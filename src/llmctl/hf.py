"""Hugging Face live search, capability profiling, and model addition."""

from __future__ import annotations

import concurrent.futures
import re
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.gguf import (
    GgufError,
    estimate_vram_fit,
    inspect_hf_repo_gguf,
    parse_gguf_header,
    parse_remote_gguf_url,
    recommend_preset_updates,
)
from llmctl.hardware import (
    HardwareInfo,
    detect_hardware,
    recommended_cpu_ctx_size,
    recommended_cpu_threads,
)
from llmctl.http_client import HttpError, request_json
from llmctl.i18n import tr
from llmctl.presets import add_preset, find_duplicate_preset
from llmctl.service import select_backend
from llmctl.service.base import load_model_via_api
from llmctl.ui import Console, SelectOption

GIB = 1024**3

TRUSTED_ORGS = {
    "unsloth",
    "qwen",
    "ggml-org",
    "bartowski",
    "lmstudio-community",
    "google",
    "mistralai",
    "deepseek-ai",
}

NOISE_PREFIXES = (
    "arxiv:",
    "license:",
    "region:",
    "base_model:",
    "dataset:",
    "doi:",
    "eval_results",
    "autotrain",
    "endpoints_",
)

NOISE_TAGS = {
    "gguf",
    "transformers",
    "safetensors",
    "pytorch",
    "text-generation",
    "text-generation-inference",
    "conversational",
    "custom_code",
    "en",
    "zh",
    "multilingual",
    "llama-cpp",
    "imatrix",
    "quantized",
}


@dataclass
class GgufCandidate:
    """A compatible GGUF file in a Hugging Face repository."""

    path: str
    size_gb: float
    fit_tag: str


def default_alias_for_repo(repo_spec: str) -> str:
    """Derive a clean preset alias from a repo ID like 'org/Qwen2.5-Coder-7B-Instruct-GGUF:Q4'."""
    base = repo_spec.split(":", 1)[0].split("/")[-1].lower()
    alias = re.sub(r"(-gguf|-instruct|\.gguf)$", "", base)
    return alias or base


def pick_best_mmproj(mmproj_files: list[str]) -> str | None:
    """Choose the best default multimodal projector file (BF16/F16/Q8_0 preferred)."""
    if not mmproj_files:
        return None
    for preferred in ("bf16", "f16", "q8_0", "f32"):
        for path in mmproj_files:
            if preferred in path.lower():
                return path
    return mmproj_files[0]


def mmproj_hf_url(repo_id: str, mmproj_file: str) -> str:
    """Build the direct Hugging Face resolve URL for an mmproj GGUF file."""
    clean_repo = repo_id.split(":", 1)[0].strip()
    return f"https://huggingface.co/{clean_repo}/resolve/main/{mmproj_file}"


def get_repo_ggufs(
    repo_id: str,
    vram_safe_gb: float,
    ram_max_gb: float,
    *,
    token: str | None = None,
) -> tuple[list[GgufCandidate], list[str]]:
    """Fetch compatible GGUF files and any mmproj filenames from a Hugging Face repo."""
    try:
        tree = request_json(
            f"https://huggingface.co/api/models/{repo_id}/tree/main?recursive=true",
            token=token,
            timeout=15.0,
        )
    except HttpError:
        return [], []

    if not isinstance(tree, list):
        return [], []

    mmproj_files: list[str] = []
    valid: list[GgufCandidate] = []
    max_limit = ram_max_gb if ram_max_gb > 0 else float("inf")

    for entry in tree:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path", ""))
        if not path.endswith(".gguf"):
            continue
        if "mmproj" in path.lower():
            mmproj_files.append(path)
            continue
        size_bytes = entry.get("size", 0)
        if not isinstance(size_bytes, (int, float)) or size_bytes <= 0:
            continue
        size_gb = size_bytes / GIB
        if size_gb <= max_limit:
            if vram_safe_gb > 0 and size_gb <= vram_safe_gb:
                tag = "100% GPU"
            elif vram_safe_gb > 0:
                tag = "GPU + RAM"
            else:
                tag = "CPU / RAM"
            valid.append(GgufCandidate(path=path, size_gb=size_gb, fit_tag=tag))

    valid.sort(key=lambda item: item.size_gb)
    mmproj_files.sort()
    return valid, mmproj_files


