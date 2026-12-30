"""Interactive and piped terminal chat client with SSE streaming, vision, files, and REPL."""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import shlex
import shutil
import sys
import textwrap
import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llmctl import context_budget as _ctx_budget
from llmctl.assistant_tools import (
    PROJECT_LOOKUP_FN,
    WEB_SEARCH_FN,
    build_pasted_urls_context,
    build_project_and_web_tools,
    build_skills_catalog_prompt,
    execute_builtin_assistant_tool,
    should_enable_web_search_tool,
    try_handle_direct_skill_install,
)
from llmctl.attachments import AttachmentError, load_attachment_from_path
from llmctl.cli_workspace import resolve_project_ref
from llmctl.config import AppConfig, parse_rigor_level
from llmctl.context_budget import (
    fit_messages_to_context,
    fit_tools_to_context,
)
from llmctl.context_paths import (
    extract_at_path_tokens,
    load_cli_path_spec,
    load_path_as_attachments,
)
from llmctl.exporter import export_report
from llmctl.history import (
    build_project_context_prompt,
    record_chat_turn,
    save_web_conversation,
)
from llmctl.http_client import HttpError, request_json, stream_sse_json
from llmctl.i18n import tr
from llmctl.mcp_client import (
    SEARCH_TOOLS_FN_NAME,
    McpError,
    build_openai_tools_from_mcps,
    call_mcp_tool,
    execute_search_tools_call,
    load_mcp_servers,
    parse_slash_mcp_command,
    route_mcp_tools,
)
from llmctl.nodes import InferenceNode, load_nodes
from llmctl.presets import list_presets
from llmctl.research import run_research_cli
from llmctl.skills import expand_skill_slash_command
from llmctl.troubleshoot import diagnose_error, simplify_error_message
from llmctl.ui import Console
from llmctl.user_context import (
    add_user_fact,
    build_user_context_prompt,
    learn_from_exchange,
    parse_learn_command,
)
from llmctl.workspace_agent import (
    WORKSPACE_TOOL_NAMES,
    HostNodeContext,
    WorkspaceAgentSession,
    build_workspace_agent_system_prompt,
    build_workspace_agent_tools,
    detect_host_node_context,
)

_IMAGE_MIME_FALLBACKS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

