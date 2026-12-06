"""Official ggml-org/llama.cpp binary installer and updater (`llmctl server install/update`)."""

from __future__ import annotations

import io
import json
import os
import platform
import shutil
import stat
import subprocess
import tarfile
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from llmctl.cache import format_bytes
from llmctl.config import AppConfig, set_config_server_binary
from llmctl.hardware import HardwareInfo, detect_hardware
from llmctl.http_client import HttpError, download_bytes, request_json
from llmctl.ui import Console

LLAMA_CPP_RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases"
LLAMA_APP_INSTALL_SH = "https://llama.app/install.sh"
LLAMA_APP_INSTALL_PS1 = "https://llama.app/install.ps1"


@dataclass
class ReleaseAssetChoice:
    """Selected official llama.cpp release archive."""

    tag: str
    asset_name: str
    download_url: str
    size_bytes: int
    backend: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def infer_accel_backend(hw: HardwareInfo, requested: str = "auto") -> str:
    """Choose best llama.cpp binary flavor: metal | cuda | vulkan | cpu."""
    clean = requested.strip().lower()
    if clean in {"metal", "cuda", "vulkan", "cpu"}:
        return clean
    if hw.os_name == "darwin":
        return "metal" if hw.arch.lower() in {"arm64", "aarch64"} else "cpu"
    vendors = {g.vendor for g in hw.gpus}
    if "nvidia" in vendors:
        return "cuda"
    if "vulkan" in vendors or "amd" in vendors or "igpu" in vendors:
        return "vulkan"
    return "cpu"


def select_release_asset(
    release_data: dict[str, Any],
    *,
    sys_platform: str,
    arch: str,
    backend: str,
) -> ReleaseAssetChoice | None:
    """Pick the matching official llama.cpp prebuilt archive for OS, arch, and backend."""
    tag = str(release_data.get("tag_name") or "").strip()
    assets = release_data.get("assets")
    if not tag or not isinstance(assets, list):
        return None

    arch_l = arch.lower()
    is_arm = arch_l in {"arm64", "aarch64"}
    is_x64 = arch_l in {"x86_64", "amd64", "x64"}

    def is_archive(name: str) -> bool:
        low = name.lower()
        return (low.endswith((".zip", ".tar.gz", ".tgz"))) and (
            "cudart" not in low and "xcframework" not in low
        )

    candidates = [
        a
        for a in assets
        if isinstance(a, dict) and isinstance(a.get("name"), str) and is_archive(str(a["name"]))
    ]

    patterns: list[list[str]] = []
    if sys_platform == "darwin":
        if is_arm:
            patterns = [["macos", "arm64"]]
        elif is_x64:
            patterns = [["macos", "x64"]]
    elif sys_platform == "win32":
        if is_arm:
            patterns = [["win", "arm64"]]
        elif is_x64:
            if backend == "cuda":
                patterns = [["win", "cuda", "x64"], ["win", "vulkan", "x64"], ["win", "cpu", "x64"]]
            elif backend == "vulkan":
                patterns = [["win", "vulkan", "x64"], ["win", "cpu", "x64"]]
            else:
                patterns = [["win", "cpu", "x64"], ["win", "vulkan", "x64"]]
    else:
        # Linux
        if is_arm:
            patterns = [["ubuntu", "arm64"], ["linux", "arm64"]]
        elif is_x64:
            if backend == "vulkan":
                patterns = [["ubuntu", "vulkan", "x64"], ["ubuntu", "x64"]]
            elif backend == "cuda":
                patterns = [
                    ["ubuntu", "cuda", "x64"],
                    ["ubuntu", "vulkan", "x64"],
                    ["ubuntu", "x64"],
                ]
            else:
                patterns = [["ubuntu", "x64"]]

    for required_tokens in patterns:
        for asset in candidates:
            name_low = str(asset["name"]).lower()
            if all(tok in name_low for tok in required_tokens):
                # Avoid picking GPU/accelerator-specific builds when plain CPU was requested
                if required_tokens in (["ubuntu", "x64"], ["ubuntu", "arm64"]) and any(
                    extra in name_low
                    for extra in (
                        "vulkan",
                        "cuda",
                        "rocm",
                        "sycl",
                        "kompute",
                        "openvino",
                        "opencl",
                        "zdnn",
                    )
                ):
                    continue
                return ReleaseAssetChoice(
                    tag=tag,
                    asset_name=str(asset["name"]),
                    download_url=str(asset.get("browser_download_url") or ""),
                    size_bytes=int(asset.get("size") or 0),
                    backend=backend,
                )
    return None


def _safe_extract_archive(data: bytes, asset_name: str, dest: Path) -> None:
    """Safely extract .zip or .tar.gz archive blocking path traversal."""
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()

    if asset_name.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for member in zf.infolist():
                target = (dest / member.filename).resolve()
                if not target.is_relative_to(dest_resolved):
                    raise ValueError(f"Ruta insegura en zip: {member.filename!r}")
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(member))
        return

    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tf:
        for member in tf.getmembers():
            target = (dest / member.name).resolve()
            if not target.is_relative_to(dest_resolved):
                raise ValueError(f"Ruta insegura en tar: {member.name!r}")
            if member.issym() or member.islnk():
                link_target = (target.parent / member.linkname).resolve()
                if not link_target.is_relative_to(dest_resolved):
                    raise ValueError(f"Enlace inseguro en tar: {member.name!r}")
        tf.extractall(dest, filter="data")


