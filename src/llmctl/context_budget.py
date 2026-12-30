"""Automatic prompt/history chunking when input exceeds the active model's `ctx_size`."""

from __future__ import annotations

import contextlib
import json
import re
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from llmctl.config import AppConfig
from llmctl.gguf import GgufError, parse_gguf_header, resolve_preset_gguf
from llmctl.history import get_conversation_summary, save_conversation_summary
from llmctl.http_client import HttpError, request_json
from llmctl.i18n import tr
from llmctl.presets import list_presets, parse_sections

DEFAULT_CTX_SIZE = 8192
CHARS_PER_TOKEN = 3.2
IMAGE_TOKEN_ALLOWANCE = 768
MAX_AUTO_CHUNKS = 8

_RUNTIME_CTX_LOCK = threading.Lock()
_RUNTIME_CTX_CACHE: dict[tuple[str, str], int] = {}

_CTX_OVERFLOW_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"request\s*\(\s*(\d+)\s*tokens?\s*\)\s*exceeds\s+the\s+available\s+context\s+size\s*\(\s*(\d+)\s*tokens?\s*\)",
        re.IGNORECASE,
    ),
    re.compile(
        r"exceeds?\s+(?:the\s+)?(?:available\s+)?context\s+(?:size|window|length)[^\d]{0,20}(\d+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"n_ctx\s*[=:]\s*(\d+)",
        re.IGNORECASE,
    ),
)


def compress_text_for_budget(text: str, *, max_chars: int = 0) -> str:
    """Deterministic LLMLingua-lite heuristic compressor for logs, JSON tool outputs, and prose.

    Preserves fenced code blocks verbatim while:
    - Compacting pretty-printed JSON payloads into minified single-line JSON.
    - Deduplicating consecutive repeated lines (e.g. noisy build/test logs).
    - Collapsing excessive blank lines and trailing whitespace.
    """
    if not text:
        return ""
    stripped = text.strip()
    # Fast path: compact large pretty-printed JSON payloads (e.g. MCP tool responses)
    if (stripped.startswith("{") and stripped.endswith("}")) or (
        stripped.startswith("[") and stripped.endswith("]")
    ):
        try:
            parsed = json.loads(stripped)
            compacted = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
            if max_chars > 0 and len(compacted) > max_chars:
                return compacted[:max_chars] + "...[compacted]"
            return compacted
        except json.JSONDecodeError:
            pass

    out_lines: list[str] = []
    in_fence = False
    prev_norm = ""
    repeat_count = 0
    blank_run = 0

    def _flush_repeats() -> None:
        nonlocal repeat_count
        if repeat_count > 0:
            out_lines.append(f"... [línea repetida {repeat_count}x]")
            repeat_count = 0

    for raw in text.splitlines():
        if raw.strip().startswith("```"):
            _flush_repeats()
            in_fence = not in_fence
            blank_run = 0
            out_lines.append(raw.rstrip())
            continue
        if in_fence:
            out_lines.append(raw.rstrip())
            continue
        cleaned = raw.rstrip()
        if not cleaned:
            _flush_repeats()
            blank_run += 1
            if blank_run <= 1:
                out_lines.append("")
            continue
        blank_run = 0
        norm = re.sub(r"\s+", " ", cleaned.strip())
        if norm == prev_norm and len(norm) >= 12:
            repeat_count += 1
            continue
        _flush_repeats()
        prev_norm = norm
        out_lines.append(cleaned)

    _flush_repeats()
    result = "\n".join(out_lines).strip()
    if max_chars > 0 and len(result) > max_chars:
        head = int(max_chars * 0.72)
        tail = max(0, max_chars - head - 40)
        tail_part = result[-tail:] if tail else ""
        result = f"{result[:head]}\n...[truncado por límite de contexto]...\n{tail_part}"
    return result