_THINK_OPEN_TAGS = ("<think>", "<thinking>")
_THINK_CLOSE_TAGS = ("</think>", "</thinking>")
_THINK_BLOCK_RE = re.compile(r"<(think|thinking)\b[^>]*>(.*?)</\1>", re.IGNORECASE | re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_HR_RE = re.compile(r"^\s*([-*_])\1{2,}\s*$")


def strip_inline_think_blocks(text: str) -> tuple[str, str]:
    """Extract inline `<think>...</think>` blocks, returning `(visible, extracted_thinking)`."""
    if not text:
        return "", ""
    extracted: list[str] = []

    def _collect(match: re.Match[str]) -> str:
        body = match.group(2).strip()
        if body:
            extracted.append(body)
        return ""

    cleaned = _THINK_BLOCK_RE.sub(_collect, text)
    # Also strip any unclosed trailing `<think>...` block cleanly
    lower = cleaned.lower()
    for tag in _THINK_OPEN_TAGS:
        pos = lower.find(tag)
        if pos != -1:
            tail = cleaned[pos + len(tag) :].strip()
            if tail:
                extracted.append(tail)
            cleaned = cleaned[:pos]
            break
    return cleaned.strip(), "\n\n".join(extracted)


class _ThinkingStreamFilter:
    """Incrementally separate inline `<think>...</think>` tags from streamed answer text."""

    def __init__(self) -> None:
        self._buf = ""
        self.in_think = False
        self._close_tag = "</think>"

    def feed(self, chunk: str) -> tuple[str, str]:
        if not chunk:
            return "", ""
        self._buf += chunk
        vis_out: list[str] = []
        th_out: list[str] = []

        while self._buf:
            low = self._buf.lower()
            if self.in_think:
                idx = low.find(self._close_tag)
                if idx != -1:
                    th_out.append(self._buf[:idx])
                    self._buf = self._buf[idx + len(self._close_tag) :]
                    self.in_think = False
                    # Swallow immediate leading newlines right after </think>
                    self._buf = self._buf.lstrip("\r\n")
                    continue
                keep = len(self._close_tag) - 1
                if len(self._buf) > keep:
                    th_out.append(self._buf[:-keep])
                    self._buf = self._buf[-keep:]
                break

            # Not inside <think>: search for earliest open tag
            found_pos = -1
            found_tag = ""
            for tag in _THINK_OPEN_TAGS:
                p = low.find(tag)
                if p != -1 and (found_pos == -1 or p < found_pos):
                    found_pos = p
                    found_tag = tag
            if found_pos != -1:
                if found_pos > 0:
                    vis_out.append(self._buf[:found_pos])
                self._buf = self._buf[found_pos + len(found_tag) :]
                self.in_think = True
                self._close_tag = "</thinking>" if found_tag == "<thinking>" else "</think>"
                continue

            # Keep potential partial prefix of `<think>` / `<thinking>` at buffer end
            max_keep = max(len(t) for t in _THINK_OPEN_TAGS) - 1
            lt = self._buf.rfind("<")
            if lt != -1 and len(self._buf) - lt <= max_keep:
                tail_low = low[lt:]
                if any(t.startswith(tail_low) for t in _THINK_OPEN_TAGS):
                    if lt > 0:
                        vis_out.append(self._buf[:lt])
                        self._buf = self._buf[lt:]
                    break
            vis_out.append(self._buf)
            self._buf = ""

        return "".join(vis_out), "".join(th_out)

    def flush(self) -> tuple[str, str]:
        if not self._buf:
            return "", ""
        rem = self._buf
        self._buf = ""
        if self.in_think:
            return "", rem
        return rem, ""


class _ThinkingSpinner:
    """Animated single-line terminal spinner shown while waiting or reasoning."""

    def __init__(self, console: Console, *, enabled: bool = True) -> None:
        self._console = console
        self._enabled = (
            enabled
            and not console.json_mode
            and not console.quiet
            and bool(getattr(console.stdout, "isatty", lambda: False)())
        )
        self._label = tr("Generando...", "Generating...")
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._started_at = 0.0
        self._active = False

    def start(self, label: str | None = None) -> None:
        if not self._enabled:
            return
        with self._lock:
            if label:
                self._label = label
            if self._active:
                return
            self._active = True
            self._started_at = time.monotonic()
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def set_label(self, label: str) -> None:
        with self._lock:
            self._label = label

    def _run(self) -> None:
        frames = (
            ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
            if self._console.unicode
            else ("|", "/", "-", "\\")
        )
        idx = 0
        while not self._stop.is_set():
            with self._lock:
                lbl = self._label
                elapsed = max(0.0, time.monotonic() - self._started_at)
            frame = frames[idx % len(frames)]
            idx += 1
            msg = f"  {self._console.cyan(frame)} {self._console.dim(f'{lbl} ({elapsed:.1f} s)')}"
            try:
                self._console.stdout.write(f"\r\x1b[2K{msg}")
                self._console.stdout.flush()
            except OSError:
                break
            self._stop.wait(0.1)

    def stop(self) -> None:
        with self._lock:
            if not self._active:
                return
            self._active = False
            self._stop.set()
            thr = self._thread
            self._thread = None
        if thr is not None:
            thr.join(timeout=0.3)
        try:
            self._console.stdout.write("\r\x1b[2K")
            self._console.stdout.flush()
        except OSError:
            pass


def _format_inline_md(text: str, console: Console) -> str:
    """Format inline Markdown (`code`, **bold**, *italic*, [label](url)) for terminal output."""
    text = _LINK_RE.sub(lambda m: f"{console.bold(m.group(1))} ({console.dim(m.group(2))})", text)
    text = _INLINE_CODE_RE.sub(lambda m: console.cyan(m.group(1)), text)
    text = _BOLD_RE.sub(lambda m: console.bold(m.group(1)), text)
    text = _ITALIC_RE.sub(lambda m: console.dim(m.group(1)), text)
    return text


def render_terminal_markdown(
    text: str,
    console: Console,
    *,
    width: int | None = None,
) -> str:
    """Render Markdown cleanly for terminal display (zero external dependencies)."""
    term_w = width or min(100, max(56, shutil.get_terminal_size((96, 24)).columns - 2))
    out_lines: list[str] = []
    in_code = False
    vbar = "│" if console.unicode else "|"
    tl = "┌─" if console.unicode else "+-"
    bl = "└" if console.unicode else "+"
    hbar = "─" if console.unicode else "-"
    bullet_ch = "•" if console.unicode else "-"

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```"):
            if not in_code:
                lang = stripped[3:].strip() or "code"
                out_lines.append(console.dim(f"  {tl} {lang}"))
                in_code = True
            else:
                out_lines.append(console.dim(f"  {bl}{hbar * min(36, max(12, term_w - 6))}"))
                in_code = False
            continue

        if in_code:
            out_lines.append(f"  {console.dim(vbar)} {console.cyan(raw_line)}")
            continue

        if not stripped:
            out_lines.append("")
            continue

        if _HR_RE.match(raw_line):
            out_lines.append(console.dim(hbar * min(48, term_w)))
            continue

        hm = _HEADING_RE.match(raw_line)
        if hm:
            lvl = len(hm.group(1))
            title = _format_inline_md(hm.group(2).strip(), console)
            if lvl <= 2:
                out_lines.append(console.bold(console.cyan(title)))
            else:
                out_lines.append(console.bold(title))
            continue

        bm = _BULLET_RE.match(raw_line)
        if bm:
            indent = " " * len(bm.group(1))
            body = _format_inline_md(bm.group(2).strip(), console)
            wrapped = textwrap.wrap(
                body,
                width=max(30, term_w - len(indent) - 4),
                break_long_words=False,
                break_on_hyphens=False,
            ) or [""]
            out_lines.append(f"{indent}  {console.cyan(bullet_ch)} {wrapped[0]}")
            out_lines.extend(f"{indent}    {cont}" for cont in wrapped[1:])
            continue

        formatted = _format_inline_md(raw_line, console)
        if len(raw_line) > term_w and not raw_line.startswith((" ", "\t", "|")):
            wrapped = textwrap.wrap(
                formatted,
                width=term_w,
                break_long_words=False,
                break_on_hyphens=False,
            )
            out_lines.extend(wrapped or [formatted])
        else:
            out_lines.append(formatted)

    if in_code:
        out_lines.append(console.dim(f"  {bl}{hbar * min(36, max(12, term_w - 6))}"))
    return "\n".join(out_lines)


class _TerminalMarkdownStreamer:
    """Stream tokens to terminal with line-buffered Markdown formatting on TTY, raw on pipes."""

    def __init__(self, console: Console) -> None:
        self._console = console
        self._pretty = bool(getattr(console.stdout, "isatty", lambda: False)())
        self._line_buf = ""
        self._in_code = False
        self._width = min(100, max(56, shutil.get_terminal_size((96, 24)).columns - 2))
        self.wrote_any = False

    def _emit_line(self, line: str, *, trailing_nl: bool = True) -> None:
        if not self._pretty:
            self._console.stdout.write(line + ("\n" if trailing_nl else ""))
            self._console.stdout.flush()
            self.wrote_any = True
            return
        stripped = line.strip()
        vbar = "│" if self._console.unicode else "|"
        tl = "┌─" if self._console.unicode else "+-"
        bl = "└" if self._console.unicode else "+"
        hbar = "─" if self._console.unicode else "-"
        if stripped.startswith("```"):
            if not self._in_code:
                lang = stripped[3:].strip() or "code"
                rendered = self._console.dim(f"  {tl} {lang}")
                self._in_code = True
            else:
                rendered = self._console.dim(f"  {bl}{hbar * min(36, max(12, self._width - 6))}")
                self._in_code = False
        elif self._in_code:
            rendered = f"  {self._console.dim(vbar)} {self._console.cyan(line)}"
        else:
            rendered = render_terminal_markdown(line, self._console, width=self._width)
        self._console.stdout.write(rendered + ("\n" if trailing_nl else ""))
        self._console.stdout.flush()
        self.wrote_any = True

    def feed(self, text: str) -> None:
        if not text:
            return
        if not self._pretty:
            self._console.stdout.write(text)
            self._console.stdout.flush()
            self.wrote_any = True
            return
        self._line_buf += text
        while "\n" in self._line_buf:
            line, self._line_buf = self._line_buf.split("\n", 1)
            self._emit_line(line, trailing_nl=True)

    def flush(self) -> None:
        if self._line_buf:
            self._emit_line(self._line_buf, trailing_nl=False)
            self._line_buf = ""
        if self._pretty and self._in_code:
            bl = "└" if self._console.unicode else "+"
            hbar = "─" if self._console.unicode else "-"
            self._console.stdout.write(
                "\n" + self._console.dim(f"  {bl}{hbar * min(36, max(12, self._width - 6))}")
            )
            self._console.stdout.flush()
            self._in_code = False


@dataclass
class TurnStats:
    """Latency and token metrics captured from a single assistant response."""

    tokens: int = 0
    elapsed_s: float = 0.0
    tps: float = 0.0


@dataclass
class ChatSessionStats:
    """Cumulative metrics tracked during an interactive chat session."""

    turns: int = 0
    total_tokens: int = 0
    last: TurnStats | None = None


def encode_image_data_url(path: Path) -> str:
    """Read an image file and return a base64 `data:<mime>;base64,...` URI."""
    if not path.is_file():
        raise FileNotFoundError(
            tr("Imagen no encontrada: {path}", "Image file not found: {path}", path=path)
        )
    mime = _IMAGE_MIME_FALLBACKS.get(path.suffix.lower())
    if not mime:
        guessed, _ = mimetypes.guess_type(path.name)
        mime = guessed if guessed and guessed.startswith("image/") else "image/png"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def build_user_message(
    text: str,
    *,
    files: Sequence[Path] = (),
    images: Sequence[Path] = (),
    piped: str = "",
    nodes: Sequence[InferenceNode] = (),
) -> dict[str, Any]:
    """Assemble an OpenAI-compatible user message (supporting @path, folders, and mixed paths)."""
    text_parts: list[str] = []
    image_data_urls: list[str] = []
    at_paths, cleaned_text = extract_at_path_tokens(text)
    body_text = cleaned_text if at_paths else text.strip()
    if body_text:
        text_parts.append(body_text)

    for fpath in files:
        exp = fpath.expanduser()
        if not exp.exists():
            raise FileNotFoundError(
                tr("Archivo o carpeta no encontrada: {path}", "Path not found: {path}", path=fpath)
            )
        try:
            loaded = (
                load_path_as_attachments(str(exp), render_scanned_pdf_images=True)
                if exp.is_dir()
                else load_attachment_from_path(exp, render_scanned_pdf_images=True)
            )
        except AttachmentError:
            if exp.is_dir():
                raise
            body = exp.read_text(encoding="utf-8", errors="replace").rstrip()
            text_parts.append(f"[{exp.name}]\n```\n{body}\n```")
        else:
            for att in loaded:
                if att.kind == "image" and att.data_url:
                    image_data_urls.append(att.data_url)
                elif att.text:
                    text_parts.append(f"[{att.name}]\n```\n{att.text.rstrip()}\n```")

    for spec in at_paths:
        loaded = load_cli_path_spec(spec, nodes=nodes)
        for att in loaded:
            if att.kind == "image" and att.data_url:
                image_data_urls.append(att.data_url)
            elif att.text:
                text_parts.append(f"[{att.name}]\n```\n{att.text.rstrip()}\n```")
    if piped.strip():
        text_parts.append(f"```\n{piped.rstrip()}\n```")

    image_data_urls.extend(encode_image_data_url(img_path) for img_path in images)

    combined = "\n\n".join(text_parts)
    if not image_data_urls:
        return {"role": "user", "content": combined}

    content_items: list[dict[str, Any]] = []
    if combined:
        content_items.append({"type": "text", "text": combined})
    else:
        content_items.append(
            {
                "type": "text",
                "text": tr("Describe esta imagen.", "Describe this image."),
            }
        )
    content_items.extend(
        {"type": "image_url", "image_url": {"url": data_url}} for data_url in image_data_urls
    )
    return {"role": "user", "content": content_items}


def _message_plain_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
            elif item.get("type") == "image_url":
                parts.append("[image]")
        return "\n".join(p for p in parts if p)
    return str(content)


def export_transcript_markdown(
    alias: str, messages: Sequence[dict[str, Any]], destination: Path
) -> Path:
    """Save the chat transcript to *destination* as clean Markdown or Word (.docx)."""
    lines = [f"# Chat with `{alias}`", ""]
    for msg in messages:
        role = str(msg.get("role") or "user").capitalize()
        text = _message_plain_text(msg.get("content", "")).strip()
        lines.append(f"## {role}")
        lines.append("")
        lines.append(text)
        lines.append("")
    md_text = "\n".join(lines)
    return export_report(md_text, destination, title=f"Chat with {alias}")


def _handle_cli_learn(
    config: AppConfig,
    console: Console,
    *,
    alias: str,
    raw_input: str,
    messages: list[dict[str, Any]],
) -> bool:
    """Handle `/learn [text]` in terminal chat; return True if handled."""
    is_learn, category, fact_text = parse_learn_command(raw_input)
    if not is_learn:
        return False
    if fact_text:
        saved = add_user_fact(config, fact_text, category=category)
        if saved is None:
            console.warn(
                tr(
                    "Ese recuerdo ya existía en tu memoria personal.",
                    "That fact already exists in your user memory.",
                )
            )
        else:
            console.ok(
                tr(
                    "Guardado en tu memoria personal ([{cat}]): {txt}",
                    "Saved to your user memory ([{cat}]): {txt}",
                    cat=saved.category,
                    txt=saved.text,
                )
            )
        return True

    last_user = ""
    last_asst = ""
    for m in reversed(messages):
        role = m.get("role")
        if role == "assistant" and not last_asst:
            last_asst = _message_plain_text(m.get("content", ""))
        elif role == "user" and not last_user:
            last_user = _message_plain_text(m.get("content", ""))
        if last_user and last_asst:
            break
    if not last_user:
        console.info(
            tr(
                "Uso: /learn <hecho sobre ti>  o  /learn [preferencia|perfil|tecnologia] <hecho> "
                "(o escribe /learn tras chatear para extraer contexto de la conversación).",
                "Usage: /learn <fact about you>  or  /learn [preferencia|perfil|tecnologia] <fact> "
                "(or run /learn after chatting to extract context from the conversation).",
            )
        )
        return True
    console.info(
        tr("Analizando la conversación para guardar recuerdos...", "Learning from chat...")
    )
    added = learn_from_exchange(
        config, model=alias, user_message=last_user, assistant_message=last_asst
    )
    if not added:
        console.info(
            tr(
                "No se detectaron datos duraderos nuevos en los últimos turnos.",
                "No new durable user facts detected in the recent turns.",
            )
        )
    else:
        for f in added:
            console.ok(f"[{f.category}] {f.text}")
    return True


def _run_cli_mcp_slash_if_matched(
    config: AppConfig,
    *,
    messages: list[dict[str, Any]],
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, tuple[Any, str]],
    dict[str, dict[str, Any]],
]:
    """If the last user message invokes `/<mcp>`, strip prefix and route scoped tools."""
    if not messages or messages[-1].get("role") != "user":
        return messages, [], {}, {}
    raw_txt = _message_plain_text(messages[-1].get("content", ""))
    if not raw_txt.strip().startswith("/"):
        return messages, [], {}, {}
    servers = load_mcp_servers(config)
    srv, tool_name, rest = parse_slash_mcp_command(raw_txt, servers)
    if srv is None:
        return messages, [], {}, {}

    updated = [dict(m) for m in messages]
    if isinstance(updated[-1].get("content"), str):
        updated[-1]["content"] = rest or f"Usa {srv.name}"
    all_by_name: dict[str, dict[str, Any]] = {}
    catalog_hint = ""
    if tool_name:
        tools, dispatch = build_openai_tools_from_mcps([srv])
        tools = [
            t
            for t in tools
            if dispatch.get(str((t.get("function") or {}).get("name") or ""), (None, ""))[1]
            == tool_name
        ]
    else:
        tools, dispatch, all_by_name, catalog_hint = route_mcp_tools(
            [srv], rest or raw_txt, direct_limit=16, top_k=10
        )
    hint = (
        f"El usuario invocó el conector MCP «{srv.name}». Tienes acceso a sus herramientas "
        "disponibles: decide cuáles necesitas llamar para responder con datos reales."
        + (f"\n\n{catalog_hint}" if catalog_hint else "")
    )
    if updated and updated[0].get("role") == "system":
        updated[0]["content"] = f"{updated[0]['content']}\n\n{hint}"
    else:
        updated.insert(0, {"role": "system", "content": hint})
    return updated, tools, dispatch, all_by_name