def _find_extracted_binary(root: Path, sys_platform: str) -> Path | None:
    exe_name = "llama-server.exe" if sys_platform == "win32" else "llama-server"
    for dirpath, _, filenames in os.walk(root):
        if exe_name in filenames:
            return Path(dirpath) / exe_name
    return None


def _read_installed_meta(base_dir: Path) -> dict[str, object]:
    meta_file = base_dir / "installed.json"
    if not meta_file.is_file():
        return {}
    try:
        data = json.loads(meta_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _has_binary_release_assets(release: dict[str, Any]) -> bool:
    """Return True when a GitHub release contains prebuilt binary archives (not just metadata)."""
    assets = release.get("assets")
    if not isinstance(assets, list):
        return False
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").lower()
        if name.endswith((".zip", ".tar.gz", ".tgz")) and "-bin-" in name:
            return True
    return False


def fetch_release_info(*, tag: str | None = None) -> dict[str, Any]:
    """Query GitHub API for latest binary (or specific tag) ggml-org/llama.cpp release."""
    headers = {"Accept": "application/vnd.github+json"}
    if tag:
        url = f"{LLAMA_CPP_RELEASES_API}/tags/{tag}"
        data = request_json(url, headers=headers, timeout=20.0)
        if not isinstance(data, dict):
            raise HttpError("Respuesta inesperada de GitHub Releases.", url=url)
        return data

    latest_url = f"{LLAMA_CPP_RELEASES_API}/latest"
    latest_data = request_json(latest_url, headers=headers, timeout=20.0)
    if isinstance(latest_data, dict) and _has_binary_release_assets(latest_data):
        return latest_data

    # Upstream occasionally tags metadata-only releases (e.g. v1.1.1 with nightly-tag.txt) as
    # /latest; fall back to scanning recent releases for the newest real build with binaries.
    list_url = f"{LLAMA_CPP_RELEASES_API}?per_page=10"
    releases = request_json(list_url, headers=headers, timeout=20.0)
    if isinstance(releases, list):
        for rel in releases:
            if isinstance(rel, dict) and not rel.get("draft") and _has_binary_release_assets(rel):
                return rel

    if isinstance(latest_data, dict):
        return latest_data
    raise HttpError("Respuesta inesperada de GitHub Releases.", url=latest_url)


def _locate_llama_server_after_installer(sys_platform: str) -> Path | None:
    """Locate `llama-server` installed by llama.app in PATH or standard user bin folders."""
    exe = "llama-server.exe" if sys_platform == "win32" else "llama-server"
    found = shutil.which(exe)
    if found:
        return Path(found)
    home = Path.home()
    candidates = [
        home / ".local" / "bin" / exe,
        home / ".llama.app" / "bin" / exe,
        home / ".cargo" / "bin" / exe,
        Path("/usr/local/bin") / exe,
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def install_via_llama_app(config: AppConfig, console: Console) -> Path | None:
    """Install llama.cpp via official llama.app installer, returning binary path or None."""
    is_win = config.sys_platform == "win32"
    if is_win:
        ps_bin = shutil.which("pwsh") or shutil.which("powershell")
        if not ps_bin:
            return None
        cmd = [ps_bin, "-NoProfile", "-Command", f"irm {LLAMA_APP_INSTALL_PS1} | iex"]
        label = LLAMA_APP_INSTALL_PS1
    else:
        curl_bin = shutil.which("curl")
        sh_bin = shutil.which("sh")
        if not curl_bin or not sh_bin:
            return None
        cmd = [sh_bin, "-c", f"curl -LsSf {LLAMA_APP_INSTALL_SH} | sh"]
        label = LLAMA_APP_INSTALL_SH

    if not console.json_mode:
        console.info(f"Instalando llama.cpp con instalador oficial ({label})...")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300.0, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return _locate_llama_server_after_installer(config.sys_platform)


def install_llama_server(
    config: AppConfig,
    console: Console,
    *,
    tag: str | None = None,
    backend_pref: str = "auto",
    install_dir: Path | None = None,
    dry_run: bool = False,
    update_only_if_newer: bool = False,
) -> int:
    """Install official llama-server (via llama.app installer or GitHub Releases) into config."""
    hw = detect_hardware(sys_platform=config.sys_platform, arch=platform.machine())
    accel = infer_accel_backend(hw, backend_pref)
    base_dir = install_dir if install_dir is not None else (config.state_dir / "bin" / "llama.cpp")

    # Prefer official llama.app one-line installer for standard default installs
    if (
        tag is None
        and install_dir is None
        and backend_pref == "auto"
        and not dry_run
        and not update_only_if_newer
    ):
        via_app = install_via_llama_app(config, console)
        if via_app is not None and via_app.is_file():
            set_config_server_binary(config.config_file, via_app)
            config.server_binary = via_app
            if console.json_mode:
                console.emit_json(
                    {
                        "ok": True,
                        "source": "llama.app",
                        "binary": str(via_app),
                    }
                )
            else:
                console.ok(f"llama-server instalado vía llama.app en {via_app}.")
                console.ok(f"Ruta guardada en {config.config_file} ([server].binary).")
            return 0

    try:
        release = fetch_release_info(tag=tag)
    except HttpError as exc:
        console.error(f"No se pudo consultar GitHub Releases de llama.cpp: {exc}")
        return 1

    choice = select_release_asset(
        release,
        sys_platform=config.sys_platform,
        arch=hw.arch,
        backend=accel,
    )
    if choice is None or not choice.download_url:
        console.error(
            f"No se encontró un binario oficial de llama.cpp para "
            f"{config.sys_platform}/{hw.arch} (backend={accel})."
        )
        return 1

    existing = _read_installed_meta(base_dir)
    if update_only_if_newer and existing.get("tag") == choice.tag and existing.get("binary"):
        existing_bin = Path(str(existing["binary"]))
        if existing_bin.is_file():
            if console.json_mode:
                console.emit_json(
                    {
                        "up_to_date": True,
                        "tag": choice.tag,
                        "binary": str(existing_bin),
                    }
                )
            else:
                console.ok(f"llama-server ya está actualizado ({choice.tag}) en {existing_bin}.")
            return 0

    if dry_run:
        if console.json_mode:
            console.emit_json({"dry_run": True, "asset": choice.to_dict(), "dest": str(base_dir)})
        else:
            console.header("Instalación simulada (--dry-run)")
            console.info(f"Release: {choice.tag} | Backend: {choice.backend}")
            console.info(f"Asset:   {choice.asset_name} ({format_bytes(choice.size_bytes)})")
            console.info(f"URL:     {choice.download_url}")
            console.info(f"Destino: {base_dir}")
        return 0

    if not console.json_mode:
        console.line(
            f"Descargando {choice.asset_name} ({format_bytes(choice.size_bytes)}, "
            f"release {choice.tag}, backend {choice.backend})..."
        )

    last_pct = -10

    def _progress(done: int, total: int | None) -> None:
        nonlocal last_pct
        if console.json_mode or not total:
            return
        pct = int((done * 100) / total)
        if pct >= last_pct + 20 or pct == 100:
            last_pct = pct
            console.stdout.write(
                f"\r  Progreso: {pct}% ({format_bytes(done)} / {format_bytes(total)})"
            )
            console.stdout.flush()

    try:
        archive = download_bytes(choice.download_url, timeout=300.0, on_progress=_progress)
    except HttpError as exc:
        console.error(f"Error descargando {choice.asset_name}: {exc}")
        return 1

    if not console.json_mode and last_pct >= 0:
        console.stdout.write("\n")
        console.stdout.flush()

    version_dir = base_dir / choice.tag
    if version_dir.exists():
        shutil.rmtree(version_dir)

    try:
        _safe_extract_archive(archive, choice.asset_name, version_dir)
    except (tarfile.TarError, zipfile.BadZipFile, ValueError) as exc:
        console.error(f"Error extrayendo {choice.asset_name}: {exc}")
        return 1

    server_bin = _find_extracted_binary(version_dir, config.sys_platform)
    if server_bin is None:
        console.error(f"El archivo descargado no contenía llama-server en {version_dir}.")
        return 1

    if config.sys_platform != "win32":
        mode = server_bin.stat().st_mode
        server_bin.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    # Maintain a `current/` directory pointing to the extracted folder containing the binary
    current_dir = base_dir / "current"
    if current_dir.is_symlink() or current_dir.is_file():
        current_dir.unlink()
    elif current_dir.is_dir():
        shutil.rmtree(current_dir)
    shutil.copytree(server_bin.parent, current_dir)
    final_bin = current_dir / server_bin.name

    meta_payload = {
        "tag": choice.tag,
        "asset": choice.asset_name,
        "backend": choice.backend,
        "binary": str(final_bin),
    }
    (base_dir / "installed.json").write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
    set_config_server_binary(config.config_file, final_bin)

    if console.json_mode:
        console.emit_json(
            {"installed": True, **meta_payload, "config_file": str(config.config_file)}
        )
    else:
        console.ok(f"llama-server {choice.tag} instalado en {final_bin}.")
        console.info(f"Ruta guardada automáticamente en {config.config_file}.")
    return 0


def server_install_info(config: AppConfig, console: Console) -> int:
    """Display installed/detected llama-server binary metadata."""
    base_dir = config.state_dir / "bin" / "llama.cpp"
    meta = _read_installed_meta(base_dir)
    payload = {
        "active_binary": str(config.server_binary) if config.server_binary else None,
        "managed_dir": str(base_dir),
        "managed_install": meta or None,
    }
    if console.json_mode:
        console.emit_json(payload)
        return 0
    console.header("Binario llama-server")
    console.line(f"  Detectado: {payload['active_binary'] or '(no encontrado)'}")
    console.line(f"  Gestionado: {meta.get('tag', 'ninguno')} ({meta.get('backend', '-')})")
    return 0
