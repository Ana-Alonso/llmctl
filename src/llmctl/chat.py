"""Interactive and piped terminal chat client with SSE streaming, vision, files, and REPL."""

from __future__ import annotations

import base64
import json
import mimetypes
import shlex
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llmctl.attachments import AttachmentError, load_attachment_from_path
from llmctl.cli_workspace import resolve_project_ref
from llmctl.config import AppConfig, parse_rigor_level
from llmctl.context_budget import fit_messages_to_context
from llmctl.context_paths import (
    extract_at_path_tokens,
    load_cli_path_spec,
    load_path_as_attachments,
)
from llmctl.exporter import export_report
from llmctl.history import build_project_context_prompt, record_chat_turn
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
from llmctl.troubleshoot import diagnose_error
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
    workspace_agent: WorkspaceAgentSession | None = None,
    workspace_ctx: HostNodeContext | None = None,
) -> tuple[str, str, TurnStats] | None:
    """Send one chat turn (supporting @node routing, workspace agent tools, and MCP tools)."""
    host_ctx, infer_cfg, infer_alias = detect_host_node_context(
        config,
        alias,
        workspace_root=workspace_agent.workspace_root if workspace_agent is not None else None,
    )
    eff_ctx = workspace_ctx or host_ctx
    turn_messages, mcp_tools, mcp_dispatch, all_mcp_by_name = _run_cli_mcp_slash_if_matched(
        config, messages=messages
    )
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

    fitted_messages, _ctx_meta = fit_messages_to_context(
        infer_cfg,
        model=infer_alias,
        messages=turn_messages,
        tools=mcp_tools or None,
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
            fitted_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "name": fn_name,
                    "content": tool_out[:12_000],
                }
            )

    if not use_stream:
        for round_idx in range(max_rounds):
            payload: dict[str, Any] = {
                "model": infer_alias,
                "messages": fitted_messages,
                "temperature": temperature,
                "stream": False,
            }
            if max_tokens is not None:
                payload["max_tokens"] = max_tokens
            if mcp_tools and round_idx < max_rounds - 1:
                payload["tools"] = mcp_tools
                payload["tool_choice"] = "auto"
            try:
                data = request_json(
                    infer_cfg.chat_completions_url,
                    method="POST",
                    payload=payload,
                    token=infer_cfg.api_key,
                    timeout=300.0,
                )
            except HttpError as exc:
                console.error(str(exc))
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
            content = str(msg.get("content") or "")
            reasoning = str(msg.get("reasoning_content") or "")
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
                console.line(content)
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
        payload = {
            "model": infer_alias,
            "messages": fitted_messages,
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if mcp_tools and round_idx < max_rounds - 1:
            payload["tools"] = mcp_tools
            payload["tool_choice"] = "auto"

        round_content: list[str] = []
        tc_acc: dict[int, dict[str, Any]] = {}
        in_thinking = False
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

                c_tok = delta.get("content")
                if isinstance(c_tok, str) and c_tok:
                    if in_thinking:
                        console.stdout.write("\n\n")
                        in_thinking = False
                    round_content.append(c_tok)
                    content_parts.append(c_tok)
                    chunk_tokens += 1
                    console.stdout.write(c_tok)
                    console.stdout.flush()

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
    if project_ref.strip():
        proj = resolve_project_ref(config, project_ref)
        if proj is None:
            console.error(
                tr("Proyecto no encontrado: {p}", "Project not found: {p}", p=project_ref)
            )
            return 1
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
        result = _send_turn(
            alias,
            messages,
            config,
            console,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
            show_thinking=show_thinking,
            workspace_agent=oneshot_agent,
            workspace_ctx=host_ctx,
        )
        if result is not None and effective_log:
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
                    "/system <texto>, /stats, /think, /clear, /exit",
                    "/learn [[cat]] <fact> (save to user memory), "
                    "/<mcp> <query> (invoke MCP connector), "
                    "/attach <path...> (attach PDF/DOCX/MD/img), "
                    "/research [--rigor 1..5] [topic] (Deep Research), "
                    "/export <path.md|.docx>, /save <path.md|.docx>, /model [alias], "
                    "/system <text>, /stats, /think, /clear, /exit",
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
            workspace_agent=ws_agent if ws_enabled else None,
            workspace_ctx=host_ctx,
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
        if content:
            messages.append({"role": "assistant", "content": content})