def extract_profile(model_meta: dict[str, Any], has_mmproj: bool) -> tuple[str, str]:
    """Infer human-readable capabilities and cleaned tags from Hugging Face metadata."""
    repo_id = str(model_meta.get("id", "")).lower()
    pipeline = str(model_meta.get("pipeline_tag") or "").lower()
    raw_tags = [str(t).lower() for t in model_meta.get("tags", [])]
    blob = " ".join([*raw_tags, pipeline, repo_id])

    caps: list[str] = []
    if (
        has_mmproj
        or pipeline == "image-text-to-text"
        or any(k in blob for k in ("vision", "multimodal", "-vl-", "vlm"))
    ):
        caps.append("Visión")
    if any(k in blob for k in ("thinking", "reasoning", "deepseek-r1", "qwq")):
        caps.append("Thinking")
    if any(k in blob for k in ("tool", "function-calling", "function_calling", "agent")):
        caps.append("Tools")
    if any(k in blob for k in ("coder", "coding", "code-generation", "programming")):
        caps.append("Código")
    if "math" in raw_tags or "-math" in repo_id:
        caps.append("Mates")
    if "moe" in raw_tags or re.search(r"a\d+b", repo_id):
        caps.append("MoE")

    useful_tags = [
        t
        for t in raw_tags
        if t not in NOISE_TAGS and not t.startswith(NOISE_PREFIXES) and len(t) <= 24
    ][:6]

    caps_str = " ".join(f"[{c}]" for c in caps) if caps else "[Chat / General]"
    tags_str = ", ".join(useful_tags) if useful_tags else (pipeline or "sin etiquetas")
    return caps_str, tags_str


def default_alias_for_local_file(model_file: Path) -> str:
    """Derive a clean preset alias from a local GGUF filename."""
    stem = model_file.stem.lower()
    cleaned = re.sub(r"(-q\d+[\w.-]*|-f16|-bf16|-instruct|-gguf)$", "", stem)
    return cleaned or stem


def add_local_model_preset(
    config: AppConfig,
    console: Console,
    *,
    model_file: Path,
    name: str | None = None,
    mmproj_file: Path | None = None,
    auto_mmproj: bool = False,
    cpu_moe: bool = False,
    n_cpu_moe: int | None = None,
    cpu_optimize: bool = False,
    no_restart: bool = False,
) -> int:
    """Register a local .gguf file directly in models.ini without Hugging Face."""
    resolved_model = model_file.expanduser().resolve()
    if not resolved_model.is_file():
        console.error(f"No se encontró el archivo GGUF local: {resolved_model}")
        return 1

    extra_options: dict[str, str] = {}
    resolved_mmproj: Path | None = None
    if mmproj_file is not None:
        resolved_mmproj = mmproj_file.expanduser().resolve()
        if not resolved_mmproj.is_file():
            console.error(f"No se encontró el archivo mmproj local: {resolved_mmproj}")
            return 1
    elif auto_mmproj:
        siblings = sorted(
            p.name
            for p in resolved_model.parent.iterdir()
            if p.is_file() and p.suffix.lower() == ".gguf" and "mmproj" in p.name.lower()
        )
        best = pick_best_mmproj(siblings)
        if best:
            resolved_mmproj = resolved_model.parent / best

    if resolved_mmproj is not None:
        extra_options["mmproj"] = str(resolved_mmproj)

    if cpu_optimize:
        hw = detect_hardware(sys_platform=config.sys_platform)
        extra_options["threads"] = str(recommended_cpu_threads(hw))
        extra_options["ctx-size"] = str(recommended_cpu_ctx_size(hw))

    alias = (name or default_alias_for_local_file(resolved_model)).strip()
    try:
        preset = add_preset(
            config.models_ini,
            alias,
            model_path=str(resolved_model),
            cpu_moe=cpu_moe,
            n_cpu_moe=n_cpu_moe,
            extra_options=extra_options or None,
        )
    except ValueError as exc:
        console.error(str(exc))
        return 1

    restarted = False
    restart_note = ""
    if not no_restart:
        backend = select_backend(config)
        if backend.name == "remote":
            restart_note = (
                f"Backend remoto ({config.api_root}): recuerda copiar el GGUF y reiniciar "
                "el router en el host remoto."
            )
        else:
            res = backend.restart()
            restarted = res.ok
            restart_note = res.message

    if console.json_mode:
        console.emit_json(
            {
                "added": preset.to_dict(),
                "local_file": str(resolved_model),
                "models_ini": str(config.models_ini),
                "restarted": restarted,
                "note": restart_note,
            }
        )
        return 0

    console.ok(f"Preset local [{preset.name}] -> {resolved_model} añadido a {config.models_ini}.")
    if restart_note:
        if restarted:
            console.ok(restart_note)
        else:
            console.warn(restart_note)
    return 0


