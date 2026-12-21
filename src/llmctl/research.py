"""Gemini-style multimodal Deep Research orchestrator with capability gate & rigor filter."""

from __future__ import annotations

import json
import re
import tempfile
import threading
import time
import urllib.parse
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from llmctl.attachments import Attachment, load_attachments
from llmctl.config import AppConfig, parse_rigor_level
from llmctl.exporter import export_report
from llmctl.history import (
    get_research_report,
    list_research_reports,
    record_research_report,
)
from llmctl.http_client import HttpError, request_json, stream_sse_json
from llmctl.i18n import tr
from llmctl.tester import (
    ModelCapabilities,
    _fetch_router_models_map,
    inspect_model_capabilities,
    list_deep_research_models,
)
from llmctl.ui import Console, open_in_editor
from llmctl.web_search import (
    SearchProvider,
    SearchResult,
    canonicalize_url,
    create_search_provider,
    fetch_and_extract_page,
    fetch_pages_parallel,
    format_search_results_json,
    get_rigor_profile,
    rigor_tier_label,
    score_source_rigor,
    search_with_rigor,
)


@dataclass(frozen=True)
class DepthProfile:
    """Iteration and source limits per Deep Research depth preset."""

    name: str
    max_rounds: int
    max_tool_calls: int
    max_sources: int
    note_chars: int


DEPTH_PROFILES: dict[str, DepthProfile] = {
    "quick": DepthProfile("quick", max_rounds=1, max_tool_calls=4, max_sources=6, note_chars=1200),
    "standard": DepthProfile(
        "standard", max_rounds=2, max_tool_calls=8, max_sources=12, note_chars=1500
    ),
    "deep": DepthProfile("deep", max_rounds=3, max_tool_calls=14, max_sources=20, note_chars=1800),
}


def get_depth_profile(name: str) -> DepthProfile:
    return DEPTH_PROFILES.get(name.strip().lower(), DEPTH_PROFILES["standard"])


class ResearchCancelledError(RuntimeError):
    """Raised when an active Deep Research job is cancelled by the user."""


class CapabilityGateError(RuntimeError):
    """Raised when a model lacks required Deep Research capabilities (vision + tools + thinking)."""

    def __init__(
        self,
        capabilities: ModelCapabilities,
        eligible_models: Sequence[str] = (),
    ) -> None:
        self.capabilities = capabilities
        self.eligible_models = list(eligible_models)
        super().__init__(format_capability_gate_message(capabilities, self.eligible_models))


def format_capability_gate_message(
    caps: ModelCapabilities,
    eligible_models: Sequence[str] = (),
) -> str:
    """Build an actionable explanation when a model fails the Deep Research capability gate."""
    cap_labels = {
        "vision": tr("Visión (leer documentos/imágenes)", "Vision (read documents/images)"),
        "tools": tr("Tools (buscar en internet)", "Tools (web search calling)"),
        "thinking": tr("Thinking (razonar y redactar)", "Thinking (reasoning & synthesis)"),
    }
    miss_tag = tr("[FALTA]", "[MISSING]")
    status_lines = [
        (
            f"  {'[OK]' if getattr(caps, key) else miss_tag} {cap_labels[key]}"
            + (f" ({caps.evidence[key]})" if key in caps.evidence else "")
        )
        for key in ("vision", "tools", "thinking")
    ]
    lines = [
        tr(
            "Deep Research requiere un modelo con Visión + Tools + Thinking. "
            "El preset [{alias}] no cumple todos los requisitos:",
            "Deep Research requires a model with Vision + Tools + Thinking. "
            "Preset [{alias}] does not meet all requirements:",
            alias=caps.alias,
        ),
        *status_lines,
    ]
    if caps.notes:
        lines.extend(f"  * {n}" for n in caps.notes)
    if eligible_models:
        lines.append(
            tr(
                "Modelos elegibles en tu models.ini: {models}",
                "Eligible models in your models.ini: {models}",
                models=", ".join(eligible_models),
            )
        )
    else:
        lines.append(
            tr(
                "Ningún preset actual cumple las 3 capacidades. Configura `mmproj` (visión), "
                "`jinja = true` (tools) y un modelo con razonamiento, o declara "
                "`capabilities = vision,tools,thinking` en models.ini para GGUFs locales.",
                "No current preset meets all 3 capabilities. Configure `mmproj` (vision), "
                "`jinja = true` (tools), and a thinking model, or set "
                "`capabilities = vision,tools,thinking` in models.ini for local GGUFs.",
            )
        )
    lines.append(
        tr(
            "Consejo avanzado (solo pruebas CLI): pasa `--ignore-capabilities` para forzar.",
            "Advanced CLI tip (testing only): pass `--ignore-capabilities` to force this model.",
        )
    )
    return "\n".join(lines)


def ensure_deep_research_eligible(
    alias: str,
    config: AppConfig,
    *,
    ignore_capabilities: bool = False,
    check_hf: bool = True,
    check_router: bool = True,
) -> tuple[ModelCapabilities, list[str]]:
    """Validate vision + tools + thinking for *alias*; raise CapabilityGateError otherwise."""
    router_map = _fetch_router_models_map(config) if check_router else {}
    caps = inspect_model_capabilities(
        alias,
        config,
        check_hf=check_hf,
        router_model_info=router_map.get(alias),
    )
    warnings: list[str] = []
    if caps.deep_research_eligible:
        if caps.ctx_size is not None and caps.ctx_size < 8192:
            warnings.append(
                tr(
                    "Aviso: [{alias}] tiene ctx-size={ctx} (< 8192). Compactación estricta.",
                    "Warning: [{alias}] has ctx-size={ctx} (< 8192). Strict compaction enabled.",
                    alias=alias,
                    ctx=caps.ctx_size,
                )
            )
        return caps, warnings

    if ignore_capabilities:
        warnings.append(
            tr(
                "AVISO (--ignore-capabilities): ejecutando [{alias}] sin validar: {missing}.",
                "WARNING (--ignore-capabilities): running [{alias}] missing: {missing}.",
                alias=alias,
                missing=", ".join(caps.missing),
            )
        )
        return caps, warnings

    all_caps = list_deep_research_models(config, check_hf=False)
    eligible = [c.alias for c in all_caps if c.deep_research_eligible]
    raise CapabilityGateError(caps, eligible)


@dataclass
class ResearchPlan:
    """Editable multi-section research plan generated in Stage 1."""

    topic: str
    title: str
    objective: str
    sections: list[str]
    queries: list[str]
    depth: str = "standard"
    rigor_level: int = 3
    local_only: bool = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ResearchPlan:
        return cls(
            topic=str(data.get("topic") or "").strip(),
            title=str(data.get("title") or data.get("topic") or "Deep Research").strip(),
            objective=str(data.get("objective") or "").strip(),
            sections=[str(s).strip() for s in data.get("sections", []) if str(s).strip()],
            queries=[str(q).strip() for q in data.get("queries", []) if str(q).strip()],
            depth=str(data.get("depth") or "standard").strip().lower(),
            rigor_level=parse_rigor_level(data.get("rigor_level"), default=3),
            local_only=bool(data.get("local_only", False)),
        )


@dataclass
class ResearchSource:
    """Single verified source (web, scholarly, local document, or attached image)."""

    cite_id: str  # "1", "2", "D1", "I1"
    origin: str  # "web" | "scholarly" | "document" | "image"
    title: str
    url: str = ""
    snippet: str = ""
    notes: str = ""
    provider: str = ""
    authors: str = ""
    year: str = ""
    venue: str = ""
    doi: str = ""
    rigor_tier: str = "general"
    rigor_score: float = 0.5
    cited_by_count: int = 0
    work_type: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class ResearchEvent:
    """Structured progress event emitted throughout the Deep Research pipeline."""

    stage: str
    message: str
    progress: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class ResearchReport:
    """Completed Deep Research output with verified citations and metadata."""

    topic: str
    alias: str
    plan: ResearchPlan
    sources: list[ResearchSource]
    markdown: str
    elapsed_s: float
    provider: str
    rigor_level: int
    depth: str
    attachments: list[dict[str, object]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    history_id: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "history_id": self.history_id,
            "topic": self.topic,
            "alias": self.alias,
            "depth": self.depth,
            "rigor_level": self.rigor_level,
            "provider": self.provider,
            "elapsed_s": round(self.elapsed_s, 2),
            "plan": self.plan.to_dict(),
            "sources": [s.to_dict() for s in self.sources],
            "attachments": self.attachments,
            "warnings": self.warnings,
            "markdown": self.markdown,
        }


EventCallback = Callable[[ResearchEvent], None]
TokenCallback = Callable[[str], None]

