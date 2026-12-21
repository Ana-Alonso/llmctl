"""Push local GGUF models to a remote homelab server with pre-transfer hardware verification."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.gguf import (
    _SPLIT_SHARD_RE,
    GgufError,
    GgufInfo,
    VramEstimate,
    estimate_vram_fit,
    parse_gguf_header,
    resolve_preset_gguf,
)
from llmctl.hardware import GpuInfo, HardwareInfo
from llmctl.hf import default_alias_for_local_file
from llmctl.i18n import tr
from llmctl.importer import (
    discover_ollama_models,
    resolve_jan_models_dir,
    resolve_lmstudio_models_dir,
    resolve_ollama_models_dir,
    scan_gguf_directory,
)
from llmctl.nodes import DEFAULT_BRIDGE_REMOTE_PORT
from llmctl.presets import get_preset
from llmctl.ui import Console

DEFAULT_REMOTE_MODELS_DIR = "~/.local/share/llmctl/models"


class PushError(RuntimeError):
    """Raised when local resolution, remote hardware probing, or transfer fails."""


@dataclass
class LocalPushSource:
    """Resolved local model artifact(s) ready for remote compatibility checking and transfer."""

    alias: str
    gguf_path: Path
    files: list[Path]
    mmproj_path: Path | None = None
    source_kind: str = "file"


@dataclass
class RemoteFitEvaluation:
    """Result of evaluating whether a local GGUF can run on a remote server's hardware."""

    can_run: bool
    verdict: str  # fits_gpu | fits_offload | fits_cpu | needs_gpu | too_large
    needed_gb: float
    remote_total_budget_gb: float
    estimate: VramEstimate
    remote_hw: HardwareInfo
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            "can_run": self.can_run,
            "verdict": self.verdict,
            "needed_gb": round(self.needed_gb, 3),
            "remote_total_budget_gb": round(self.remote_total_budget_gb, 3),
            "reason": self.reason,
            "estimate": self.estimate.to_dict(),
            "remote_hardware": self.remote_hw.to_dict(),
        }


def _collect_gguf_shards(gguf_path: Path) -> list[Path]:
    """Return all shard files belonging to a split GGUF (or `[gguf_path]` for single files)."""
    m = _SPLIT_SHARD_RE.match(gguf_path.name)
    if not m or not gguf_path.parent.is_dir():
        return [gguf_path]
    stem = m.group("stem")
    total = int(m.group("total"))
    shards: list[Path] = []
    for idx in range(1, total + 1):
        cand = gguf_path.parent / f"{stem}-{idx:05d}-of-{total:05d}.gguf"
        if cand.is_file():
            shards.append(cand)
    return shards if shards else [gguf_path]


def _detect_sibling_mmproj(gguf_path: Path) -> Path | None:
    """Find an unambiguous sibling `*mmproj*.gguf` in the same folder as *gguf_path*."""
    if not gguf_path.parent.is_dir():
        return None
    candidates = sorted(
        p for p in gguf_path.parent.glob("*.gguf") if p.is_file() and "mmproj" in p.name.lower()
    )
    if len(candidates) == 1:
        return candidates[0]
    return None