def parse_ctx_overflow_error(error_text: str) -> tuple[int, int] | None:
    """Parse llama-server context overflow errors and return `(requested_tokens, available_ctx)`.

    Returns `None` if *error_text* is not a context-window overflow error.
    """
    raw = str(error_text or "")
    if not raw:
        return None
    m0 = _CTX_OVERFLOW_PATTERNS[0].search(raw)
    if m0:
        req_tok = int(m0.group(1))
        avail_ctx = int(m0.group(2))
        if avail_ctx >= 256:
            return req_tok, avail_ctx
    low = raw.lower()
    if any(
        k in low
        for k in ("exceeds the available context", "context size", "context length", "n_ctx")
    ):
        for pat in _CTX_OVERFLOW_PATTERNS[1:]:
            m = pat.search(raw)
            if m:
                avail_ctx = int(m.group(1))
                if avail_ctx >= 256:
                    return 0, avail_ctx
    return None


def record_runtime_ctx_size(api_root: str, model: str, ctx_size: int) -> None:
    """Remember the real runtime `n_ctx` reported by a running llama-server instance."""
    clean_root = (api_root or "").strip().rstrip("/").lower()
    clean_model = (model or "").strip().lower()
    val = int(ctx_size or 0)
    if not clean_root or val < 256:
        return
    with _RUNTIME_CTX_LOCK:
        _RUNTIME_CTX_CACHE[(clean_root, clean_model)] = val


def clear_runtime_ctx_size(api_root: str = "", model: str = "") -> None:
    """Invalidate cached runtime `n_ctx` after preset edits, tuning, or model reloads."""
    clean_root = (api_root or "").strip().rstrip("/").lower()
    clean_model = (model or "").strip().lower()
    with _RUNTIME_CTX_LOCK:
        if not clean_root:
            _RUNTIME_CTX_CACHE.clear()
            return
        if clean_model:
            _RUNTIME_CTX_CACHE.pop((clean_root, clean_model), None)
            _RUNTIME_CTX_CACHE.pop((clean_root, ""), None)
        else:
            for key in [k for k in _RUNTIME_CTX_CACHE if k[0] == clean_root]:
                _RUNTIME_CTX_CACHE.pop(key, None)


def get_runtime_ctx_size(api_root: str, model: str) -> int | None:
    """Return a previously observed live `n_ctx` for `(api_root, model)` if known."""
    clean_root = (api_root or "").strip().rstrip("/").lower()
    clean_model = (model or "").strip().lower()
    if not clean_root:
        return None
    with _RUNTIME_CTX_LOCK:
        if clean_model and (clean_root, clean_model) in _RUNTIME_CTX_CACHE:
            return _RUNTIME_CTX_CACHE[(clean_root, clean_model)]
        return _RUNTIME_CTX_CACHE.get((clean_root, ""))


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


def _global_ini_ctx_size(config: AppConfig) -> int | None:
    """Read optional `ctx-size` from the global `[*]` section of `models.ini`."""
    if not config.models_ini.is_file():
        return None
    with contextlib.suppress(OSError):
        text = config.models_ini.read_text(encoding="utf-8", errors="replace")
        for name, lines in parse_sections(text):
            if name != "*":
                continue
            for line in lines[1:]:
                stripped = line.strip()
                if not stripped or stripped.startswith(("#", ";")) or "=" not in stripped:
                    continue
                k, v = stripped.split("=", 1)
                if k.strip() in {"ctx-size", "ctx_size", "c"}:
                    with contextlib.suppress(ValueError):
                        val = int(v.strip())
                        if val >= 512:
                            return val
    return None