_THINK_BLOCK_RE = re.compile(r"<(?:think|thought)>(.*?)</(?:think|thought)>", re.DOTALL | re.I)
_TRAILING_REF_HEADING_RE = re.compile(
    r"\n#{1,3}\s+(?:referencias(?:\s+y\s+fuentes)?|references(?:\s+(?:&|and)\s+sources)?"
    r"|fuentes(?:\s+consultadas)?|bibliograf[ií]a|sources)\s*(?:\r?\n|$).*",
    re.DOTALL | re.I,
)


def strip_thinking_tags(text: str) -> tuple[str, str]:
    """Separate `<think>...</think>` reasoning trace from visible answer text."""
    thoughts = [m.group(1).strip() for m in _THINK_BLOCK_RE.finditer(text) if m.group(1).strip()]
    cleaned = _THINK_BLOCK_RE.sub("", text).strip()
    return cleaned, "\n\n".join(thoughts)


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    cleaned, _ = strip_thinking_tags(raw)
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned.strip(), flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned.strip())
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    snippet = cleaned[start : end + 1]
    for candidate in (snippet, re.sub(r",\s*([}\]])", r"\1", snippet)):
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


def _safe_parse_tool_args(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if not isinstance(raw_args, str):
        return {}
    parsed = _extract_json_object(raw_args)
    return parsed if parsed is not None else {}


def _compute_synthesis_budget(ctx_size: int | None) -> int:
    effective_ctx = ctx_size if (ctx_size and ctx_size > 0) else 8192
    approx_chars = int(effective_ctx * 3.4 * 0.55)
    return max(8_000, min(approx_chars, 28_000))


def _chat_completion(
    alias: str,
    messages: list[dict[str, Any]],
    config: AppConfig,
    *,
    temperature: float = 0.3,
    max_tokens: int | None = None,
    tools: list[dict[str, Any]] | None = None,
    timeout: float = 300.0,
) -> dict[str, Any]:
    from llmctl.context_budget import (
        fit_messages_to_context,
        parse_ctx_overflow_error,
        record_runtime_ctx_size,
    )

    work_msgs = [dict(m) for m in messages]
    include_tools = bool(tools)
    for ctx_retry in range(3):
        payload: dict[str, Any] = {
            "model": alias,
            "messages": work_msgs,
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if include_tools and tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        try:
            data = request_json(
                config.chat_completions_url,
                method="POST",
                payload=payload,
                token=config.api_key,
                timeout=timeout,
            )
            return data if isinstance(data, dict) else {}
        except HttpError as exc:
            ovf = parse_ctx_overflow_error(str(exc))
            if ovf is not None and ctx_retry < 2:
                _req_t, avail_ctx = ovf
                record_runtime_ctx_size(config.api_root, alias, avail_ctx)
                if ctx_retry >= 1:
                    include_tools = False
                target_ctx = avail_ctx if ctx_retry == 0 else max(1024, int(avail_ctx * 0.75))
                work_msgs, _ = fit_messages_to_context(
                    config,
                    model=alias,
                    messages=work_msgs,
                    tools=tools if include_tools else None,
                    ctx_size=target_ctx,
                    force_compact=True,
                    requester=request_json,
                )
                continue
            raise
    return {}


def _extract_choice_message(data: dict[str, Any]) -> tuple[str, str, list[dict[str, Any]]]:
    choices = data.get("choices")
    msg = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
    raw_content = str(msg.get("content") or "")
    content, inline_think = strip_thinking_tags(raw_content)
    reasoning = str(msg.get("reasoning_content") or "").strip() or inline_think
    raw_calls = msg.get("tool_calls")
    calls = [tc for tc in raw_calls if isinstance(tc, dict)] if isinstance(raw_calls, list) else []
    return content, reasoning, calls


def _summarize_long_document(
    alias: str,
    doc: Attachment,
    topic: str,
    config: AppConfig,
    *,
    chunk_size: int = 5_000,
    max_chunks: int = 6,
) -> str:
    """Map-reduce summarization for long local documents so context windows never overflow."""
    text = doc.text.strip()
    if len(text) <= 6_000:
        return text

    chunks: list[str] = []
    pos = 0
    while pos < len(text) and len(chunks) < max_chunks:
        chunks.append(text[pos : pos + chunk_size])
        pos += chunk_size

    partial_notes: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        prompt = (
            f"Documento: {doc.name} (parte {idx}/{len(chunks)})\n"
            f"Tema de investigación: {topic or 'Análisis general del documento'}\n\n"
            "Extrae en 4-6 viñetas concisas los hechos, cifras, fechas, argumentos, entidades "
            "y afirmaciones verificables de este fragmento. No inventes información.\n\n"
            f"{chunk}"
        )
        try:
            resp = _chat_completion(
                alias,
                [{"role": "user", "content": prompt}],
                config,
                temperature=0.2,
                max_tokens=450,
            )
            summary, _, _ = _extract_choice_message(resp)
            if summary:
                partial_notes.append(summary)
        except HttpError:
            partial_notes.append(chunk[:600])

    combined = "\n".join(partial_notes).strip()
    return combined[:2_400] if len(combined) > 2_400 else combined


def _analyze_image_attachment(
    alias: str,
    img: Attachment,
    topic: str,
    config: AppConfig,
) -> tuple[str, str | None]:
    """Use the model's Vision capability to extract structured technical notes from an image."""
    prompt_text = (
        f"Analiza esta imagen adjunta ({img.name}) en el contexto de la investigación: "
        f"'{topic or 'análisis profundo de los materiales adjuntos'}'. "
        "Describe de forma precisa y estructurada todo el texto legible, datos, cifras, "
        "tablas, diagramas, etiquetas, relaciones visuales y elementos clave relevantes."
    )
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt_text},
                {"type": "image_url", "image_url": {"url": img.data_url}},
            ],
        }
    ]
    try:
        resp = _chat_completion(alias, messages, config, temperature=0.2, max_tokens=700)
        notes, _, _ = _extract_choice_message(resp)
        if notes:
            return notes[:2_000], None
        return f"Imagen adjunta: {img.name} (sin descripción devuelta).", None
    except HttpError as exc:
        warn = tr(
            "No se pudo analizar visualmente '{name}' ({err}). "
            "Verifica que [{alias}] tenga `mmproj`.",
            "Could not visually analyze '{name}' ({err}). "
            "Ensure [{alias}] has `mmproj` configured.",
            name=img.name,
            err=exc,
            alias=alias,
        )
        return f"Imagen adjunta: {img.name} (análisis visual no disponible).", warn


def prepare_attachments_context(
    alias: str,
    topic: str,
    attachments: Sequence[Attachment],
    config: AppConfig,
    *,
    on_event: EventCallback | None = None,
) -> tuple[list[ResearchSource], list[str]]:
    """Stage 0: ingest documents [D#] (with map-reduce) and images [I#] (with Vision)."""
    local_sources: list[ResearchSource] = []
    warnings: list[str] = []
    doc_idx = 0
    img_idx = 0

    for att in attachments:
        warnings.extend(att.warnings)
        if att.kind == "document":
            doc_idx += 1
            cite_id = f"D{doc_idx}"
            if on_event:
                on_event(
                    ResearchEvent(
                        stage="ingesting",
                        message=tr(
                            "Procesando documento [{cid}]: {name} ({words} palabras)",
                            "Processing document [{cid}]: {name} ({words} words)",
                            cid=cite_id,
                            name=att.name,
                            words=att.word_count,
                        ),
                        progress=0.08,
                        data={"cite_id": cite_id, "name": att.name},
                    )
                )
            notes = _summarize_long_document(alias, att, topic, config) if att.text else ""
            local_sources.append(
                ResearchSource(
                    cite_id=cite_id,
                    origin="document",
                    title=att.name,
                    snippet=(att.text[:260] if att.text else ""),
                    notes=notes,
                    provider="local",
                    rigor_tier="institutional",
                    rigor_score=1.0,
                )
            )
        else:
            img_idx += 1
            cite_id = f"I{img_idx}"
            if on_event:
                on_event(
                    ResearchEvent(
                        stage="vision",
                        message=tr(
                            "Analizando imagen con Visión [{cid}]: {name}",
                            "Analyzing image with Vision [{cid}]: {name}",
                            cid=cite_id,
                            name=att.name,
                        ),
                        progress=0.12,
                        data={"cite_id": cite_id, "name": att.name},
                    )
                )
            notes, warn = _analyze_image_attachment(alias, att, topic, config)
            if warn:
                warnings.append(warn)
            local_sources.append(
                ResearchSource(
                    cite_id=cite_id,
                    origin="image",
                    title=att.name,
                    snippet=notes[:260],
                    notes=notes,
                    provider="vision",
                    rigor_tier="institutional",
                    rigor_score=1.0,
                )
            )

    return local_sources, warnings


