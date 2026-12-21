"""Zero-copy importers for Ollama models and local GGUF directories (`import` / `scan`)."""

from __future__ import annotations

import contextlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

from llmctl.cache import format_bytes
from llmctl.config import AppConfig
from llmctl.hardware import (
    detect_hardware,
    recommended_cpu_ctx_size,
    recommended_cpu_threads,
)
from llmctl.hf import default_alias_for_local_file, pick_best_mmproj
from llmctl.presets import add_preset, get_preset
from llmctl.service import select_backend
from llmctl.ui import Console

GIB = 1024**3
OLLAMA_MODEL_MEDIA_TYPE = "application/vnd.ollama.image.model"
OLLAMA_PROJECTOR_MEDIA_TYPE = "application/vnd.ollama.image.projector"


@dataclass
class DiscoveredModel:
    """A GGUF model discovered on disk (from Ollama blobs or a local folder)."""

    alias: str
    source: str
    model_path: Path
    size_bytes: int
    mmproj_path: Path | None = None
    fit_tag: str = ""

    @property
    def size_gb(self) -> float:
        return self.size_bytes / GIB

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["model_path"] = str(self.model_path)
        data["mmproj_path"] = str(self.mmproj_path) if self.mmproj_path else None
        data["size_gb"] = round(self.size_gb, 3)
        return data