def resolve_local_model_for_push(
    config: AppConfig,
    target: str,
    *,
    name: str | None = None,
    mmproj: str | None = None,
    source_app: str | None = None,
) -> LocalPushSource:
    """Resolve a local `.gguf` file, `models.ini` alias, or Ollama/LM Studio/Jan model."""
    clean = target.strip()
    if not clean:
        raise PushError(
            tr(
                "Indica un archivo .gguf o alias local a enviar.",
                "Specify a local .gguf file or model alias to push.",
            )
        )

    explicit_mmproj = Path(mmproj).expanduser() if mmproj else None
    if explicit_mmproj is not None and not explicit_mmproj.is_file():
        raise PushError(
            tr("Archivo mmproj no encontrado: {p}", "mmproj file not found: {p}", p=explicit_mmproj)
        )

    # 1. Explicit importer source (--from ollama|lmstudio|jan)
    if source_app:
        src = source_app.strip().lower()
        discovered = []
        if src == "ollama":
            odir = resolve_ollama_models_dir()
            if odir is not None:
                discovered = discover_ollama_models(odir)
        elif src == "lmstudio":
            ldir = resolve_lmstudio_models_dir()
            if ldir is not None:
                discovered = scan_gguf_directory(ldir)
        elif src == "jan":
            jdir = resolve_jan_models_dir()
            if jdir is not None:
                discovered = scan_gguf_directory(jdir)
        else:
            raise PushError(f"Unsupported --from source: {source_app}")
        needle = clean.lower()
        hit = next(
            (
                d
                for d in discovered
                if d.alias.lower() == needle
                or d.model_path.name.lower() == needle
                or needle in d.alias.lower()
            ),
            None,
        )
        if hit is None:
            raise PushError(
                tr(
                    "No se encontró «{t}» en {src}.",
                    "Model '{t}' was not found in {src}.",
                    t=clean,
                    src=src,
                )
            )
        chosen_mmproj = explicit_mmproj or hit.mmproj_path
        shards = _collect_gguf_shards(hit.model_path)
        files = list(shards) + ([chosen_mmproj] if chosen_mmproj else [])
        return LocalPushSource(
            alias=(name or hit.alias).strip(),
            gguf_path=hit.model_path,
            files=files,
            mmproj_path=chosen_mmproj,
            source_kind=src,
        )

    # 2. Direct file path
    cand = Path(clean).expanduser()
    if cand.is_file():
        chosen_mmproj = explicit_mmproj or _detect_sibling_mmproj(cand)
        shards = _collect_gguf_shards(cand)
        files = list(shards) + ([chosen_mmproj] if chosen_mmproj else [])
        alias = (name or default_alias_for_local_file(cand)).strip()
        return LocalPushSource(
            alias=alias,
            gguf_path=cand,
            files=files,
            mmproj_path=chosen_mmproj,
            source_kind="file",
        )

    # 3. Local models.ini preset alias
    preset = get_preset(config.models_ini, clean)
    if preset is not None:
        gguf_path = resolve_preset_gguf(preset, config.hf_cache)
        if gguf_path is None:
            raise PushError(
                tr(
                    "El preset [{a}] no tiene un archivo .gguf descargado en disco. "
                    "Descárgalo primero o pasa la ruta del archivo .gguf.",
                    "Preset [{a}] does not have a local .gguf file on disk.",
                    a=preset.name,
                )
            )
        preset_mmproj_raw = str(preset.options.get("mmproj") or "").strip()
        preset_mmproj = Path(preset_mmproj_raw).expanduser() if preset_mmproj_raw else None
        if preset_mmproj is not None and not preset_mmproj.is_file():
            preset_mmproj = None
        chosen_mmproj = explicit_mmproj or preset_mmproj or _detect_sibling_mmproj(gguf_path)
        shards = _collect_gguf_shards(gguf_path)
        files = list(shards) + ([chosen_mmproj] if chosen_mmproj else [])
        return LocalPushSource(
            alias=(name or preset.name).strip(),
            gguf_path=gguf_path,
            files=files,
            mmproj_path=chosen_mmproj,
            source_kind="preset",
        )

    raise PushError(
        tr(
            "No se encontró el archivo .gguf ni el alias local «{t}».",
            "Neither local .gguf file nor preset alias '{t}' was found.",
            t=clean,
        )
    )