def _format_local_context_brief(
    local_sources: Sequence[ResearchSource], *, max_chars: int = 7_000
) -> str:
    if not local_sources:
        return ""
    blocks: list[str] = []
    used = 0
    for src in local_sources:
        body = src.notes or src.snippet or "(sin contenido textual)"
        entry = f"[{src.cite_id}] {src.title} ({src.origin}):\n{body}\n"
        if used + len(entry) > max_chars:
            rem = max(300, max_chars - used)
            blocks.append(entry[:rem] + "...")
            break
        blocks.append(entry)
        used += len(entry)
    return "\n".join(blocks).strip()


def generate_research_plan(
    alias: str,
    topic: str,
    config: AppConfig,
    *,
    attachments: Sequence[Attachment] = (),
    local_sources: Sequence[ResearchSource] | None = None,
    depth: str = "standard",
    rigor_level: int = 3,
    local_only: bool = False,
    on_event: EventCallback | None = None,
) -> tuple[ResearchPlan, list[ResearchSource], list[str]]:
    """Stage 0 + Stage 1: prepare attachments and generate an editable JSON research plan."""
    profile = get_depth_profile(depth)
    rigor = get_rigor_profile(rigor_level)
    effective_topic = topic.strip()

    if local_sources is None:
        resolved_local, warnings = prepare_attachments_context(
            alias, effective_topic, attachments, config, on_event=on_event
        )
    else:
        resolved_local, warnings = list(local_sources), []

    if not effective_topic:
        if resolved_local:
            names = ", ".join(s.title for s in resolved_local[:4])
            effective_topic = tr(
                "Análisis e investigación profunda sobre los materiales adjuntos: {names}",
                "Deep analysis and research on attached materials: {names}",
                names=names,
            )
        else:
            raise ValueError(
                tr(
                    "Proporciona un tema de investigación o al menos un documento/imagen adjunto.",
                    "Provide a research topic or at least one attached document/image.",
                )
            )

    if on_event:
        on_event(
            ResearchEvent(
                stage="planning",
                message=tr(
                    "Diseñando plan de investigación (rigor {lvl}/5: {lbl})...",
                    "Designing research plan (rigor {lvl}/5: {lbl})...",
                    lvl=rigor.level,
                    lbl=rigor.label(),
                ),
                progress=0.18,
            )
        )

    local_brief = _format_local_context_brief(resolved_local)
    rigor_hint = (
        "Enfoca las consultas a literatura revisada por pares, papers científicos, "
        "estudios empíricos, estadísticas oficiales e instituciones académicas."
        if rigor.level >= 4
        else "Enfoca las consultas a documentación oficial, datos verificables y fuentes serias."
    )
    query_count = 0 if local_only else min(6, max(3, profile.max_tool_calls // 2 + 1))

    sys_prompt = (
        "Eres un arquitecto de Deep Research. Responde ÚNICAMENTE con un objeto JSON válido "
        'con las claves: {"title": str, "objective": str, "sections": [str], "queries": [str]}. '
        "Responde en el mismo idioma que la petición del usuario."
    )
    user_prompt = (
        f"Tema / petición: {effective_topic}\n"
        f"Profundidad: {profile.name}\n"
        f"Baremo de rigor ({rigor.level}/5 - {rigor.key}): {rigor_hint}\n"
        f"Número objetivo de consultas de búsqueda: {query_count}\n"
    )
    if local_only:
        user_prompt += "Modo solo local: NO generes consultas web (queries = []).\n"
    if local_brief:
        user_prompt += f"\nMateriales adjuntos del usuario:\n{local_brief}\n"

    parsed: dict[str, Any] | None = None
    try:
        resp = _chat_completion(
            alias,
            [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            config,
            temperature=0.25,
            max_tokens=900,
        )
        content, _, _ = _extract_choice_message(resp)
        parsed = _extract_json_object(content)
    except HttpError as exc:
        warnings.append(str(exc))

    if parsed:
        title = str(parsed.get("title") or effective_topic).strip()
        objective = str(parsed.get("objective") or effective_topic).strip()
        sections = [str(s).strip() for s in parsed.get("sections", []) if str(s).strip()][:8]
        queries = (
            []
            if local_only
            else [str(q).strip() for q in parsed.get("queries", []) if str(q).strip()][:8]
        )
    else:
        title = effective_topic[:100]
        objective = effective_topic
        sections = [
            tr("Resumen ejecutivo", "Executive Summary"),
            tr("Contexto y estado actual", "Context & Current Landscape"),
            tr("Análisis comparativo y evidencia", "Comparative Analysis & Evidence"),
            tr("Riesgos, limitaciones y conclusiones", "Risks, Limitations & Conclusions"),
        ]
        queries = [] if local_only else [effective_topic, f"{effective_topic} analysis evidence"]

    if not sections:
        sections = [
            tr("Resumen ejecutivo", "Executive Summary"),
            tr("Hallazgos principales", "Key Findings"),
            tr("Conclusiones", "Conclusions"),
        ]
    if not local_only and not queries:
        queries = [effective_topic]

    plan = ResearchPlan(
        topic=effective_topic,
        title=title,
        objective=objective,
        sections=sections,
        queries=queries,
        depth=profile.name,
        rigor_level=rigor.level,
        local_only=local_only,
    )
    return plan, resolved_local, warnings


_RESEARCH_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Search the internet (and scholarly OpenAlex/arXiv when rigor >= 4) "
                "for verifiable sources on a focused query."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Focused search query"},
                    "max_results": {
                        "type": "integer",
                        "description": "Number of filtered results (1..8)",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_webpage",
            "description": (
                "Fetch and read a specific URL returned by web_search to extract concrete facts, "
                "metrics, dates, and verifiable claims."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Exact http(s) URL to read"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish_research",
            "description": (
                "Signal that sufficient evidence has been gathered across all plan sections."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Brief summary of coverage achieved",
                    }
                },
                "required": ["summary"],
            },
        },
    },
]


def _extract_source_notes(
    alias: str,
    topic: str,
    source: ResearchSource,
    raw_text: str,
    config: AppConfig,
    *,
    max_note_chars: int,
) -> str:
    """Compress fetched page text into dense, verifiable notes linked to [cite_id]."""
    cleaned = raw_text.strip()
    if not cleaned:
        return source.snippet
    if len(cleaned) <= max_note_chars:
        return cleaned
    tier_lbl = rigor_tier_label(source.rigor_tier)
    prompt = (
        f"Tema de investigación: {topic}\n"
        f"Fuente [{source.cite_id}]: {source.title} ({source.url})\n"
        f"Tipo real de fuente: {tier_lbl}"
        + (f" | Citas registradas: {source.cited_by_count}" if source.cited_by_count else "")
        + "\n\n"
        "Genera una ficha estructurada muy breve (máximo 6 viñetas) que indique:\n"
        "- Alcance real: (global, revisión sistemática, informe institucional, "
        "o estudio de caso regional/local).\n"
        "- Hallazgo concreto y cifras/fechas verificables que aporta EXCLUSIVAMENTE esta fuente.\n"
        "- Limitación o matiz metodológico (si es preprint, working paper, libro o caso local).\n"
        "Responde solo con las viñetas.\n\n"
        f"{cleaned[:8_000]}"
    )
    try:
        resp = _chat_completion(
            alias,
            [{"role": "user", "content": prompt}],
            config,
            temperature=0.15,
            max_tokens=420,
        )
        notes, _, _ = _extract_choice_message(resp)
        if notes:
            return notes[:max_note_chars]
    except HttpError:
        pass
    return cleaned[:max_note_chars]