def _is_gguf_file(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        with path.open("rb") as fh:
            return fh.read(4) == b"GGUF"
    except OSError:
        return False


def _fit_tag_for_size(size_gb: float, vram_safe_gb: float) -> str:
    if vram_safe_gb > 0 and size_gb <= vram_safe_gb:
        return "100% GPU"
    if vram_safe_gb > 0:
        return "GPU + RAM"
    return "CPU / RAM"


def resolve_ollama_models_dir(
    *,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path | None:
    """Locate Ollama's models directory across Linux, macOS, and Windows."""
    environ = os.environ if env is None else env
    user_home = Path.home() if home is None else home

    candidates: list[Path] = []
    override = environ.get("OLLAMA_MODELS", "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    candidates.extend(
        [
            user_home / ".ollama" / "models",
            Path("/usr/share/ollama/.ollama/models"),
            Path("/var/lib/ollama/.ollama/models"),
        ]
    )
    for cand in candidates:
        if (cand / "manifests").is_dir() and (cand / "blobs").is_dir():
            return cand
    return None


def _digest_to_blob_path(blobs_dir: Path, digest: str) -> Path:
    filename = digest.strip().replace(":", "-")
    return blobs_dir / filename


def discover_ollama_models(
    ollama_dir: Path,
    *,
    vram_safe_gb: float = 0.0,
) -> list[DiscoveredModel]:
    """Parse Ollama manifests and resolve underlying GGUF model & projector blobs."""
    manifests_dir = ollama_dir / "manifests"
    blobs_dir = ollama_dir / "blobs"
    if not manifests_dir.is_dir() or not blobs_dir.is_dir():
        return []

    found: list[DiscoveredModel] = []
    seen_aliases: set[str] = set()

    for root, _, files in os.walk(manifests_dir):
        for tag_file in sorted(files):
            manifest_path = Path(root) / tag_file
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, json.JSONDecodeError):
                continue
            layers = data.get("layers") if isinstance(data, dict) else None
            if not isinstance(layers, list):
                continue

            model_blob: Path | None = None
            mmproj_blob: Path | None = None
            for layer in layers:
                if not isinstance(layer, dict):
                    continue
                media_type = str(layer.get("mediaType") or "")
                digest = str(layer.get("digest") or "")
                if not digest:
                    continue
                blob_path = _digest_to_blob_path(blobs_dir, digest)
                if media_type == OLLAMA_MODEL_MEDIA_TYPE and _is_gguf_file(blob_path):
                    model_blob = blob_path
                elif media_type == OLLAMA_PROJECTOR_MEDIA_TYPE and blob_path.is_file():
                    mmproj_blob = blob_path

            if model_blob is None:
                continue

            model_name = manifest_path.parent.name.lower()
            tag_name = manifest_path.name.lower()
            alias = model_name if tag_name == "latest" else f"{model_name}-{tag_name}"
            if alias in seen_aliases:
                continue
            seen_aliases.add(alias)

            size_bytes = model_blob.stat().st_size
            found.append(
                DiscoveredModel(
                    alias=alias,
                    source=f"ollama:{model_name}:{tag_name}",
                    model_path=model_blob.resolve(),
                    size_bytes=size_bytes,
                    mmproj_path=mmproj_blob.resolve() if mmproj_blob else None,
                    fit_tag=_fit_tag_for_size(size_bytes / GIB, vram_safe_gb),
                )
            )

    found.sort(key=lambda item: item.alias)
    return found


def scan_gguf_directory(
    directory: Path,
    *,
    vram_safe_gb: float = 0.0,
) -> list[DiscoveredModel]:
    """Recursively scan *directory* for local .gguf models and pair sibling mmproj files."""
    root_dir = directory.expanduser().resolve()
    if not root_dir.is_dir():
        return []

    by_dir: dict[Path, list[Path]] = {}
    for cur_root, dirnames, filenames in os.walk(root_dir):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        cur_path = Path(cur_root)
        ggufs = [cur_path / f for f in sorted(filenames) if f.lower().endswith(".gguf")]
        if ggufs:
            by_dir[cur_path] = ggufs

    discovered: list[DiscoveredModel] = []
    seen_aliases: set[str] = set()

    shard_re = re.compile(r"^(.*)-(\d{5})-of-(\d{5})\.gguf$", re.IGNORECASE)
    for folder, files in sorted(by_dir.items()):
        mmprojs = [f.name for f in files if "mmproj" in f.name.lower()]
        best_mmproj_name = pick_best_mmproj(mmprojs)
        best_mmproj_path = (folder / best_mmproj_name).resolve() if best_mmproj_name else None

        # Sum total bytes per split-GGUF prefix so only shard 00001-of-NNNNN is registered
        # with the full combined model size.
        shard_totals: dict[str, int] = {}
        for fp in files:
            m_sh = shard_re.match(fp.name)
            if m_sh:
                prefix_key = m_sh.group(1).lower()
                with contextlib.suppress(OSError):
                    shard_totals[prefix_key] = shard_totals.get(prefix_key, 0) + fp.stat().st_size

        for file_path in files:
            if "mmproj" in file_path.name.lower():
                continue
            m_sh = shard_re.match(file_path.name)
            if m_sh and int(m_sh.group(2)) != 1:
                continue
            base_alias = default_alias_for_local_file(file_path)
            alias = base_alias
            suffix = 2
            while alias in seen_aliases:
                alias = f"{base_alias}-{suffix}"
                suffix += 1
            seen_aliases.add(alias)

            try:
                size_bytes = (
                    shard_totals[m_sh.group(1).lower()]
                    if m_sh and m_sh.group(1).lower() in shard_totals
                    else file_path.stat().st_size
                )
            except OSError:
                continue

            discovered.append(
                DiscoveredModel(
                    alias=alias,
                    source=str(file_path.parent),
                    model_path=file_path.resolve(),
                    size_bytes=size_bytes,
                    mmproj_path=best_mmproj_path,
                    fit_tag=_fit_tag_for_size(size_bytes / GIB, vram_safe_gb),
                )
            )

    return discovered


def _register_discovered_models(
    models: list[DiscoveredModel],
    config: AppConfig,
    console: Console,
    *,
    cpu_optimize: bool = False,
    no_restart: bool = False,
) -> tuple[list[str], list[str]]:
    """Register discovered models into models.ini, skipping existing aliases."""
    hw = detect_hardware(sys_platform=config.sys_platform) if cpu_optimize else None
    added: list[str] = []
    skipped: list[str] = []

    for item in models:
        if get_preset(config.models_ini, item.alias) is not None:
            skipped.append(item.alias)
            continue
        extra: dict[str, str] = {}
        if item.mmproj_path is not None:
            extra["mmproj"] = str(item.mmproj_path)
        if hw is not None:
            extra["threads"] = str(recommended_cpu_threads(hw))
            extra["ctx-size"] = str(recommended_cpu_ctx_size(hw))
        add_preset(
            config.models_ini,
            item.alias,
            model_path=str(item.model_path),
            extra_options=extra or None,
        )
        added.append(item.alias)

    if added and not no_restart:
        backend = select_backend(config)
        if backend.name != "remote":
            res = backend.restart()
            if not console.json_mode:
                if res.ok:
                    console.ok(res.message)
                else:
                    console.warn(res.message)
    return added, skipped


def run_import_ollama(
    config: AppConfig,
    console: Console,
    *,
    ollama_dir: Path | None = None,
    import_all: bool = False,
    cpu_optimize: bool = False,
    no_restart: bool = False,
) -> int:
    """Discover and zero-copy import Ollama GGUF models into models.ini."""
    resolved_dir = ollama_dir or resolve_ollama_models_dir()
    if resolved_dir is None or not resolved_dir.is_dir():
        msg = (
            "No se encontró el directorio de modelos de Ollama (~/.ollama/models o OLLAMA_MODELS)."
        )
        if console.json_mode:
            console.emit_json({"found": [], "added": [], "skipped": [], "error": msg})
        else:
            console.warn(msg)
        return 1

    hw = detect_hardware(sys_platform=config.sys_platform)
    found = discover_ollama_models(resolved_dir, vram_safe_gb=hw.vram_safe_gb)
    if not found:
        if console.json_mode:
            console.emit_json({"ollama_dir": str(resolved_dir), "found": [], "added": []})
        else:
            console.info(f"No se encontraron modelos GGUF en {resolved_dir}.")
        return 0

    if not console.json_mode:
        console.header(f"Modelos Ollama detectados ({resolved_dir})")
        rows = [
            [
                m.alias,
                format_bytes(m.size_bytes),
                m.fit_tag,
                "sí" if m.mmproj_path else "-",
            ]
            for m in found
        ]
        console.print_table(["ALIAS", "TAMAÑO", "AJUSTE", "MMPROJ"], rows)

    if (
        not import_all
        and not console.assume_yes
        and not console.json_mode
        and not console.confirm(
            f"\n¿Importar {len(found)} modelo(s) a {config.models_ini} (sin copiar archivos)?",
            default=True,
        )
    ):
        console.line("Cancelado.")
        return 0

    added, skipped = _register_discovered_models(
        found,
        config,
        console,
        cpu_optimize=cpu_optimize,
        no_restart=no_restart,
    )
    if console.json_mode:
        console.emit_json(
            {
                "ollama_dir": str(resolved_dir),
                "found": [m.to_dict() for m in found],
                "added": added,
                "skipped": skipped,
            }
        )
        return 0

    console.ok(f"Importados {len(added)} modelo(s) (omitidos ya existentes: {len(skipped)}).")
    return 0


def run_scan_directory(
    directory: Path,
    config: AppConfig,
    console: Console,
    *,
    register: bool = False,
    cpu_optimize: bool = False,
    no_restart: bool = False,
) -> int:
    """Scan a local directory for GGUF files and optionally register them in models.ini."""
    target = directory.expanduser()
    if not target.is_dir():
        console.error(f"El directorio no existe: {target}")
        return 1

    hw = detect_hardware(sys_platform=config.sys_platform)
    found = scan_gguf_directory(target, vram_safe_gb=hw.vram_safe_gb)
    if not found:
        if console.json_mode:
            console.emit_json({"directory": str(target), "found": [], "added": []})
        else:
            console.info(f"No se encontraron archivos .gguf en {target}.")
        return 0

    if not console.json_mode:
        console.header(f"Archivos GGUF encontrados en {target}")
        rows = [
            [
                m.alias,
                m.model_path.name,
                format_bytes(m.size_bytes),
                m.fit_tag,
                "sí" if m.mmproj_path else "-",
            ]
            for m in found
        ]
        console.print_table(["ALIAS", "ARCHIVO", "TAMAÑO", "AJUSTE", "MMPROJ"], rows)

    added: list[str] = []
    skipped: list[str] = []
    if register:
        added, skipped = _register_discovered_models(
            found,
            config,
            console,
            cpu_optimize=cpu_optimize,
            no_restart=no_restart,
        )

    if console.json_mode:
        console.emit_json(
            {
                "directory": str(target),
                "found": [m.to_dict() for m in found],
                "added": added,
                "skipped": skipped,
            }
        )
        return 0

    if register:
        console.ok(f"Registrados {len(added)} modelo(s) (omitidos ya existentes: {len(skipped)}).")
    else:
        console.info("Usa '--add' para registrar todos los modelos encontrados en models.ini.")
    return 0


def resolve_lmstudio_models_dir(
    *,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path | None:
    """Locate LM Studio's local GGUF models directory across Linux, macOS, and Windows."""
    environ = os.environ if env is None else env
    user_home = Path.home() if home is None else home

    candidates: list[Path] = []
    override = environ.get("LMSTUDIO_MODELS", "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    candidates.extend(
        [
            user_home / ".lmstudio" / "models",
            user_home / ".cache" / "lm-studio" / "models",
        ]
    )
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def resolve_jan_models_dir(
    *,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path | None:
    """Locate Jan's local GGUF models directory across Linux, macOS, and Windows."""
    environ = os.environ if env is None else env
    user_home = Path.home() if home is None else home

    candidates: list[Path] = []
    override = environ.get("JAN_DATA_FOLDER", "").strip()
    if override:
        candidates.append(Path(override).expanduser() / "models")
    appdata = environ.get("APPDATA", "").strip()
    if appdata:
        candidates.append(Path(appdata) / "Jan" / "data" / "models")
    candidates.extend(
        [
            user_home / "jan" / "models",
            user_home / "Library" / "Application Support" / "Jan" / "data" / "models",
            user_home / ".local" / "share" / "Jan" / "data" / "models",
        ]
    )
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def _run_import_app_folder(
    app_name: str,
    resolved_dir: Path | None,
    config: AppConfig,
    console: Console,
    *,
    import_all: bool = False,
    cpu_optimize: bool = False,
    no_restart: bool = False,
) -> int:
    if resolved_dir is None or not resolved_dir.is_dir():
        console.error(f"No se encontró la carpeta de modelos de {app_name}. Usa '--dir <ruta>'.")
        return 1

    hw = detect_hardware(sys_platform=config.sys_platform)
    found = scan_gguf_directory(resolved_dir, vram_safe_gb=hw.vram_safe_gb)
    if not found:
        if console.json_mode:
            console.emit_json({"source": app_name.lower(), "dir": str(resolved_dir), "added": []})
        else:
            console.info(f"No se encontraron modelos .gguf de {app_name} en {resolved_dir}.")
        return 0

    if not console.json_mode:
        console.header(f"Modelos de {app_name} detectados ({resolved_dir})")
        rows = [
            [
                m.alias,
                m.model_path.name,
                format_bytes(m.size_bytes),
                m.fit_tag,
                "sí" if m.mmproj_path else "-",
            ]
            for m in found
        ]
        console.print_table(["ALIAS", "ARCHIVO", "TAMAÑO", "AJUSTE", "MMPROJ"], rows)

    if (
        not import_all
        and not console.assume_yes
        and not console.json_mode
        and not console.confirm(
            f"¿Importar {len(found)} modelo(s) de {app_name} a {config.models_ini} sin copiar?",
            default=True,
        )
    ):
        console.line("Cancelado.")
        return 0

    added, skipped = _register_discovered_models(
        found,
        config,
        console,
        cpu_optimize=cpu_optimize,
        no_restart=no_restart,
    )
    if console.json_mode:
        console.emit_json(
            {
                "source": app_name.lower(),
                "dir": str(resolved_dir),
                "found": [m.to_dict() for m in found],
                "added": added,
                "skipped": skipped,
            }
        )
        return 0

    console.ok(
        f"Importados {len(added)} modelo(s) de {app_name} sin copiar archivos "
        f"(omitidos ya existentes: {len(skipped)})."
    )
    return 0


def run_import_lmstudio(
    config: AppConfig,
    console: Console,
    *,
    models_dir: Path | None = None,
    import_all: bool = False,
    cpu_optimize: bool = False,
    no_restart: bool = False,
) -> int:
    """Zero-copy import of GGUF models downloaded by LM Studio."""
    target = models_dir.expanduser() if models_dir else resolve_lmstudio_models_dir()
    return _run_import_app_folder(
        "LM Studio",
        target,
        config,
        console,
        import_all=import_all,
        cpu_optimize=cpu_optimize,
        no_restart=no_restart,
    )


def run_import_jan(
    config: AppConfig,
    console: Console,
    *,
    models_dir: Path | None = None,
    import_all: bool = False,
    cpu_optimize: bool = False,
    no_restart: bool = False,
) -> int:
    """Zero-copy import of GGUF models downloaded by Jan."""
    target = models_dir.expanduser() if models_dir else resolve_jan_models_dir()
    return _run_import_app_folder(
        "Jan",
        target,
        config,
        console,
        import_all=import_all,
        cpu_optimize=cpu_optimize,
        no_restart=no_restart,
    )