VALID_REASONING_EFFORTS: frozenset[str] = frozenset({"low", "medium", "high"})


def normalize_reasoning_effort(raw: str | None) -> str:
    """Normalize reasoning effort to ``''`` (auto) or ``'low' | 'medium' | 'high'``."""
    clean = (raw or "").strip().lower()
    if clean in {"", "auto", "default", "none"}:
        return ""
    aliases = {"bajo": "low", "medio": "medium", "alto": "high"}
    mapped = aliases.get(clean, clean)
    if mapped not in VALID_REASONING_EFFORTS:
        raise ValueError(
            tr(
                "Nivel de razonamiento inválido '{val}'. Usa: auto, low, medium o high.",
                "Invalid reasoning effort '{val}'. Use: auto, low, medium, or high.",
                val=raw,
            )
        )
    return mapped


def _send_turn(
    alias: str,
    messages: list[dict[str, Any]],
    config: AppConfig,
    console: Console,
    *,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    stream: bool = True,
    show_thinking: bool = False,
    reasoning_effort: str = "",
    workspace_agent: WorkspaceAgentSession | None = None,
    workspace_ctx: HostNodeContext | None = None,
    project_id: str = "",
    exclude_conv_id: str = "",
) -> tuple[str, str, TurnStats] | None:
    """Send one chat turn (with @node routing, workspace, project/web, and MCP tools)."""
    host_ctx, infer_cfg, infer_alias = detect_host_node_context(
        config,
        alias,
        workspace_root=workspace_agent.workspace_root if workspace_agent is not None else None,
    )
    eff_ctx = workspace_ctx or host_ctx
    turn_messages, mcp_tools, mcp_dispatch, all_mcp_by_name = _run_cli_mcp_slash_if_matched(
        config, messages=messages
    )
    if turn_messages:
        last_plain = ""
        last_user_idx = -1
        for idx_m in range(len(turn_messages) - 1, -1, -1):
            if turn_messages[idx_m].get("role") == "user":
                last_user_idx = idx_m
                last_plain = _message_plain_text(turn_messages[idx_m].get("content"))
                break
        if last_user_idx >= 0 and last_plain.startswith("/"):
            matched_sk, sk_sys, sk_prompt = expand_skill_slash_command(
                config.skills_dir, last_plain
            )
            if matched_sk is not None:
                turn_messages = [dict(m) for m in turn_messages]
                if isinstance(turn_messages[last_user_idx].get("content"), str):
                    turn_messages[last_user_idx]["content"] = sk_prompt
                if turn_messages and turn_messages[0].get("role") == "system":
                    turn_messages[0]["content"] = f"{turn_messages[0]['content']}\n\n{sk_sys}"
                else:
                    turn_messages.insert(0, {"role": "system", "content": sk_sys})
            else:
                from llmctl.slash_commands import expand_custom_slash_command

                matched_custom, expanded_prompt = expand_custom_slash_command(config, last_plain)
                if matched_custom is not None:
                    turn_messages = [dict(m) for m in turn_messages]
                    if isinstance(turn_messages[last_user_idx].get("content"), str):
                        turn_messages[last_user_idx]["content"] = expanded_prompt
        if last_plain:
            handled_sk, sk_reply = try_handle_direct_skill_install(
                config, last_plain, messages=turn_messages
            )
            if handled_sk:
                if not console.json_mode:
                    console.info(sk_reply)
                return sk_reply, "", TurnStats()
            if "http://" in last_plain or "https://" in last_plain:
                url_ctx, _url_meta = build_pasted_urls_context(last_plain)
                if url_ctx:
                    turn_messages = [dict(m) for m in turn_messages]
                    if turn_messages and turn_messages[0].get("role") == "system":
                        turn_messages[0]["content"] = f"{turn_messages[0]['content']}\n\n{url_ctx}"
                    else:
                        turn_messages.insert(0, {"role": "system", "content": url_ctx})
            skills_cat = build_skills_catalog_prompt(
                config.skills_dir,
                user_text=last_plain,
                include_fallback_bodies=True,
            )
            if skills_cat:
                turn_messages = [dict(m) for m in turn_messages]
                if turn_messages and turn_messages[0].get("role") == "system":
                    turn_messages[0]["content"] = f"{turn_messages[0]['content']}\n\n{skills_cat}"
                else:
                    turn_messages.insert(0, {"role": "system", "content": skills_cat})
    native_proj_web_names: set[str] = set()
    if should_enable_web_search_tool(turn_messages, project_id=project_id):
        existing_names = {
            str((t.get("function") or {}).get("name") or "")
            for t in mcp_tools
            if isinstance(t, dict)
        }
        for nt in build_project_and_web_tools(project_id=project_id):
            n_name = str((nt.get("function") or {}).get("name") or "")
            if n_name and n_name not in existing_names:
                mcp_tools.append(nt)
                native_proj_web_names.add(n_name)
    if workspace_agent is not None:
        ws_prompt = build_workspace_agent_system_prompt(eff_ctx)
        turn_messages = [dict(m) for m in turn_messages]
        if turn_messages and turn_messages[0].get("role") == "system":
            if "Modo Workspace CLI" not in str(turn_messages[0].get("content") or ""):
                turn_messages[0]["content"] = f"{turn_messages[0]['content']}\n\n{ws_prompt}"
        else:
            turn_messages.insert(0, {"role": "system", "content": ws_prompt})
        mcp_tools = [*build_workspace_agent_tools(), *mcp_tools]

    def _on_ctx_progress(_step: int, _total: int, label: str) -> None:
        if not console.json_mode:
            console.info(label)

    from llmctl.caveman import apply_caveman_to_messages

    turn_messages = apply_caveman_to_messages(turn_messages, config.caveman)
    chat_ctx = _ctx_budget.resolve_model_ctx_size(infer_cfg, infer_alias, requester=request_json)
    if mcp_tools:
        mcp_tools = fit_tools_to_context(mcp_tools, chat_ctx)

    fitted_messages, _ctx_meta = fit_messages_to_context(
        infer_cfg,
        model=infer_alias,
        messages=turn_messages,
        tools=mcp_tools or None,
        ctx_size=chat_ctx,
        on_progress=_on_ctx_progress,
        requester=request_json,
    )

    use_stream = stream and (not console.json_mode)
    max_rounds = (10 if workspace_agent is not None else 4) if mcp_tools else 1
    t0 = time.monotonic()

    def _dispatch_tool_calls(tcalls: list[dict[str, Any]]) -> None:
        for tc in tcalls:
            if not isinstance(tc, dict):
                continue
            tc_id = str(tc.get("id") or "call_1")
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name") or "")
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except (json.JSONDecodeError, TypeError, ValueError):
                parsed_args = {}
            if fn_name in WORKSPACE_TOOL_NAMES and workspace_agent is not None:
                tool_out = workspace_agent.execute_tool(fn_name, parsed_args)
            elif fn_name in native_proj_web_names or fn_name in {PROJECT_LOOKUP_FN, WEB_SEARCH_FN}:
                tool_out = execute_builtin_assistant_tool(
                    config,
                    fn_name,
                    parsed_args,
                    default_model=alias,
                    project_id=project_id,
                    exclude_conv_id=exclude_conv_id,
                )
            elif fn_name == SEARCH_TOOLS_FN_NAME:
                tool_out = execute_search_tools_call(
                    str(parsed_args.get("query") or ""),
                    all_mcp_by_name,
                    mcp_tools,
                    limit=int(parsed_args.get("limit") or 8),
                )
            else:
                target_pair = mcp_dispatch.get(fn_name)
                if not target_pair:
                    tool_out = json.dumps({"error": f"Unknown tool: {fn_name}"})
                else:
                    srv_obj, real_name = target_pair
                    if not console.json_mode:
                        console.info(f"MCP {srv_obj.name} · {real_name}...")
                    try:
                        tool_out = call_mcp_tool(srv_obj, real_name, parsed_args)
                    except McpError as mexc:
                        tool_out = json.dumps({"error": str(mexc)})
            from llmctl.turn_engine import clip_tool_result

            fitted_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "name": fn_name,
                    "content": clip_tool_result(tool_out, ctx_size=chat_ctx),
                }
            )

    if not use_stream:
        from llmctl.turn_engine import ContextOverflowController

        for round_idx in range(max_rounds):
            payload: dict[str, Any] = {
                "model": infer_alias,
                "messages": fitted_messages,
                "temperature": temperature,
                "stream": False,
            }
            data: Any = None
            ctrl_ns = ContextOverflowController(
                ctx_size=chat_ctx,
                tools=mcp_tools,
                tools_enabled=bool(mcp_tools and round_idx < max_rounds - 1),
            )
            while True:
                payload = {
                    "model": infer_alias,
                    "messages": fitted_messages,
                    "temperature": temperature,
                    "stream": False,
                }
                if max_tokens is not None:
                    payload["max_tokens"] = max_tokens
                if reasoning_effort in VALID_REASONING_EFFORTS:
                    payload["reasoning_effort"] = reasoning_effort
                if ctrl_ns.tools_enabled and ctrl_ns.tools:
                    payload["tools"] = ctrl_ns.tools
                    payload["tool_choice"] = "auto"
                try:
                    data = request_json(
                        infer_cfg.chat_completions_url,
                        method="POST",
                        payload=payload,
                        token=infer_cfg.api_key,
                        timeout=300.0,
                    )
                    break
                except HttpError as exc:
                    recovered, fitted_messages = ctrl_ns.recover(
                        str(exc),
                        config=infer_cfg,
                        model=infer_alias,
                        messages=fitted_messages,
                        requester=request_json,
                    )
                    if recovered:
                        chat_ctx = ctrl_ns.ctx_size
                        mcp_tools = ctrl_ns.tools
                        continue
                    console.error(simplify_error_message(str(exc)))
                    hint = diagnose_error(str(exc))
                    if hint:
                        console.hint(hint)
                    return None
            choices = data.get("choices") if isinstance(data, dict) else None
            msg = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
            tcalls = msg.get("tool_calls") or []
            if mcp_tools and isinstance(tcalls, list) and tcalls and round_idx < max_rounds - 1:
                fitted_messages.append(
                    {
                        "role": "assistant",
                        "content": str(msg.get("content") or ""),
                        "tool_calls": tcalls,
                    }
                )
                _dispatch_tool_calls(tcalls)
                continue
            elapsed = max(0.001, time.monotonic() - t0)
            raw_content = str(msg.get("content") or "")
            raw_reasoning = str(msg.get("reasoning_content") or "")
            vis_content, inline_think = strip_inline_think_blocks(raw_content)
            reasoning = "\n\n".join(p for p in (raw_reasoning.strip(), inline_think) if p)
            content = vis_content
            if not content.strip() and reasoning.strip():
                content = (
                    "⚠️ El modelo completó el razonamiento sin emitir respuesta visible. "
                    "Reformula o vuelve a intentarlo."
                )
            timings = data.get("timings", {}) if isinstance(data, dict) else {}
            pred_n = int(timings.get("predicted_n") or 0) if isinstance(timings, dict) else 0
            pred_tps = (
                float(timings.get("predicted_per_second") or 0.0)
                if isinstance(timings, dict)
                else 0.0
            )
            if console.json_mode:
                out_json: dict[str, Any] = {
                    "model": alias,
                    "content": content,
                    "reasoning_content": reasoning,
                    "timings": timings,
                }
                if workspace_agent is not None:
                    out_json["host_context"] = eff_ctx.to_dict()
                console.emit_json(out_json)
            else:
                if show_thinking and reasoning.strip():
                    console.line(console.dim(f"[Thinking]\n{reasoning.strip()}\n"))
                is_tty = bool(getattr(console.stdout, "isatty", lambda: False)())
                console.line(render_terminal_markdown(content, console) if is_tty else content)
            stats = TurnStats(
                tokens=pred_n or max(1, len(content.split())),
                elapsed_s=elapsed,
                tps=pred_tps or (pred_n / elapsed if pred_n else 0.0),
            )
            return content, reasoning, stats
        return None

    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    chunk_tokens = 0
    pred_n = 0
    pred_tps = 0.0
    for round_idx in range(max_rounds):
        include_tools_st = bool(mcp_tools and round_idx < max_rounds - 1)
        ctx_retries_left = 3
        while True:
            payload = {
                "model": infer_alias,
                "messages": fitted_messages,
                "temperature": temperature,
                "stream": True,
            }
            if max_tokens is not None:
                payload["max_tokens"] = max_tokens
            if reasoning_effort in VALID_REASONING_EFFORTS:
                payload["reasoning_effort"] = reasoning_effort
            if include_tools_st:
                payload["tools"] = mcp_tools
                payload["tool_choice"] = "auto"

            round_content: list[str] = []
            tc_acc: dict[int, dict[str, Any]] = {}
            in_thinking = False
            think_filter = _ThinkingStreamFilter()
            md_streamer = _TerminalMarkdownStreamer(console)
            spinner = _ThinkingSpinner(console, enabled=not show_thinking)
            spinner.start(tr("Conectando...", "Connecting..."))
            try:
                for chunk in stream_sse_json(
                    infer_cfg.chat_completions_url,
                    payload=payload,
                    token=infer_cfg.api_key,
                    timeout=300.0,
                ):
                    timings = chunk.get("timings")
                    if isinstance(timings, dict):
                        pred_n = int(timings.get("predicted_n") or pred_n)
                        pred_tps = float(timings.get("predicted_per_second") or pred_tps)

                    choices = chunk.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    delta = choices[0].get("delta") or choices[0].get("message")
                    if not isinstance(delta, dict):
                        continue

                    r_tok = delta.get("reasoning_content")
                    if isinstance(r_tok, str) and r_tok:
                        reasoning_parts.append(r_tok)
                        chunk_tokens += 1
                        if show_thinking:
                            if not in_thinking:
                                console.stdout.write(console.dim("[Thinking] "))
                                in_thinking = True
                            console.stdout.write(console.dim(r_tok))
                            console.stdout.flush()
                        else:
                            spinner.set_label(tr("Pensando...", "Thinking..."))

                    c_tok = delta.get("content")
                    if isinstance(c_tok, str) and c_tok:
                        vis_part, inline_th = think_filter.feed(c_tok)
                        if inline_th:
                            reasoning_parts.append(inline_th)
                            chunk_tokens += 1
                            if show_thinking:
                                if not in_thinking:
                                    console.stdout.write(console.dim("[Thinking] "))
                                    in_thinking = True
                                console.stdout.write(console.dim(inline_th))
                                console.stdout.flush()
                            else:
                                spinner.set_label(tr("Pensando...", "Thinking..."))
                        if vis_part:
                            spinner.stop()
                            if in_thinking:
                                console.stdout.write("\n\n")
                                in_thinking = False
                            round_content.append(vis_part)
                            content_parts.append(vis_part)
                            chunk_tokens += 1
                            md_streamer.feed(vis_part)

                    tc_deltas = delta.get("tool_calls")
                    if isinstance(tc_deltas, list):
                        for tc_d in tc_deltas:
                            if not isinstance(tc_d, dict):
                                continue
                            idx = int(tc_d.get("index", 0))
                            entry = tc_acc.setdefault(
                                idx,
                                {
                                    "id": f"call_{idx}",
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                },
                            )
                            if tc_d.get("id"):
                                entry["id"] = str(tc_d["id"])
                            fn_d = tc_d.get("function")
                            if isinstance(fn_d, dict):
                                if fn_d.get("name"):
                                    entry["function"]["name"] += str(fn_d["name"])
                                if fn_d.get("arguments"):
                                    entry["function"]["arguments"] += str(fn_d["arguments"])
                rem_vis, rem_th = think_filter.flush()
                if rem_th:
                    reasoning_parts.append(rem_th)
                    if show_thinking:
                        console.stdout.write(console.dim(rem_th))
                        console.stdout.flush()
                if rem_vis:
                    spinner.stop()
                    if in_thinking:
                        console.stdout.write("\n\n")
                        in_thinking = False
                    round_content.append(rem_vis)
                    content_parts.append(rem_vis)
                    md_streamer.feed(rem_vis)
                md_streamer.flush()
                break
            except HttpError as exc:
                spinner.stop()
                md_streamer.flush()
                if not round_content and ctx_retries_left > 0:
                    from llmctl.turn_engine import ContextOverflowController

                    ctrl = ContextOverflowController(
                        ctx_size=chat_ctx,
                        tools=mcp_tools,
                        tools_enabled=include_tools_st,
                        max_retries=3,
                        retries_used=3 - ctx_retries_left,
                    )
                    recovered, fitted_messages = ctrl.recover(
                        str(exc),
                        config=infer_cfg,
                        model=infer_alias,
                        messages=fitted_messages,
                        requester=request_json,
                    )
                    if recovered:
                        chat_ctx = ctrl.ctx_size
                        mcp_tools = ctrl.tools
                        include_tools_st = ctrl.tools_enabled
                        ctx_retries_left = ctrl.max_retries - ctrl.retries_used
                        continue
                if content_parts:
                    console.stdout.write("\n")
                    console.stdout.flush()
                    console.warn(
                        tr(
                            "La llamada se cortó antes de terminar ({err}).",
                            "Stream cut off before completion ({err}).",
                            err=simplify_error_message(str(exc)),
                        )
                    )
                else:
                    console.error(simplify_error_message(str(exc)))
                    hint = diagnose_error(str(exc))
                    if hint:
                        console.hint(hint)
                return None
            except (TimeoutError, OSError) as exc:
                spinner.stop()
                md_streamer.flush()
                if content_parts:
                    console.stdout.write("\n")
                    console.stdout.flush()
                console.error(
                    tr(
                        "Se cortó la conexión con el servidor durante la respuesta ({err}).",
                        "Connection to the server was interrupted during the response ({err}).",
                        err=exc,
                    )
                )
                console.hint(
                    tr(
                        "Comprueba que el servidor siga activo: 'llmctl status' o 'llmctl logs'.",
                        "Check that the server is running: 'llmctl status' or 'llmctl logs'.",
                    )
                )
                return None
            except KeyboardInterrupt:
                spinner.stop()
                md_streamer.flush()
                if not content_parts:
                    console.warn(
                        tr(
                            "Consulta cancelada por el usuario antes de recibir respuesta.",
                            "Request cancelled by user before receiving a response.",
                        )
                    )
                else:
                    console.stdout.write("\n")
                    console.stdout.flush()
                elapsed = max(0.001, time.monotonic() - t0)
                tokens = pred_n or chunk_tokens
                return (
                    "".join(content_parts),
                    "".join(reasoning_parts),
                    TurnStats(tokens=tokens, elapsed_s=elapsed, tps=pred_tps or (tokens / elapsed)),
                )
            finally:
                spinner.stop()

        tcalls = [
            tc_acc[i]
            for i in sorted(tc_acc)
            if str(tc_acc[i]["function"].get("name") or "").strip()
        ]
        if mcp_tools and tcalls and round_idx < max_rounds - 1:
            if in_thinking or round_content:
                console.stdout.write("\n")
                console.stdout.flush()
            fitted_messages.append(
                {
                    "role": "assistant",
                    "content": "".join(round_content),
                    "tool_calls": tcalls,
                }
            )
            _dispatch_tool_calls(tcalls)
            continue
        break

    final_content = "".join(content_parts)
    final_reasoning = "".join(reasoning_parts)
    if not final_content.strip():
        if final_reasoning.strip():
            fallback_msg = tr(
                "El modelo completó el razonamiento sin emitir una respuesta visible "
                "(reintenta con --max-tokens más alto o usa --show-thinking para verlo).",
                "The model finished reasoning without emitting a visible answer "
                "(retry with a higher --max-tokens or pass --show-thinking to inspect it).",
            )
            console.warn(fallback_msg)
            final_content = fallback_msg
        else:
            empty_msg = tr(
                "No se recibió respuesta del servidor (la llamada terminó vacía o se cortó). "
                "Revisa 'llmctl status' y 'llmctl logs'.",
                "No response was received from the server (the stream ended empty or was cut). "
                "Check 'llmctl status' and 'llmctl logs'.",
            )
            console.error(empty_msg)
            return None
    else:
        console.stdout.write("\n")
        console.stdout.flush()
    elapsed = max(0.001, time.monotonic() - t0)
    tokens = pred_n or chunk_tokens
    stats = TurnStats(tokens=tokens, elapsed_s=elapsed, tps=pred_tps or (tokens / elapsed))
    return final_content, final_reasoning, stats