def _execute_web_research(
    alias: str,
    plan: ResearchPlan,
    local_sources: Sequence[ResearchSource],
    config: AppConfig,
    *,
    provider: SearchProvider,
    max_sources_override: int | None = None,
    scholarly_providers: Sequence[SearchProvider] | None = None,
    on_event: EventCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[list[ResearchSource], list[str]]:
    """Stage 2: agentic tool-calling search/browse loop with fallback and strict caps."""
    if plan.local_only:
        return [], []

    profile = get_depth_profile(plan.depth)
    rigor = get_rigor_profile(plan.rigor_level)
    max_sources = max_sources_override or profile.max_sources
    max_tool_calls = profile.max_tool_calls

    warnings: list[str] = []
    discovered_by_canon: dict[str, SearchResult] = {}
    sources: list[ResearchSource] = []
    sources_by_canon: dict[str, ResearchSource] = {}
    seen_calls: set[tuple[str, str]] = set()
    tool_calls_used = 0

    def _register_source(res: SearchResult, raw_text: str = "") -> ResearchSource:
        canon = canonicalize_url(res.url)
        if canon in sources_by_canon:
            existing = sources_by_canon[canon]
            if raw_text and len(raw_text) > len(existing.notes):
                existing.notes = _extract_source_notes(
                    alias,
                    plan.topic,
                    existing,
                    raw_text,
                    config,
                    max_note_chars=profile.note_chars,
                )
            return existing
        cite_num = str(len(sources) + 1)
        origin = "scholarly" if res.provider in {"openalex", "arxiv"} else "web"
        src = ResearchSource(
            cite_id=cite_num,
            origin=origin,
            title=res.title,
            url=res.url,
            snippet=res.snippet,
            notes=res.snippet,
            provider=res.provider,
            authors=res.authors,
            year=res.year,
            venue=res.venue,
            doi=res.doi,
            rigor_tier=res.rigor_tier,
            rigor_score=res.rigor_score,
            cited_by_count=res.cited_by_count,
            work_type=res.work_type,
        )
        if raw_text:
            src.notes = _extract_source_notes(
                alias,
                plan.topic,
                src,
                raw_text,
                config,
                max_note_chars=profile.note_chars,
            )
        sources.append(src)
        sources_by_canon[canon] = src
        return src

    def _run_search(query: str, limit: int = 6) -> list[SearchResult]:
        if on_event:
            on_event(
                ResearchEvent(
                    stage="searching",
                    message=tr(
                        "Buscando ({prov}, rigor {r}/5): {q}",
                        "Searching ({prov}, rigor {r}/5): {q}",
                        prov=provider.name,
                        r=rigor.level,
                        q=query,
                    ),
                    progress=min(0.65, 0.22 + 0.05 * tool_calls_used),
                    data={"query": query, "rigor": rigor.level},
                )
            )
        hits, w = search_with_rigor(
            query,
            provider,
            rigor_level=rigor.level,
            max_results=max(1, min(8, limit)),
            scholarly_providers=scholarly_providers,
        )
        warnings.extend(w)
        for h in hits:
            canon = canonicalize_url(h.url)
            if canon not in discovered_by_canon:
                discovered_by_canon[canon] = h
            if h.full_text and len(sources) < max_sources:
                _register_source(h, raw_text=h.full_text)
        return hits

    def _run_read(url: str) -> str:
        canon = canonicalize_url(url)
        hit = discovered_by_canon.get(canon)
        allowed, score, tier = score_source_rigor(
            url,
            hit.title if hit else "",
            hit.snippet if hit else "",
            rigor_level=rigor.level,
            scholarly_api=bool(hit and hit.provider in {"openalex", "arxiv"}),
            query=plan.topic,
            cited_by_count=hit.cited_by_count if hit else 0,
            work_type=hit.work_type if hit else "",
            venue=hit.venue if hit else "",
            source_type=hit.source_type if hit else "",
            is_retracted=hit.is_retracted if hit else False,
        )
        if not allowed:
            return json.dumps(
                {
                    "error": tr(
                        "URL descartada por el baremo académico ({r}/5): {u}",
                        "URL rejected by academic rigor filter ({r}/5): {u}",
                        r=rigor.level,
                        u=url,
                    )
                },
                ensure_ascii=False,
            )
        if hit and hit.full_text:
            src = _register_source(hit, raw_text=hit.full_text)
            return json.dumps(
                {"cite_id": src.cite_id, "title": src.title, "notes": src.notes},
                ensure_ascii=False,
            )
        if on_event:
            on_event(
                ResearchEvent(
                    stage="reading",
                    message=tr("Leyendo fuente: {u}", "Reading source: {u}", u=url),
                    progress=min(0.70, 0.28 + 0.04 * len(sources)),
                    data={"url": url, "rigor_tier": tier},
                )
            )
        page = fetch_and_extract_page(url)
        if page.error or not page.text:
            return json.dumps({"error": page.error or "Empty page"}, ensure_ascii=False)
        res_obj = hit or SearchResult(
            title=page.title,
            url=page.url,
            snippet=page.text[:300],
            provider=provider.name,
            rigor_tier=tier,
            rigor_score=score,
        )
        src = _register_source(res_obj, raw_text=page.text)
        return json.dumps(
            {
                "cite_id": src.cite_id,
                "title": src.title,
                "url": src.url,
                "rigor_tier": src.rigor_tier,
                "notes": src.notes,
            },
            ensure_ascii=False,
        )

    # Agentic tool-calling conversation
    local_brief = _format_local_context_brief(local_sources, max_chars=2_500)
    system_msg = (
        "Eres un agente de Deep Research. Usa las herramientas `web_search` y `read_webpage` "
        "para recopilar evidencia sólida y verificada que cubra todas las secciones del plan. "
        f"Nivel de rigor exigido: {rigor.level}/5 ({rigor.key}). "
        f"Presupuesto máximo: {max_tool_calls} llamadas a herramientas. "
        "Evita repetir consultas idénticas y llama a `finish_research` cuando baste la evidencia."
    )
    user_msg = (
        f"Plan aprobado:\nTítulo: {plan.title}\nObjetivo: {plan.objective}\n"
        f"Secciones: {', '.join(plan.sections)}\n"
        f"Consultas sugeridas: {json.dumps(plan.queries, ensure_ascii=False)}\n"
    )
    if local_brief:
        user_msg += f"\nAdjuntos locales disponibles:\n{local_brief}\n"

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": user_msg},
    ]

    max_turns = max(2, profile.max_rounds * 3)
    no_progress_turns = 0
    finished = False

    for turn_idx in range(max_turns):
        if cancel_event is not None and cancel_event.is_set():
            raise ResearchCancelledError(
                tr("Investigación cancelada por el usuario.", "Research cancelled by user.")
            )
        if tool_calls_used >= max_tool_calls or len(sources) >= max_sources or finished:
            break
        try:
            resp = _chat_completion(
                alias,
                messages,
                config,
                temperature=0.2,
                max_tokens=700,
                tools=_RESEARCH_TOOLS_SCHEMA,
            )
        except HttpError as exc:
            warnings.append(str(exc))
            break

        content, _, tool_calls = _extract_choice_message(resp)
        if not tool_calls:
            # Deterministic round-1 fallback if local model didn't emit tool_calls
            if turn_idx == 0 and not discovered_by_canon:
                break
            no_progress_turns += 1
            if no_progress_turns >= 2:
                break
            messages.append({"role": "assistant", "content": content})
            messages.append(
                {
                    "role": "user",
                    "content": "Usa `web_search`, `read_webpage` o `finish_research`.",
                }
            )
            continue

        no_progress_turns = 0
        messages.append({"role": "assistant", "content": content, "tool_calls": tool_calls})
        made_progress = False

        for tc in tool_calls:
            if tool_calls_used >= max_tool_calls or len(sources) >= max_sources:
                break
            tc_id = str(tc.get("id") or f"call_{tool_calls_used}")
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name") or "").strip()
            args = _safe_parse_tool_args(fn.get("arguments"))

            if fn_name == "finish_research":
                finished = True
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "name": fn_name,
                        "content": json.dumps({"status": "ok"}),
                    }
                )
                break

            if fn_name == "web_search":
                q = str(args.get("query") or "").strip()
                if not q:
                    obs = json.dumps({"error": "Missing required parameter: query"})
                else:
                    call_sig = ("web_search", q.lower())
                    if call_sig in seen_calls:
                        obs = json.dumps({"error": "Duplicate query already executed."})
                    else:
                        seen_calls.add(call_sig)
                        tool_calls_used += 1
                        made_progress = True
                        limit_raw = args.get("max_results", 6)
                        try:
                            lim = int(limit_raw)
                        except (TypeError, ValueError):
                            lim = 6
                        hits = _run_search(q, limit=lim)
                        obs = format_search_results_json(hits)
                messages.append(
                    {"role": "tool", "tool_call_id": tc_id, "name": fn_name, "content": obs}
                )
            elif fn_name == "read_webpage":
                target_url = str(args.get("url") or "").strip()
                if not target_url.startswith(("http://", "https://")):
                    obs = json.dumps({"error": "Invalid or missing http(s) url."})
                else:
                    call_sig = ("read_webpage", canonicalize_url(target_url))
                    if call_sig in seen_calls:
                        obs = json.dumps({"error": "URL already read."})
                    else:
                        seen_calls.add(call_sig)
                        tool_calls_used += 1
                        made_progress = True
                        obs = _run_read(target_url)
                messages.append(
                    {"role": "tool", "tool_call_id": tc_id, "name": fn_name, "content": obs}
                )
            else:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "name": fn_name or "unknown",
                        "content": json.dumps({"error": f"Unknown tool: {fn_name}"}),
                    }
                )

        if not made_progress and not finished:
            no_progress_turns += 1
            if no_progress_turns >= 2:
                break

    # Deterministic fallback: run planned queries if model did not search at all
    if not discovered_by_canon and plan.queries:
        for q in plan.queries[: max(1, profile.max_tool_calls)]:
            if len(discovered_by_canon) >= max_sources * 2:
                break
            _run_search(q, limit=6)

    # Fetch top unread high-rigor discovered URLs up to max_sources
    unread = [hit for canon, hit in discovered_by_canon.items() if canon not in sources_by_canon]
    unread.sort(key=lambda r: (r.rigor_score, r.cited_by_count, bool(r.doi)), reverse=True)
    slots_left = max(0, max_sources - len(sources))
    if unread and slots_left > 0:
        to_fetch = unread[: min(slots_left, 6)]
        if on_event:
            on_event(
                ResearchEvent(
                    stage="reading",
                    message=tr(
                        "Leyendo y resumiendo {n} fuente(s) prioritarias...",
                        "Reading and summarizing {n} priority source(s)...",
                        n=len(to_fetch),
                    ),
                    progress=0.72,
                    data={"count": len(to_fetch)},
                )
            )
        pages = fetch_pages_parallel([h.url for h in to_fetch], max_workers=4)
        for hit, page in zip(to_fetch, pages, strict=False):
            if len(sources) >= max_sources:
                break
            raw_text = page.text if (page.text and not page.error) else hit.snippet
            _register_source(hit, raw_text=raw_text)

    return sources, warnings