def add_model_preset(
    config: AppConfig,
    console: Console,
    *,
    repo: str,
    name: str | None = None,
    hf_file: str | None = None,
    cpu_moe: bool = False,
    n_cpu_moe: int | None = None,
    mmproj_url: str | None = None,
    auto_mmproj: bool = False,
    cpu_optimize: bool = False,
    no_restart: bool = False,
) -> int:
    """Add a model preset to models.ini and optionally restart the local router."""
    alias = (name or default_alias_for_repo(repo)).strip()
    dup = find_duplicate_preset(config.models_ini, name=alias, hf_repo=repo, hf_file=hf_file)
    if dup is not None:
        existing, _reason = dup
        console.error(
            tr(
                "Este modelo ya está añadido como [{a}] ({src}). No se descargará de nuevo.",
                "This model is already added as [{a}] ({src}). Skipping duplicate download.",
                a=existing.name,
                src=existing.hf_repo or existing.model_path,
            )
        )
        return 1
    extra_options: dict[str, str] = {}

    resolved_mmproj = mmproj_url
    if not resolved_mmproj and auto_mmproj:
        repo_id = repo.split(":", 1)[0].strip()
        _, mmproj_files = get_repo_ggufs(repo_id, 0.0, 0.0, token=config.hf_token)
        best = pick_best_mmproj(mmproj_files)
        if best:
            resolved_mmproj = mmproj_hf_url(repo_id, best)

    if resolved_mmproj:
        extra_options["mmproj-url"] = resolved_mmproj

    if cpu_optimize:
        hw = detect_hardware(sys_platform=config.sys_platform)
        extra_options["threads"] = str(recommended_cpu_threads(hw))
        extra_options["ctx-size"] = str(recommended_cpu_ctx_size(hw))

    try:
        preset = add_preset(
            config.models_ini,
            alias,
            repo,
            hf_file=hf_file,
            cpu_moe=cpu_moe,
            n_cpu_moe=n_cpu_moe,
            extra_options=extra_options or None,
        )
    except ValueError as exc:
        console.error(str(exc))
        return 1

    restarted = False
    restart_note = ""
    if not no_restart:
        backend = select_backend(config)
        if backend.name == "remote":
            restart_note = (
                f"Backend remoto ({config.api_root}): reinicia el router en el host remoto "
                "para cargar el nuevo preset."
            )
        else:
            res = backend.restart()
            restarted = res.ok
            restart_note = res.message

    if console.json_mode:
        console.emit_json(
            {
                "added": preset.to_dict(),
                "models_ini": str(config.models_ini),
                "restarted": restarted,
                "note": restart_note,
            }
        )
        return 0

    console.ok(f"Preset [{preset.name}] añadido a {config.models_ini}.")
    if restart_note:
        if restarted:
            console.ok(restart_note)
        else:
            console.warn(restart_note)
    console.info("Recarga la lista de modelos en tu cliente OpenAI-compatible para usarlo.")
    return 0


def query_hf_live(
    config: AppConfig,
    console: Console,
    hw: HardwareInfo,
    *,
    search: str | None = None,
    sort: str = "trendingScore",
    pipeline_tag: str | None = None,
    only_trusted: bool = True,
    no_restart: bool = False,
) -> int:
    """Query Hugging Face Hub interactively and add the selected GGUF preset."""
    params: dict[str, str] = {
        "filter": "gguf",
        "sort": sort,
        "direction": "-1",
        "limit": "40",
    }
    if search:
        params["search"] = search
    if pipeline_tag:
        params["pipeline_tag"] = pipeline_tag

    url = "https://huggingface.co/api/models?" + urllib.parse.urlencode(params)
    try:
        with console.spinner("Consultando Hugging Face en vivo..."):
            models = request_json(url, token=config.hf_token, timeout=15.0)
    except HttpError as exc:
        console.error(f"Error consultando Hugging Face: {exc}")
        return 1

    if not isinstance(models, list):
        console.error("Respuesta inesperada de la API de Hugging Face.")
        return 1

    if only_trusted:
        models = [
            m
            for m in models
            if isinstance(m, dict) and str(m.get("id", "")).split("/")[0].lower() in TRUSTED_ORGS
        ]

    if not models:
        console.warn("0 resultados en Hugging Face con los filtros aplicados.")
        return 0

    candidates = [m for m in models[:20] if isinstance(m, dict) and m.get("id")]
    compatible: list[tuple[dict[str, Any], list[GgufCandidate], list[str]]] = []

    with (
        console.spinner(f"Analizando archivos GGUF en {len(candidates)} repositorios..."),
        concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor,
    ):
        futures = {
            executor.submit(
                get_repo_ggufs,
                str(m["id"]),
                hw.vram_safe_gb,
                hw.ram_usable_gb,
                token=config.hf_token,
            ): m
            for m in candidates
        }
        for fut in concurrent.futures.as_completed(futures):
            ggufs, mmproj_files = fut.result()
            if ggufs:
                compatible.append((futures[fut], ggufs, mmproj_files))

    if not compatible:
        limit = f"{hw.ram_usable_gb:.1f}"
        console.warn(
            f"Ninguno de los {len(candidates)} modelos devueltos tiene un GGUF <= {limit} GB."
        )
        return 0

    order = {str(m["id"]): idx for idx, m in enumerate(candidates)}
    compatible.sort(key=lambda item: order[str(item[0]["id"])])
    compatible = compatible[:12]

    is_cpu_only = hw.vram_total_gb <= 0
    repo_options: list[SelectOption] = []
    for meta, ggufs, mmproj_files in compatible:
        repo_id = str(meta["id"])
        org = repo_id.split("/")[0].lower()
        star = "★ " if org in TRUSTED_ORGS else "  "
        min_gb, max_gb = ggufs[0].size_gb, ggufs[-1].size_gb
        caps_str, _ = extract_profile(meta, bool(mmproj_files))
        if is_cpu_only and ("[MoE]" in caps_str or min_gb <= 6.0):
            caps_str = f"{caps_str} [CPU-friendly]"
        dl_count = meta.get("downloads", 0)
        repo_options.append(
            SelectOption(
                label=f"{star}{repo_id}",
                value=(meta, ggufs, mmproj_files),
                badge=f"({min_gb:.1f}-{max_gb:.1f} GB | ↓ {dl_count})",
                description=caps_str,
            )
        )

    picked = console.select(
        f"{len(compatible)} modelos compatibles en vivo (<= {hw.ram_usable_gb:.1f} GB)",
        repo_options,
    )
    if picked is None:
        console.line("Cancelado.")
        return 0
    meta, ggufs, mmproj_files = picked

    repo_id = str(meta["id"])
    gguf_options = [
        SelectOption(
            label=item.path,
            value=item,
            badge=console.badge(
                item.fit_tag,
                "green"
                if item.fit_tag == "100% GPU"
                else ("yellow" if item.fit_tag == "GPU + RAM" else "cyan"),
            ),
            description=f"{item.size_gb:.1f} GB",
        )
        for item in ggufs
    ]
    chosen = console.select(f"Archivos GGUF compatibles en {repo_id}", gguf_options)
    if chosen is None:
        console.line("Cancelado.")
        return 0

    suggested = default_alias_for_repo(repo_id)
    alias = console.prompt("\nAlias/ID del modelo", default=suggested)
    use_cpu_moe = (
        (hw.vram_safe_gb > 0) and (chosen.size_gb > hw.vram_safe_gb) and (not hw.unified_memory)
    )
    best_mmproj = pick_best_mmproj(mmproj_files)
    mmproj_url = mmproj_hf_url(repo_id, best_mmproj) if best_mmproj else None
    if best_mmproj:
        console.info(f"Proyector multimodal detectado: {best_mmproj} (se añadirá mmproj-url).")
    if is_cpu_only:
        t_rec = recommended_cpu_threads(hw)
        c_rec = recommended_cpu_ctx_size(hw)
        console.info(f"Modo CPU-only: se configurará threads={t_rec} y ctx-size={c_rec}.")

    return add_model_preset(
        config,
        console,
        repo=repo_id,
        name=alias,
        hf_file=chosen.path,
        cpu_moe=use_cpu_moe,
        mmproj_url=mmproj_url,
        cpu_optimize=is_cpu_only,
        no_restart=no_restart,
    )