def _live_props_ctx_size(
    config: AppConfig,
    *,
    requester: Callable[..., Any] = request_json,
) -> int | None:
    """Query llama-server `/props` or `/slots` for the live runtime slot `n_ctx`."""
    if not config.api_root:
        return None
    base = config.api_root.rstrip("/")
    for suffix in ("/props", "/slots"):
        try:
            data = requester(f"{base}{suffix}", token=config.api_key, timeout=0.8)
        except HttpError as exc:
            if exc.status is None:
                break
            continue
        except OSError:
            break
        except (ValueError, KeyError, AttributeError, TypeError):
            continue
        if isinstance(data, dict):
            dgs = data.get("default_generation_settings")
            if isinstance(dgs, dict):
                n_ctx = dgs.get("n_ctx")
                if isinstance(n_ctx, int) and n_ctx >= 512:
                    return n_ctx
            n_ctx = data.get("n_ctx")
            if isinstance(n_ctx, int) and n_ctx >= 512:
                return n_ctx
        elif isinstance(data, list) and data and isinstance(data[0], dict):
            n_ctx = data[0].get("n_ctx")
            if isinstance(n_ctx, int) and n_ctx >= 512:
                return n_ctx
    return None


def _live_router_ctx_size(
    config: AppConfig,
    alias: str,
    *,
    requester: Callable[..., Any] = request_json,
) -> int | None:
    """Query live llama-server `/models` (and `/props` fallback) for *alias*'s real `--ctx-size`."""
    target = alias.strip().lower()
    if not target or not config.api_root:
        return None
    cached = get_runtime_ctx_size(config.api_root, target)
    if cached is not None:
        return cached
    try:
        data = requester(config.router_models_url, token=config.api_key, timeout=0.8)
    except HttpError as exc:
        if exc.status is None:
            return None
        data = None
    except OSError:
        return None
    except (ValueError, KeyError, AttributeError, TypeError):
        data = None
    entries = data.get("data") if isinstance(data, dict) else None
    if isinstance(entries, list):
        for item in entries:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip().lower()
            aliases = [str(a).strip().lower() for a in (item.get("aliases") or []) if a]
            if mid != target and target not in aliases:
                continue
            status_obj = item.get("status")
            if isinstance(status_obj, dict):
                args_list = status_obj.get("args")
                if isinstance(args_list, list):
                    for idx, tok in enumerate(args_list):
                        if tok in {"--ctx-size", "-c"} and idx + 1 < len(args_list):
                            nxt = str(args_list[idx + 1]).strip()
                            if nxt.isdigit() and int(nxt) >= 512:
                                return int(nxt)
            # Only trust `n_ctx` (runtime slot) directly; avoid mistaking model training
            # `context_length` (e.g. 262144) for a smaller runtime slot (e.g. 8192).
            raw_n_ctx = item.get("n_ctx")
            if isinstance(raw_n_ctx, int) and raw_n_ctx >= 512:
                return raw_n_ctx
    props_ctx = _live_props_ctx_size(config, requester=requester)
    if props_ctx is not None:
        return props_ctx
    return None


def resolve_model_ctx_size(
    config: AppConfig,
    alias: str,
    *,
    requester: Callable[..., Any] | None = None,
) -> int:
    """Resolve real `ctx-size` (runtime cache -> preset -> `[*]` -> live server -> GGUF -> 8192)."""
    target = alias.strip()
    if target and config.api_root:
        runtime_cached = get_runtime_ctx_size(config.api_root, target)
        if runtime_cached is not None:
            return runtime_cached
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
                global_ctx = _global_ini_ctx_size(config)
                if global_ctx is not None:
                    return global_ctx
                if requester is not None:
                    live_ctx = _live_router_ctx_size(config, target, requester=requester)
                    if live_ctx is not None:
                        return live_ctx
                gguf_path = resolve_preset_gguf(preset, config.hf_cache)
                if gguf_path is not None:
                    with contextlib.suppress(GgufError, OSError):
                        info = parse_gguf_header(gguf_path)
                        if info.context_length >= 512:
                            return min(65536, info.context_length)
                break
    global_ctx = _global_ini_ctx_size(config)
    if global_ctx is not None:
        return global_ctx
    if target and requester is not None:
        live_ctx = _live_router_ctx_size(config, target, requester=requester)
        if live_ctx is not None:
            return live_ctx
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