def _format_source_citation_line(src: ResearchSource) -> str:
    tier_lbl = rigor_tier_label(src.rigor_tier)
    meta_parts: list[str] = []
    if src.authors:
        meta_parts.append(src.authors)
    if src.year:
        meta_parts.append(f"({src.year})")
    if src.venue:
        meta_parts.append(src.venue)
    meta_str = " ".join(meta_parts).strip()

    if src.url:
        host = urllib.parse.urlparse(src.url).netloc or src.url
        title_link = f"[{src.title}]({src.url})"
        extra = f" — {meta_str}" if meta_str else f" — {host}"
        cites_str = (
            f" · {src.cited_by_count} {tr('citas', 'citations')}" if src.cited_by_count > 0 else ""
        )
        doi_str = f" | DOI: `{src.doi}`" if src.doi and src.doi != src.url else ""
        return f"- **[{src.cite_id}]** {title_link}{extra} *[{tier_lbl}{cites_str}]*{doi_str}"
    return f"- **[{src.cite_id}]** {src.title} *({src.origin})*"


_GROUPED_CITE_RE = re.compile(
    r"(?<!\[)\[((?:\d+|D\d+|I\d+)(?:\s*[,;]\s*(?:\d+|D\d+|I\d+))+)\](?!\]|\s*[\(:])"
)
_CITE_CLUSTER_RE = re.compile(
    r"(?:(?<!\[)\[(?:\d+|D\d+|I\d+)\](?!\]|\s*[\(:])"
    r"(?:[ \t,;]*"
    r"(?<!\[)\[(?:\d+|D\d+|I\d+)\](?!\]|\s*[\(:])){1,})"
)
_SINGLE_CITE_RE = re.compile(r"(?<!\[)\[(\d+|D\d+|I\d+)\](?!\]|\s*[\(:])")


def _normalize_and_cap_citation_clusters(
    text: str,
    sources_by_id: dict[str, ResearchSource],
    *,
    max_per_cluster: int = 3,
) -> str:
    """Expand `[1, 2]` groups, drop unknown IDs, and cap clusters to at most 3 citations."""

    def _expand_group(m: re.Match[str]) -> str:
        ids = [tok.strip() for tok in re.split(r"[,;]+", m.group(1)) if tok.strip()]
        return " ".join(f"[{cid}]" for cid in ids)

    expanded = _GROUPED_CITE_RE.sub(_expand_group, text)

    def _cap_cluster(m: re.Match[str]) -> str:
        raw_ids = re.findall(r"\[(\d+|D\d+|I\d+)\]", m.group(0))
        unique_valid: list[str] = []
        seen: set[str] = set()
        for cid in raw_ids:
            if cid in sources_by_id and cid not in seen:
                seen.add(cid)
                unique_valid.append(cid)
        if not unique_valid:
            return ""
        if len(unique_valid) > max_per_cluster:
            # Keep top-rigor / highest-citation distinct sources while preserving order
            ranked = sorted(
                unique_valid,
                key=lambda cid: (
                    sources_by_id[cid].origin in {"document", "image"},
                    sources_by_id[cid].rigor_score,
                    sources_by_id[cid].cited_by_count,
                ),
                reverse=True,
            )[:max_per_cluster]
            keep_set = set(ranked)
            unique_valid = [cid for cid in unique_valid if cid in keep_set]
        return " ".join(f"[{cid}]" for cid in unique_valid)

    capped = _CITE_CLUSTER_RE.sub(_cap_cluster, expanded)
    # Clean stray double-brackets like [[[1]]](url) -> [[1]](url)
    capped = re.sub(r"\[\[\[(\d+|D\d+|I\d+)\]\]\]\((https?://[^\s)]+)\)", r"[[\1]](\2)", capped)
    return capped


def verify_and_link_citations(
    report_md: str,
    sources: Sequence[ResearchSource],
    *,
    max_per_cluster: int = 3,
) -> str:
    """Deterministically link `[n]` citations to verified URLs, cap clusters, and append Refs."""
    cleaned, _ = strip_thinking_tags(report_md)
    # Remove any LLM-authored trailing references block to prevent hallucinated URLs
    body = _TRAILING_REF_HEADING_RE.sub("", cleaned).rstrip()

    sources_by_id: dict[str, ResearchSource] = {s.cite_id: s for s in sources}
    web_map: dict[str, ResearchSource] = {
        s.cite_id: s for s in sources if s.url and s.cite_id.isdigit()
    }
    valid_ids = set(sources_by_id.keys())

    # Split by fenced code blocks so we never rewrite brackets inside code
    segments = re.split(r"(```[\s\S]*?```)", body)

    def _replace_cite(match: re.Match[str]) -> str:
        cid = match.group(1)
        if cid in web_map:
            return f"[[{cid}]]({web_map[cid].url})"
        if cid in valid_ids:
            return f"[{cid}]"
        return ""

    rebuilt_segments: list[str] = []
    for idx, seg in enumerate(segments):
        if idx % 2 == 1:  # code block
            rebuilt_segments.append(seg)
        else:
            norm = _normalize_and_cap_citation_clusters(
                seg, sources_by_id, max_per_cluster=max_per_cluster
            )
            linked = _SINGLE_CITE_RE.sub(_replace_cite, norm)
            # Ensure adjacent linked citations have clean spacing & tidy removed-citation gaps
            linked = re.sub(r"(\]\(https?://[^\s)]+\))(\[\[)", r"\1 \2", linked)
            linked = re.sub(r"[ \t]{2,}([.,;:])", r"\1", linked)
            linked = re.sub(r" ([.,;:])", r"\1", linked)
            rebuilt_segments.append(linked)

    linked_body = "".join(rebuilt_segments).rstrip()
    if not sources:
        return linked_body

    web_sources = [s for s in sources if s.origin in {"web", "scholarly"}]
    local_sources = [s for s in sources if s.origin in {"document", "image"}]

    ref_lines = ["", "", f"## {tr('Referencias y Fuentes', 'References & Sources')}", ""]
    if web_sources:
        ref_lines.append(f"### {tr('Fuentes de Internet', 'Web & Scholarly Sources')}")
        ref_lines.extend(_format_source_citation_line(s) for s in web_sources)
        ref_lines.append("")
    if local_sources:
        ref_lines.append(
            f"### {tr('Documentos e Imágenes Adjuntos', 'Attached Documents & Images')}"
        )
        ref_lines.extend(_format_source_citation_line(s) for s in local_sources)
        ref_lines.append("")

    return linked_body + "\n" + "\n".join(ref_lines).rstrip() + "\n"


def _summarize_corpus_composition(web_sources: Sequence[ResearchSource]) -> str:
    """Return an honest human-readable breakdown of retrieved source types."""
    if not web_sources:
        return tr("Sin fuentes web externas (solo adjuntos locales).", "No external web sources.")
    counts: dict[str, int] = {}
    for s in web_sources:
        lbl = rigor_tier_label(s.rigor_tier)
        counts[lbl] = counts.get(lbl, 0) + 1
    return ", ".join(f"{n} {lbl}" for lbl, n in counts.items())