def run_interactive_add(
    config: AppConfig,
    console: Console,
    *,
    no_restart: bool = False,
) -> int:
    """Interactive Hugging Face search wizard."""
    hw = detect_hardware(sys_platform=config.sys_platform)
    vram_label = "Memoria unificada" if hw.unified_memory else "VRAM"
    console.info(
        f"Hardware: {hw.vram_total_gb:.1f} GB {vram_label} (útil ~{hw.vram_safe_gb:.1f} GB) | "
        f"{hw.ram_total_gb:.1f} GB RAM (útil ~{hw.ram_usable_gb:.1f} GB)"
    )

    opt = console.select(
        "Búsqueda en vivo en Hugging Face",
        [
            SelectOption("Trending ahora", "1", "sort=trendingScore"),
            SelectOption("Más descargados", "2", "sort=downloads"),
            SelectOption("Más recientes", "3", "sort=lastModified"),
            SelectOption("Visión / Multimodal", "4", "pipeline_tag=image-text-to-text"),
            SelectOption("Búsqueda libre", "5", "Introduce un término personalizado"),
        ],
        allow_filter=False,
    )
    if opt not in {"1", "2", "3", "4", "5"}:
        console.line("Cancelado.")
        return 0

    only_trusted = console.confirm("¿Filtrar estrictamente por repos fiables ★?", default=True)

    if opt == "1":
        return query_hf_live(
            config,
            console,
            hw,
            sort="trendingScore",
            only_trusted=only_trusted,
            no_restart=no_restart,
        )
    if opt == "2":
        return query_hf_live(
            config, console, hw, sort="downloads", only_trusted=only_trusted, no_restart=no_restart
        )
    if opt == "3":
        return query_hf_live(
            config,
            console,
            hw,
            sort="lastModified",
            only_trusted=only_trusted,
            no_restart=no_restart,
        )
    if opt == "4":
        return query_hf_live(
            config,
            console,
            hw,
            sort="trendingScore",
            pipeline_tag="image-text-to-text",
            only_trusted=only_trusted,
            no_restart=no_restart,
        )

    query = console.prompt("Término de búsqueda")
    if not query:
        console.line("Cancelado.")
        return 0
    return query_hf_live(
        config,
        console,
        hw,
        search=query,
        sort="downloads",
        only_trusted=only_trusted,
        no_restart=no_restart,
    )