def estimate_tools_tokens(tools: list[dict[str, Any]] | None) -> int:
    """Conservatively estimate prompt tokens consumed by OpenAI tool schemas."""
    if not tools:
        return 0
    total = 0
    for tool in tools:
        try:
            raw = json.dumps(tool, ensure_ascii=False, separators=(",", ":"))
            # Chat templates (Qwen3, Llama3, etc.) expand JSON tool definitions ~25%
            total += 18 + max(1, int(len(raw) / 2.5) + 1)
        except (TypeError, ValueError):
            total += 400
    return total


def max_tool_result_chars(ctx_size: int) -> int:
    """Compute a safe per-tool-response character cap proportional to *ctx_size*."""
    eff = max(1024, int(ctx_size or DEFAULT_CTX_SIZE))
    return max(1200, min(14_000, int(eff * 0.28 * 3.0)))


def _compact_schema_node(node: Any, *, depth: int = 0) -> Any:
    """Strip verbose descriptions/examples from a JSON Schema while keeping its structure."""
    if depth > 5:
        return {}
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for k, v in node.items():
            if k in {
                "description",
                "title",
                "examples",
                "default",
                "$schema",
                "additionalProperties",
            }:
                continue
            if k == "properties" and isinstance(v, dict):
                out[k] = {
                    str(pk): _compact_schema_node(pv, depth=depth + 1) for pk, pv in v.items()
                }
            elif k in {"items", "anyOf", "oneOf", "allOf"}:
                out[k] = _compact_schema_node(v, depth=depth + 1)
            else:
                out[k] = v
        return out
    if isinstance(node, list):
        return [_compact_schema_node(item, depth=depth + 1) for item in node[:6]]
    return node


def _compact_tool_def(tool: dict[str, Any], *, max_desc_chars: int = 72) -> dict[str, Any]:
    """Return a slimmed copy of one OpenAI function tool schema preserving name and parameters."""
    if not isinstance(tool, dict):
        return tool
    fn = tool.get("function")
    if not isinstance(fn, dict):
        return dict(tool)
    desc = str(fn.get("description") or "").strip()
    if len(desc) > max_desc_chars:
        desc = desc[: max(12, max_desc_chars - 1)].rstrip() + "…"
    compact_fn: dict[str, Any] = {"name": fn.get("name", "")}
    if desc:
        compact_fn["description"] = desc
    params = fn.get("parameters")
    if isinstance(params, dict):
        compact_fn["parameters"] = _compact_schema_node(params)
    return {"type": tool.get("type", "function"), "function": compact_fn}


def fit_tools_to_context(
    tools: list[dict[str, Any]] | None,
    ctx_size: int,
    *,
    max_fraction: float = 0.34,
    aggressive: bool = False,
) -> list[dict[str, Any]]:
    """Trim/compact OpenAI tool schemas so they never starve or overflow *ctx_size*."""
    if not tools:
        return []
    eff_ctx = max(1024, int(ctx_size or DEFAULT_CTX_SIZE))
    frac = 0.22 if aggressive else max_fraction
    budget = max(240, int(eff_ctx * frac))
    if not aggressive and estimate_tools_tokens(tools) <= budget:
        return list(tools)

    compacted = [_compact_tool_def(t, max_desc_chars=48 if aggressive else 72) for t in tools]
    if estimate_tools_tokens(compacted) <= budget:
        return compacted

    # Preserve tool order (already relevance-ranked by route_mcp_tools) and drop tail tools
    kept: list[dict[str, Any]] = []
    used = 0
    for tool in compacted:
        cost = estimate_tools_tokens([tool])
        if kept and used + cost > budget:
            continue
        if not kept and cost > max(budget, int(eff_ctx * 0.42)):
            # Strip even descriptions for the #1 tool so at least 1 tool fits on tiny contexts
            bare = _compact_tool_def(tool, max_desc_chars=0)
            if estimate_tools_tokens([bare]) <= int(eff_ctx * 0.45):
                kept.append(bare)
                used += estimate_tools_tokens([bare])
            continue
        kept.append(tool)
        used += cost
        if aggressive and len(kept) >= 4:
            break
    return kept


