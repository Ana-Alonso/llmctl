"""Hugging Face live search, capability profiling, and model addition."""

from __future__ import annotations

import concurrent.futures
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.hardware import (
    HardwareInfo,
    detect_hardware,
    recommended_cpu_ctx_size,
    recommended_cpu_threads,
)
from llmctl.http_client import HttpError, request_json
from llmctl.presets import add_preset
from llmctl.service import select_backend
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
            f"https://huggingface.co/api/models/{repo_id}/tree/main",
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