def _pick_hf_spec_interactive(
    config: AppConfig,
    console: Console,
    hw: HardwareInfo,
) -> tuple[str, str, str | None] | None:
    """Interactive HF search returning `(repo_id, chosen_gguf_path, mmproj_url)` without saving."""
    vram_label = tr("Memoria unificada", "Unified memory") if hw.unified_memory else "VRAM"
    console.info(
        f"Hardware: {hw.vram_total_gb:.1f} GB {vram_label} (~{hw.vram_safe_gb:.1f} GB) | "
        f"{hw.ram_total_gb:.1f} GB RAM (~{hw.ram_usable_gb:.1f} GB)"
    )
    opt = console.select(
        tr("Buscar modelo en Hugging Face", "Search model on Hugging Face"),
        [
            SelectOption(tr("Trending ahora", "Trending now"), "1", "sort=trendingScore"),
            SelectOption(tr("Más descargados", "Most downloaded"), "2", "sort=downloads"),
            SelectOption(tr("Más recientes", "Most recent"), "3", "sort=lastModified"),
            SelectOption(
                tr("Visión / Multimodal", "Vision / Multimodal"),
                "4",
                "pipeline_tag=image-text-to-text",
            ),
            SelectOption(
                tr("Búsqueda libre", "Free search"),
                "5",
                tr("Introduce un término personalizado", "Enter a custom search term"),
            ),
        ],
        allow_filter=False,
    )
    if opt not in {"1", "2", "3", "4", "5"}:
        console.line(tr("Cancelado.", "Cancelled."))
        return None

    only_trusted = console.confirm(
        tr("¿Filtrar estrictamente por repos fiables ★?", "Filter strictly by trusted orgs ★?"),
        default=True,
    )
    search_term: str | None = None
    sort = "trendingScore"
    pipeline_tag: str | None = None
    if opt == "2":
        sort = "downloads"
    elif opt == "3":
        sort = "lastModified"
    elif opt == "4":
        pipeline_tag = "image-text-to-text"
    elif opt == "5":
        search_term = console.prompt(tr("Término de búsqueda", "Search term"))
        if not search_term:
            console.line(tr("Cancelado.", "Cancelled."))
            return None
        sort = "downloads"

    params: dict[str, str] = {
        "filter": "gguf",
        "sort": sort,
        "direction": "-1",
        "limit": "40",
    }
    if search_term:
        params["search"] = search_term
    if pipeline_tag:
        params["pipeline_tag"] = pipeline_tag

    url = "https://huggingface.co/api/models?" + urllib.parse.urlencode(params)
    try:
        with console.spinner(
            tr("Consultando Hugging Face en vivo...", "Querying Hugging Face live...")
        ):
            models = request_json(url, token=config.hf_token, timeout=15.0)
    except HttpError as exc:
        console.error(f"Error consultando Hugging Face: {exc}")
        return None

    if not isinstance(models, list):
        console.error(tr("Respuesta inesperada de Hugging Face.", "Unexpected Hugging Face reply."))
        return None
    if only_trusted:
        models = [
            m
            for m in models
            if isinstance(m, dict) and str(m.get("id", "")).split("/")[0].lower() in TRUSTED_ORGS
        ]
    candidates = [m for m in models[:20] if isinstance(m, dict) and m.get("id")]
    if not candidates:
        console.warn(tr("0 resultados en Hugging Face.", "0 results on Hugging Face."))
        return None

    compatible: list[tuple[dict[str, Any], list[GgufCandidate], list[str]]] = []
    with (
        console.spinner(
            tr(
                "Analizando archivos GGUF en {n} repositorios...",
                "Inspecting GGUF files in {n} repositories...",
                n=len(candidates),
            )
        ),
        concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor,
    ):
        futures = {
            executor.submit(
                get_repo_ggufs,
                str(m["id"]),
                hw.vram_safe_gb,
                hw.ram_usable_gb,
                token=config.hf_token,
            ): m
            for m in candidates
        }
        for fut in concurrent.futures.as_completed(futures):
            ggufs, mmproj_files = fut.result()
            if ggufs:
                compatible.append((futures[fut], ggufs, mmproj_files))

    if not compatible:
        console.warn(
            tr(
                "Ningún modelo devuelto tiene un GGUF <= {gb:.1f} GB.",
                "None of the returned repos has a GGUF <= {gb:.1f} GB.",
                gb=hw.ram_usable_gb,
            )
        )
        return None

    order = {str(m["id"]): idx for idx, m in enumerate(candidates)}
    compatible.sort(key=lambda item: order[str(item[0]["id"])])
    compatible = compatible[:12]

    repo_options: list[SelectOption] = []
    for meta, ggufs, mmproj_files in compatible:
        repo_id = str(meta["id"])
        org = repo_id.split("/")[0].lower()
        star = "★ " if org in TRUSTED_ORGS else "  "
        min_gb, max_gb = ggufs[0].size_gb, ggufs[-1].size_gb
        caps_str, _ = extract_profile(meta, bool(mmproj_files))
        repo_options.append(
            SelectOption(
                label=f"{star}{repo_id}",
                value=(meta, ggufs, mmproj_files),
                badge=f"({min_gb:.1f}-{max_gb:.1f} GB | ↓ {meta.get('downloads', 0)})",
                description=caps_str,
            )
        )
    picked = console.select(
        tr("Elige repositorio", "Choose repository"),
        repo_options,
    )
    if picked is None:
        console.line(tr("Cancelado.", "Cancelled."))
        return None
    meta, ggufs, mmproj_files = picked
    repo_id = str(meta["id"])

    gguf_options = [
        SelectOption(
            label=item.path,
            value=item,
            badge=console.badge(
                item.fit_tag,
                "green"
                if item.fit_tag == "100% GPU"
                else ("yellow" if item.fit_tag == "GPU + RAM" else "cyan"),
            ),
            description=f"{item.size_gb:.1f} GB",
        )
        for item in ggufs
    ]
    chosen = console.select(
        tr("Elige cuantización GGUF en {r}", "Choose GGUF quantization in {r}", r=repo_id),
        gguf_options,
    )
    if chosen is None:
        console.line(tr("Cancelado.", "Cancelled."))
        return None

    best_mmproj = pick_best_mmproj(mmproj_files)
    mmproj_url = mmproj_hf_url(repo_id, best_mmproj) if best_mmproj else None
    return repo_id, chosen.path, mmproj_url


