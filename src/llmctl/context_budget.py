"""Automatic prompt/history chunking when input exceeds the active model's `ctx_size`."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from llmctl.config import AppConfig
from llmctl.gguf import GgufError, parse_gguf_header, resolve_preset_gguf
from llmctl.history import get_conversation_summary, save_conversation_summary
from llmctl.http_client import HttpError, request_json
from llmctl.i18n import tr
from llmctl.presets import list_presets

DEFAULT_CTX_SIZE = 8192
CHARS_PER_TOKEN = 3.2
MAX_AUTO_CHUNKS = 24


@dataclass(frozen=True)
class ContextBudget:
    """Dynamic per-model token budget split across system, RAG, history, and response."""

    ctx_size: int
    system_tokens: int
    rag_tokens: int
    history_tokens: int
    response_tokens: int

    @property
    def max_input_tokens(self) -> int:
        return max(512, self.ctx_size - self.response_tokens)

    def to_dict(self) -> dict[str, int]:
        data = asdict(self)
        data["max_input_tokens"] = self.max_input_tokens
        return data


def compute_context_budget(ctx_size: int) -> ContextBudget:
    """Allocate model context dynamically: 15% system/memory, 25% RAG, 45% history, 15% reply."""
    eff = max(1024, int(ctx_size))
    system_t = max(160, int(eff * 0.15))
    rag_t = max(256, int(eff * 0.25))
    history_t = max(384, int(eff * 0.45))
    response_t = max(256, eff - system_t - rag_t - history_t)
    return ContextBudget(
        ctx_size=eff,
        system_tokens=system_t,
        rag_tokens=rag_t,
        history_tokens=history_t,
        response_tokens=response_t,
    )


def resolve_model_ctx_size(config: AppConfig, alias: str) -> int:
    """Resolve `ctx-size` for *alias* from `models.ini`, falling back to GGUF header or 8192."""
    target = alias.strip()
    if target and config.models_ini.is_file():
        for preset in list_presets(config.models_ini):
            if preset.name == target:
                for key in ("ctx-size", "ctx_size", "c"):
                    raw = preset.options.get(key)
                    if raw:
                        try:
                            val = int(str(raw).strip())
                            if val >= 512:
                                return val
                        except ValueError:
                            pass
                gguf_path = resolve_preset_gguf(preset, config.hf_cache)
                if gguf_path is not None:
                    with contextlib.suppress(GgufError, OSError):
                        info = parse_gguf_header(gguf_path)
                        if info.context_length >= 512:
                            return min(32768, info.context_length)
                break
    return DEFAULT_CTX_SIZE


def estimate_tokens(text: str) -> int:
    """Conservative token estimator (~3.2 chars/token) safe for Spanish, English, and code."""
    if not text:
        return 0
    return max(1, int(len(text) / CHARS_PER_TOKEN) + 1)


def _extract_message_text(msg: dict[str, Any]) -> str:
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        return "\n".join(parts)
    return ""


def _extract_message_images(msg: dict[str, Any]) -> list[dict[str, Any]]:
    content = msg.get("content")
    if not isinstance(content, list):
        return []
    return [item for item in content if isinstance(item, dict) and item.get("type") == "image_url"]


def estimate_messages_tokens(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
) -> int:
    """Estimate total input tokens for an OpenAI chat payload (messages + optional tool schemas)."""
    total = 0
    for msg in messages:
        total += 6 + estimate_tokens(_extract_message_text(msg))
        # Modest allowance per attached image
        total += 256 * len(_extract_message_images(msg))
    if tools:
        try:
            total += estimate_tokens(json.dumps(tools, ensure_ascii=False))
        except (TypeError, ValueError):
            total += 400 * len(tools)
    return total


def split_text_into_chunks(
    text: str,
    *,
    max_chunk_tokens: int,
    overlap_tokens: int = 80,
) -> list[str]:
    """Split long text cleanly along paragraph/line/word boundaries within *max_chunk_tokens*."""
    clean = text.strip()
    if not clean:
        return []
    max_chars = max(400, int(max_chunk_tokens * CHARS_PER_TOKEN))
    overlap_chars = min(max_chars // 4, max(0, int(overlap_tokens * CHARS_PER_TOKEN)))
    if len(clean) <= max_chars:
        return [clean]

    chunks: list[str] = []
    start = 0
    n = len(clean)
    while start < n:
        end = min(n, start + max_chars)
        if end < n:
            # Prefer clean break: paragraph -> newline -> sentence -> space
            cut = -1
            floor = start + (max_chars // 2)
            for sep in ("\n\n", "\n", ". ", " "):
                pos = clean.rfind(sep, floor, end)
                if pos > start:
                    cut = pos + len(sep)
                    break
            if cut > start:
                end = cut
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= n:
            break
        next_start = max(start + 1, end - overlap_chars)
        if next_start <= start:
            next_start = end
        start = next_start
    return chunks


def _strip_think(raw: str) -> str:
    text = raw.strip()
    while True:
        s = text.find("<think>")
        if s == -1:
            break
        e = text.find("</think>", s + 7)
        if e == -1:
            text = text[:s]
            break
        text = text[:s] + text[e + 8 :]
    return text.strip()


def _ask_mini_prompt(
    config: AppConfig,
    *,
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int,
    requester: Callable[..., Any] = request_json,
) -> str:
    """Execute one bounded non-streaming mini-prompt against `llama-server`."""
    try:
        resp = requester(
            config.chat_completions_url,
            method="POST",
            payload={
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.2,
                "max_tokens": max(256, min(1536, max_tokens)),
                "stream": False,
            },
            token=config.api_key,
            timeout=180.0,
        )
    except (HttpError, OSError, ValueError):
        return ""
    choices = resp.get("choices") if isinstance(resp, dict) else None
    if not isinstance(choices, list) or not choices:
        return ""
    msg = choices[0].get("message") if isinstance(choices[0], dict) else None
    raw = str(msg.get("content") or "") if isinstance(msg, dict) else ""
    return _strip_think(raw)


def _extract_task_instruction(full_user_text: str) -> str:
    """Extract the core user instruction (head before attachments or first 500 chars)."""
    text = full_user_text.strip()
    marker_idx = text.find("\n\n[")
    if 0 < marker_idx <= 1200:
        return text[:marker_idx].strip()
    first_para = text.split("\n\n", 1)[0].strip()
    if 10 <= len(first_para) <= 600:
        return first_para
    return text[:500].strip()


def fit_messages_to_context(
    config: AppConfig,
    *,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    ctx_size: int | None = None,
    conv_id: str = "",
    on_progress: Callable[[int, int, str], None] | None = None,
    requester: Callable[..., Any] = request_json,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Ensure *messages* fit inside the model's dynamic budget with rolling SQLite summaries.

    - Fast-path (zero extra calls): when the estimated tokens fit within `budget.max_input_tokens`,
      returns the original messages untouched.
    - Overflow path:
      1. Compacts older conversation turns incrementally into a persistent rolling summary stored
         in SQLite (`conversation_summaries` when *conv_id* is given) so history stays within 45%.
      2. Splits an oversized user prompt/document into clean chunks, runs bounded Map mini-prompts
         (with optional hierarchical Reduce), and returns a synthesis-ready message list that fits
         comfortably inside `ctx_size`.
    """
    eff_ctx = (
        int(ctx_size) if (ctx_size and ctx_size >= 512) else resolve_model_ctx_size(config, model)
    )
    budget = compute_context_budget(eff_ctx)
    reserve_output = budget.response_tokens
    max_input_tokens = budget.max_input_tokens

    initial_est = estimate_messages_tokens(messages, tools=tools)
    if initial_est <= max_input_tokens or not messages:
        return messages, {
            "chunked": False,
            "ctx_size": eff_ctx,
            "budget": budget.to_dict(),
            "estimated_tokens": initial_est,
            "chunks": 0,
            "summarized_turns": 0,
            "rolling_summary_saved": False,
        }

    # Separate system messages, prior history, and the final user turn
    sys_msgs = [dict(m) for m in messages if m.get("role") == "system"]
    non_sys = [dict(m) for m in messages if m.get("role") != "system"]
    if not non_sys:
        return messages, {
            "chunked": False,
            "ctx_size": eff_ctx,
            "budget": budget.to_dict(),
            "estimated_tokens": initial_est,
            "chunks": 0,
            "summarized_turns": 0,
            "rolling_summary_saved": False,
        }

    last_msg = non_sys[-1]
    prior_msgs = non_sys[:-1]
    summarized_turns = 0
    rolling_saved = False

    # Step 1: Compact older history into an incremental SQLite rolling summary if over budget
    prior_tokens = estimate_messages_tokens(prior_msgs)
    if len(prior_msgs) > 2 and (
        prior_tokens > budget.history_tokens or prior_tokens > max(256, max_input_tokens // 6)
    ):
        keep_tail = prior_msgs[-2:]
        older = prior_msgs[:-2]
        prev_count, prev_summary = (
            get_conversation_summary(config, conv_id) if conv_id.strip() else (0, "")
        )
        # Only summarize newly evicted turns when we already have a persisted rolling summary
        if prev_summary and 0 < prev_count <= len(older):
            to_summarize = older[prev_count:]
            rolling = prev_summary
        else:
            to_summarize = older
            rolling = ""

        if to_summarize:
            older_blob = "\n\n".join(
                f"{m.get('role', 'user').upper()}: {_extract_message_text(m)}" for m in to_summarize
            )
            if on_progress:
                on_progress(
                    1,
                    2,
                    tr(
                        f"Compactando {len(to_summarize)} mensajes para caber en ctx ({eff_ctx})...",  # noqa: E501
                        f"Compacting {len(to_summarize)} older messages to fit ctx ({eff_ctx})...",
                    ),
                )
            hist_chunks = split_text_into_chunks(
                older_blob,
                max_chunk_tokens=max(400, int(max_input_tokens * 0.55)),
                overlap_tokens=40,
            )[:8]
            for idx, hc in enumerate(hist_chunks, 1):
                prompt = (
                    (f"Resumen previo:\n{rolling}\n\n" if rolling else "")
                    + f"Bloque {idx}/{len(hist_chunks)} de la conversación:\n{hc}\n\n"
                    + "Actualiza un resumen conciso con decisiones, datos clave, nombres y "
                    "contexto imprescindible."
                )
                part_sum = _ask_mini_prompt(
                    config,
                    model=model,
                    system_prompt=(
                        "Eres un asistente que resume conversaciones preservando hechos clave."
                    ),
                    user_prompt=prompt,
                    max_tokens=512,
                    requester=requester,
                )
                if part_sum:
                    rolling = part_sum
        if rolling:
            summarized_turns = len(older)
            if conv_id.strip():
                with contextlib.suppress(Exception):
                    save_conversation_summary(config, conv_id, len(older), rolling)
                    rolling_saved = True
            prior_msgs = [
                {
                    "role": "system",
                    "content": (
                        f"Resumen rodante del historial previo de esta conversación:\n{rolling}"
                    ),
                },
                *keep_tail,
            ]
        else:
            prior_msgs = keep_tail

    candidate = [*sys_msgs, *prior_msgs, last_msg]
    if estimate_messages_tokens(candidate, tools=tools) <= max_input_tokens:
        return candidate, {
            "chunked": True,
            "ctx_size": eff_ctx,
            "budget": budget.to_dict(),
            "estimated_tokens": initial_est,
            "chunks": 0,
            "summarized_turns": summarized_turns,
            "rolling_summary_saved": rolling_saved,
        }

    # Step 2: The final user prompt/attachment itself exceeds the remaining context window.
    # Split it cleanly into bounded mini-prompts (Map) and prepare a synthesis prompt (Reduce).
    last_text = _extract_message_text(last_msg)
    last_images = _extract_message_images(last_msg)
    instruction = _extract_task_instruction(last_text)

    # Budget available for each map mini-prompt body
    chunk_token_budget = max(350, int(max_input_tokens * 0.55))
    chunks = split_text_into_chunks(
        last_text, max_chunk_tokens=chunk_token_budget, overlap_tokens=60
    )
    if len(chunks) > MAX_AUTO_CHUNKS:
        chunks = chunks[:MAX_AUTO_CHUNKS]

    total_steps = len(chunks)
    partial_notes: list[str] = []
    map_sys = (
        "Estás procesando una tarea larga dividida automáticamente en mini-prompts para "
        "respetar la ventana de contexto del modelo. Extrae, analiza y sintetiza con precisión "
        "toda la información relevante de esta parte para cumplir la petición del usuario."
    )

    for idx, chunk in enumerate(chunks, 1):
        if on_progress:
            on_progress(
                idx,
                total_steps,
                tr(
                    f"Prompt > ctx ({eff_ctx}): procesando mini-prompt {idx}/{total_steps}...",
                    f"Prompt > ctx ({eff_ctx}): processing mini-prompt {idx}/{total_steps}...",
                ),
            )
        mini_user = (
            f"Petición del usuario:\n{instruction}\n\n"
            f"--- PARTE {idx} DE {total_steps} ---\n{chunk}\n--- FIN PARTE {idx} ---\n\n"
            "Devuelve notas claras, completas y fieles con lo relevante de esta parte para "
            "responder la petición (sin inventar datos)."
        )
        note = _ask_mini_prompt(
            config,
            model=model,
            system_prompt=map_sys,
            user_prompt=mini_user,
            max_tokens=min(900, max(320, reserve_output // 2)),
            requester=requester,
        )
        if note:
            partial_notes.append(f"### Parte {idx}/{total_steps}\n{note}")
        else:
            # Deterministic fallback if the mini-prompt returned empty
            partial_notes.append(f"### Parte {idx}/{total_steps}\n{chunk[:600]}")

    combined_notes = "\n\n".join(partial_notes)

    # Optional hierarchical reduce pass if combined notes still exceed final input budget
    overhead = estimate_messages_tokens([*sys_msgs, *prior_msgs], tools=tools)
    final_budget = max(450, max_input_tokens - overhead - estimate_tokens(instruction) - 120)
    if estimate_tokens(combined_notes) > final_budget:
        if on_progress:
            on_progress(
                total_steps,
                total_steps,
                tr(
                    "Consolidando resultados de los mini-prompts...",
                    "Consolidating mini-prompt results...",
                ),
            )
        reduce_chunks = split_text_into_chunks(
            combined_notes,
            max_chunk_tokens=max(400, int(max_input_tokens * 0.55)),
            overlap_tokens=30,
        )
        reduced_parts: list[str] = []
        for r_idx, rc in enumerate(reduce_chunks, 1):
            red = _ask_mini_prompt(
                config,
                model=model,
                system_prompt=(
                    "Consolida notas parciales eliminando redundancias y conservando "
                    "todos los datos clave."
                ),
                user_prompt=(
                    f"Petición: {instruction}\n\n"
                    f"Notas parciales ({r_idx}/{len(reduce_chunks)}):\n{rc}"
                ),
                max_tokens=600,
                requester=requester,
            )
            reduced_parts.append(
                red
                or rc[: max(400, int(final_budget * CHARS_PER_TOKEN // max(1, len(reduce_chunks))))]
            )
        combined_notes = "\n\n".join(reduced_parts)

    # Hard cap to guarantee the final synthesis prompt always fits inside ctx_size
    max_notes_chars = max(800, int(final_budget * CHARS_PER_TOKEN))
    if len(combined_notes) > max_notes_chars:
        combined_notes = combined_notes[:max_notes_chars]

    synthesis_text = (
        f"Petición original del usuario:\n{instruction}\n\n"
        f"El contenido completo superaba el límite de contexto ({eff_ctx} tokens) y ha sido "
        f"procesado automáticamente en {total_steps} mini-prompts. Aquí tienes las notas "
        f"extraídas de todas las partes:\n\n{combined_notes}\n\n"
        "Ahora redacta la respuesta final completa, coherente y bien estructurada para el usuario."
    )

    new_last: dict[str, Any] = {"role": "user"}
    if last_images:
        new_last["content"] = [{"type": "text", "text": synthesis_text}, *last_images]
    else:
        new_last["content"] = synthesis_text

    fitted = [*sys_msgs, *prior_msgs, new_last]
    return fitted, {
        "chunked": True,
        "ctx_size": eff_ctx,
        "budget": budget.to_dict(),
        "estimated_tokens": initial_est,
        "chunks": total_steps,
        "summarized_turns": summarized_turns,
        "rolling_summary_saved": rolling_saved,
    }