def hardware_info_from_dict(data: dict[str, Any]) -> HardwareInfo:
    """Reconstruct a *HardwareInfo* instance from `llmctl --json gpu` output."""
    gpus_raw = data.get("gpus") or []
    gpus: list[GpuInfo] = []
    if isinstance(gpus_raw, list):
        for g in gpus_raw:
            if not isinstance(g, dict):
                continue
            gpus.append(
                GpuInfo(
                    vendor=str(g.get("vendor") or "gpu"),
                    name=str(g.get("name") or "GPU"),
                    vram_total_gb=float(g.get("vram_total_gb") or 0.0),
                    vram_used_gb=(
                        float(g["vram_used_gb"]) if g.get("vram_used_gb") is not None else None
                    ),
                    utilization_pct=(
                        float(g["utilization_pct"])
                        if g.get("utilization_pct") is not None
                        else None
                    ),
                    unified_memory=bool(g.get("unified_memory", False)),
                )
            )
    return HardwareInfo(
        os_name=str(data.get("os_name") or "linux"),
        arch=str(data.get("arch") or "x86_64"),
        ram_total_gb=float(data.get("ram_total_gb") or 0.0),
        ram_available_gb=(
            float(data["ram_available_gb"]) if data.get("ram_available_gb") is not None else None
        ),
        ram_usable_gb=float(data.get("ram_usable_gb") or 0.0),
        vram_total_gb=float(data.get("vram_total_gb") or 0.0),
        vram_used_gb=(
            float(data["vram_used_gb"]) if data.get("vram_used_gb") is not None else None
        ),
        vram_safe_gb=float(data.get("vram_safe_gb") or 0.0),
        unified_memory=bool(data.get("unified_memory", False)),
        cpu_cores_physical=int(data.get("cpu_cores_physical") or 1),
        cpu_cores_logical=int(data.get("cpu_cores_logical") or 1),
        gpus=gpus,
    )


# Non-interactive SSH shells on Debian/Ubuntu often lack ~/.local/bin in PATH.
_REMOTE_PATH_PREFIX = 'export PATH="$HOME/.local/bin:$PATH"; '


def _ssh_base_cmd(ssh_target: str, ssh_port: int = 22) -> list[str]:
    from llmctl.nodes import validate_ssh_target

    try:
        clean_target = validate_ssh_target(ssh_target)
    except ValueError as exc:
        raise PushError(str(exc)) from exc
    ssh_bin = shutil.which("ssh")
    if not ssh_bin:
        raise PushError(
            tr("No se encontró el binario 'ssh' en PATH.", "'ssh' binary not found in PATH.")
        )
    cmd = [ssh_bin]
    if ssh_port != 22:
        cmd.extend(["-p", str(int(ssh_port))])
    cmd.extend(["--", clean_target])
    return cmd


