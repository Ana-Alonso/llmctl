"""Static linter and VRAM/OOM validator for `models.ini` (`llmctl validate`).

Catches the most common llama-server router pitfalls reported by the community:
  - Router-level CLI flags mistakenly placed in models.ini (silently ignored -> OOM)
  - Common key typos (ctx_size, ngl, flash_attn, etc.)
  - Duplicate section aliases or missing model sources (hf-repo / model)
  - Missing local .gguf / mmproj files on disk
  - Real VRAM + KV-cache overflow via native GGUF header parsing
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from llmctl.config import AppConfig
from llmctl.gguf import GgufError, estimate_vram_fit, parse_gguf_header, resolve_preset_gguf
from llmctl.hardware import HardwareInfo, detect_hardware
from llmctl.i18n import tr
from llmctl.presets import list_presets, parse_sections
from llmctl.ui import Console

# Flags that llama-server only honors on the command line (NOT inside models.ini sections)
ROUTER_CLI_ONLY_KEYS: dict[str, str] = {
    "models-max": "Pass via config.toml [server].models_max or `--models-max` CLI arg.",
    "host": "Pass via config.toml [server].host or `--host` CLI arg.",
    "port": "Pass via config.toml [server].port or `--port` CLI arg.",
    "api-key": "Pass via config.toml [server].api_key or `--api-key` CLI arg.",
    "models-preset": "Pass via `--models-preset` CLI arg.",
    "models-dir": "Pass via `--models-dir` CLI arg.",
}

# Common underscore/alias typos -> canonical llama-server models.ini key
KEY_TYPO_SUGGESTIONS: dict[str, str] = {
    "ctx_size": "ctx-size",
    "context-size": "ctx-size",
    "context_length": "ctx-size",
    "ngl": "n-gpu-layers",
    "gpu-layers": "n-gpu-layers",
    "n_gpu_layers": "n-gpu-layers",
    "flash_attn": "flash-attn",
    "fa": "flash-attn",
    "cache_type_k": "cache-type-k",
    "cache_type_v": "cache-type-v",
    "hf_repo": "hf-repo",
    "hf_file": "hf-file",
    "mmproj_url": "mmproj-url",
    "cpu_moe": "cpu-moe",
    "n_cpu_moe": "n-cpu-moe",
    "temperature": "temp",
}


@dataclass
class ValidationIssue:
    """Single diagnostic produced by `validate_models_ini`."""

    severity: str  # "error" | "warn"
    section: str
    code: str
    message: str
    hint: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def validate_models_ini(
    config: AppConfig,
    *,
    hw: HardwareInfo | None = None,
    check_vram: bool = True,
) -> list[ValidationIssue]:
    """Audit *config.models_ini* for silent router traps, typos, broken paths, and VRAM risks."""
    ini_path = config.models_ini
    issues: list[ValidationIssue] = []

    if not ini_path.is_file():
        return [
            ValidationIssue(
                severity="error",
                section="*",
                code="missing_ini",
                message=tr(
                    "No existe {path}.",
                    "File not found: {path}.",
                    path=ini_path,
                ),
                hint=tr(
                    "Ejecuta 'llmctl init' o 'llmctl add -i' para crearlo.",
                    "Run 'llmctl init' or 'llmctl add -i' to create it.",
                ),
            )
        ]

    text = ini_path.read_text(encoding="utf-8", errors="replace")
    sections = parse_sections(text)

    seen_sections: set[str] = set()
    for name, lines in sections:
        if name is None:
            continue
        if name in seen_sections:
            issues.append(
                ValidationIssue(
                    severity="error",
                    section=name,
                    code="duplicate_section",
                    message=tr(
                        "Sección duplicada [{name}] en models.ini.",
                        "Duplicate section [{name}] in models.ini.",
                        name=name,
                    ),
                    hint=tr(
                        "Renombra o elimina la sección repetida.",
                        "Rename or remove the duplicate section.",
                    ),
                )
            )
        seen_sections.add(name)

        for raw in lines[1:]:
            stripped = raw.strip()
            if not stripped or stripped.startswith(("#", ";")):
                continue
            if "=" not in stripped:
                issues.append(
                    ValidationIssue(
                        severity="warn",
                        section=name,
                        code="malformed_line",
                        message=tr(
                            "Línea sin '=' ignorada: {line}",
                            "Malformed line without '=': {line}",
                            line=stripped[:60],
                        ),
                    )
                )
                continue
            key = stripped.split("=", 1)[0].strip()
            low_key = key.lower()
            if low_key in ROUTER_CLI_ONLY_KEYS:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        section=name,
                        code="router_cli_only_flag",
                        message=tr(
                            "'{key}' dentro de models.ini es ignorado por llama-server router.",
                            "'{key}' inside models.ini is silently ignored by llama-server router.",
                            key=key,
                        ),
                        hint=ROUTER_CLI_ONLY_KEYS[low_key],
                    )
                )
            elif low_key in KEY_TYPO_SUGGESTIONS:
                fixed = KEY_TYPO_SUGGESTIONS[low_key]
                issues.append(
                    ValidationIssue(
                        severity="error",
                        section=name,
                        code="invalid_key_typo",
                        message=tr(
                            "Clave incorrecta '{key}' en [{sec}].",
                            "Invalid key '{key}' in [{sec}].",
                            key=key,
                            sec=name,
                        ),
                        hint=tr(
                            "Usa '{fixed}' (llmctl set {sec} {fixed}=... --unset {key}).",
                            "Use '{fixed}' (llmctl set {sec} {fixed}=... --unset {key}).",
                            fixed=fixed,
                            sec=name,
                            key=key,
                        ),
                    )
                )

    presets = list_presets(ini_path)
    resolved_hw = (
        hw
        if hw is not None
        else (detect_hardware(sys_platform=config.sys_platform) if check_vram else None)
    )

    for preset in presets:
        if not preset.hf_repo and not preset.model_path:
            issues.append(
                ValidationIssue(
                    severity="error",
                    section=preset.name,
                    code="missing_model_source",
                    message=tr(
                        "El preset [{name}] no define ni 'hf-repo' ni 'model'.",
                        "Preset [{name}] defines neither 'hf-repo' nor 'model'.",
                        name=preset.name,
                    ),
                )
            )
            continue

        if preset.model_path and not Path(preset.model_path).expanduser().is_file():
            issues.append(
                ValidationIssue(
                    severity="error",
                    section=preset.name,
                    code="missing_local_model",
                    message=tr(
                        "Archivo local no encontrado: {path}",
                        "Local model file not found: {path}",
                        path=preset.model_path,
                    ),
                    hint=tr(
                        "Actualiza la ruta con 'llmctl set' o borra el preset con 'llmctl rm'.",
                        "Update the path with 'llmctl set' or remove it with 'llmctl rm'.",
                    ),
                )
            )

        mmproj_local = preset.options.get("mmproj", "").strip()
        if mmproj_local and not Path(mmproj_local).expanduser().is_file():
            issues.append(
                ValidationIssue(
                    severity="error",
                    section=preset.name,
                    code="missing_local_mmproj",
                    message=tr(
                        "Archivo mmproj no encontrado: {path}",
                        "Local mmproj file not found: {path}",
                        path=mmproj_local,
                    ),
                )
            )

        if check_vram and resolved_hw is not None and resolved_hw.vram_safe_gb > 0:
            gguf_path = resolve_preset_gguf(preset, config.hf_cache)
            if gguf_path is not None:
                try:
                    info = parse_gguf_header(gguf_path)
                except GgufError:
                    info = None
                if info is not None:
                    ctx_raw = preset.options.get("ctx-size")
                    ctx_val = int(ctx_raw) if ctx_raw and ctx_raw.isdigit() else None
                    kv_val = preset.options.get("cache-type-k")
                    est = estimate_vram_fit(info, resolved_hw, ctx_size=ctx_val, kv_type=kv_val)
                    ngl_raw = preset.options.get("n-gpu-layers", "").strip()
                    wants_all_gpu = not ngl_raw or ngl_raw in {"-1", "99", "999", "all"}
                    if (
                        est.fit_status != "100% GPU"
                        and wants_all_gpu
                        and not preset.options.get("cpu-moe")
                    ):
                        issues.append(
                            ValidationIssue(
                                severity="warn",
                                section=preset.name,
                                code="vram_oom_risk",
                                message=tr(
                                    "[{name}] pide ~{req:.1f} GiB (VRAM: {avail:.1f} GiB).",
                                    "[{name}] needs ~{req:.1f} GiB (VRAM: {avail:.1f} GiB).",
                                    name=preset.name,
                                    req=est.total_vram_gb,
                                    avail=est.available_vram_gb,
                                ),
                                hint=tr(
                                    "Ejecuta 'llmctl tune {name} --apply' para evitar OOM.",
                                    "Run 'llmctl tune {name} --apply' to avoid OOM crashes.",
                                    name=preset.name,
                                ),
                            )
                        )

    return issues


def run_validate(config: AppConfig, console: Console, *, check_vram: bool = True) -> int:
    """Execute `llmctl validate` and print a diagnostic report or JSON."""
    issues = validate_models_ini(config, check_vram=check_vram)
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warn"]

    if console.json_mode:
        console.emit_json(
            {
                "models_ini": str(config.models_ini),
                "ok": len(errors) == 0,
                "error_count": len(errors),
                "warning_count": len(warnings),
                "issues": [i.to_dict() for i in issues],
            }
        )
        return 0 if not errors else 1

    console.header(
        tr(
            "Validación de presets ({ini})",
            "Preset Validation ({ini})",
            ini=config.models_ini,
        )
    )
    if not issues:
        console.ok(
            tr(
                "models.ini es válido: 0 errores y 0 avisos.",
                "models.ini is valid: 0 errors and 0 warnings.",
            )
        )
        return 0

    rows = [
        [
            console.badge("ERROR", "red")
            if item.severity == "error"
            else console.badge("WARN", "yellow"),
            f"[{item.section}]",
            item.message,
            item.hint or "-",
        ]
        for item in issues
    ]
    console.print_table(
        [
            tr("NIVEL", "LEVEL"),
            tr("PRESET", "PRESET"),
            tr("PROBLEMA", "ISSUE"),
            tr("SOLUCIÓN", "FIX"),
        ],
        rows,
    )
    if errors:
        console.error(
            tr(
                "Encontrados {e} error(es) y {w} aviso(s).",
                "Found {e} error(s) and {w} warning(s).",
                e=len(errors),
                w=len(warnings),
            )
        )
        return 1
    console.warn(
        tr(
            "Sin errores críticos, pero hay {w} aviso(s).",
            "No critical errors, but {w} warning(s) found.",
            w=len(warnings),
        )
    )
    return 0
