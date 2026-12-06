"""Web UI backend helpers for model preset management (HF search/add/tune/edit/rm) and health."""

from __future__ import annotations

import contextlib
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
from llmctl.hardware import detect_hardware
from llmctl.hf import TRUSTED_ORGS, default_alias_for_repo, extract_profile
from llmctl.http_client import HttpError, request_json
from llmctl.presets import (
    add_preset,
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


def list_managed_presets(config: AppConfig, *, check_router: bool = True) -> list[dict[str, Any]]:
    """Return all models.ini presets enriched with capabilities and options."""
    presets = list_presets(config.models_ini)
    caps_by_name = {
        c.alias: c.to_dict()
        for c in list_deep_research_models(config, check_hf=False, check_router=check_router)
    }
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
        out.append(
            {
                "repo_id": repo_id,
                "suggested_alias": default_alias_for_repo(repo_id),
                "downloads": int(item.get("downloads") or 0),
                "likes": int(item.get("likes") or 0),
                "trusted": trusted,
                "profile": profile_lbl,
                "pipeline_tag": str(item.get("pipeline_tag") or ""),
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
    """Validate and apply allowed models.ini option edits for *alias*."""
    clean_alias = alias.strip()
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
    preset = set_preset_options(config.models_ini, clean_alias, updates)
    return {"preset": preset.to_dict(), "updated_keys": sorted(updates)}


def remove_preset_from_web(config: AppConfig, alias: str) -> dict[str, Any]:
    """Delete *alias* from models.ini."""
    removed = remove_preset(config.models_ini, alias.strip())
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
