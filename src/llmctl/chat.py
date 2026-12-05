"""Interactive and piped terminal chat client with SSE streaming, vision, files, and REPL."""

from __future__ import annotations

import base64
import mimetypes
import shlex
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llmctl.attachments import AttachmentError, load_attachment_from_path
from llmctl.config import AppConfig, parse_rigor_level
from llmctl.context_budget import fit_messages_to_context
from llmctl.exporter import export_report
from llmctl.history import record_chat_turn
from llmctl.http_client import HttpError, request_json, stream_sse_json
from llmctl.i18n import tr
from llmctl.presets import list_presets
from llmctl.research import run_research_cli
from llmctl.troubleshoot import diagnose_error
from llmctl.ui import Console

_IMAGE_MIME_FALLBACKS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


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
) -> dict[str, Any]:
    """Assemble an OpenAI-compatible user message (plain string or multimodal content parts)."""
    text_parts: list[str] = []
    image_data_urls: list[str] = []
    if text.strip():
        text_parts.append(text.strip())
    for fpath in files:
        if not fpath.is_file():
            raise FileNotFoundError(
                tr("Archivo no encontrado: {path}", "File not found: {path}", path=fpath)
            )
        try:
            loaded = load_attachment_from_path(fpath, render_scanned_pdf_images=True)
        except AttachmentError:
            body = fpath.read_text(encoding="utf-8", errors="replace").rstrip()
            text_parts.append(f"[{fpath.name}]\n```\n{body}\n```")
        else:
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