def probe_remote_hardware(
    ssh_target: str,
    *,
    ssh_port: int = 22,
    timeout: float = 20.0,
) -> HardwareInfo:
    """Query the remote server's real GPU/VRAM/RAM capacity via `ssh <target> llmctl --json gpu`."""
    cmd = [*_ssh_base_cmd(ssh_target, ssh_port), f"{_REMOTE_PATH_PREFIX}llmctl --json gpu"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise PushError(
            tr(
                "No se pudo conectar por SSH con {t}: {err}",
                "Could not connect via SSH to {t}: {err}",
                t=ssh_target,
                err=exc,
            )
        ) from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise PushError(
            tr(
                "No se pudo consultar el hardware remoto en {t} (¿está llmctl instalado allí?): "
                "{err}",
                "Failed to probe remote hardware on {t} (is llmctl installed there?): {err}",
                t=ssh_target,
                err=detail or f"exit {proc.returncode}",
            )
        )

    raw = proc.stdout.strip()
    start = raw.find("{")
    if start < 0:
        raise PushError(
            tr(
                "Respuesta inválida de 'llmctl --json gpu' en {t}.",
                "Invalid JSON output from 'llmctl --json gpu' on {t}.",
                t=ssh_target,
            )
        )
    try:
        parsed = json.loads(raw[start:])
    except json.JSONDecodeError as exc:
        raise PushError(f"JSON inválido desde {ssh_target}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise PushError(f"Respuesta inesperada desde {ssh_target}.")
    return hardware_info_from_dict(parsed)


def evaluate_remote_fit(
    info: GgufInfo,
    remote_hw: HardwareInfo,
    *,
    ctx_size: int | None = None,
    kv_type: str | None = None,
    gpu_only: bool = False,
) -> RemoteFitEvaluation:
    """Determine whether *info* can actually run on *remote_hw* before transferring files."""
    est = estimate_vram_fit(info, remote_hw, ctx_size=ctx_size, kv_type=kv_type)
    needed_gb = est.total_vram_gb

    if remote_hw.unified_memory:
        total_budget_gb = remote_hw.vram_safe_gb
    elif remote_hw.vram_safe_gb > 0:
        total_budget_gb = remote_hw.vram_safe_gb + remote_hw.ram_usable_gb
    else:
        total_budget_gb = remote_hw.ram_usable_gb

    if est.fit_status == "100% GPU":
        return RemoteFitEvaluation(
            can_run=True,
            verdict="fits_gpu",
            needed_gb=needed_gb,
            remote_total_budget_gb=total_budget_gb,
            estimate=est,
            remote_hw=remote_hw,
            reason=tr(
                "Cabe al 100% en la VRAM remota ({need:.1f} GiB <= {vram:.1f} GiB útiles).",
                "Fits 100% in remote VRAM ({need:.1f} GiB <= {vram:.1f} GiB usable).",
                need=needed_gb,
                vram=remote_hw.vram_safe_gb,
            ),
        )

    if gpu_only:
        return RemoteFitEvaluation(
            can_run=False,
            verdict="needs_gpu",
            needed_gb=needed_gb,
            remote_total_budget_gb=remote_hw.vram_safe_gb,
            estimate=est,
            remote_hw=remote_hw,
            reason=tr(
                "Requiere {need:.1f} GiB y el servidor remoto solo tiene {vram:.1f} GiB de VRAM "
                "útil (--gpu-only activo).",
                "Requires {need:.1f} GiB and remote server only has {vram:.1f} GiB usable VRAM "
                "(--gpu-only set).",
                need=needed_gb,
                vram=remote_hw.vram_safe_gb,
            ),
        )

    if needed_gb <= total_budget_gb:
        verdict = "fits_offload" if est.fit_status == "GPU + RAM" else "fits_cpu"
        reason = (
            tr(
                "Cabe en el servidor en modo híbrido GPU+RAM ({need:.1f} GiB <= {tot:.1f} GiB "
                "combinados, {ngl}/{layers} capas en GPU).",
                "Fits on remote server with GPU+RAM offload ({need:.1f} GiB <= {tot:.1f} GiB "
                "combined, {ngl}/{layers} GPU layers).",
                need=needed_gb,
                tot=total_budget_gb,
                ngl=est.recommended_gpu_layers,
                layers=est.total_layers,
            )
            if verdict == "fits_offload"
            else tr(
                "Cabe en la RAM del servidor en modo CPU ({need:.1f} GiB <= {tot:.1f} GiB útiles).",
                "Fits in remote server RAM in CPU mode ({need:.1f} GiB <= {tot:.1f} GiB usable).",
                need=needed_gb,
                tot=total_budget_gb,
            )
        )
        return RemoteFitEvaluation(
            can_run=True,
            verdict=verdict,
            needed_gb=needed_gb,
            remote_total_budget_gb=total_budget_gb,
            estimate=est,
            remote_hw=remote_hw,
            reason=reason,
        )

    return RemoteFitEvaluation(
        can_run=False,
        verdict="too_large",
        needed_gb=needed_gb,
        remote_total_budget_gb=total_budget_gb,
        estimate=est,
        remote_hw=remote_hw,
        reason=tr(
            "Demasiado grande para el servidor remoto: necesita ~{need:.1f} GiB (pesos + KV cache) "
            "y el servidor solo dispone de ~{tot:.1f} GiB utilizables "
            "(VRAM {vram:.1f} GiB + RAM útil {ram:.1f} GiB).",
            "Too large for the remote server: requires ~{need:.1f} GiB (weights + KV cache) "
            "and remote host only has ~{tot:.1f} GiB usable "
            "(VRAM {vram:.1f} GiB + usable RAM {ram:.1f} GiB).",
            need=needed_gb,
            tot=total_budget_gb,
            vram=remote_hw.vram_safe_gb,
            ram=remote_hw.ram_usable_gb,
        ),
    )


def _transfer_files_to_remote(
    files: list[Path],
    ssh_target: str,
    remote_dir: str,
    *,
    ssh_port: int = 22,
) -> str:
    """Transfer *files* to *ssh_target*:*remote_dir* using `rsync` (fallback `scp`)."""
    # Ensure remote directory exists (supports leading ~/ safely without quoting ~)
    clean_dir = remote_dir.strip().rstrip("/")
    if clean_dir.startswith("~/"):
        mkdir_expr = f'mkdir -p "$HOME"/{shlex.quote(clean_dir[2:])}'
    elif clean_dir == "~":
        mkdir_expr = 'mkdir -p "$HOME"'
    else:
        mkdir_expr = f"mkdir -p {shlex.quote(clean_dir)}"

    mk_proc = subprocess.run(
        [*_ssh_base_cmd(ssh_target, ssh_port), mkdir_expr],
        capture_output=True,
        text=True,
        check=False,
    )
    if mk_proc.returncode != 0:
        raise PushError(
            tr(
                "No se pudo crear la carpeta remota {d}: {err}",
                "Could not create remote directory {d}: {err}",
                d=clean_dir,
                err=(mk_proc.stderr or mk_proc.stdout).strip(),
            )
        )

    dest = f"{ssh_target.strip()}:{clean_dir}/"
    rsync_bin = shutil.which("rsync")
    if rsync_bin:
        ssh_opt = f"ssh -p {int(ssh_port)}" if ssh_port != 22 else "ssh"
        cmd = [
            rsync_bin,
            "-avh",
            "--partial",
            "--progress",
            "-e",
            ssh_opt,
            *[str(f) for f in files],
            dest,
        ]
        tool_used = "rsync"
    else:
        scp_bin = shutil.which("scp")
        if not scp_bin:
            raise PushError(
                tr(
                    "No se encontró 'rsync' ni 'scp' en PATH.",
                    "Neither 'rsync' nor 'scp' was found in PATH.",
                )
            )
        cmd = [scp_bin]
        if ssh_port != 22:
            cmd.extend(["-P", str(int(ssh_port))])
        cmd.extend([*[str(f) for f in files], dest])
        tool_used = "scp"

    proc = subprocess.run(cmd, check=False)
    if proc.returncode != 0:
        raise PushError(
            tr(
                "Error transfiriendo archivos con {tool} (código {rc}).",
                "File transfer via {tool} failed (exit code {rc}).",
                tool=tool_used,
                rc=proc.returncode,
            )
        )
    return tool_used


def _register_and_tune_remote(
    ssh_target: str,
    remote_gguf: str,
    alias: str,
    *,
    remote_mmproj: str | None = None,
    ssh_port: int = 22,
    no_restart: bool = False,
) -> tuple[bool, str]:
    """Run remote `llmctl add` + `llmctl tune --apply` over SSH."""

    def _remote_path_expr(p: str) -> str:
        if p.startswith("~/"):
            return f'"$HOME"/{shlex.quote(p[2:])}'
        return shlex.quote(p)

    add_parts = [
        "llmctl",
        "add",
        _remote_path_expr(remote_gguf),
        "--name",
        shlex.quote(alias),
        "--no-restart",
    ]
    if remote_mmproj:
        add_parts.extend(["--mmproj", _remote_path_expr(remote_mmproj)])

    tune_parts = ["llmctl", "tune", shlex.quote(alias), "--apply"]
    if no_restart:
        tune_parts.append("--no-restart")

    remote_script = f"{_REMOTE_PATH_PREFIX}{' '.join(add_parts)} && {' '.join(tune_parts)}"
    proc = subprocess.run(
        [*_ssh_base_cmd(ssh_target, ssh_port), remote_script],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip()
    return True, (proc.stdout or "").strip()


def run_push_model(
    config: AppConfig,
    console: Console,
    *,
    target: str,
    ssh_target: str | None = None,
    name: str | None = None,
    mmproj: str | None = None,
    source_app: str | None = None,
    remote_dir: str = DEFAULT_REMOTE_MODELS_DIR,
    ssh_port: int | None = None,
    ctx_size: int | None = None,
    kv_type: str | None = None,
    gpu_only: bool = False,
    check_only: bool = False,
    copy_only: bool = False,
    force: bool = False,
    no_restart: bool = False,
) -> int:
    """Check remote server hardware compatibility and push a local GGUF model if it fits."""
    eff_ssh = (ssh_target or config.homelab_ssh_target or "").strip()
    if not eff_ssh:
        console.error(
            tr(
                "Indica el servidor destino por SSH (ej: llmctl push modelo.gguf usuario@servidor) "
                "o configúralo con 'llmctl --set-homelab'.",
                "Provide a destination SSH server (e.g. llmctl push model.gguf user@server) "
                "or configure it with 'llmctl --set-homelab'.",
            )
        )
        return 1
    eff_port = int(ssh_port or config.homelab_ssh_port or 22)

    try:
        src = resolve_local_model_for_push(
            config, target, name=name, mmproj=mmproj, source_app=source_app
        )
        gguf_info = parse_gguf_header(src.gguf_path)
        remote_hw = probe_remote_hardware(eff_ssh, ssh_port=eff_port)
    except (PushError, GgufError) as exc:
        console.error(str(exc))
        return 1

    ev = evaluate_remote_fit(
        gguf_info,
        remote_hw,
        ctx_size=ctx_size,
        kv_type=kv_type,
        gpu_only=gpu_only,
    )

    hybrid_bridge_cmd = f"llmctl node bridge {eff_ssh}"
    hybrid_add_cmd = f"llmctl node add mi-nodo http://127.0.0.1:{DEFAULT_BRIDGE_REMOTE_PORT}"

    if not console.json_mode:
        console.header(
            tr(
                "Comprobación de hardware remoto ({host})",
                "Remote hardware check ({host})",
                host=eff_ssh,
            )
        )
        console.info(
            f"Modelo: {src.alias} ({gguf_info.quantization}, {gguf_info.weights_gb:.2f} GiB "
            f"pesos · ~{ev.needed_gb:.2f} GiB con KV cache ctx={ev.estimate.ctx_size})"
        )
        console.info(
            f"Servidor remoto: VRAM útil {remote_hw.vram_safe_gb:.1f} GiB · "
            f"RAM útil {remote_hw.ram_usable_gb:.1f} GiB · "
            f"CPU {remote_hw.cpu_cores_physical}c/{remote_hw.cpu_cores_logical}t"
        )

    if not ev.can_run and not force:
        if console.json_mode:
            console.emit_json(
                {
                    "ok": False,
                    "transferred": False,
                    "recommend_hybrid": True,
                    "alias": src.alias,
                    "ssh_target": eff_ssh,
                    "evaluation": ev.to_dict(),
                    "hybrid_commands": {
                        "local_bridge": hybrid_bridge_cmd,
                        "server_register": hybrid_add_cmd,
                    },
                }
            )
            return 2

        console.warn(ev.reason)
        console.line("")
        console.warn(
            tr(
                "Envío cancelado: este modelo debe ejecutarse en LOCAL (no cabe en el servidor).",
                "Transfer cancelled: this model should run LOCALLY (does not fit on the server).",
            )
        )
        console.info(
            tr(
                "Puedes usar el Modo Híbrido (el modelo corre en este equipo, pero tus "
                "conversaciones, proyectos, memoria y MCPs siguen viviendo en el servidor):\n"
                "  1. En este equipo (local):  {bridge}\n"
                "  2. En el servidor (1 vez):  {reg}\n"
                "  (Si quieres forzar la copia igualmente, añade --force.)",
                "You can use Hybrid Mode (model runs on this machine while conversations, "
                "projects, memory, and MCPs stay on the server):\n"
                "  1. On this machine (local): {bridge}\n"
                "  2. On the server (once):    {reg}\n"
                "  (Pass --force to transfer anyway.)",
                bridge=hybrid_bridge_cmd,
                reg=hybrid_add_cmd,
            )
        )
        return 2

    if check_only:
        if console.json_mode:
            console.emit_json(
                {
                    "ok": ev.can_run,
                    "check_only": True,
                    "transferred": False,
                    "alias": src.alias,
                    "ssh_target": eff_ssh,
                    "evaluation": ev.to_dict(),
                }
            )
        else:
            console.ok(ev.reason)
            console.info(
                tr(
                    "Modo --check-only: no se copiaron archivos.",
                    "Dry-run (--check-only): no files were transferred.",
                )
            )
        return 0 if ev.can_run else 2

    if not console.json_mode:
        if ev.can_run:
            console.ok(ev.reason)
        else:
            console.warn(
                tr(
                    "Aviso (--force): {reason}",
                    "Warning (--force): {reason}",
                    reason=ev.reason,
                )
            )
        console.info(
            tr(
                "Enviando {n} archivo(s) a {host}:{dir}...",
                "Transferring {n} file(s) to {host}:{dir}...",
                n=len(src.files),
                host=eff_ssh,
                dir=remote_dir,
            )
        )

    try:
        tool_used = _transfer_files_to_remote(src.files, eff_ssh, remote_dir, ssh_port=eff_port)
    except PushError as exc:
        console.error(str(exc))
        return 1

    clean_dir = remote_dir.strip().rstrip("/")
    remote_gguf = f"{clean_dir}/{src.gguf_path.name}"
    remote_mmproj = f"{clean_dir}/{src.mmproj_path.name}" if src.mmproj_path else None

    registered = False
    reg_detail = ""
    if not copy_only:
        registered, reg_detail = _register_and_tune_remote(
            eff_ssh,
            remote_gguf,
            src.alias,
            remote_mmproj=remote_mmproj,
            ssh_port=eff_port,
            no_restart=no_restart,
        )

    if console.json_mode:
        console.emit_json(
            {
                "ok": True if copy_only else registered,
                "transferred": True,
                "tool": tool_used,
                "alias": src.alias,
                "ssh_target": eff_ssh,
                "remote_gguf": remote_gguf,
                "remote_mmproj": remote_mmproj,
                "registered": registered,
                "register_detail": reg_detail,
                "evaluation": ev.to_dict(),
            }
        )
        return 0 if (copy_only or registered) else 1

    if copy_only:
        console.ok(
            tr(
                "Archivos copiados vía {tool} en {host}:{path}.",
                "Files copied via {tool} to {host}:{path}.",
                tool=tool_used,
                host=eff_ssh,
                path=remote_gguf,
            )
        )
        return 0

    if registered:
        console.ok(
            tr(
                "Modelo [{a}] enviado, registrado y ajustado automáticamente en {host}.",
                "Model [{a}] pushed, registered, and auto-tuned on {host}.",
                a=src.alias,
                host=eff_ssh,
            )
        )
        return 0

    console.warn(
        tr(
            "Archivos copiados en {path}, pero falló el registro remoto: {err}",
            "Files copied to {path}, but remote registration failed: {err}",
            path=remote_gguf,
            err=reg_detail,
        )
    )
    return 1