def estimate_messages_tokens(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
) -> int:
    """Estimate total input tokens for an OpenAI chat payload (messages + optional tool schemas)."""
    total = 0
    for msg in messages:
        total += 6 + estimate_tokens(_extract_message_text(msg))
        if isinstance(msg.get("tool_calls"), list):
            with contextlib.suppress(TypeError, ValueError):
                total += estimate_tokens(json.dumps(msg["tool_calls"], ensure_ascii=False))
        # Vision models typically consume 512-1024+ tokens per attached image
        total += IMAGE_TOKEN_ALLOWANCE * len(_extract_message_images(msg))
    if tools:
        total += estimate_tools_tokens(tools)
    return total


def count_messages_tokens(
    config: AppConfig,
    *,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    requester: Callable[..., Any] = request_json,
) -> tuple[int, str]:
    """Calculate exact token count via llama-server `/tokenize` when available, else heuristic.

    Always runs *before* deciding whether history compaction or chunking is needed, preventing
    unnecessary mini-prompts when the real token count already fits inside the context window.
    """
    est = estimate_messages_tokens(messages, tools=tools)
    # Fast-path: tiny conversations don't even need a network round-trip to /tokenize
    if est < 1024 or not config.api_root:
        return est, "heuristic"
    joined = "\n".join(_extract_message_text(m) for m in messages)
    if tools:
        with contextlib.suppress(TypeError, ValueError):
            joined += "\n" + json.dumps(tools, ensure_ascii=False)
    try:
        resp = requester(
            f"{config.api_root}/tokenize",
            method="POST",
            payload={"content": joined, "model": model, "add_special": True},
            token=config.api_key,
            timeout=2.5,
        )
        tokens = resp.get("tokens") if isinstance(resp, dict) else None
        if isinstance(tokens, list) and tokens:
            img_allowance = sum(
                IMAGE_TOKEN_ALLOWANCE * len(_extract_message_images(m)) for m in messages
            )
            return len(tokens) + (6 * len(messages)) + img_allowance, "tokenize"
    except (HttpError, OSError, ValueError, KeyError, AttributeError):
        pass
    return est, "heuristic"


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
            timeout=45.0,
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


def _trim_text_for_budget(text: str, max_tokens: int) -> str:
    """Keep the beginning and end of *text* within *max_tokens* cleanly."""
    clean = str(text or "")
    max_chars = max(240, int(max_tokens * CHARS_PER_TOKEN))
    if len(clean) <= max_chars:
        return clean
    head_len = int(max_chars * 0.65)
    tail_len = max(120, max_chars - head_len - 48)
    return (
        clean[:head_len].rstrip()
        + "\n\n[... contenido acortado automáticamente para ajustarse al contexto ...]\n\n"
        + clean[-tail_len:].lstrip()
    )


def _drop_oldest_atomic_turn(msgs: list[dict[str, Any]]) -> None:
    """Remove the oldest turn in-place without leaving orphaned `role='tool'` messages."""
    if not msgs:
        return
    first = msgs.pop(0)
    if first.get("role") == "assistant" and first.get("tool_calls"):
        while msgs and msgs[0].get("role") == "tool":
            msgs.pop(0)
    else:
        while msgs and msgs[0].get("role") == "tool":
            msgs.pop(0)