def run_chat(
    alias: str,
    config: AppConfig,
    console: Console,
    *,
    prompt: str = "",
    system_prompt: str = "",
    temperature: float = 0.7,
    max_tokens: int | None = None,
    stream: bool = True,
    show_thinking: bool = False,
    reasoning_effort: str = "",
    log_history: bool = True,
    ephemeral: bool = False,
    project_ref: str = "",
    files: Sequence[Path] = (),
    images: Sequence[Path] = (),
    stdin_text: str | None = None,
    workspace_mode: bool | None = None,
    workspace_dir: Path | None = None,
    auto_approve: bool = False,
) -> int:
    """Run one-shot or interactive chat with workspace coding-agent and node detection."""
    from llmctl.users import config_for_user, get_active_cli_user_id

    active_uid = get_active_cli_user_id(config)
    if active_uid != "default":
        config = config_for_user(config, active_uid)
    piped = stdin_text
    if piped is None and not console.is_interactive():
        try:
            piped = sys.stdin.read()
        except OSError:
            piped = ""

    ws_root = (workspace_dir or Path.cwd()).expanduser().resolve()
    if not ws_root.is_dir():
        console.error(
            tr(
                "Directorio de trabajo no encontrado: {p}",
                "Workspace directory not found: {p}",
                p=ws_root,
            )
        )
        return 1

    host_ctx, _, _ = detect_host_node_context(config, alias, workspace_root=ws_root)
    effective_log = log_history and not ephemeral
    sys_blocks: list[str] = []
    if system_prompt.strip():
        sys_blocks.append(system_prompt.strip())
    active_project_id = ""
    cli_project_conv_id = ""
    cli_project_messages: list[dict[str, Any]] = []
    if project_ref.strip():
        proj = resolve_project_ref(config, project_ref)
        if proj is None:
            console.error(
                tr("Proyecto no encontrado: {p}", "Project not found: {p}", p=project_ref)
            )
            return 1
        active_project_id = proj.id
        cli_project_conv_id = f"cli_{uuid.uuid4().hex[:12]}"
        proj_ctx = build_project_context_prompt(config, proj.id)
        if proj_ctx:
            sys_blocks.append(proj_ctx)
    if not ephemeral:
        user_ctx = build_user_context_prompt(config)
        if user_ctx:
            sys_blocks.append(user_ctx)

    messages: list[dict[str, Any]] = []
    if sys_blocks:
        messages.append({"role": "system", "content": "\n\n".join(sys_blocks)})

    has_one_shot = bool(prompt.strip() or (piped is not None and piped.strip()) or files or images)
    if has_one_shot:
        if (
            prompt.strip()
            and not (piped and piped.strip())
            and not files
            and not images
            and _handle_cli_learn(
                config, console, alias=alias, raw_input=prompt.strip(), messages=messages
            )
        ):
            return 0
        try:
            user_msg = build_user_message(
                prompt,
                files=files,
                images=images,
                piped=piped or "",
                nodes=load_nodes(config),
            )
        except (FileNotFoundError, OSError, AttachmentError) as exc:
            console.error(str(exc))
            return 1
        messages.append(user_msg)
        oneshot_ws_enabled = bool(workspace_mode or workspace_dir is not None)
        oneshot_agent = (
            WorkspaceAgentSession(
                workspace_root=ws_root,
                auto_approve=auto_approve,
                interactive=console.is_interactive(),
                on_status=(None if console.json_mode else console.info),
            )
            if oneshot_ws_enabled
            else None
        )
        try:
            eff_reasoning = normalize_reasoning_effort(reasoning_effort)
        except ValueError as exc:
            console.error(str(exc))
            return 1
        result = _send_turn(
            alias,
            messages,
            config,
            console,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
            show_thinking=show_thinking,
            reasoning_effort=eff_reasoning,
            workspace_agent=oneshot_agent,
            workspace_ctx=host_ctx,
            project_id=active_project_id,
            exclude_conv_id=cli_project_conv_id,
        )
        if result is not None and effective_log:
            reply_text, _, stats = result
            plain_prompt = _message_plain_text(user_msg["content"])
            record_chat_turn(
                config,
                alias=alias,
                prompt=plain_prompt,
                response=reply_text,
                tokens=stats.tokens,
                tps=stats.tps,
                elapsed_s=stats.elapsed_s,
            )
            if active_project_id:
                cli_project_messages.append({"role": "user", "content": plain_prompt})
                cli_project_messages.append({"role": "assistant", "content": reply_text})
                save_web_conversation(
                    config,
                    conv_id=cli_project_conv_id,
                    title=(plain_prompt.splitlines()[0][:64] if plain_prompt else "CLI chat"),
                    model=alias,
                    messages=cli_project_messages,
                    project_id=active_project_id,
                )
        return 0 if result is not None else 1

    if not console.is_interactive():
        console.error(
            tr(
                "Proporciona un prompt o entrada por pipe cuando no haya TTY.",
                "Provide a prompt or piped stdin when running without a TTY.",
            )
        )
        return 1

    active_alias = alias
    thinking_enabled = show_thinking
    try:
        active_reasoning = normalize_reasoning_effort(reasoning_effort)
    except ValueError as exc:
        console.error(str(exc))
        return 1
    ws_enabled = True if workspace_mode is None else bool(workspace_mode)
    ws_agent = WorkspaceAgentSession(
        workspace_root=ws_root,
        auto_approve=auto_approve,
        interactive=True,
        on_status=console.info,
    )
    session = ChatSessionStats()
    pending_files: list[Path] = []
    last_research_md: str = ""
    last_research_title: str = ""

    from llmctl import __version__

    console.banner(__version__, host_ctx.banner_summary())
    console.header(
        tr(
            "Chat con [{alias}] ({url})",
            "Chat with [{alias}] ({url})",
            alias=active_alias,
            url=host_ctx.inference_url,
        )
    )
    console.info(host_ctx.banner_summary())
    ws_badge = (
        tr(
            "Modo Workspace CLI ACTIVO (lectura/edición de archivos en el directorio actual · "
            "auto-aprobar: {ap}). Usa /ws off para desactivar.",
            "CLI Workspace Mode ON (read/edit files in current directory · "
            "auto-approve: {ap}). Use /ws off to disable.",
            ap="ON" if ws_agent.auto_approve else "OFF",
        )
        if ws_enabled
        else tr(
            "Modo Workspace CLI desactivado (usa /ws on para activarlo).",
            "CLI Workspace Mode OFF (/ws on).",
        )
    )
    console.info(ws_badge)
    console.info(
        tr(
            "Comandos: /ws [on|off], /approve [on|off], /cd <dir>, @ruta, "
            "/learn, /<mcp>, /model, /help, /exit",
            "Commands: /ws [on|off], /approve [on|off], /cd <dir>, @path, "
            "/learn, /<mcp>, /model, /help, /exit",
        )
    )

    while True:
        try:
            user_input = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            console.line("")
            return 0

        if not user_input:
            continue
        if user_input in {"/exit", "/quit", ":q"}:
            return 0
        if user_input == "/help":
            console.info(
                tr(
                    "/learn [[cat]] <hecho> (guardar en memoria personal), "
                    "/<mcp> <consulta> (invocar conector MCP), "
                    "/attach <ruta...> (adjuntar PDF/DOCX/MD/img), "
                    "/research [--rigor 1..5] [tema] (Deep Research), "
                    "/export <ruta.md|.docx>, /save <ruta.md|.docx>, /model [alias], "
                    "/reasoning [auto|low|medium|high], /system <texto>, /stats, /think, "
                    "/clear, /exit",
                    "/learn [[cat]] <fact> (save to user memory), "
                    "/<mcp> <query> (invoke MCP connector), "
                    "/attach <path...> (attach PDF/DOCX/MD/img), "
                    "/research [--rigor 1..5] [topic] (Deep Research), "
                    "/export <path.md|.docx>, /save <path.md|.docx>, /model [alias], "
                    "/reasoning [auto|low|medium|high], /system <text>, /stats, /think, "
                    "/clear, /exit",
                )
            )
            continue
        if _handle_cli_learn(
            config, console, alias=active_alias, raw_input=user_input, messages=messages
        ):
            continue
        if user_input == "/clear":
            messages = [m for m in messages if m["role"] == "system"]
            pending_files.clear()
            console.info(tr("Historial limpiado.", "Conversation history cleared."))
            continue
        from llmctl.caveman import parse_caveman_slash_command
        from llmctl.config import set_config_caveman

        cave_match, cave_level, cave_err = parse_caveman_slash_command(user_input)
        if cave_match:
            if cave_err:
                console.warn(cave_err)
            else:
                target_lvl = (
                    ("off" if config.caveman != "off" else "full")
                    if cave_level == "__toggle__"
                    else str(cave_level or "off")
                )
                config.caveman = set_config_caveman(config.config_file, target_lvl)
                console.ok(f"Modo Caveman: {config.caveman}")
            continue
        if user_input == "/attach" or user_input.startswith("/attach "):
            raw_paths = user_input[len("/attach") :].strip()
            if not raw_paths:
                if pending_files:
                    console.info(
                        tr(
                            "Adjuntos en cola: {items}",
                            "Queued attachments: {items}",
                            items=", ".join(p.name for p in pending_files),
                        )
                    )
                else:
                    console.info(
                        tr("Uso: /attach <ruta1> [ruta2 ...]", "Usage: /attach <path1> [path2 ...]")
                    )
                continue
            try:
                parts = shlex.split(raw_paths)
            except ValueError:
                parts = raw_paths.split()
            for item in parts:
                p = Path(item).expanduser()
                if not p.exists():
                    console.error(
                        tr("Archivo no encontrado: {path}", "File not found: {path}", path=p)
                    )
                else:
                    pending_files.append(p)
                    console.ok(tr("Adjuntado: {name}", "Attached: {name}", name=p.name))
            continue
        if user_input == "/research" or user_input.startswith("/research "):
            arg_str = user_input[len("/research") :].strip()
            rigor_override: int | None = None
            local_only_flag = False
            topic_tokens: list[str] = []
            try:
                tokens = shlex.split(arg_str) if arg_str else []
            except ValueError:
                tokens = arg_str.split()
            i = 0
            while i < len(tokens):
                tok = tokens[i]
                if tok == "--rigor" and i + 1 < len(tokens):
                    rigor_override = parse_rigor_level(tokens[i + 1])
                    i += 2
                elif tok.startswith("--rigor="):
                    rigor_override = parse_rigor_level(tok.split("=", 1)[1])
                    i += 1
                elif tok == "--local-only":
                    local_only_flag = True
                    i += 1
                else:
                    topic_tokens.append(tok)
                    i += 1
            res_topic = " ".join(topic_tokens).strip()
            report = run_research_cli(
                active_alias,
                res_topic,
                config,
                console,
                files=tuple(pending_files),
                rigor_level=rigor_override,
                local_only=local_only_flag,
            )
            if report is not None:
                pending_files.clear()
                last_research_md = report.markdown
                last_research_title = report.plan.title
                messages.append({"role": "user", "content": f"[Deep Research] {report.topic}"})
                messages.append({"role": "assistant", "content": report.markdown})
                console.info(
                    tr(
                        "Puedes exportar este informe con `/export informe.docx` o "
                        "`/export informe.md`, o hacer preguntas de seguimiento aquí.",
                        "You can export this report with `/export report.docx` or "
                        "`/export report.md`, or ask follow-up questions here.",
                    )
                )
            continue
        if user_input.startswith("/export"):
            dest_raw = user_input[len("/export") :].strip() or f"research-{active_alias}.docx"
            if not last_research_md:
                console.warn(
                    tr(
                        "No hay ningún informe de Deep Research en esta sesión. "
                        "Usa `/save` para el chat.",
                        "No Deep Research report in this session yet. "
                        "Use `/save` for chat history.",
                    )
                )
                continue
            try:
                dest = export_report(
                    last_research_md, Path(dest_raw).expanduser(), title=last_research_title
                )
                console.ok(tr("Informe exportado a {path}", "Report exported to {path}", path=dest))
            except (ValueError, OSError) as exc:
                console.error(str(exc))
            continue
        if user_input == "/think":
            thinking_enabled = not thinking_enabled
            state_lbl = tr("visible", "visible") if thinking_enabled else tr("oculto", "hidden")
            console.info(
                tr(
                    "Razonamiento [Thinking]: {state}.",
                    "[Thinking] trace: {state}.",
                    state=state_lbl,
                )
            )
            continue
        if user_input == "/stats":
            approx_chars = sum(len(_message_plain_text(m.get("content", ""))) for m in messages)
            approx_ctx_tokens = approx_chars // 4
            if session.last:
                console.info(
                    tr(
                        "Modelo: {model} | Turnos: {turns} | "
                        "Último: {ltok} tok ({tps:.1f} tok/s, {el:.1f}s) | "
                        "Total: {tot} tok | Contexto est.: ~{ctx} tok",
                        "Model: {model} | Turns: {turns} | "
                        "Last: {ltok} tok ({tps:.1f} tok/s, {el:.1f}s) | "
                        "Total: {tot} tok | Est. context: ~{ctx} tok",
                        model=active_alias,
                        turns=session.turns,
                        ltok=session.last.tokens,
                        tps=session.last.tps,
                        el=session.last.elapsed_s,
                        tot=session.total_tokens,
                        ctx=approx_ctx_tokens,
                    )
                )
            else:
                console.info(
                    tr(
                        "Modelo: {model} | Sin turnos completados aún.",
                        "Model: {model} | No completed turns yet.",
                        model=active_alias,
                    )
                )
            continue
        if user_input in {"/ws", "/workspace"} or user_input.startswith(("/ws ", "/workspace ")):
            arg = user_input.split(None, 1)[1].strip().lower() if " " in user_input else ""
            if arg in {"on", "1", "true"}:
                ws_enabled = True
            elif arg in {"off", "0", "false"}:
                ws_enabled = False
            host_ctx, _, _ = detect_host_node_context(
                config, active_alias, workspace_root=ws_agent.workspace_root
            )
            console.info(
                f"Workspace: {'ON' if ws_enabled else 'OFF'} · "
                f"Auto-aprobar: {'ON' if ws_agent.auto_approve else 'OFF'} · "
                f"{host_ctx.banner_summary()}"
            )
            continue
        if user_input == "/approve" or user_input.startswith("/approve "):
            arg = user_input[len("/approve") :].strip().lower()
            if arg in {"on", "1", "true"}:
                ws_agent.auto_approve = True
            elif arg in {"off", "0", "false"}:
                ws_agent.auto_approve = False
            else:
                ws_agent.auto_approve = not ws_agent.auto_approve
            console.info(
                tr(
                    "Auto-aprobar cambios en archivos: {st}.",
                    "Auto-approve file edits: {st}.",
                    st="ON" if ws_agent.auto_approve else "OFF",
                )
            )
            continue
        if user_input == "/cd" or user_input.startswith("/cd "):
            raw_dir = user_input[len("/cd") :].strip()
            if not raw_dir:
                console.info(f"Directorio de trabajo actual: {ws_agent.workspace_root}")
                continue
            cand = Path(raw_dir).expanduser()
            next_dir = (cand if cand.is_absolute() else ws_agent.workspace_root / cand).resolve()
            if not next_dir.is_dir():
                console.error(f"Directorio no encontrado: {next_dir}")
                continue
            ws_agent.workspace_root = next_dir
            host_ctx, _, _ = detect_host_node_context(
                config, active_alias, workspace_root=ws_agent.workspace_root
            )
            console.ok(f"Directorio cambiado: {host_ctx.banner_summary()}")
            continue
        if user_input == "/model" or user_input.startswith("/model "):
            target = user_input[len("/model") :].strip()
            if not target:
                names = [p.name for p in list_presets(config.models_ini)]
                console.info(
                    tr(
                        "Modelo actual: {cur} | Presets: {avail}",
                        "Active model: {cur} | Presets: {avail}",
                        cur=active_alias,
                        avail=", ".join(names) if names else "-",
                    )
                )
            else:
                active_alias = target
                host_ctx, _, _ = detect_host_node_context(
                    config, active_alias, workspace_root=ws_agent.workspace_root
                )
                console.ok(
                    tr(
                        "Modelo cambiado a [{alias}] ({summary}).",
                        "Switched active model to [{alias}] ({summary}).",
                        alias=active_alias,
                        summary=host_ctx.banner_summary(),
                    )
                )
            continue
        if user_input == "/save" or user_input.startswith("/save "):
            dest_raw = user_input[len("/save") :].strip() or f"chat-{active_alias}.md"
            try:
                dest = export_transcript_markdown(
                    active_alias, messages, Path(dest_raw).expanduser()
                )
            except (OSError, ValueError) as exc:
                console.error(str(exc))
            else:
                console.ok(
                    tr(
                        "Conversación guardada en {path}",
                        "Transcript saved to {path}",
                        path=dest,
                    )
                )
            continue
        if user_input.startswith("/reasoning"):
            arg_r = user_input[len("/reasoning") :].strip()
            if not arg_r:
                cur_lbl = active_reasoning or "auto"
                console.info(
                    tr(
                        "Nivel de razonamiento actual: {lvl} (usa /reasoning auto|low|medium|high)",
                        "Current reasoning effort: {lvl} (use /reasoning auto|low|medium|high)",
                        lvl=cur_lbl,
                    )
                )
            else:
                try:
                    active_reasoning = normalize_reasoning_effort(arg_r)
                except ValueError as exc:
                    console.error(str(exc))
                else:
                    console.ok(
                        tr(
                            "Nivel de razonamiento cambiado a: {lvl}",
                            "Reasoning effort set to: {lvl}",
                            lvl=active_reasoning or "auto",
                        )
                    )
            continue
        if user_input.startswith("/system "):
            new_sys = user_input[len("/system ") :].strip()
            messages = [m for m in messages if m["role"] != "system"]
            if new_sys:
                messages.insert(0, {"role": "system", "content": new_sys})
            console.info(tr("Prompt de sistema actualizado.", "System prompt updated."))
            continue

        try:
            user_msg = build_user_message(
                user_input,
                files=tuple(pending_files),
                nodes=load_nodes(config),
            )
        except (FileNotFoundError, OSError, AttachmentError) as exc:
            console.error(str(exc))
            continue
        pending_files.clear()
        messages.append(user_msg)
        result = _send_turn(
            active_alias,
            messages,
            config,
            console,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
            show_thinking=thinking_enabled,
            reasoning_effort=active_reasoning,
            workspace_agent=ws_agent if ws_enabled else None,
            workspace_ctx=host_ctx,
            project_id=active_project_id,
            exclude_conv_id=cli_project_conv_id,
        )
        if result is None:
            messages.pop()
            continue
        content, _, turn_stats = result
        session.turns += 1
        session.total_tokens += turn_stats.tokens
        session.last = turn_stats
        if effective_log:
            record_chat_turn(
                config,
                alias=active_alias,
                prompt=user_input,
                response=content,
                tokens=turn_stats.tokens,
                tps=turn_stats.tps,
                elapsed_s=turn_stats.elapsed_s,
            )
            if active_project_id:
                cli_project_messages.append({"role": "user", "content": user_input})
                cli_project_messages.append({"role": "assistant", "content": content})
                first_title = str(
                    cli_project_messages[0].get("content") or "CLI chat"
                ).splitlines()[0][:64]
                save_web_conversation(
                    config,
                    conv_id=cli_project_conv_id,
                    title=first_title,
                    model=active_alias,
                    messages=cli_project_messages,
                    project_id=active_project_id,
                )
        if content:
            messages.append({"role": "assistant", "content": content})
