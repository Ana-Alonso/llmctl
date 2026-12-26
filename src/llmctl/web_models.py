"""Web UI backend helpers for model preset management (HF search/add/tune/edit/rm) and health."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from collections import deque
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig, set_config_models_max
from llmctl.context_paths import default_allowed_roots
from llmctl.doctor import collect_diagnostics
from llmctl.gguf import (
    KV_CACHE_BYTES_PER_ELEM,
    GgufError,
    GgufInfo,
    _llama_cpp_cache_dirs,
    estimate_vram_fit,
    inspect_hf_repo_gguf,
    parse_gguf_header,
    recommend_preset_updates,
    resolve_preset_gguf,
    simulate_preset_memory_fit,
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
    repo_cache_dirname,
    set_preset_options,
)
from llmctl.rag import get_rag_stats
from llmctl.service.base import load_model_via_api, unload_model_via_api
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
    """Return real detected host hardware telemetry for exact model validation (no fake tables)."""
    if hw is None:
        hw = detect_hardware()

    has_gpu = bool(hw.gpus) and hw.vram_total_gb > 0
    vram_total = round(float(hw.vram_total_gb), 2)
    vram_safe = round(float(hw.vram_safe_gb), 2)
    ram_total = round(float(hw.ram_total_gb), 2)
    ram_avail = (
        round(float(hw.ram_available_gb), 2) if hw.ram_available_gb is not None else ram_total
    )
    ram_usable = round(float(hw.ram_usable_gb), 2)
    cpu_cores = max(1, int(hw.cpu_cores_physical))
    cpu_threads = max(cpu_cores, int(hw.cpu_cores_logical))
    if has_gpu and not hw.unified_memory:
        memory_mode = "vram"
        memory_label = "VRAM"
        effective_usable_gb = vram_safe
        effective_total_gb = vram_total
    elif has_gpu and hw.unified_memory:
        memory_mode = "unified"
        memory_label = "Memoria unificada"
        effective_usable_gb = vram_safe
        effective_total_gb = vram_total
    else:
        memory_mode = "ram"
        memory_label = "RAM (CPU)"
        effective_usable_gb = ram_usable
        effective_total_gb = ram_total

    return {
        "has_gpu": has_gpu,
        "gpu_name": hw.gpus[0].name if hw.gpus else "",
        "vram_total_gb": vram_total,
        "vram_safe_gb": vram_safe,
        "ram_total_gb": ram_total,
        "ram_available_gb": ram_avail,
        "ram_usable_gb": ram_usable,
        "unified_memory": bool(hw.unified_memory),
        "memory_mode": memory_mode,
        "memory_label": memory_label,
        "effective_usable_gb": round(effective_usable_gb, 2),
        "effective_total_gb": round(effective_total_gb, 2),
        "cpu_cores": cpu_cores,
        "cpu_threads": cpu_threads,
        "min_ctx_size": 256,
        "min_threads": 1,
        "max_threads": cpu_threads,
        "allowed_kv_types": list(_ALLOWED_KV_TYPES),
        "kv_bytes_per_elem": dict(KV_CACHE_BYTES_PER_ELEM),
    }


def validate_preset_options_for_hardware(
    updates: dict[str, str | None],
    *,
    hw: HardwareInfo | None = None,
    existing_options: dict[str, str] | None = None,
    ginfo: GgufInfo | None = None,
) -> tuple[list[str], list[str]]:
    """Validate edited model parameters against REAL host hardware and GGUF header metadata.

    Returns `(errors, warnings)` where `errors` block saving and `warnings` inform tradeoffs.
    """
    real_hw = hw if hw is not None else detect_hardware()
    limits = compute_hardware_edit_limits(real_hw)
    errors: list[str] = []
    warnings: list[str] = []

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

    def _effective_str(key: str) -> str | None:
        if key in updates:
            return updates[key]
        if existing_options and existing_options.get(key):
            return existing_options[key]
        return None

    parsed_ctx: int | None = None
    if updates.get("ctx-size") is not None:
        parsed_ctx = _parse_int("ctx-size", str(updates["ctx-size"]))
        if parsed_ctx is not None and parsed_ctx < limits["min_ctx_size"]:
            errors.append(f"ctx-size mínimo permitido: {limits['min_ctx_size']}.")
    else:
        raw_existing_ctx = _effective_str("ctx-size")
        if raw_existing_ctx:
            with contextlib.suppress(ValueError):
                parsed_ctx = int(raw_existing_ctx)

    parsed_ngl: int | None = None
    if updates.get("n-gpu-layers") is not None:
        parsed_ngl = _parse_int("n-gpu-layers", str(updates["n-gpu-layers"]))
        if parsed_ngl is not None:
            if not limits["has_gpu"] and parsed_ngl != 0:
                errors.append("Este equipo no tiene GPU dedicada: n-gpu-layers debe ser 0.")
            elif parsed_ngl < -1:
                errors.append("n-gpu-layers debe ser -1 (todas las capas) o >= 0.")
    else:
        raw_existing_ngl = _effective_str("n-gpu-layers")
        if raw_existing_ngl:
            with contextlib.suppress(ValueError):
                parsed_ngl = int(raw_existing_ngl)

    if updates.get("threads") is not None:
        val = _parse_int("threads", str(updates["threads"]))
        if val is not None and (val < 1 or val > limits["max_threads"]):
            errors.append(
                f"threads debe estar entre 1 y {limits['max_threads']} (hilos reales de esta CPU)."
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
        if eff_batch is not None and eff_batch < 32:
            errors.append("batch-size mínimo permitido: 32.")
    elif existing_options and existing_options.get("batch-size"):
        with contextlib.suppress(ValueError):
            eff_batch = int(existing_options["batch-size"])

    if updates.get("ubatch-size") is not None:
        uval = _parse_int("ubatch-size", str(updates["ubatch-size"]))
        if uval is not None:
            if uval < 32:
                errors.append("ubatch-size mínimo permitido: 32.")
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

    # Exact real-hardware + GGUF header memory fit check (zero approximation tables)
    if ginfo is not None and not errors:
        eff_ctx = parsed_ctx if parsed_ctx is not None else min(8192, ginfo.context_length or 8192)
        eff_ngl = parsed_ngl if parsed_ngl is not None else (-1 if limits["has_gpu"] else 0)
        eff_kv = (_effective_str("cache-type-k") or "f16").strip().lower()
        sim = simulate_preset_memory_fit(
            ginfo,
            real_hw,
            ctx_size=eff_ctx,
            n_gpu_layers=eff_ngl,
            kv_type=eff_kv,
        )
        errors.extend(sim.errors)
        warnings.extend(sim.warnings)

    return errors, warnings


def is_preset_auto_tuned(
    config: AppConfig,
    preset: Preset,
    *,
    hw: HardwareInfo | None = None,
    ginfo: GgufInfo | None = None,
    tuned_registry: dict[str, str] | None = None,
) -> bool:
    """Return True if *preset* currently matches its hardware auto-tuned parameters."""
    local_info = ginfo
    if local_info is None and hw is not None:
        gguf_path = resolve_preset_gguf(preset, config.hf_cache)
        if gguf_path is not None:
            with contextlib.suppress(GgufError, OSError, ValueError):
                local_info = parse_gguf_header(gguf_path)
    if local_info is not None and hw is not None:
        try:
            rec = recommend_preset_updates(estimate_vram_fit(local_info, hw))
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
    """Return all models.ini presets enriched with capabilities, options, GGUF meta, and tune."""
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
        ginfo: GgufInfo | None = None
        gguf_path = resolve_preset_gguf(p, config.hf_cache)
        if gguf_path is not None:
            with contextlib.suppress(GgufError, OSError, ValueError):
                ginfo = parse_gguf_header(gguf_path)
        gguf_meta: dict[str, Any] | None = (
            {
                "weights_gb": round(ginfo.weights_gb, 3),
                "block_count": ginfo.block_count,
                "context_length": ginfo.context_length,
                "head_count_kv": ginfo.head_count_kv,
                "head_dim": ginfo.head_dim,
                "is_moe": ginfo.is_moe,
                "architecture": ginfo.architecture,
            }
            if ginfo is not None
            else None
        )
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
                "is_tuned": is_preset_auto_tuned(
                    config, p, hw=hw, ginfo=ginfo, tuned_registry=tuned_reg
                ),
                "gguf_meta": gguf_meta,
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
        from llmctl.context_budget import clear_runtime_ctx_size

        clear_runtime_ctx_size(config.api_root, clean_alias)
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
    config: AppConfig,
    alias: str,
    raw_updates: dict[str, Any],
    *,
    reload_model: bool = False,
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
    ginfo: GgufInfo | None = None
    gguf_path = resolve_preset_gguf(existing, config.hf_cache)
    if gguf_path is not None:
        with contextlib.suppress(GgufError, OSError, ValueError):
            ginfo = parse_gguf_header(gguf_path)
    validation_errors, validation_warnings = validate_preset_options_for_hardware(
        updates, existing_options=existing.options, ginfo=ginfo
    )
    if validation_errors:
        raise ValueError(" · ".join(validation_errors))
    preset = set_preset_options(config.models_ini, clean_alias, updates)
    from llmctl.context_budget import clear_runtime_ctx_size

    clear_runtime_ctx_size(config.api_root, clean_alias)
    reloaded = False
    reload_detail = ""
    if reload_model:
        unload_model_via_api(config, clean_alias)
        ok_load, reload_detail = load_model_via_api(config, clean_alias)
        reloaded = bool(ok_load)
    return {
        "preset": preset.to_dict(),
        "updated_keys": sorted(updates),
        "warnings": validation_warnings,
        "reloaded": reloaded,
        "reload_detail": reload_detail,
    }


def update_models_max_from_web(config: AppConfig, models_max: int) -> dict[str, Any]:
    """Persist and apply the parallel loaded models limit (`models_max`, 1..8)."""
    saved = set_config_models_max(config.config_file, models_max)
    config.models_max = saved
    return {"models_max": saved}


def recommend_parallel_models(
    config: AppConfig,
    *,
    hw: HardwareInfo | None = None,
    managed_presets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Recommend how many models can safely stay loaded in parallel on this real hardware."""
    real_hw = hw if hw is not None else detect_hardware()
    limits = compute_hardware_edit_limits(real_hw)
    usable_gb = float(limits["effective_usable_gb"])
    total_gb = float(limits["effective_total_gb"])
    memory_mode = str(limits["memory_mode"])
    memory_label = str(limits["memory_label"])

    # Gather real model footprints from managed_presets or local GGUF headers
    footprints: list[float] = []
    if managed_presets:
        for item in managed_presets:
            sim = item.get("memory_fit")
            if isinstance(sim, dict) and sim.get("total_gb"):
                footprints.append(float(sim["total_gb"]))
            elif item.get("size_gb"):
                footprints.append(round(float(item["size_gb"]) * 1.18, 2))
    else:
        for preset in list_presets(config.models_ini):
            gguf = resolve_preset_gguf(preset, config.hf_cache)
            if gguf is not None and gguf.is_file():
                with contextlib.suppress(OSError):
                    sz_gb = gguf.stat().st_size / (1024**3)
                    if sz_gb > 0:
                        footprints.append(round(sz_gb * 1.18, 2))

    if footprints:
        footprints.sort()
        # Median footprint represents a typical model on this machine
        mid = footprints[len(footprints) // 2]
        by_median = int(usable_gb // max(1.0, mid))
        # Also count how many of the smallest configured models fit simultaneously
        acc = 0.0
        fit_count = 0
        for fp in footprints:
            if acc + fp <= usable_gb:
                acc += fp
                fit_count += 1
            else:
                break
        recommended = max(1, min(8, max(by_median, fit_count)))
        basis = f"{usable_gb:.1f} GB de {memory_label} usable (consumo típico ~{mid:.1f} GB/modelo)"
    else:
        if usable_gb < 12.0:
            recommended = 1
        elif usable_gb < 24.0:
            recommended = 2
        elif usable_gb < 48.0:
            recommended = 3
        else:
            recommended = min(6, max(1, int(usable_gb // 14.0)))
        basis = f"{usable_gb:.1f} GB de {memory_label} usable"

    # CPU-only machines contend heavily for memory bandwidth & threads, so cap safely at 2
    if memory_mode == "ram":
        recommended = min(recommended, 2)

    exceeds = config.models_max > recommended
    if exceeds:
        advice = (
            f"⚠️ Tienes configurado {config.models_max} modelos en paralelo, pero para este "
            f"equipo ({basis}) se recomienda como máximo {recommended} para evitar saturación "
            f"de {memory_label}."
        )
    else:
        advice = f"Recomendado para este hardware: hasta {recommended} modelo(s) ({basis})."

    return {
        "recommended_models_max": recommended,
        "current_models_max": config.models_max,
        "exceeds_recommended": exceeds,
        "memory_mode": memory_mode,
        "memory_label": memory_label,
        "usable_gb": round(usable_gb, 2),
        "total_gb": round(total_gb, 2),
        "ram_available_gb": float(limits["ram_available_gb"]),
        "advice": advice,
    }


def _inspect_router_models(
    config: AppConfig, *, timeout: float = 1.5
) -> tuple[bool, set[str], set[str]]:
    """Query `/models` and return `(router_ok, known_models, loaded_models)`."""
    try:
        data = request_json(config.router_models_url, token=config.api_key, timeout=timeout)
    except Exception:
        return False, set(), set()
    items = data.get("data", []) if isinstance(data, dict) else []
    if not isinstance(items, list):
        return False, set(), set()
    known: set[str] = set()
    loaded: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if not mid:
            continue
        known.add(mid)
        st = item.get("status")
        val = str(st.get("value") or "").lower() if isinstance(st, dict) else str(st or "").lower()
        if val == "loaded":
            loaded.add(mid)
    return True, known, loaded


def _list_loaded_router_models(config: AppConfig, *, timeout: float = 1.5) -> set[str]:
    """Return aliases currently marked `loaded` on the local llama-server router."""
    _, _, loaded = _inspect_router_models(config, timeout=timeout)
    return loaded


def _active_slot_models(config: AppConfig, *, timeout: float = 1.0) -> set[str]:
    """Return model aliases currently executing an active generation slot."""
    try:
        slots = fetch_server_slots(config, timeout=timeout)
    except Exception:
        return set()
    active: set[str] = set()
    for slot in slots:
        if not isinstance(slot, dict) or not slot.get("is_processing"):
            continue
        mid = str(slot.get("model") or slot.get("id_model") or "").strip()
        if mid:
            active.add(mid)
    return active


def enforce_memory_safety_before_run(
    config: AppConfig,
    target_model: str,
    *,
    hw: HardwareInfo | None = None,
) -> dict[str, Any]:
    """Safety-first guard: unload inactive loaded models when >1 are loaded under memory pressure.

    Protects both GPU (dedicated VRAM) and CPU-only / unified hosts (system RAM) so running
    a task or chat never triggers OOM or runaway swap when multiple models are loaded.
    """
    clean_target = target_model.strip()
    loaded = _list_loaded_router_models(config)
    if len(loaded) <= 1 and (not clean_target or clean_target in loaded):
        return {"unloaded": [], "pressure": "", "reason": ""}

    real_hw = hw if hw is not None else detect_hardware()
    ram_total = float(real_hw.ram_total_gb or 0.0)
    ram_avail = (
        float(real_hw.ram_available_gb) if real_hw.ram_available_gb is not None else ram_total
    )
    ram_low_threshold = max(2.5, ram_total * 0.15) if ram_total > 0 else 2.5
    ram_high_pressure = ram_total > 0 and ram_avail < ram_low_threshold

    vram_high_pressure = False
    if (
        not real_hw.unified_memory
        and real_hw.vram_total_gb > 0
        and real_hw.vram_used_gb is not None
    ):
        vram_free = max(0.0, float(real_hw.vram_total_gb) - float(real_hw.vram_used_gb))
        vram_high_pressure = vram_free < max(1.5, float(real_hw.vram_total_gb) * 0.12)

    over_limit = len(loaded) > max(1, int(config.models_max))
    need_room_for_new = (
        bool(clean_target)
        and clean_target not in loaded
        and (
            len(loaded) >= max(1, int(config.models_max)) or ram_high_pressure or vram_high_pressure
        )
    )

    if not (
        (len(loaded) > 1 and (ram_high_pressure or vram_high_pressure or over_limit))
        or need_room_for_new
    ):
        return {"unloaded": [], "pressure": "", "reason": ""}

    active_models = _active_slot_models(config)
    candidates = [m for m in sorted(loaded) if m != clean_target and m not in active_models]
    unloaded: list[str] = []
    for alias in candidates:
        ok, _ = unload_model_via_api(config, alias)
        if ok:
            unloaded.append(alias)

    pressure_kind = (
        "ram"
        if ram_high_pressure
        else (
            "vram" if vram_high_pressure else ("limit" if over_limit or need_room_for_new else "")
        )
    )
    reason = ""
    if unloaded:
        mem_desc = (
            f"RAM libre baja ({ram_avail:.1f} GB)"
            if pressure_kind == "ram"
            else ("VRAM justa" if pressure_kind == "vram" else "límite de modelos en paralelo")
        )
        reason = (
            f"Seguridad de memoria ({mem_desc}): descargado(s) "
            f"{', '.join(unloaded)} por estar inactivo(s)."
        )
    return {"unloaded": unloaded, "pressure": pressure_kind, "reason": reason}


def reload_llama_router_presets(
    config: AppConfig,
    *,
    expected_alias: str = "",
    wait_timeout_s: float = 12.0,
) -> tuple[bool, str]:
    """Restart ONLY llama-server so newly added/edited presets in models.ini are recognized."""
    from llmctl.service import select_backend
    from llmctl.service.base import list_router_models

    backend = select_backend(config)
    res = backend.restart_llama_router()
    if not res.ok:
        return False, res.message

    deadline = time.monotonic() + max(1.0, float(wait_timeout_s))
    target = expected_alias.strip()
    while time.monotonic() < deadline:
        reachable, rows = list_router_models(config, timeout=1.5)
        if reachable:
            if not target:
                return True, res.message
            known_ids = {str(r.get("id") or "").strip() for r in rows if isinstance(r, dict)}
            if target in known_ids:
                return True, res.message
        time.sleep(0.35)
    return True, res.message


def ensure_model_loaded_for_chat(
    config: AppConfig,
    target_model: str,
    *,
    hw: HardwareInfo | None = None,
) -> dict[str, Any]:
    """Run safety-first memory guard and auto-load *target_model* if router reports it unloaded."""
    clean_target = target_model.strip()
    if not clean_target:
        return {"ok": False, "loaded_now": False, "unloaded": [], "notice": ""}
    router_ok, known, loaded = _inspect_router_models(config)
    if not router_ok:
        return {"ok": True, "loaded_now": False, "unloaded": [], "notice": ""}
    safety = enforce_memory_safety_before_run(config, clean_target, hw=hw)
    if clean_target in loaded:
        return {
            "ok": True,
            "loaded_now": False,
            "unloaded": safety["unloaded"],
            "notice": safety["reason"],
        }
    if known and clean_target not in known:
        if get_preset(config.models_ini, clean_target) is not None:
            reloaded, _msg = reload_llama_router_presets(config, expected_alias=clean_target)
            if not reloaded:
                return {
                    "ok": True,
                    "loaded_now": False,
                    "unloaded": safety["unloaded"],
                    "notice": safety["reason"],
                }
        else:
            return {
                "ok": True,
                "loaded_now": False,
                "unloaded": safety["unloaded"],
                "notice": safety["reason"],
            }
    ok, detail = load_model_via_api(config, clean_target)
    return {
        "ok": bool(ok),
        "loaded_now": bool(ok),
        "unloaded": safety["unloaded"],
        "notice": safety["reason"],
        "detail": detail,
    }


def remove_preset_from_web(config: AppConfig, alias: str) -> dict[str, Any]:
    """Delete *alias* from models.ini and clean any tuned state entry."""
    removed = remove_preset(config.models_ini, alias.strip())
    reg = _load_tuned_registry(config)
    if removed.name in reg:
        reg.pop(removed.name, None)
        _save_tuned_registry(config, reg)
    return {"removed": removed.name}


def _read_recent_logs(config: AppConfig, max_lines: int = 80) -> tuple[str, list[str]]:
    """Read tail lines from active llmctl log files, falling back to systemd journalctl."""
    limit = max(10, min(250, max_lines))
    candidates = [
        config.log_dir / "llama-server.log",
        config.log_dir / "server.log",
        config.log_dir / "web.log",
    ]
    for path in candidates:
        if path.is_file():
            try:
                with path.open("r", encoding="utf-8", errors="replace") as fh:
                    tail = list(deque(fh, maxlen=limit))
                return str(path), [ln.rstrip("\r\n") for ln in tail]
            except OSError:
                continue

    if sys.platform.startswith("linux"):
        jctl = shutil.which("journalctl")
        if jctl:
            try:
                proc = subprocess.run(
                    [jctl, "--user", "-u", "llama-server", "-n", str(limit), "--no-pager"],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    lines = [ln.rstrip("\r\n") for ln in proc.stdout.splitlines() if ln.strip()]
                    return "journalctl --user -u llama-server", lines[-limit:]
            except (OSError, subprocess.SubprocessError):
                pass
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


_PARTIAL_DOWNLOAD_SUFFIXES = (".downloadinprogress", ".incomplete", ".part", ".tmp")
_DL_SAMPLE_LOCK = threading.Lock()
_DL_SPEED_SAMPLES: dict[str, tuple[float, int, float]] = {}
_DL_EXPECTED_BYTES: dict[str, int] = {}


def _find_partial_download_file(preset: Preset, hf_cache: Path) -> Path | None:
    """Locate the most recently modified partial GGUF download file for *preset*."""
    if not preset.hf_repo:
        return None
    repo_part = preset.hf_repo.split(":", 1)[0].strip()
    candidates: list[Path] = []

    if hf_cache.is_dir():
        target_dir = repo_cache_dirname(preset.hf_repo)
        repo_dir: Path | None = None
        direct = hf_cache / target_dir
        if direct.is_dir():
            repo_dir = direct
        else:
            with contextlib.suppress(OSError):
                for child in hf_cache.iterdir():
                    if child.is_dir() and child.name.lower() == target_dir:
                        repo_dir = child
                        break
        if repo_dir is not None:
            with contextlib.suppress(OSError):
                candidates.extend(
                    p
                    for p in repo_dir.rglob("*")
                    if p.is_file() and p.name.lower().endswith(_PARTIAL_DOWNLOAD_SUFFIXES)
                )

    if repo_part:
        flat_prefix = repo_part.replace("/", "_").lower()
        for cache_dir in _llama_cpp_cache_dirs(hf_cache):
            with contextlib.suppress(OSError):
                candidates.extend(
                    p
                    for p in cache_dir.iterdir()
                    if (
                        p.is_file()
                        and p.name.lower().startswith(flat_prefix)
                        and p.name.lower().endswith(_PARTIAL_DOWNLOAD_SUFFIXES)
                    )
                )

    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime if p.exists() else 0.0)


def inspect_model_download_progress(
    config: AppConfig,
    alias: str,
    *,
    expected_total_bytes: int | None = None,
    probe_hf_size: bool = False,
) -> dict[str, Any]:
    """Inspect active GGUF download progress (bytes, %, speed, ETA) for *alias*."""
    preset = get_preset(config.models_ini, alias)
    if preset is None:
        return {"alias": alias, "downloading": False}

    partial = _find_partial_download_file(preset, config.hf_cache)
    if partial is None or not partial.exists():
        with _DL_SAMPLE_LOCK:
            _DL_SPEED_SAMPLES.pop(alias, None)
        return {"alias": alias, "downloading": False}

    try:
        st = partial.stat()
    except OSError:
        return {"alias": alias, "downloading": False}

    downloaded = int(st.st_size)
    now = time.monotonic()

    total_bytes = int(expected_total_bytes or 0)
    if total_bytes <= 0:
        with _DL_SAMPLE_LOCK:
            total_bytes = _DL_EXPECTED_BYTES.get(alias, 0)
    if total_bytes <= 0 and probe_hf_size and preset.hf_repo:
        with contextlib.suppress(Exception):
            info, _fname = inspect_hf_repo_gguf(
                preset.hf_repo,
                token=config.hf_token,
            )
            if info.file_size_bytes > 0:
                total_bytes = int(info.file_size_bytes)
                with _DL_SAMPLE_LOCK:
                    _DL_EXPECTED_BYTES[alias] = total_bytes

    speed_bps = 0.0
    with _DL_SAMPLE_LOCK:
        prev = _DL_SPEED_SAMPLES.get(alias)
        if prev is not None:
            prev_t, prev_b, prev_speed = prev
            dt = now - prev_t
            db = downloaded - prev_b
            if dt >= 0.25 and db > 0:
                inst_speed = db / dt
                speed_bps = (
                    (0.45 * inst_speed + 0.55 * prev_speed) if prev_speed > 0 else inst_speed
                )
                _DL_SPEED_SAMPLES[alias] = (now, downloaded, speed_bps)
            else:
                speed_bps = prev_speed
        else:
            _DL_SPEED_SAMPLES[alias] = (now, downloaded, 0.0)

    remaining_bytes: int | None = None
    pct: float | None = None
    eta_seconds: int | None = None
    if total_bytes > 0:
        remaining_bytes = max(0, total_bytes - downloaded)
        pct = round(min(99.9, (downloaded / total_bytes) * 100.0), 1)
        if speed_bps > 1024.0:
            eta_seconds = round(remaining_bytes / speed_bps)

    return {
        "alias": alias,
        "downloading": True,
        "file": partial.name,
        "downloaded_bytes": downloaded,
        "total_bytes": total_bytes if total_bytes > 0 else None,
        "remaining_bytes": remaining_bytes,
        "pct": pct,
        "speed_bps": round(speed_bps, 1) if speed_bps > 0 else None,
        "eta_seconds": eta_seconds,
    }


def list_active_model_downloads(
    config: AppConfig, *, probe_hf_size: bool = False
) -> list[dict[str, Any]]:
    """Return active GGUF download progress entries for all configured presets."""
    active: list[dict[str, Any]] = []
    for preset in list_presets(config.models_ini):
        prog = inspect_model_download_progress(config, preset.name, probe_hf_size=probe_hf_size)
        if prog.get("downloading"):
            active.append(prog)
    return active


def safe_web_error(exc: Exception) -> str:
    """Simplify any backend exception for clean JSON error responses."""
    return simplify_error_message(str(exc))
