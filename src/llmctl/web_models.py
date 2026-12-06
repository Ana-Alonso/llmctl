"""Web UI backend helpers for model preset management (HF search/add/tune/edit/rm) and health."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import urllib.parse
from collections import deque
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.context_paths import default_allowed_roots
from llmctl.doctor import collect_diagnostics
from llmctl.gguf import (
    GgufError,
    estimate_vram_fit,
    inspect_hf_repo_gguf,
    parse_gguf_header,
    recommend_preset_updates,
    resolve_preset_gguf,
)
from llmctl.hardware import HardwareInfo, detect_hardware
from llmctl.hf import TRUSTED_ORGS, default_alias_for_repo, extract_profile
from llmctl.http_client import HttpError, request_json
from llmctl.presets import (
    Preset,
    PresetDuplicateError,
    add_preset,
    find_duplicate_preset,
    get_preset,
    list_presets,
    remove_preset,
    set_preset_options,
)
from llmctl.rag import get_rag_stats
from llmctl.tester import list_deep_research_models
from llmctl.top import fetch_server_slots
from llmctl.troubleshoot import simplify_error_message

_ALLOWED_EDIT_KEYS = frozenset(
    {
        "ctx-size",
        "n-gpu-layers",
        "temp",
        "top-p",
        "top-k",
        "threads",
        "batch-size",
        "ubatch-size",
        "cache-type-k",
        "cache-type-v",
        "flash-attn",
        "cpu-moe",
        "n-cpu-moe",
        "jinja",
        "reasoning-format",
        "reasoning-budget",
        "capabilities",
    }
)


_ALLOWED_KV_TYPES = (
    "f32",
    "f16",
    "bf16",
    "q8_0",
    "q4_0",
    "q4_1",
    "q5_0",
    "q5_1",
    "iq4_nl",
)
_ALLOWED_FLASH_ATTN = frozenset({"on", "off", "auto", "1", "0", "true", "false"})
_TUNED_OPT_KEYS = (
    "ctx-size",
    "n-gpu-layers",
    "cache-type-k",
    "cache-type-v",
    "flash-attn",
    "cpu-moe",
    "n-cpu-moe",
    "threads",
    "batch-size",
    "ubatch-size",
)


def _tuned_registry_path(config: AppConfig) -> Path:
    return config.state_dir / "tuned_presets.json"


def _tuned_fingerprint(options: dict[str, str]) -> str:
    norm = {
        k: str(options[k]).strip().lower()
        for k in _TUNED_OPT_KEYS
        if k in options and str(options[k]).strip() != ""
    }
    raw = json.dumps(norm, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _load_tuned_registry(config: AppConfig) -> dict[str, str]:
    path = _tuned_registry_path(config)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_tuned_registry(config: AppConfig, reg: dict[str, str]) -> None:
    path = _tuned_registry_path(config)
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(reg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def mark_preset_tuned(config: AppConfig, alias: str, options: dict[str, str]) -> None:
    """Persist the auto-tuned options fingerprint for *alias*."""
    reg = _load_tuned_registry(config)
    reg[alias.strip()] = _tuned_fingerprint(options)
    _save_tuned_registry(config, reg)


def compute_hardware_edit_limits(hw: HardwareInfo | None = None) -> dict[str, Any]:
    """Compute hardware-aware validation bounds for editing model parameters."""
    if hw is None:
        try:
            hw = detect_hardware()
        except Exception:
            hw = None
    if hw is None:
        return {
            "has_gpu": True,
            "gpu_name": "",
            "vram_total_gb": 0.0,
            "ram_total_gb": 0.0,
            "cpu_cores": 4,
            "cpu_threads": max(1, os.cpu_count() or 8),
            "min_ctx_size": 256,
            "max_ctx_size": 65536,
            "min_ngl": -1,
            "max_ngl": 999,
            "min_threads": 1,
            "max_threads": max(1, os.cpu_count() or 8),
            "min_batch_size": 32,
            "max_batch_size": 4096,
            "allowed_kv_types": list(_ALLOWED_KV_TYPES),
        }

    has_gpu = bool(hw.gpus) and hw.vram_total_gb > 0
    vram_gb = round(float(hw.vram_total_gb), 2)
    ram_gb = round(float(hw.ram_total_gb), 1)
    cpu_cores = max(1, int(hw.cpu_cores_physical or 1))
    cpu_threads = max(cpu_cores, int(hw.cpu_cores_logical or os.cpu_count() or cpu_cores))

    eff_mem = vram_gb if (has_gpu and not hw.unified_memory) else max(vram_gb, ram_gb * 0.75)
    if eff_mem <= 0:
        max_ctx = 65536
    elif eff_mem <= 6.5:
        max_ctx = 16384
    elif eff_mem <= 12.5:
        max_ctx = 32768
    elif eff_mem <= 24.5:
        max_ctx = 65536
    elif eff_mem <= 48.5:
        max_ctx = 131072
    else:
        max_ctx = 262144

    max_batch = 4096 if (eff_mem <= 0 or eff_mem >= 16.0) else 2048
    return {
        "has_gpu": has_gpu,
        "gpu_name": hw.gpus[0].name if hw.gpus else "",
        "vram_total_gb": vram_gb,
        "ram_total_gb": ram_gb,
        "cpu_cores": cpu_cores,
        "cpu_threads": cpu_threads,
        "min_ctx_size": 256,
        "max_ctx_size": max_ctx,
        "min_ngl": -1 if has_gpu else 0,
        "max_ngl": 999 if has_gpu else 0,
        "min_threads": 1,
        "max_threads": cpu_threads,
        "min_batch_size": 32,
        "max_batch_size": max_batch,
        "allowed_kv_types": list(_ALLOWED_KV_TYPES),
    }


def validate_preset_options_for_hardware(
    updates: dict[str, str | None],
    *,
    hw: HardwareInfo | None = None,
    existing_options: dict[str, str] | None = None,
) -> list[str]:
    """Validate edited model parameters against host hardware capabilities."""
    limits = compute_hardware_edit_limits(hw)
    errors: list[str] = []

    def _parse_int(key: str, raw: str) -> int | None:
        try:
            return int(raw)
        except ValueError:
            errors.append(f"{key} debe ser un número entero.")
            return None

    def _parse_float(key: str, raw: str) -> float | None:
        try:
            return float(raw)
        except ValueError:
            errors.append(f"{key} debe ser un número válido.")
            return None

    if updates.get("ctx-size") is not None:
        val = _parse_int("ctx-size", str(updates["ctx-size"]))
        if val is not None:
            if val < limits["min_ctx_size"]:
                errors.append(f"ctx-size mínimo permitido: {limits['min_ctx_size']}.")
            elif val > limits["max_ctx_size"]:
                mem_hint = (
                    f"{limits['vram_total_gb']} GB VRAM"
                    if limits["has_gpu"]
                    else f"{limits['ram_total_gb']} GB RAM"
                )
                errors.append(
                    f"ctx-size ({val}) supera el límite seguro para este hardware "
                    f"({limits['max_ctx_size']} con {mem_hint})."
                )

    if updates.get("n-gpu-layers") is not None:
        val = _parse_int("n-gpu-layers", str(updates["n-gpu-layers"]))
        if val is not None:
            if not limits["has_gpu"] and val != 0:
                errors.append("Este equipo no tiene GPU dedicada: n-gpu-layers debe ser 0.")
            elif val < limits["min_ngl"] or val > limits["max_ngl"]:
                errors.append(
                    f"n-gpu-layers debe estar entre {limits['min_ngl']} y {limits['max_ngl']}."
                )

    if updates.get("threads") is not None:
        val = _parse_int("threads", str(updates["threads"]))
        if val is not None and (val < 1 or val > limits["max_threads"]):
            errors.append(
                f"threads debe estar entre 1 y {limits['max_threads']} "
                f"(hilos disponibles en esta CPU)."
            )

    if updates.get("temp") is not None:
        fval = _parse_float("temp", str(updates["temp"]))
        if fval is not None and not (0.0 <= fval <= 2.0):
            errors.append("temp debe estar entre 0.0 y 2.0.")

    if updates.get("top-p") is not None:
        fval = _parse_float("top-p", str(updates["top-p"]))
        if fval is not None and not (0.0 < fval <= 1.0):
            errors.append("top-p debe ser mayor que 0.0 y menor o igual que 1.0.")

    if updates.get("top-k") is not None:
        val = _parse_int("top-k", str(updates["top-k"]))
        if val is not None and not (0 <= val <= 1000):
            errors.append("top-k debe estar entre 0 y 1000.")

    eff_batch: int | None = None
    if updates.get("batch-size") is not None:
        eff_batch = _parse_int("batch-size", str(updates["batch-size"]))
        if eff_batch is not None and not (
            limits["min_batch_size"] <= eff_batch <= limits["max_batch_size"]
        ):
            errors.append(
                f"batch-size debe estar entre {limits['min_batch_size']} "
                f"y {limits['max_batch_size']} para este hardware."
            )
    elif existing_options and existing_options.get("batch-size"):
        with contextlib.suppress(ValueError):
            eff_batch = int(existing_options["batch-size"])

    if updates.get("ubatch-size") is not None:
        uval = _parse_int("ubatch-size", str(updates["ubatch-size"]))
        if uval is not None:
            if not (limits["min_batch_size"] <= uval <= limits["max_batch_size"]):
                errors.append(
                    f"ubatch-size debe estar entre {limits['min_batch_size']} "
                    f"y {limits['max_batch_size']}."
                )
            elif eff_batch is not None and uval > eff_batch:
                errors.append(f"ubatch-size ({uval}) no puede superar a batch-size ({eff_batch}).")

    for kv_key in ("cache-type-k", "cache-type-v"):
        if updates.get(kv_key) is not None:
            kv_val = str(updates[kv_key]).strip().lower()
            if kv_val not in _ALLOWED_KV_TYPES:
                errors.append(
                    f"{kv_key} inválido ('{kv_val}'). Valores permitidos: "
                    f"{', '.join(_ALLOWED_KV_TYPES)}."
                )

    if updates.get("flash-attn") is not None:
        fa = str(updates["flash-attn"]).strip().lower()
        if fa not in _ALLOWED_FLASH_ATTN:
            errors.append("flash-attn debe ser on, off o auto.")

    if updates.get("n-cpu-moe") is not None:
        val = _parse_int("n-cpu-moe", str(updates["n-cpu-moe"]))
        if val is not None and val < 0:
            errors.append("n-cpu-moe debe ser mayor o igual que 0.")

    return errors


def is_preset_auto_tuned(
    config: AppConfig,
    preset: Preset,
    *,
    hw: HardwareInfo | None = None,
    tuned_registry: dict[str, str] | None = None,
) -> bool:
    """Return True if *preset* currently matches its hardware auto-tuned parameters."""
    gguf_path = resolve_preset_gguf(preset, config.hf_cache)
    if gguf_path is not None and hw is not None:
        try:
            ginfo = parse_gguf_header(gguf_path)
            rec = recommend_preset_updates(estimate_vram_fit(ginfo, hw))
            rec_matches = all(
                str(preset.options.get(k, "")).strip().lower() == str(v).strip().lower()
                for k, v in rec.items()
            )
            cpu_moe_matches = ("cpu-moe" in preset.options) == ("cpu-moe" in rec)
            return bool(rec_matches and cpu_moe_matches)
        except (GgufError, OSError, ValueError):
            pass

    reg = tuned_registry if tuned_registry is not None else _load_tuned_registry(config)
    saved_fp = reg.get(preset.name)
    if not saved_fp:
        return False
    return saved_fp == _tuned_fingerprint(preset.options)


def list_managed_presets(config: AppConfig, *, check_router: bool = True) -> list[dict[str, Any]]:
    """Return all models.ini presets enriched with capabilities, options, and auto-tune state."""
    presets = list_presets(config.models_ini)
    caps_by_name = {
        c.alias: c.to_dict()
        for c in list_deep_research_models(config, check_hf=False, check_router=check_router)
    }
    hw: HardwareInfo | None = None
    with contextlib.suppress(Exception):
        hw = detect_hardware()
    tuned_reg = _load_tuned_registry(config)
    rows: list[dict[str, Any]] = []
    for p in presets:
        cap = caps_by_name.get(p.name) or {}
        rows.append(
            {
                "alias": p.name,
                "hf_repo": p.hf_repo,
                "hf_file": p.hf_file,
                "model_path": p.model_path,
                "mmproj": p.mmproj or p.mmproj_url,
                "options": dict(p.options),
                "router_status": cap.get("router_status", ""),
                "ctx_size": cap.get("ctx_size"),
                "vision": bool(cap.get("vision", False)),
                "tools": bool(cap.get("tools", False)),
                "thinking": bool(cap.get("thinking", False)),
                "code": bool(cap.get("code", False)),
                "embed": bool(cap.get("embed", False)),
                "is_moe": bool(cap.get("is_moe", False)),
                "quant": str(cap.get("quant") or ""),
                "is_tuned": is_preset_auto_tuned(config, p, hw=hw, tuned_registry=tuned_reg),
            }
        )
    return rows


def search_hf_gguf_models(
    config: AppConfig,
    query: str,
    *,
    limit: int = 12,
    only_trusted: bool = False,
) -> list[dict[str, Any]]:
    """Search Hugging Face Hub for GGUF repositories suitable for llama-server."""
    clean_q = query.strip()
    params: dict[str, str] = {
        "filter": "gguf",
        "sort": "downloads" if clean_q else "trendingScore",
        "direction": "-1",
        "limit": str(max(1, min(30, limit * 2 if only_trusted else limit))),
    }
    if clean_q:
        params["search"] = clean_q
    url = "https://huggingface.co/api/models?" + urllib.parse.urlencode(params)
    raw = request_json(url, token=config.hf_token, timeout=15.0)
    if not isinstance(raw, list):
        return []

    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        repo_id = str(item.get("id") or "").strip()
        if not repo_id:
            continue
        org = repo_id.split("/", 1)[0].lower()
        trusted = org in TRUSTED_ORGS
        if only_trusted and not trusted:
            continue
        profile_lbl, _ = extract_profile(item, has_mmproj=False)
        dup = find_duplicate_preset(config.models_ini, hf_repo=repo_id)
        out.append(
            {
                "repo_id": repo_id,
                "suggested_alias": default_alias_for_repo(repo_id),
                "downloads": int(item.get("downloads") or 0),
                "likes": int(item.get("likes") or 0),
                "trusted": trusted,
                "profile": profile_lbl,
                "pipeline_tag": str(item.get("pipeline_tag") or ""),
                "already_added": dup is not None,
                "existing_alias": dup[0].name if dup is not None else "",
            }
        )
        if len(out) >= limit:
            break
    return out


def _resolve_safe_local_gguf(raw_path: str) -> Path | None:
    """Resolve *raw_path* to an existing `.gguf` file strictly inside allowed local roots."""
    clean = raw_path.strip()
    if not clean or "\x00" in clean or not clean.lower().endswith(".gguf"):
        return None
    expanded = os.path.expanduser(clean)
    norm = os.path.normpath(os.path.realpath(expanded))
    for root in default_allowed_roots():
        root_real = os.path.normpath(os.path.realpath(str(root)))
        prefix = root_real if root_real.endswith(os.sep) else root_real + os.sep
        if norm.startswith(prefix):
            cand = Path(norm)
            if cand.is_file():
                return cand
            return None
    return None


def add_preset_from_web(
    config: AppConfig,
    *,
    hf_repo: str = "",
    model_path: str = "",
    alias: str = "",
    auto_tune: bool = True,
) -> dict[str, Any]:
    """Add a Hugging Face or local GGUF preset to models.ini with optional dynamic tuning."""
    clean_repo = hf_repo.strip()
    clean_path = model_path.strip()
    if not clean_repo and not clean_path:
        raise ValueError("Indica un repositorio de Hugging Face o una ruta local .gguf.")

    chosen_alias = alias.strip()
    if not chosen_alias:
        if clean_repo:
            chosen_alias = default_alias_for_repo(clean_repo)
        else:
            chosen_alias = Path(clean_path).stem.lower().replace(" ", "-")

    dup = find_duplicate_preset(
        config.models_ini,
        name=chosen_alias,
        hf_repo=clean_repo,
        model_path=clean_path or None,
    )
    if dup is not None:
        existing, reason = dup
        if reason == "alias":
            raise PresetDuplicateError(
                f"El preset [{existing.name}] ya existe en models.ini.",
                existing=existing,
                reason=reason,
            )
        src_desc = existing.hf_repo or existing.model_path
        raise PresetDuplicateError(
            f"Este modelo ya está añadido como [{existing.name}] ({src_desc}).",
            existing=existing,
            reason=reason,
        )

    extra_options: dict[str, str] = {}
    cpu_moe = False
    tuning_summary: dict[str, Any] | None = None

    if auto_tune:
        hw = detect_hardware()
        ginfo = None
        if clean_path:
            local_p = _resolve_safe_local_gguf(clean_path)
            if local_p is not None:
                with contextlib.suppress(GgufError, OSError):
                    ginfo = parse_gguf_header(local_p)
        elif clean_repo:
            with contextlib.suppress(GgufError, HttpError, OSError, ValueError):
                ginfo, _ = inspect_hf_repo_gguf(clean_repo, token=config.hf_token)

        if ginfo is not None:
            est = estimate_vram_fit(ginfo, hw)
            rec = recommend_preset_updates(est)
            cpu_moe = rec.pop("cpu-moe", "") == "true"
            extra_options.update(rec)
            tuning_summary = {
                "fit_status": est.fit_status,
                "weights_gb": round(est.weights_gb, 2),
                "total_vram_gb": round(est.total_vram_gb, 2),
                "ctx_size": est.ctx_size,
                "recommended_gpu_layers": est.recommended_gpu_layers,
                "kv_type": est.recommended_kv_type,
                "applied": dict(extra_options, **({"cpu-moe": "true"} if cpu_moe else {})),
            }

    preset = add_preset(
        config.models_ini,
        chosen_alias,
        hf_repo=clean_repo,
        model_path=clean_path or None,
        cpu_moe=cpu_moe,
        extra_options=extra_options or None,
    )
    if auto_tune and tuning_summary is not None:
        mark_preset_tuned(config, preset.name, preset.options)
    return {
        "preset": preset.to_dict(),
        "tuning": tuning_summary,
    }


def tune_preset_from_web(
    config: AppConfig,
    alias: str,
    *,
    ctx_size: int | None = None,
    apply: bool = True,
) -> dict[str, Any]:
    """Compute hardware-aware tuning for an existing preset and optionally apply it."""
    clean_alias = alias.strip()
    preset = get_preset(config.models_ini, clean_alias)
    if preset is None:
        raise KeyError(f"No existe el preset [{clean_alias}].")

    hw = detect_hardware()
    gguf_path = resolve_preset_gguf(preset, config.hf_cache)
    ginfo = None
    if gguf_path is not None:
        ginfo = parse_gguf_header(gguf_path)
    elif preset.hf_repo:
        ginfo, _ = inspect_hf_repo_gguf(preset.hf_repo, token=config.hf_token)
    else:
        raise ValueError("No se encontró el archivo GGUF ni hf-repo para analizar este preset.")

    est = estimate_vram_fit(ginfo, hw, ctx_size=ctx_size)
    rec = recommend_preset_updates(est)
    updated = preset
    if apply:
        updates_map: dict[str, str | None] = dict(rec)
        if "cpu-moe" not in rec and "cpu-moe" in preset.options:
            updates_map["cpu-moe"] = None
        updated = set_preset_options(config.models_ini, clean_alias, updates_map)
        mark_preset_tuned(config, clean_alias, updated.options)
    return {
        "alias": clean_alias,
        "fit_status": est.fit_status,
        "weights_gb": round(est.weights_gb, 2),
        "total_vram_gb": round(est.total_vram_gb, 2),
        "available_vram_gb": round(est.available_vram_gb, 2),
        "recommended": rec,
        "applied": apply,
        "preset": updated.to_dict(),
    }


def update_preset_options_from_web(
    config: AppConfig, alias: str, raw_updates: dict[str, Any]
) -> dict[str, Any]:
    """Validate (against host hardware) and apply allowed models.ini option edits for *alias*."""
    clean_alias = alias.strip()
    existing = get_preset(config.models_ini, clean_alias)
    if existing is None:
        raise KeyError(f"No existe el preset [{clean_alias}].")
    updates: dict[str, str | None] = {}
    for k, v in raw_updates.items():
        key = str(k).strip().lower()
        if key not in _ALLOWED_EDIT_KEYS:
            continue
        if v is None or str(v).strip() == "":
            updates[key] = None
        else:
            val_str = str(v).strip()
            if "\n" in val_str or "\r" in val_str:
                raise ValueError(f"Valor inválido para {key}.")
            updates[key] = val_str
    if not updates:
        raise ValueError("No se enviaron parámetros válidos para actualizar.")
    validation_errors = validate_preset_options_for_hardware(
        updates, existing_options=existing.options
    )
    if validation_errors:
        raise ValueError(" · ".join(validation_errors))
    preset = set_preset_options(config.models_ini, clean_alias, updates)
    return {"preset": preset.to_dict(), "updated_keys": sorted(updates)}


def remove_preset_from_web(config: AppConfig, alias: str) -> dict[str, Any]:
    """Delete *alias* from models.ini and clean any tuned state entry."""
    removed = remove_preset(config.models_ini, alias.strip())
    reg = _load_tuned_registry(config)
    if removed.name in reg:
        reg.pop(removed.name, None)
        _save_tuned_registry(config, reg)
    return {"removed": removed.name}


def _read_recent_logs(config: AppConfig, max_lines: int = 80) -> tuple[str, list[str]]:
    """Read tail lines from the active llmctl / llama-server log file if present."""
    candidates = [
        config.log_dir / "llama-server.log",
        config.log_dir / "server.log",
        config.log_dir / "web.log",
    ]
    for path in candidates:
        if path.is_file():
            try:
                with path.open("r", encoding="utf-8", errors="replace") as fh:
                    tail = list(deque(fh, maxlen=max(10, min(250, max_lines))))
                return str(path), [ln.rstrip("\r\n") for ln in tail]
            except OSError:
                continue
    return "", []


def collect_system_health(config: AppConfig, *, log_lines: int = 80) -> dict[str, Any]:
    """Aggregate doctor checks, live llama-server slots, RAG stats, and recent logs for Web UI."""
    checks = [c.to_dict() for c in collect_diagnostics(config)]
    slots = fetch_server_slots(config, timeout=1.2)
    rag = get_rag_stats(config)
    log_path, lines = _read_recent_logs(config, max_lines=log_lines)
    hw_info: dict[str, Any] = {}
    try:
        hw = detect_hardware()
        hw_info = {
            "gpu_name": hw.gpus[0].name if hw.gpus else "",
            "vram_total_gb": round(hw.vram_total_gb, 2),
            "vram_used_gb": round(hw.vram_used_gb, 2) if hw.vram_used_gb is not None else None,
            "ram_total_gb": round(hw.ram_total_gb, 1),
            "cpu_cores": hw.cpu_cores_physical,
        }
    except Exception:
        hw_info = {}
    return {
        "checks": checks,
        "slots": slots,
        "rag": rag,
        "hardware": hw_info,
        "log_path": log_path,
        "logs": lines,
    }


def safe_web_error(exc: Exception) -> str:
    """Simplify any backend exception for clean JSON error responses."""
    return simplify_error_message(str(exc))