def _send_turn(
    alias: str,
    messages: list[dict[str, Any]],
    config: AppConfig,
    console: Console,
    *,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    stream: bool = True,
    show_thinking: bool = True,
) -> tuple[str, str, TurnStats] | None:
    """Send one chat turn and print streaming (or complete) output."""

    def _on_ctx_progress(_step: int, _total: int, label: str) -> None:
        if not console.json_mode:
            console.info(label)

    fitted_messages, _ctx_meta = fit_messages_to_context(
        config,
        model=alias,
        messages=messages,
        on_progress=_on_ctx_progress,
        requester=request_json,
    )
    payload: dict[str, Any] = {
        "model": alias,
        "messages": fitted_messages,
        "temperature": temperature,
        "stream": stream and (not console.json_mode),
    }
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    t0 = time.monotonic()

    if not payload["stream"]:
        try:
            data = request_json(
                config.chat_completions_url,
                method="POST",
                payload=payload,
                token=config.api_key,
                timeout=300.0,
            )
        except HttpError as exc:
            console.error(str(exc))
            hint = diagnose_error(str(exc))
            if hint:
                console.hint(hint)
            return None
        elapsed = max(0.001, time.monotonic() - t0)
        choices = data.get("choices") if isinstance(data, dict) else None
        msg = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
        content = str(msg.get("content") or "")
        reasoning = str(msg.get("reasoning_content") or "")
        timings = data.get("timings", {}) if isinstance(data, dict) else {}
        pred_n = int(timings.get("predicted_n") or 0) if isinstance(timings, dict) else 0
        pred_tps = (
            float(timings.get("predicted_per_second") or 0.0) if isinstance(timings, dict) else 0.0
        )
        if console.json_mode:
            console.emit_json(
                {
                    "model": alias,
                    "content": content,
                    "reasoning_content": reasoning,
                    "timings": timings,
                }
            )
        else:
            if show_thinking and reasoning.strip():
                console.line(console.dim(f"[Thinking]\n{reasoning.strip()}\n"))
            console.line(content)
        stats = TurnStats(
            tokens=pred_n or max(1, len(content.split())),
            elapsed_s=elapsed,
            tps=pred_tps or (pred_n / elapsed if pred_n else 0.0),
        )
        return content, reasoning, stats

    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    in_thinking = False
    chunk_tokens = 0
    pred_n = 0
    pred_tps = 0.0
    try:
        for chunk in stream_sse_json(
            config.chat_completions_url,
            payload=payload,
            token=config.api_key,
            timeout=300.0,
        ):
            timings = chunk.get("timings")
            if isinstance(timings, dict):
                pred_n = int(timings.get("predicted_n") or pred_n)
                pred_tps = float(timings.get("predicted_per_second") or pred_tps)

            choices = chunk.get("choices")
            if not isinstance(choices, list) or not choices:
                continue
            delta = choices[0].get("delta")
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

            c_tok = delta.get("content")
            if isinstance(c_tok, str) and c_tok:
                if in_thinking:
                    console.stdout.write("\n\n")
                    in_thinking = False
                content_parts.append(c_tok)
                chunk_tokens += 1
                console.stdout.write(c_tok)
                console.stdout.flush()
    except HttpError as exc:
        console.error(str(exc))
        hint = diagnose_error(str(exc))
        if hint:
            console.hint(hint)
        return None
    except KeyboardInterrupt:
        console.stdout.write("\n")
        console.stdout.flush()
        elapsed = max(0.001, time.monotonic() - t0)
        tokens = pred_n or chunk_tokens
        return (
            "".join(content_parts),
            "".join(reasoning_parts),
            TurnStats(tokens=tokens, elapsed_s=elapsed, tps=pred_tps or (tokens / elapsed)),
        )

    console.stdout.write("\n")
    console.stdout.flush()
    elapsed = max(0.001, time.monotonic() - t0)
    tokens = pred_n or chunk_tokens
    stats = TurnStats(tokens=tokens, elapsed_s=elapsed, tps=pred_tps or (tokens / elapsed))
    return "".join(content_parts), "".join(reasoning_parts), stats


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
    show_thinking: bool = True,
    log_history: bool = True,
    files: Sequence[Path] = (),
    images: Sequence[Path] = (),
    stdin_text: str | None = None,
) -> int:
    """Run one-shot (prompt/pipe/files/images) or interactive multi-turn chat against *alias*."""
    piped = stdin_text
    if piped is None and not console.is_interactive():
        try:
            piped = sys.stdin.read()
        except OSError:
            piped = ""

    messages: list[dict[str, Any]] = []
    if system_prompt.strip():
        messages.append({"role": "system", "content": system_prompt.strip()})

    has_one_shot = bool(prompt.strip() or (piped is not None and piped.strip()) or files or images)
    if has_one_shot:
        try:
            user_msg = build_user_message(
                prompt,
                files=files,
                images=images,
                piped=piped or "",
            )
        except (FileNotFoundError, OSError) as exc:
            console.error(str(exc))
            return 1
        messages.append(user_msg)
        result = _send_turn(
            alias,
            messages,
            config,
            console,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
            show_thinking=show_thinking,
        )
        if result is not None and log_history:
            reply_text, _, stats = result
            record_chat_turn(
                config,
                alias=alias,
                prompt=_message_plain_text(user_msg["content"]),
                response=reply_text,
                tokens=stats.tokens,
                tps=stats.tps,
                elapsed_s=stats.elapsed_s,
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
    session = ChatSessionStats()
    pending_files: list[Path] = []
    last_research_md: str = ""
    last_research_title: str = ""

    console.header(
        tr(
            "Chat con [{alias}] ({url})",
            "Chat with [{alias}] ({url})",
            alias=active_alias,
            url=config.api_root,
        )
    )
    console.info(
        tr(
            "Comandos: /help, /attach <ruta>, /research [--rigor 1..5] [tema], "
            "/save <archivo.md|.docx>, /export <archivo.md|.docx>, /model, /stats, "
            "/think, /clear, /exit",
            "Commands: /help, /attach <path>, /research [--rigor 1..5] [topic], "
            "/save <file.md|.docx>, /export <file.md|.docx>, /model, /stats, "
            "/think, /clear, /exit",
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
                    "/attach <ruta...> (adjuntar PDF/DOCX/MD/img), "
                    "/research [--rigor 1..5] [tema] (Deep Research), "
                    "/export <ruta.md|.docx> (exportar último informe), "
                    "/save <ruta.md|.docx> (guardar chat), /model [alias], "
                    "/system <texto>, /stats, /think, /clear, /exit",
                    "/attach <path...> (attach PDF/DOCX/MD/img), "
                    "/research [--rigor 1..5] [topic] (Deep Research), "
                    "/export <path.md|.docx> (export last report), "
                    "/save <path.md|.docx> (save chat), /model [alias], "
                    "/system <text>, /stats, /think, /clear, /exit",
                )
            )
            continue
        if user_input == "/clear":
            messages = [m for m in messages if m["role"] == "system"]
            pending_files.clear()
            console.info(tr("Historial limpiado.", "Conversation history cleared."))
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
                console.ok(
                    tr(
                        "Modelo cambiado a [{alias}].",
                        "Switched active model to [{alias}].",
                        alias=active_alias,
                    )
                )
            continue
        if user_input.startswith("/save"):
            dest_raw = user_input[len("/save") :].strip() or f"chat-{active_alias}.md"
            dest = export_transcript_markdown(active_alias, messages, Path(dest_raw).expanduser())
            console.ok(
                tr(
                    "Conversación guardada en {path}",
                    "Transcript saved to {path}",
                    path=dest,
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

        if pending_files:
            try:
                user_msg = build_user_message(user_input, files=tuple(pending_files))
            except (FileNotFoundError, OSError) as exc:
                console.error(str(exc))
                continue
            pending_files.clear()
            messages.append(user_msg)
        else:
            messages.append({"role": "user", "content": user_input})
        result = _send_turn(
            active_alias,
            messages,
            config,
            console,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
            show_thinking=thinking_enabled,
        )
        if result is None:
            messages.pop()
            continue
        content, _, turn_stats = result
        session.turns += 1
        session.total_tokens += turn_stats.tokens
        session.last = turn_stats
        if log_history:
            record_chat_turn(
                config,
                alias=active_alias,
                prompt=user_input,
                response=content,
                tokens=turn_stats.tokens,
                tps=turn_stats.tps,
                elapsed_s=turn_stats.elapsed_s,
            )
        if content:
            messages.append({"role": "assistant", "content": content})