def polish_report_markdown(
    alias: str,
    draft_md: str,
    sources: Sequence[ResearchSource],
    config: AppConfig,
    *,
    topic: str = "",
    on_event: EventCallback | None = None,
) -> str:
    """Stage 4: short style, typo, and agreement polish pass with strict preservation guards."""
    cleaned_draft, _ = strip_thinking_tags(draft_md)
    cleaned_draft = cleaned_draft.strip()
    if len(cleaned_draft) < 250:
        return cleaned_draft

    if on_event:
        on_event(
            ResearchEvent(
                stage="polishing",
                message=tr(
                    "Puliendo redacción, estilo y concordancia del informe...",
                    "Polishing report style, grammar, and agreement...",
                ),
                progress=0.93,
            )
        )

    valid_ids = {s.cite_id for s in sources}
    orig_cites = {c for c in _SINGLE_CITE_RE.findall(cleaned_draft) if c in valid_ids}

    sys_prompt = (
        "Eres un corrector editorial experto. Realiza una revisión breve de estilo, ortografía "
        "y concordancia gramatical sobre el informe Markdown en su mismo idioma.\n"
        "Reglas estrictas:\n"
        "1. Corrige erratas, palabras fusionadas (p. ej. 'forclimáticos') y fallos de "
        "concordancia de género o número (p. ej. 'la próxima ciclo' -> 'el próximo ciclo').\n"
        "2. NO alteres datos numéricos, nombres propios, encabezados, tablas ni los marcadores "
        "de cita entre corchetes como [1], [2], [D1], [I1].\n"
        "3. Si ves bloques de 4 o más citas apiladas al final de una frase genérica, deja solo "
        "las 1-3 citas más pertinentes a esa afirmación.\n"
        "4. NO añadas secciones de Referencias ni comentarios meta; devuelve únicamente el "
        "informe Markdown corregido."
    )
    user_prompt = (f"Tema: {topic}\n\n" if topic else "") + "Informe a pulir:\n\n" + cleaned_draft
    try:
        resp = _chat_completion(
            alias,
            [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            config,
            temperature=0.15,
            timeout=180.0,
        )
        polished, _, _ = _extract_choice_message(resp)
        polished = polished.strip()
    except HttpError:
        return cleaned_draft

    # Safety guards: reject truncated outputs or outputs that stripped citations
    if not polished or len(polished) < int(len(cleaned_draft) * 0.72):
        return cleaned_draft
    if orig_cites:
        new_cites = {c for c in _SINGLE_CITE_RE.findall(polished) if c in valid_ids}
        if len(new_cites) < max(1, int(len(orig_cites) * 0.7)):
            return cleaned_draft
    return polished


def _pack_notes_within_budget(
    local_sources: Sequence[ResearchSource],
    web_sources: Sequence[ResearchSource],
    *,
    budget_chars: int,
) -> str:
    """Pack structured per-source evidence cards under a strict context budget."""
    ordered = [
        *local_sources,
        *sorted(
            web_sources,
            key=lambda s: (s.rigor_score, s.cited_by_count, bool(s.doi)),
            reverse=True,
        ),
    ]
    blocks: list[str] = []
    used = 0
    for src in ordered:
        tier_lbl = rigor_tier_label(src.rigor_tier)
        header = f"[{src.cite_id}] {src.title}"
        if src.authors or src.year or src.venue:
            header += f" ({', '.join(p for p in (src.authors, src.year, src.venue) if p)})"
        if src.url:
            header += f" | URL: {src.url}"
        cites_meta = f" | Citas: {src.cited_by_count}" if src.cited_by_count > 0 else ""
        header += f" | Tipo real: {tier_lbl}{cites_meta}"
        body_notes = (src.notes or src.snippet or "").strip()
        entry = f"{header}\nHallazgos concretos:\n{body_notes}\n"
        if used + len(entry) > budget_chars:
            remaining = budget_chars - used
            if remaining < 220:
                break
            blocks.append(entry[:remaining].rsplit(" ", 1)[0] + "...")
            break
        blocks.append(entry)
        used += len(entry)
    return "\n".join(blocks).strip()


def synthesize_report(
    alias: str,
    plan: ResearchPlan,
    all_sources: Sequence[ResearchSource],
    config: AppConfig,
    *,
    ctx_size: int | None = None,
    stream: bool = True,
    polish: bool = True,
    on_token: TokenCallback | None = None,
    on_thinking: TokenCallback | None = None,
    on_event: EventCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> str:
    """Stage 3 & 4: synthesize cited report, polish style/agreement, and verify citations."""
    if cancel_event is not None and cancel_event.is_set():
        raise ResearchCancelledError("Investigación cancelada por el usuario.")
    rigor = get_rigor_profile(plan.rigor_level)
    local_sources = [s for s in all_sources if s.origin in {"document", "image"}]
    web_sources = [s for s in all_sources if s.origin in {"web", "scholarly"}]

    budget = _compute_synthesis_budget(ctx_size)
    evidence_block = _pack_notes_within_budget(local_sources, web_sources, budget_chars=budget)
    corpus_summary = _summarize_corpus_composition(web_sources)

    if on_event:
        on_event(
            ResearchEvent(
                stage="writing",
                message=tr(
                    "Redactando informe final con {n} fuentes verificadas...",
                    "Writing final report with {n} verified sources...",
                    n=len(all_sources),
                ),
                progress=0.80,
                data={"sources_count": len(all_sources), "budget_chars": budget},
            )
        )

    academic_style = (
        "Redacta con rigor académico honesto y sobrio: distingue explícitamente entre artículos "
        "Peer-reviewed, informes institucionales, working papers/preprints y repositorios/libros "
        "según su 'Tipo real' en la evidencia. NO afirmes por decreto que toda la evidencia es de "
        "máximo rigor revisado por pares si el corpus contiene preprints, working papers, "
        "repositorios o estudios locales; refleja las limitaciones reales con transparencia."
        if rigor.level >= 4
        else "Redacta con claridad profesional, estructura ejecutiva y tablas comparativas."
    )

    sys_prompt = (
        "Eres un investigador experto redactando un informe final de Deep Research en Markdown. "
        f"{academic_style}\n"
        "Reglas estrictas de citación, alcance y estilo:\n"
        "1. Inserta citas en línea usando el identificador exacto entre corchetes tras el dato "
        "concreto que sustenta esa fuente, por ejemplo [1], [2], [D1], [I1].\n"
        "2. PROHIBIDO apilar citas en bloque ('ametralladoras de citas'): coloca como MÁXIMO "
        "1 a 3 citas por afirmación o dato específico; NUNCA pegues 4 o más citas juntas al final "
        "de una frase genérica.\n"
        "3. Usa cada [n] únicamente para el hallazgo concreto que figura en su ficha de "
        "evidencia; no cites una fuente solo porque apareció en la búsqueda.\n"
        "4. Coherencia de escala: si el tema es amplio o global, centra el hilo argumental en "
        "revisiones sistemáticas, informes de síntesis y tendencias globales, señalando "
        "explícitamente el alcance local si mencionas un estudio de caso.\n"
        "5. Usa ÚNICAMENTE los identificadores presentes en la evidencia proporcionada y NO "
        "inventes URLs ni sección final de Referencias (el cliente la generará automáticamente).\n"
        "6. Responde con ortografía, concordancia y redacción impecables en el mismo idioma que "
        "el tema del usuario."
    )
    user_prompt = (
        f"# Título sugerido: {plan.title}\n"
        f"Tema original: {plan.topic}\n"
        f"Objetivo: {plan.objective}\n"
        f"Baremo de rigor solicitado: {rigor.level}/5 ({rigor.label()})\n"
        f"Composición real del corpus recuperado: {corpus_summary}\n"
        f"Secciones requeridas:\n"
        + "\n".join(f"- {s}" for s in plan.sections)
        + f"\n\nEvidencia recopilada por fuente:\n{evidence_block or '(sin evidencia externa)'}\n\n"
        "Redacta ahora el informe completo en Markdown (empezando por `# Título`)."
    )

    messages = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": user_prompt},
    ]

    if not stream:
        resp = _chat_completion(alias, messages, config, temperature=0.35)
        content, reasoning, _ = _extract_choice_message(resp)
        if reasoning and on_thinking:
            on_thinking(reasoning)
        if content and on_token:
            on_token(content)
        draft = content
    else:
        from llmctl.context_budget import (
            fit_messages_to_context,
            parse_ctx_overflow_error,
            record_runtime_ctx_size,
        )

        content_parts: list[str] = []
        synth_msgs = [dict(m) for m in messages]
        for ctx_retry in range(3):
            if cancel_event is not None and cancel_event.is_set():
                raise ResearchCancelledError("Investigación cancelada por el usuario.")
            content_parts = []
            payload = {
                "model": alias,
                "messages": synth_msgs,
                "temperature": 0.35,
                "stream": True,
            }
            try:
                for chunk in stream_sse_json(
                    config.chat_completions_url,
                    payload=payload,
                    token=config.api_key,
                    timeout=300.0,
                ):
                    if cancel_event is not None and cancel_event.is_set():
                        raise ResearchCancelledError("Investigación cancelada por el usuario.")
                    choices = chunk.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    delta = choices[0].get("delta")
                    if not isinstance(delta, dict):
                        continue
                    r_tok = delta.get("reasoning_content")
                    if isinstance(r_tok, str) and r_tok and on_thinking:
                        on_thinking(r_tok)
                    c_tok = delta.get("content")
                    if isinstance(c_tok, str) and c_tok:
                        content_parts.append(c_tok)
                        if on_token:
                            on_token(c_tok)
                break
            except HttpError as exc:
                if cancel_event is not None and cancel_event.is_set():
                    raise ResearchCancelledError("Investigación cancelada por el usuario.") from exc
                ovf = parse_ctx_overflow_error(str(exc))
                if ovf is not None and ctx_retry < 2 and not content_parts:
                    _req_t, avail_ctx = ovf
                    record_runtime_ctx_size(config.api_root, alias, avail_ctx)
                    target_ctx = avail_ctx if ctx_retry == 0 else max(1024, int(avail_ctx * 0.75))
                    synth_msgs, _ = fit_messages_to_context(
                        config,
                        model=alias,
                        messages=synth_msgs,
                        ctx_size=target_ctx,
                        force_compact=True,
                        requester=request_json,
                    )
                    continue
                raise
        draft = "".join(content_parts)

    if cancel_event is not None and cancel_event.is_set():
        raise ResearchCancelledError("Investigación cancelada por el usuario.")
    if polish:
        draft = polish_report_markdown(
            alias,
            draft,
            all_sources,
            config,
            topic=plan.topic,
            on_event=on_event,
        )
    return verify_and_link_citations(draft, all_sources)


def run_deep_research(
    alias: str,
    topic: str,
    config: AppConfig,
    *,
    attachments: Sequence[Attachment] = (),
    approved_plan: ResearchPlan | None = None,
    prepared_local_sources: Sequence[ResearchSource] | None = None,
    depth: str | None = None,
    rigor_level: int | None = None,
    provider_name: str | None = None,
    local_only: bool = False,
    max_sources: int | None = None,
    ignore_capabilities: bool = False,
    check_hf: bool = True,
    stream: bool = True,
    provider_override: SearchProvider | None = None,
    scholarly_providers: Sequence[SearchProvider] | None = None,
    on_event: EventCallback | None = None,
    on_token: TokenCallback | None = None,
    on_thinking: TokenCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> ResearchReport:
    """Execute the full end-to-end Deep Research pipeline and persist the resulting report."""

    def _check_cancelled() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise ResearchCancelledError(
                tr("Investigación cancelada por el usuario.", "Research cancelled by user.")
            )

    _check_cancelled()
    t0 = time.monotonic()
    caps, gate_warnings = ensure_deep_research_eligible(
        alias,
        config,
        ignore_capabilities=ignore_capabilities,
        check_hf=check_hf,
    )
    all_warnings = list(gate_warnings)
    for w in gate_warnings:
        if on_event:
            on_event(ResearchEvent(stage="warning", message=w, progress=0.02))

    chosen_depth = (depth or config.research_depth or "standard").strip().lower()
    chosen_rigor = parse_rigor_level(
        rigor_level if rigor_level is not None else config.research_rigor,
        default=3,
    )
    chosen_provider_name = (provider_name or config.search_provider or "duckduckgo").strip().lower()

    if approved_plan is not None:
        plan = approved_plan
        plan.depth = chosen_depth
        plan.rigor_level = chosen_rigor
        plan.local_only = local_only or plan.local_only
        if prepared_local_sources is not None:
            local_sources = list(prepared_local_sources)
        else:
            local_sources, att_w = prepare_attachments_context(
                alias, plan.topic, attachments, config, on_event=on_event
            )
            all_warnings.extend(att_w)
    else:
        plan, local_sources, plan_w = generate_research_plan(
            alias,
            topic,
            config,
            attachments=attachments,
            local_sources=prepared_local_sources,
            depth=chosen_depth,
            rigor_level=chosen_rigor,
            local_only=local_only,
            on_event=on_event,
        )
        all_warnings.extend(plan_w)

    _check_cancelled()
    if plan.local_only:
        web_sources: list[ResearchSource] = []
        active_provider_name = "local-only"
    else:
        provider = provider_override or create_search_provider(
            chosen_provider_name,
            api_key=config.search_api_key,
            searxng_url=config.searxng_url,
        )
        active_provider_name = provider.name
        web_sources, search_w = _execute_web_research(
            alias,
            plan,
            local_sources,
            config,
            provider=provider,
            max_sources_override=max_sources,
            scholarly_providers=scholarly_providers,
            on_event=on_event,
            cancel_event=cancel_event,
        )
        all_warnings.extend(search_w)

    _check_cancelled()
    all_sources = [*web_sources, *local_sources]
    report_md = synthesize_report(
        alias,
        plan,
        all_sources,
        config,
        ctx_size=caps.ctx_size,
        stream=stream,
        on_token=on_token,
        on_thinking=on_thinking,
        on_event=on_event,
        cancel_event=cancel_event,
    )
    _check_cancelled()
    elapsed_s = max(0.01, time.monotonic() - t0)
    att_summaries = [a.to_summary_dict() for a in attachments]

    history_id = record_research_report(
        config,
        alias=alias,
        topic=plan.topic,
        depth=plan.depth,
        rigor_level=plan.rigor_level,
        provider=active_provider_name,
        attachments_json=json.dumps(att_summaries, ensure_ascii=False),
        plan_json=json.dumps(plan.to_dict(), ensure_ascii=False),
        sources_json=json.dumps([s.to_dict() for s in all_sources], ensure_ascii=False),
        report_md=report_md,
        elapsed_s=elapsed_s,
    )

    report = ResearchReport(
        topic=plan.topic,
        alias=alias,
        plan=plan,
        sources=all_sources,
        markdown=report_md,
        elapsed_s=elapsed_s,
        provider=active_provider_name,
        rigor_level=plan.rigor_level,
        depth=plan.depth,
        attachments=att_summaries,
        warnings=all_warnings,
        history_id=history_id,
    )
    if on_event:
        on_event(
            ResearchEvent(
                stage="done",
                message=tr(
                    "Investigación completada ({s} fuentes, {t:.1f}s).",
                    "Research completed ({s} sources, {t:.1f}s).",
                    s=len(all_sources),
                    t=elapsed_s,
                ),
                progress=1.0,
                data={"history_id": history_id, "sources_count": len(all_sources)},
            )
        )
    return report


def _edit_plan_in_editor(plan: ResearchPlan, editor: str) -> ResearchPlan:
    with tempfile.NamedTemporaryFile(
        mode="w+", suffix=".json", prefix="llmctl-plan-", encoding="utf-8", delete=False
    ) as tf:
        json.dump(plan.to_dict(), tf, indent=2, ensure_ascii=False)
        tf.write("\n")
        tmp_path = Path(tf.name)
    try:
        open_in_editor(tmp_path, configured_editor=editor)
        raw = tmp_path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if isinstance(data, dict):
            return ResearchPlan.from_dict(data)
    except (OSError, json.JSONDecodeError):
        pass
    finally:
        tmp_path.unlink(missing_ok=True)
    return plan


def run_research_cli(
    alias: str,
    topic: str,
    config: AppConfig,
    console: Console,
    *,
    files: Sequence[Path] = (),
    images: Sequence[Path] = (),
    stdin_text: str = "",
    depth: str | None = None,
    rigor_level: int | None = None,
    provider_name: str | None = None,
    local_only: bool = False,
    max_sources: int | None = None,
    out_md: Path | None = None,
    out_docx: Path | None = None,
    ignore_capabilities: bool = False,
    check_hf: bool = True,
) -> ResearchReport | None:
    """Interactive/non-interactive CLI runner for `llmctl research` and `chat /research`."""
    try:
        attachments = load_attachments(files, images)
    except (FileNotFoundError, ValueError, OSError) as exc:
        console.error(str(exc))
        return None

    combined_topic = topic.strip()
    if stdin_text.strip():
        combined_topic = f"{combined_topic}\n\n{stdin_text.strip()}".strip()

    from llmctl.nodes import resolve_inference_target

    infer_cfg, infer_model, infer_node = resolve_inference_target(config, alias)
    eff_ignore_caps = ignore_capabilities or (infer_node is not None)

    try:
        _, gate_warnings = ensure_deep_research_eligible(
            infer_model,
            infer_cfg,
            ignore_capabilities=eff_ignore_caps,
            check_hf=check_hf,
        )
    except CapabilityGateError as exc:
        if console.json_mode:
            console.emit_json(
                {
                    "ok": False,
                    "error": "capability_gate",
                    "capabilities": exc.capabilities.to_dict(),
                    "eligible_models": exc.eligible_models,
                    "message": str(exc),
                }
            )
        else:
            console.error(str(exc))
        return None

    for w in gate_warnings:
        console.warn(w)

    chosen_depth = (depth or config.research_depth or "standard").strip().lower()
    chosen_rigor = parse_rigor_level(
        rigor_level if rigor_level is not None else config.research_rigor,
        default=3,
    )
    rigor_prof = get_rigor_profile(chosen_rigor)

    def _on_event(ev: ResearchEvent) -> None:
        if console.json_mode:
            return
        if ev.stage == "warning":
            console.warn(ev.message)
        elif ev.stage != "done":
            pct = int(ev.progress * 100)
            console.info(f"[{pct:3d}%] {ev.message}")

    try:
        plan, local_sources, plan_w = generate_research_plan(
            infer_model,
            combined_topic,
            infer_cfg,
            attachments=attachments,
            depth=chosen_depth,
            rigor_level=chosen_rigor,
            local_only=local_only,
            on_event=_on_event,
        )
    except (ValueError, HttpError) as exc:
        from llmctl.troubleshoot import simplify_error_message

        console.error(simplify_error_message(str(exc)))
        return None

    for w in plan_w:
        console.warn(w)

    # Interactive plan approval/editing (just like Gemini)
    if not console.json_mode and console.is_interactive() and not console.assume_yes:
        while True:
            console.header(
                tr(
                    "Plan de Deep Research [{alias}] · Rigor {r}/5 ({rlbl})",
                    "Deep Research Plan [{alias}] · Rigor {r}/5 ({rlbl})",
                    alias=alias,
                    r=rigor_prof.level,
                    rlbl=rigor_prof.label(),
                )
            )
            console.line(f"{tr('Título', 'Title')}: {plan.title}")
            console.line(f"{tr('Objetivo', 'Objective')}: {plan.objective}")
            console.line(tr("Secciones:", "Sections:"))
            for idx, sec in enumerate(plan.sections, start=1):
                console.line(f"  {idx}. {sec}")
            if plan.queries:
                console.line(tr("Consultas iniciales:", "Initial queries:"))
                for q in plan.queries:
                    console.line(f"  - {q}")
            if local_sources:
                console.line(
                    tr(
                        "Adjuntos cargados: {items}",
                        "Loaded attachments: {items}",
                        items=", ".join(f"[{s.cite_id}] {s.title}" for s in local_sources),
                    )
                )
            try:
                choice = (
                    input(
                        tr(
                            "\n[Enter] Iniciar investigación | [e] Editar plan | [c] Cancelar: ",
                            "\n[Enter] Start research | [e] Edit plan | [c] Cancel: ",
                        )
                    )
                    .strip()
                    .lower()
                )
            except (EOFError, KeyboardInterrupt):
                console.info(tr("Investigación cancelada.", "Research cancelled."))
                return None
            if choice in {"c", "cancel", "q"}:
                console.info(tr("Investigación cancelada.", "Research cancelled."))
                return None
            if choice in {"e", "edit"}:
                plan = _edit_plan_in_editor(plan, config.editor)
                continue
            break

    in_think = False
    think_buf = ""

    def _emit_filtered_tokens(tok: str, *, flush_all: bool = False) -> None:
        nonlocal in_think, think_buf
        if console.json_mode:
            return
        buf = think_buf + tok
        think_buf = ""
        out_parts: list[str] = []
        while buf:
            if in_think:
                end_idx = buf.lower().find("</think>")
                if end_idx != -1:
                    buf = buf[end_idx + len("</think>") :]
                    in_think = False
                    continue
                if not flush_all and len(buf) > 8:
                    think_buf = buf[-8:]
                elif not flush_all:
                    think_buf = buf
                break
            start_idx = buf.lower().find("<think>")
            if start_idx != -1:
                if start_idx > 0:
                    out_parts.append(buf[:start_idx])
                buf = buf[start_idx + len("<think>") :]
                in_think = True
                continue
            if not flush_all:
                lt = buf.rfind("<")
                if lt != -1 and len(buf) - lt < len("<think>"):
                    out_parts.append(buf[:lt])
                    think_buf = buf[lt:]
                    break
            out_parts.append(buf)
            break
        if out_parts:
            console.stdout.write("".join(out_parts))
            console.stdout.flush()

    def _on_token(tok: str) -> None:
        _emit_filtered_tokens(tok)

    try:
        report = run_deep_research(
            infer_model,
            plan.topic,
            infer_cfg,
            attachments=attachments,
            approved_plan=plan,
            prepared_local_sources=local_sources,
            depth=chosen_depth,
            rigor_level=chosen_rigor,
            provider_name=provider_name,
            local_only=local_only,
            max_sources=max_sources,
            ignore_capabilities=eff_ignore_caps,
            check_hf=False,
            stream=not console.json_mode,
            on_event=_on_event,
            on_token=_on_token,
        )
    except (ValueError, HttpError, CapabilityGateError) as exc:
        from llmctl.troubleshoot import simplify_error_message

        console.error(simplify_error_message(str(exc)))
        return None

    if not console.json_mode:
        _emit_filtered_tokens("", flush_all=True)
        ref_heading = f"## {tr('Referencias y Fuentes', 'References & Sources')}"
        ref_pos = report.markdown.find(ref_heading)
        if ref_pos != -1:
            console.stdout.write("\n\n" + report.markdown[ref_pos:].rstrip() + "\n")
        else:
            console.stdout.write("\n")
        console.stdout.flush()
        console.ok(
            tr(
                "Informe #{rid} completado ({n} fuentes en {t:.1f}s).",
                "Report #{rid} completed ({n} sources in {t:.1f}s).",
                rid=report.history_id or "-",
                n=len(report.sources),
                t=report.elapsed_s,
            )
        )

    exported_paths: dict[str, str] = {}
    subtitle = (
        f"Model: {alias} | Rigor: {rigor_prof.level}/5 ({rigor_prof.label()}) | "
        f"Sources: {len(report.sources)}"
    )
    if out_md is not None:
        dest_md = export_report(report.markdown, out_md, fmt="md", title=plan.title)
        exported_paths["md"] = str(dest_md)
        if not console.json_mode:
            console.ok(tr("Exportado Markdown: {p}", "Exported Markdown: {p}", p=dest_md))
    if out_docx is not None:
        dest_docx = export_report(
            report.markdown, out_docx, fmt="docx", title=plan.title, subtitle=subtitle
        )
        exported_paths["docx"] = str(dest_docx)
        if not console.json_mode:
            console.ok(tr("Exportado Word (.docx): {p}", "Exported Word (.docx): {p}", p=dest_docx))

    if console.json_mode:
        payload = report.to_dict()
        payload["exported"] = exported_paths
        console.emit_json(payload)

    return report


def run_research_history_cli(
    config: AppConfig,
    console: Console,
    *,
    show_id: int | None = None,
    export_spec: tuple[int, Path] | None = None,
    limit: int = 25,
) -> int:
    """Handle `llmctl research --list | --show <id> | --export <id> <path>`."""
    if export_spec is not None:
        rid, dest = export_spec
        entry = get_research_report(config, rid)
        if entry is None:
            console.error(tr("Informe #{rid} no encontrado.", "Report #{rid} not found.", rid=rid))
            return 1
        written = export_report(
            entry.report_md,
            dest,
            title=entry.topic,
            subtitle=f"Model: {entry.alias} | Rigor: {entry.rigor_level}/5",
        )
        if console.json_mode:
            console.emit_json({"id": entry.id, "exported": str(written)})
        else:
            console.ok(
                tr(
                    "Informe #{rid} exportado a {p}",
                    "Report #{rid} exported to {p}",
                    rid=rid,
                    p=written,
                )
            )
        return 0

    if show_id is not None:
        entry = get_research_report(config, show_id)
        if entry is None:
            console.error(
                tr("Informe #{rid} no encontrado.", "Report #{rid} not found.", rid=show_id)
            )
            return 1
        if console.json_mode:
            console.emit_json(entry.to_dict(include_report=True))
        else:
            console.raw_line(entry.report_md)
        return 0

    entries = list_research_reports(config, limit=limit)
    if console.json_mode:
        console.emit_json({"reports": [e.to_dict(include_report=False) for e in entries]})
        return 0
    if not entries:
        console.info(
            tr(
                "No hay informes de Deep Research guardados aún.",
                "No saved Deep Research reports yet.",
            )
        )
        return 0

    console.header(tr("Informes de Deep Research guardados", "Saved Deep Research reports"))
    rows = [
        [
            str(e.id),
            e.created_at[:16].replace("T", " "),
            e.alias,
            f"{e.rigor_level}/5",
            e.depth,
            e.topic.replace("\n", " ")[:48],
        ]
        for e in entries
    ]
    console.print_table(["ID", "DATE (UTC)", "MODEL", "RIGOR", "DEPTH", "TOPIC"], rows)
    return 0