def run_get_model(
    config: AppConfig,
    console: Console,
    *,
    target: str | None = None,
    name: str | None = None,
    ctx_size: int | None = None,
    kv_type: str | None = None,
    interactive: bool = False,
    no_pull: bool = False,
    no_restart: bool = False,
    force: bool = False,
) -> int:
    """All-in-one pipeline: inspect (remote/local) -> hardware fit check -> add + tune -> pull."""
    hw = detect_hardware(sys_platform=config.sys_platform)
    chosen_hf_file: str | None = None
    repo_id = ""
    mmproj_url: str | None = None
    local_file: Path | None = None
    repo_ggufs: list[GgufCandidate] = []

    raw_target = (target or "").strip()
    from_hf_picker = False
    if interactive or not raw_target:
        if console.json_mode or not console.is_interactive():
            console.error(
                tr(
                    "Uso: llmctl get <org/repo[:quant]|archivo.gguf> [-n alias] [--no-pull]",
                    "Usage: llmctl get <org/repo[:quant]|file.gguf> [-n alias] [--no-pull]",
                )
            )
            return 1
        picked = _pick_hf_spec_interactive(config, console, hw)
        if picked is None:
            return 0
        repo_id, chosen_hf_file, mmproj_url = picked
        raw_target = f"{repo_id}:{chosen_hf_file}"
        from_hf_picker = True

    # Step 1: Inspect GGUF header (local or remote via HTTP Range — zero download)
    local_cand = Path(raw_target).expanduser()
    is_url = raw_target.lower().startswith(("http://", "https://"))
    looks_local_gguf = (
        not from_hf_picker
        and not is_url
        and (
            local_cand.is_file()
            or (
                raw_target.lower().endswith(".gguf")
                and (
                    ":" not in raw_target
                    or (len(raw_target) > 2 and raw_target[1] == ":" and raw_target[0].isalpha())
                )
            )
        )
    )
    try:
        if looks_local_gguf:
            if not local_cand.is_file():
                console.error(
                    tr(
                        "No se encontró el archivo GGUF local: {p}",
                        "Local GGUF file not found: {p}",
                        p=local_cand,
                    )
                )
                return 1
            local_file = local_cand.resolve()
            dup_local = find_duplicate_preset(
                config.models_ini, name=(name or "").strip(), model_path=str(local_file)
            )
            if dup_local is not None:
                existing, _ = dup_local
                console.error(
                    tr(
                        "Este modelo ya está añadido como [{a}] ({src}).",
                        "This model is already added as [{a}] ({src}).",
                        a=existing.name,
                        src=existing.model_path or existing.hf_repo,
                    )
                )
                return 1
            info = parse_gguf_header(local_file)
            resolved_label = str(local_file)
        elif is_url:
            with console.spinner(
                tr("Inspeccionando cabecera GGUF remota...", "Inspecting remote GGUF header...")
            ):
                info = parse_remote_gguf_url(raw_target, token=config.hf_token)
            m_hf_url = re.match(
                r"^https?://(?:www\.)?huggingface\.co/([^/]+/[^/]+)/(?:resolve|blob)/[^/]+/(.+?)(?:\?.*)?$",
                raw_target,
            )
            if m_hf_url:
                repo_id = m_hf_url.group(1)
                chosen_hf_file = urllib.parse.unquote(m_hf_url.group(2))
            resolved_label = raw_target
        else:
            clean_spec = (
                raw_target[3:].strip() if raw_target.lower().startswith("hf:") else raw_target
            )
            repo_id = clean_spec.split(":", 1)[0].strip()
            dup_hf = find_duplicate_preset(
                config.models_ini,
                name=(name or "").strip(),
                hf_repo=clean_spec,
                hf_file=chosen_hf_file,
            )
            if dup_hf is not None:
                existing, _ = dup_hf
                console.error(
                    tr(
                        "Este modelo ya está añadido como [{a}] ({src}). "
                        "No se descargará de nuevo.",
                        "This model is already added as [{a}] ({src}). "
                        "Skipping duplicate download.",
                        a=existing.name,
                        src=existing.hf_repo or existing.model_path,
                    )
                )
                return 1
            with console.spinner(
                tr(
                    "Inspeccionando cabecera GGUF en Hugging Face ({r})...",
                    "Inspecting GGUF header on Hugging Face ({r})...",
                    r=repo_id,
                )
            ):
                info, resolved_label = inspect_hf_repo_gguf(clean_spec, token=config.hf_token)
                repo_ggufs, mmproj_files = get_repo_ggufs(
                    repo_id, hw.vram_safe_gb, hw.ram_usable_gb, token=config.hf_token
                )
            if chosen_hf_file is None and resolved_label.startswith(f"{repo_id}/"):
                chosen_hf_file = resolved_label[len(repo_id) + 1 :]
            if mmproj_url is None:
                best_mm = pick_best_mmproj(mmproj_files)
                if best_mm:
                    mmproj_url = mmproj_hf_url(repo_id, best_mm)
    except GgufError as exc:
        console.error(str(exc))
        return 1

    # Step 2: Estimate real VRAM + KV-cache fit and compute optimal tuning
    est = estimate_vram_fit(info, hw, ctx_size=ctx_size, kv_type=kv_type)
    rec = recommend_preset_updates(est)

    max_budget_gb = (
        max(hw.vram_safe_gb, hw.ram_usable_gb)
        if hw.unified_memory
        else (hw.vram_safe_gb + hw.ram_usable_gb)
    )
    fits = (max_budget_gb <= 0) or (est.total_vram_gb <= max_budget_gb)

    if local_file is not None:
        default_alias = default_alias_for_local_file(local_file)
    elif repo_id:
        default_alias = default_alias_for_repo(repo_id)
    else:
        default_alias = default_alias_for_local_file(Path(resolved_label))
    alias = (name or default_alias).strip()

    fit_badge = est.fit_status if fits else tr("NO CABE (OOM)", "DOES NOT FIT (OOM)")
    alternatives: list[GgufCandidate] = []
    if not fits and repo_ggufs and max_budget_gb > 0:
        alternatives = [g for g in repo_ggufs if g.size_gb * 1.15 <= max_budget_gb][:3]

    if not console.json_mode:
        console.header(tr("Análisis hardware para [{a}]", "Hardware fit for [{a}]", a=alias))
        summary_rows = [
            [tr("Origen", "Source"), resolved_label],
            [
                tr("Arquitectura / Quant", "Architecture / Quant"),
                f"{info.architecture} · {info.quantization or 'GGUF'}"
                + (f" · MoE ({info.expert_count} exp)" if info.is_moe else ""),
            ],
            [
                tr("Memoria estimada", "Estimated memory"),
                f"{est.total_vram_gb:.2f} GB "
                f"({est.weights_gb:.2f} GB + {est.kv_cache_gb:.2f} GB KV "
                f"{est.recommended_kv_type})",
            ],
            [
                tr("Tu hardware", "Your hardware"),
                f"{hw.vram_safe_gb:.1f} GB VRAM + {hw.ram_usable_gb:.1f} GB RAM "
                f"(límite ~{max_budget_gb:.1f} GB)",
            ],
            [tr("Ajuste", "Fit"), fit_badge],
        ]
        if mmproj_url:
            summary_rows.append([tr("Visión (mmproj)", "Vision (mmproj)"), Path(mmproj_url).name])
        console.print_table([tr("CAMPO", "FIELD"), tr("VALOR", "VALUE")], summary_rows)

        console.line("")
        rec_rows = [[k, v] for k, v in rec.items()]
        console.print_table(
            [tr("AJUSTE ÓPTIMO", "OPTIMAL SETTING"), tr("VALOR", "VALUE")],
            rec_rows,
        )

    if not fits and not force:
        if console.json_mode:
            console.emit_json(
                {
                    "ok": False,
                    "fits": False,
                    "alias": alias,
                    "source": resolved_label,
                    "estimate": est.to_dict(),
                    "max_budget_gb": round(max_budget_gb, 2),
                    "alternatives": [
                        {"path": a.path, "size_gb": round(a.size_gb, 2)} for a in alternatives
                    ],
                }
            )
            return 1
        console.error(
            tr(
                "El modelo necesita ~{need:.1f} GB y tu equipo dispone de ~{avail:.1f} GB útiles "
                "(VRAM + RAM).",
                "Model needs ~{need:.1f} GB but your machine has ~{avail:.1f} GB usable "
                "(VRAM + RAM).",
                need=est.total_vram_gb,
                avail=max_budget_gb,
            )
        )
        if alternatives:
            console.info(
                tr(
                    "Cuantizaciones más pequeñas que sí caben en este repo:",
                    "Smaller quantizations that fit in this repo:",
                )
            )
            for alt in alternatives:
                console.line(f"  llmctl get {repo_id}:{alt.path}  ({alt.size_gb:.1f} GB)")
        console.hint(
            tr(
                "Si aun así quieres forzarlo, añade --force.",
                "Pass --force if you still want to proceed.",
            )
        )
        return 1

    # Step 3: Confirmation
    if not console.json_mode and not console.assume_yes:
        if not name and console.is_interactive():
            alias = console.prompt(tr("\nAlias del modelo", "\nModel alias"), default=alias)
        action_msg = (
            tr(
                "¿Añadir [{a}] con estos ajustes y descargarlo/cargarlo en llama-server?",
                "Add [{a}] with these settings and download/load it via llama-server?",
                a=alias,
            )
            if not no_pull
            else tr(
                "¿Añadir [{a}] con estos ajustes a models.ini?",
                "Add [{a}] with these settings to models.ini?",
                a=alias,
            )
        )
        if not console.confirm(action_msg, default=True):
            console.line(tr("Cancelado.", "Cancelled."))
            return 0

    # Step 4: Write tuned preset atomically to models.ini
    extra_options = {k: v for k, v in rec.items() if k != "cpu-moe"}
    if mmproj_url:
        extra_options["mmproj-url"] = mmproj_url
    try:
        if local_file is not None:
            preset = add_preset(
                config.models_ini,
                alias,
                model_path=str(local_file),
                cpu_moe=est.recommended_cpu_moe,
                extra_options=extra_options,
            )
        elif is_url and not repo_id:
            preset = add_preset(
                config.models_ini,
                alias,
                model_url=raw_target,
                cpu_moe=est.recommended_cpu_moe,
                extra_options=extra_options,
            )
        else:
            preset = add_preset(
                config.models_ini,
                alias,
                repo_id or raw_target,
                hf_file=chosen_hf_file,
                cpu_moe=est.recommended_cpu_moe,
                extra_options=extra_options,
            )
    except ValueError as exc:
        console.error(str(exc))
        console.hint(
            tr(
                "Usa -n <otro-alias> o reajusta el existente con 'llmctl tune {a} --apply'.",
                "Use -n <other-alias> or tune the existing one with 'llmctl tune {a} --apply'.",
                a=alias,
            )
        )
        return 1

    restarted = False
    restart_note = ""
    if not no_restart:
        backend = select_backend(config)
        if backend.name != "remote":
            res = backend.restart()
            restarted = res.ok
            restart_note = res.message

    # Step 5: Download & load via llama-server (unless --no-pull)
    pulled = False
    pull_detail = ""
    elapsed_s = 0.0
    if not no_pull:
        t0 = time.monotonic()
        with console.spinner(
            tr(
                "Descargando y cargando [{a}] en llama-server...",
                "Downloading and loading [{a}] into llama-server...",
                a=preset.name,
            )
        ):
            pulled, pull_detail = load_model_via_api(config, preset.name, timeout=None)
        elapsed_s = round(time.monotonic() - t0, 2)

    if console.json_mode:
        console.emit_json(
            {
                "ok": (pulled or no_pull),
                "fits": fits,
                "alias": preset.name,
                "preset": preset.to_dict(),
                "estimate": est.to_dict(),
                "recommended": rec,
                "restarted": restarted,
                "pulled": pulled,
                "pull_detail": pull_detail,
                "elapsed_s": elapsed_s,
            }
        )
        return 0 if (pulled or no_pull) else 1

    console.ok(
        tr(
            "Preset [{a}] añadido y optimizado en {ini}.",
            "Preset [{a}] added and tuned in {ini}.",
            a=preset.name,
            ini=config.models_ini,
        )
    )
    if restart_note:
        if restarted:
            console.ok(restart_note)
        else:
            console.warn(restart_note)
    if not no_pull:
        if pulled:
            console.ok(f"{pull_detail} ({elapsed_s:.2f}s)")
            console.info(
                tr(
                    "Listo para usar: llmctl chat {a}",
                    "Ready to use: llmctl chat {a}",
                    a=preset.name,
                )
            )
            return 0
        console.error(pull_detail)
        console.hint(
            tr(
                "Preset guardado y optimizado; cárgalo luego con 'llmctl load {a}'.",
                "The preset is saved and tuned; load it later with 'llmctl load {a}'.",
                a=preset.name,
            )
        )
        return 1
    return 0