def _sanitize_tool_sequence(msgs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ensure every `role='tool'` message has a preceding `assistant(tool_calls)` parent."""
    out: list[dict[str, Any]] = []
    idx = 0
    n = len(msgs)
    while idx < n:
        m = msgs[idx]
        role = m.get("role")
        if role == "tool":
            idx += 1
            continue
        if role == "assistant" and m.get("tool_calls"):
            j = idx + 1
            tool_group: list[dict[str, Any]] = []
            while j < n and msgs[j].get("role") == "tool":
                tool_group.append(msgs[j])
                j += 1
            if tool_group:
                out.append(m)
                out.extend(tool_group)
            elif str(m.get("content") or "").strip():
                stripped = dict(m)
                stripped.pop("tool_calls", None)
                out.append(stripped)
            idx = j
            continue
        out.append(m)
        idx += 1
    return out


def _split_protected_tail(
    non_sys: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split `non_sys` into `(prior, tail)`, keeping active `assistant+tool` pairs atomic."""
    if not non_sys:
        return [], []
    if non_sys[-1].get("role") != "tool":
        return non_sys[:-1], [non_sys[-1]]
    cut = len(non_sys) - 1
    while cut > 0 and non_sys[cut - 1].get("role") == "tool":
        cut -= 1
    if (
        cut > 0
        and non_sys[cut - 1].get("role") == "assistant"
        and non_sys[cut - 1].get("tool_calls")
    ):
        cut -= 1
    return non_sys[:cut], non_sys[cut:]


def _enforce_hard_message_budget(
    sys_msgs: list[dict[str, Any]],
    prior_msgs: list[dict[str, Any]],
    last_msg: dict[str, Any] | list[dict[str, Any]],
    *,
    max_input_tokens: int,
    tools: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Deterministically guarantee `[sys_msgs + prior_msgs + tail]` fits `max_input_tokens`."""
    sys_work = [dict(m) for m in sys_msgs]
    prior_work = _sanitize_tool_sequence([dict(m) for m in prior_msgs])
    tail_work = [dict(m) for m in last_msg] if isinstance(last_msg, list) else [dict(last_msg)]

    # 1. Cap bulky system/RAG/memory blocks to at most 40% of input budget
    max_sys_tokens = max(320, int(max_input_tokens * 0.40))
    if sys_work and estimate_messages_tokens(sys_work) > max_sys_tokens:
        per_sys = max(180, max_sys_tokens // len(sys_work))
        for sm in sys_work:
            if isinstance(sm.get("content"), str) and estimate_tokens(sm["content"]) > per_sys:
                sm["content"] = _trim_text_for_budget(sm["content"], per_sys)

    # 2. Drop oldest atomic prior turns one by one while over budget
    while (
        prior_work
        and estimate_messages_tokens([*sys_work, *prior_work, *tail_work], tools=tools)
        > max_input_tokens
    ):
        if len(prior_work) == 1 and prior_work[0].get("role") == "system":
            break
        _drop_oldest_atomic_turn(prior_work)

    # 3. Trim any remaining oversized prior message
    if (
        prior_work
        and estimate_messages_tokens([*sys_work, *prior_work, *tail_work], tools=tools)
        > max_input_tokens
    ):
        avail_prior = max(
            160,
            max_input_tokens - estimate_messages_tokens([*sys_work, *tail_work], tools=tools) - 40,
        )
        per_prior = max(120, avail_prior // len(prior_work))
        for pm in prior_work:
            if isinstance(pm.get("content"), str) and estimate_tokens(pm["content"]) > per_prior:
                pm["content"] = _trim_text_for_budget(pm["content"], per_prior)
        while (
            prior_work
            and estimate_messages_tokens([*sys_work, *prior_work, *tail_work], tools=tools)
            > max_input_tokens
        ):
            _drop_oldest_atomic_turn(prior_work)

    # 4. If still over budget, trim system blocks further and finally cap tail message text
    if (
        estimate_messages_tokens([*sys_work, *prior_work, *tail_work], tools=tools)
        > max_input_tokens
    ):
        for sm in sys_work:
            if isinstance(sm.get("content"), str):
                sys_cap = max(160, int(max_input_tokens * 0.22))
                sm["content"] = _trim_text_for_budget(sm["content"], sys_cap)
    if (
        estimate_messages_tokens([*sys_work, *prior_work, *tail_work], tools=tools)
        > max_input_tokens
    ):
        tools_tok = estimate_messages_tokens([], tools=tools)
        overhead = estimate_messages_tokens([*sys_work, *prior_work]) + tools_tok
        img_tok = sum(IMAGE_TOKEN_ALLOWANCE * len(_extract_message_images(tm)) for tm in tail_work)
        avail_tail = max(220, max_input_tokens - overhead - img_tok - 32)
        per_tail = max(120, avail_tail // max(1, len(tail_work)))
        for tm in tail_work:
            if isinstance(tm.get("content"), str) and estimate_tokens(tm["content"]) > per_tail:
                tm["content"] = _trim_text_for_budget(tm["content"], per_tail)
            elif isinstance(tm.get("content"), list):
                new_parts = []
                for part in tm["content"]:
                    if isinstance(part, dict) and part.get("type") == "text":
                        trimmed = _trim_text_for_budget(str(part.get("text") or ""), per_tail)
                        new_parts.append({**part, "text": trimmed})
                    else:
                        new_parts.append(part)
                tm["content"] = new_parts

    return [*sys_work, *_sanitize_tool_sequence([*prior_work, *tail_work])]


def fit_messages_to_context(
    config: AppConfig,
    *,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    ctx_size: int | None = None,
    conv_id: str = "",
    force_compact: bool = False,
    on_progress: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    requester: Callable[..., Any] = request_json,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Ensure *messages* fit inside the model's dynamic budget with rolling SQLite summaries.

    - First calculates the real token count (via `/tokenize` when near/above threshold, else
      heuristic) against the model's actual `ctx_size` (runtime cache -> preset -> `[*]` ->
      live router/props -> GGUF).
    - Fast-path (zero extra calls): when the token count fits within `budget.max_input_tokens`
      and `force_compact` is False, returns the original messages untouched.
    - Overflow path: compacts older turns, trims bulky context if needed, and splits only when
      strictly over budget, guaranteeing the final payload fits `max_input_tokens`.
    """
    eff_ctx = (
        int(ctx_size)
        if (ctx_size and ctx_size >= 512)
        else resolve_model_ctx_size(config, model, requester=requester)
    )
    budget = compute_context_budget(eff_ctx)
    reserve_output = budget.response_tokens
    max_input_tokens = budget.max_input_tokens
    if force_compact:
        # Leave extra headroom when recovering from a server-reported context overflow
        max_input_tokens = max(512, int(max_input_tokens * 0.82))

    # Check heuristic; if near/above 78% of threshold, verify with exact /tokenize
    initial_est = estimate_messages_tokens(messages, tools=tools)
    count_source = "heuristic"
    if not force_compact and initial_est > int(max_input_tokens * 0.78) and messages:
        tok_est, count_source = count_messages_tokens(
            config, model=model, messages=messages, tools=tools, requester=requester
        )
        initial_est = max(initial_est, tok_est) if count_source == "heuristic" else tok_est
    if not force_compact and (initial_est <= max_input_tokens or not messages):
        return messages, {
            "chunked": False,
            "ctx_size": eff_ctx,
            "budget": budget.to_dict(),
            "estimated_tokens": initial_est,
            "token_source": count_source,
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

    prior_msgs, tail_msgs = _split_protected_tail(non_sys)
    last_msg = tail_msgs[-1]
    summarized_turns = 0
    rolling_saved = False

    # Fast deterministic path when recovering immediately from a live server overflow:
    # avoid slow mini-prompt round-trips that could also overflow or stall the user.
    if force_compact:
        if len(prior_msgs) > 2:
            prev_count, prev_summary = (
                get_conversation_summary(config, conv_id) if conv_id.strip() else (0, "")
            )
            keep_tail = _sanitize_tool_sequence(prior_msgs[-2:])
            if prev_summary:
                prior_msgs = [
                    {
                        "role": "system",
                        "content": (
                            "Resumen rodante del historial previo de esta conversación:\n"
                            f"{prev_summary}"
                        ),
                    },
                    *keep_tail,
                ]
            else:
                # Build an instant extractive digest of older turns so continuity is preserved
                older = prior_msgs[:-2]
                digest_lines = []
                for om in older[-8:]:
                    role_lbl = "Usuario" if om.get("role") == "user" else "Asistente"
                    snippet = " ".join(_extract_message_text(om).split())[:180]
                    if snippet:
                        digest_lines.append(f"- {role_lbl}: {snippet}")
                if digest_lines:
                    summarized_turns = len(older)
                    prior_msgs = [
                        {
                            "role": "system",
                            "content": (
                                "Resumen automático de turnos anteriores (compactado para "
                                "ajustarse a la ventana de contexto):\n" + "\n".join(digest_lines)
                            ),
                        },
                        *keep_tail,
                    ]
                else:
                    prior_msgs = keep_tail
        fitted = _enforce_hard_message_budget(
            sys_msgs, prior_msgs, tail_msgs, max_input_tokens=max_input_tokens, tools=tools
        )
        return fitted, {
            "chunked": True,
            "ctx_size": eff_ctx,
            "budget": budget.to_dict(),
            "estimated_tokens": initial_est,
            "chunks": 0,
            "summarized_turns": summarized_turns,
            "rolling_summary_saved": False,
        }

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
                    tr("Preparando contexto...", "Preparing context..."),
                )
            hist_chunks = split_text_into_chunks(
                older_blob,
                max_chunk_tokens=max(400, int(max_input_tokens * 0.55)),
                overlap_tokens=40,
            )[:4]
            for idx, hc in enumerate(hist_chunks, 1):
                if cancel_check and cancel_check():
                    break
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
        if cancel_check and cancel_check():
            break
        if on_progress:
            on_progress(
                idx,
                total_steps,
                tr("Analizando contenido extenso...", "Analyzing long content..."),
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
            # Deterministic fallback if the step returned empty
            partial_notes.append(f"### Parte {idx}/{total_steps}\n{chunk[:600]}")

    combined_notes = "\n\n".join(partial_notes)

    # Optional hierarchical reduce pass if combined notes still exceed final input budget
    overhead = estimate_messages_tokens([*sys_msgs, *prior_msgs], tools=tools)
    final_budget = max(450, max_input_tokens - overhead - estimate_tokens(instruction) - 120)
    if estimate_tokens(combined_notes) > final_budget and not (cancel_check and cancel_check()):
        if on_progress:
            on_progress(
                total_steps,
                total_steps,
                tr("Sintetizando contexto...", "Synthesizing context..."),
            )
        reduce_chunks = split_text_into_chunks(
            combined_notes,
            max_chunk_tokens=max(400, int(max_input_tokens * 0.55)),
            overlap_tokens=30,
        )[:4]
        reduced_parts: list[str] = []
        for r_idx, rc in enumerate(reduce_chunks, 1):
            if cancel_check and cancel_check():
                break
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
        f"Notas extraídas del contenido completo ({total_steps} bloques):\n\n{combined_notes}\n\n"
        "Ahora redacta la respuesta final completa, coherente y bien estructurada para el usuario. "
        "No menciones divisiones internas ni bloques al usuario."
    )

    new_last: dict[str, Any] = {"role": "user"}
    if last_images:
        new_last["content"] = [{"type": "text", "text": synthesis_text}, *last_images]
    else:
        new_last["content"] = synthesis_text

    fitted = _enforce_hard_message_budget(
        sys_msgs, prior_msgs, new_last, max_input_tokens=max_input_tokens, tools=tools
    )
    return fitted, {
        "chunked": True,
        "ctx_size": eff_ctx,
        "budget": budget.to_dict(),
        "estimated_tokens": initial_est,
        "chunks": total_steps,
        "summarized_turns": summarized_turns,
        "rolling_summary_saved": rolling_saved,
    }
