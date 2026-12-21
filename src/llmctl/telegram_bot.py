"""Zero-dependency Telegram Assistant Bot ("Modo Google Mini") for llmctl.

Listens via Telegram Bot API long-polling (`getUpdates`) strictly for messages
from the configured `telegram_chat_id`, verifies live that the server/device
hosting `llmctl` is active (returning a clear error otherwise), and executes
either instant commands (`/status`, `/models`, `/load`, `/unload`, `/tasks`,
`/mcps`, `/help`) or natural-language commands via the local LLM with built-in
assistant tools (create scheduled tasks & MCPs) and routed MCP tools.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from llmctl.assistant_tools import (
    BUILTIN_ASSISTANT_FN_NAMES,
    assistant_tools_system_hint,
    build_builtin_assistant_tools,
    build_project_and_web_tools,
    execute_builtin_assistant_tool,
)
from llmctl.config import AppConfig
from llmctl.context_budget import (
    fit_messages_to_context,
    parse_ctx_overflow_error,
    record_runtime_ctx_size,
    resolve_model_ctx_size,
)
from llmctl.history import (
    build_project_context_prompt,
    get_project,
    get_web_conversation,
    list_projects,
    save_web_conversation,
)
from llmctl.http_client import HttpError, check_json_endpoint, default_headers, request_json
from llmctl.mcp_client import (
    SEARCH_TOOLS_FN_NAME,
    McpError,
    call_mcp_tool,
    execute_search_tools_call,
    load_mcp_servers,
    route_mcp_tools,
)
from llmctl.nodes import collect_hybrid_models, resolve_inference_target
from llmctl.notifications import load_notification_settings, publish_live_event, send_telegram_reply
from llmctl.scheduler import format_clock_context, list_scheduled_tasks
from llmctl.service.base import list_router_models, load_model_via_api, unload_model_via_api
from llmctl.skills import expand_skill_slash_command
from llmctl.slash_commands import expand_custom_slash_command, load_custom_slash_commands
from llmctl.user_context import build_user_context_prompt
from llmctl.users import config_for_user, list_users

_THINK_RE = re.compile(
    r"<(?:think|thought|thinking|reasoning)>[\s\S]*?</(?:think|thought|thinking|reasoning)>\s*"
    r"|<\|channel>thought[\s\S]*?<channel\|>\s*"
    r"|<\|thought\|>[\s\S]*?<\|/thought\|>\s*",
    re.IGNORECASE,
)
_ORPHAN_THINK_RE = re.compile(r"^[\s\S]*?</(?:think|thought|thinking|reasoning)>\s*", re.IGNORECASE)
_BOT_TOKEN_RE = re.compile(r"^[0-9]{5,15}:[A-Za-z0-9_-]{20,80}$")

TELEGRAM_BOT_COMMANDS: list[dict[str, str]] = [
    {"command": "status", "description": "Ver estado del servidor, reloj y modelo activo"},
    {"command": "models", "description": "Listar modelos disponibles"},
    {"command": "load", "description": "Cargar un modelo en VRAM (/load alias)"},
    {"command": "unload", "description": "Descargar modelos de VRAM"},
    {"command": "project", "description": "Ver o cambiar el proyecto activo (/project nombre|off)"},
    {"command": "tasks", "description": "Listar tareas programadas"},
    {"command": "mcps", "description": "Listar conectores MCP"},
    {"command": "nueva", "description": "Empezar una conversación limpia en Telegram"},
    {"command": "help", "description": "Mostrar guía de uso y ejemplos"},
]

_ACTIVE_DAEMON_LOCK = threading.Lock()
_ACTIVE_DAEMON: TelegramAssistantDaemon | None = None


def _telegram_thread_path(config: AppConfig) -> Path:
    return config.state_dir / "telegram_thread.json"


def _telegram_project_path(config: AppConfig) -> Path:
    return config.state_dir / "telegram_project.json"


def load_active_telegram_project_id(config: AppConfig) -> str:
    """Return the active project ID pinned to Telegram conversations, or empty string."""
    path = _telegram_project_path(config)
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return str(data.get("project_id") or "").strip() if isinstance(data, dict) else ""
    except (OSError, json.JSONDecodeError):
        return ""


def save_active_telegram_project_id(config: AppConfig, project_id: str) -> None:
    """Persist or clear the active project ID for Telegram conversations."""
    path = _telegram_project_path(config)
    clean = project_id.strip()
    if not clean:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
        return
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"project_id": clean}, ensure_ascii=False), encoding="utf-8")


def _load_active_telegram_conv_id(config: AppConfig) -> str:
    path = _telegram_thread_path(config)
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return str(data.get("conv_id") or "").strip() if isinstance(data, dict) else ""
    except (OSError, json.JSONDecodeError):
        return ""


def _save_active_telegram_conv_id(config: AppConfig, conv_id: str) -> None:
    path = _telegram_thread_path(config)
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"conv_id": conv_id.strip()}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )


def reset_telegram_conversation(config: AppConfig) -> None:
    """Detach the active Telegram thread so the next message starts a fresh synced conversation."""
    path = _telegram_thread_path(config)
    with contextlib.suppress(OSError):
        if path.is_file():
            path.unlink()


def load_telegram_conversation_history(config: AppConfig) -> tuple[str, list[dict[str, str]]]:
    """Load the persisted Telegram conversation turns from history.py (up to last 12 turns)."""
    conv_id = _load_active_telegram_conv_id(config)
    if not conv_id:
        return "", []
    conv = get_web_conversation(config, conv_id)
    if conv is None:
        return "", []
    turns: list[dict[str, str]] = []
    for msg in conv.messages[-12:]:
        role = str(msg.get("role") or "")
        content = str(msg.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            turns.append({"role": role, "content": content})
    return conv.id, turns


def append_telegram_conversation_turn(
    config: AppConfig,
    *,
    model: str,
    user_text: str,
    assistant_text: str,
) -> str:
    """Persist one Telegram Q&A exchange to history.py and broadcast live sync to Web UI."""
    conv_id = _load_active_telegram_conv_id(config)
    existing = get_web_conversation(config, conv_id) if conv_id else None
    msgs: list[dict[str, Any]] = list(existing.messages) if existing is not None else []
    msgs.append({"role": "user", "content": user_text})
    msgs.append({"role": "assistant", "content": assistant_text, "model": model})
    title = existing.title if existing is not None else f"Telegram · {user_text[:48]}"
    active_pid = (
        existing.project_id
        if existing is not None and existing.project_id
        else load_active_telegram_project_id(config)
    )
    saved = save_web_conversation(
        config,
        conv_id=existing.id if existing is not None else None,
        title=title,
        model=model,
        messages=msgs,
        project_id=active_pid,
    )
    _save_active_telegram_conv_id(config, saved.id)
    sd = config.state_dir
    tg_uid = (
        sd.parent.name if (sd.name == "state" and sd.parent.parent.name == "users") else "default"
    )
    publish_live_event("conversations_updated", user_id=tg_uid, source="telegram", conv_id=saved.id)
    return saved.id


def _strip_think_tags(text: str) -> str:
    cleaned = _THINK_RE.sub("", text)
    cleaned = _ORPHAN_THINK_RE.sub("", cleaned)
    return cleaned.strip()


def _telegram_api_base(bot_token: str) -> str:
    tok = bot_token.strip()
    if not _BOT_TOKEN_RE.match(tok):
        raise ValueError("Invalid Telegram bot token format")
    return f"https://api.telegram.org/bot{tok}"


def check_llmctl_host_active(
    config: AppConfig,
    *,
    timeout: float = 3.0,
) -> tuple[bool, dict[str, Any]]:
    """Verify live that `llama-server` or at least one hybrid `@node` is active."""
    ok, _body = check_json_endpoint(
        config.health_url,
        token=config.api_key,
        timeout=timeout,
    )
    host_label = socket.gethostname() or "servidor"
    hybrid_aliases: list[str] = []
    with contextlib.suppress(Exception):
        hybrid_entries, _ = collect_hybrid_models(config, timeout=min(1.5, timeout))
        hybrid_aliases = [
            str(entry.get("alias") or "")
            for entry in hybrid_entries
            if isinstance(entry, dict) and entry.get("alias")
        ]

    if not ok and not hybrid_aliases:
        return False, {
            "active": False,
            "local_active": False,
            "host": host_label,
            "endpoint": config.api_root,
            "loaded_models": [],
            "available_models": [],
            "hybrid_models": [],
            "error": (
                "El servidor o dispositivo donde vive llmctl no está activo "
                "o no responde en este momento."
            ),
        }

    loaded: list[str] = []
    available: list[str] = []
    if ok:
        _ok_m, rows = list_router_models(config, timeout=max(2.0, timeout))
        loaded = [
            str(r.get("id") or "")
            for r in rows
            if str(r.get("status") or "").lower() == "loaded" and r.get("id")
        ]
        available = [str(r.get("id") or "") for r in rows if r.get("id")]
    for h_alias in hybrid_aliases:
        if h_alias not in available:
            available.append(h_alias)
    return True, {
        "active": True,
        "local_active": ok,
        "host": host_label,
        "endpoint": config.api_root,
        "loaded_models": loaded,
        "available_models": available,
        "hybrid_models": hybrid_aliases,
    }


def _offline_error_reply(info: dict[str, Any]) -> str:
    detail = str(info.get("error") or "").strip()
    extra = f"\n{detail}" if detail else ""
    return (
        "❌ **Error: servidor llmctl no activo**\n"
        f"El servidor o dispositivo donde vive `llmctl` no está activo o no responde.{extra}\n\n"
        "Comprueba que el equipo esté encendido y ejecuta `llmctl start`."
    )


def _status_header(info: dict[str, Any]) -> str:
    loaded = info.get("loaded_models") or []
    hybrid = info.get("hybrid_models") or []
    if loaded:
        return f"🟢 **Servidor llmctl activo** · Modelo: `{loaded[0]}`"
    if hybrid and not info.get("local_active", True):
        return f"🟢 **Servidor llmctl activo (híbrido)** · Nodo: `{hybrid[0]}`"
    return "🟢 **Servidor llmctl activo** · Sin modelo en VRAM"


def _format_help_reply(info: dict[str, Any]) -> str:
    return (
        f"{_status_header(info)}\n\n"
        "**Modo asistente (tipo Google Mini)**\n"
        "Puedes escribir o dictar por voz cualquier orden natural, por ejemplo:\n"
        "• _«Recuérdame mañana a las 09:00 revisar las copias de seguridad»_\n"
        "• _«Crea una tarea diaria a las 08:00 con un resumen de mis notas»_\n"
        "• _«Añade un MCP HTTP llamado MiAPI en https://ejemplo.local/mcp»_\n"
        "• _«¿Qué tareas programadas tengo activas?»_\n\n"
        "**Comandos rápidos**\n"
        "• `/status` — Ver estado del servidor, reloj y modelo cargado\n"
        "• `/models` — Listar modelos disponibles\n"
        "• `/load <alias>` — Cargar un modelo en VRAM\n"
        "• `/unload` — Liberar modelos cargados\n"
        "• `/tasks` — Listar tareas programadas\n"
        "• `/mcps` — Listar conectores MCP\n"
        "• `/nueva` — Reiniciar el contexto de la conversación"
    )


def _select_target_model(info: dict[str, Any], default_model: str) -> str:
    clean_default = default_model.strip()
    loaded = info.get("loaded_models") or []
    available = info.get("available_models") or []
    if clean_default and ("@" in clean_default or clean_default in available or not loaded):
        return clean_default
    if loaded:
        return str(loaded[0])
    if clean_default:
        return clean_default
    return str(available[0]) if available else ""


def _parse_tool_args(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed = json.loads(raw_args)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return {}
    return {}


def handle_telegram_command(
    config: AppConfig,
    text: str,
    *,
    default_model: str = "",
    history: list[dict[str, str]] | None = None,
    persist_history: bool = False,
    requester: Callable[..., Any] = request_json,
    health_checker: Callable[..., tuple[bool, dict[str, Any]]] = check_llmctl_host_active,
) -> str:
    """Process one authorized Telegram command or natural-language request."""
    clean_text = text.strip()
    if not clean_text:
        return ""

    active, info = health_checker(config)
    if not active:
        return _offline_error_reply(info)

    lower = clean_text.lower()
    parts = clean_text.split(maxsplit=1)
    cmd = parts[0].lower().split("@", 1)[0]
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in {"/start", "/help", "/ayuda"}:
        return _format_help_reply(info)

    if cmd in {"/nueva", "/nuevo", "/reset", "/clear"}:
        if history is not None:
            history.clear()
        if persist_history:
            reset_telegram_conversation(config)
        return (
            f"{_status_header(info)}\n\n"
            "🧹 Conversación de Telegram reiniciada. ¿En qué te ayudo ahora?"
        )

    if lower in {"ping", "/ping"}:
        return f"{_status_header(info)}\n\nPong — servidor activo y listo."

    if cmd in {"/status", "/estado"}:
        tasks = list_scheduled_tasks(config)
        mcps = load_mcp_servers(config)
        loaded = info.get("loaded_models") or []
        avail = info.get("available_models") or []
        clock_line = format_clock_context(config)
        loaded_str = ", ".join(f"`{m}`" for m in loaded) if loaded else "Ninguno"
        active_tasks = sum(1 for t in tasks if t.enabled)
        active_mcps = sum(1 for s in mcps if s.enabled)
        active_pid = load_active_telegram_project_id(config)
        active_proj = get_project(config, active_pid) if active_pid else None
        proj_line = f"\n• **Proyecto activo:** `{active_proj.name}`" if active_proj else ""
        return (
            f"{_status_header(info)}\n\n"
            f"• **Modelos cargados:** {loaded_str}\n"
            f"• **Modelos configurados:** {len(avail)}\n"
            f"• **Tareas programadas:** {active_tasks} activas / {len(tasks)} totales\n"
            f"• **Conectores MCP:** {active_mcps} activos / {len(mcps)} totales"
            f"{proj_line}\n"
            f"• **Reloj:** {clock_line}"
        )

    if cmd in {"/project", "/proyecto", "/proyectos"}:
        projects = list_projects(config)
        if not arg:
            active_pid = load_active_telegram_project_id(config)
            if not projects:
                return (
                    f"{_status_header(info)}\n\n"
                    "No hay proyectos creados todavía. Crea uno desde la Web UI "
                    "o con `llmctl project create`."
                )
            lines = [
                f"• {'🟢' if p.id == active_pid else '⚪'} **{p.name}** (`{p.id}`)"
                + (" _(activo)_" if p.id == active_pid else "")
                for p in projects[:20]
            ]
            return (
                f"{_status_header(info)}\n\n"
                "**Proyectos disponibles:**\n"
                + "\n".join(lines)
                + "\n\nUsa `/project <nombre>` para activar uno o `/project off` para salir."
            )
        if arg.lower() in {"off", "none", "ninguno", "clear", "salir"}:
            save_active_telegram_project_id(config, "")
            if history is not None:
                history.clear()
            if persist_history:
                reset_telegram_conversation(config)
            return f"{_status_header(info)}\n\n✅ Proyecto desactivado. Volviendo al chat general."
        needle = arg.lower()
        match = next(
            (p for p in projects if p.id.lower() == needle or p.name.lower() == needle),
            None,
        ) or next((p for p in projects if needle in p.name.lower()), None)
        if match is None:
            return (
                f"{_status_header(info)}\n\n"
                f"❌ No encontré ningún proyecto que coincida con `{arg}`. "
                "Usa `/project` para ver la lista."
            )
        save_active_telegram_project_id(config, match.id)
        if history is not None:
            history.clear()
        if persist_history:
            reset_telegram_conversation(config)
        return (
            f"{_status_header(info)}\n\n"
            f"📁 Proyecto activo cambiado a **{match.name}** (`{match.id}`). "
            "Tus mensajes consultarán sus archivos e historial automáticamente."
        )

    if cmd in {"/models", "/modelos"}:
        loaded_set = set(info.get("loaded_models") or [])
        avail = info.get("available_models") or []
        if not avail:
            return f"{_status_header(info)}\n\nNo hay modelos configurados en `models.ini`."
        lines = [
            f"• {'🟢' if m in loaded_set else '⚪'} `{m}`"
            + (" _(cargado)_" if m in loaded_set else "")
            for m in avail
        ]
        return f"{_status_header(info)}\n\n**Modelos disponibles:**\n" + "\n".join(lines)

    if cmd in {"/load", "/cargar"}:
        if not arg:
            return f"{_status_header(info)}\n\nUso: `/load <alias_del_modelo>`"
        infer_cfg, infer_model, _ = resolve_inference_target(config, arg)
        ok_load, detail = load_model_via_api(infer_cfg, infer_model)
        if ok_load:
            publish_live_event("models_updated", source="telegram", model=arg)
        icon = "✅" if ok_load else "❌"
        return f"{_status_header(info)}\n\n{icon} {detail}"

    if cmd in {"/unload", "/liberar"}:
        loaded = list(info.get("loaded_models") or [])
        targets = [arg] if arg else loaded
        if not targets:
            return f"{_status_header(info)}\n\nNo hay ningún modelo cargado actualmente."
        results: list[str] = []
        any_ok = False
        for alias in targets:
            infer_cfg, infer_model, _ = resolve_inference_target(config, alias)
            ok_u, detail = unload_model_via_api(infer_cfg, infer_model)
            any_ok = any_ok or ok_u
            results.append(f"{'✅' if ok_u else '❌'} `{alias}`: {detail}")
        if any_ok:
            publish_live_event("models_updated", source="telegram")
        return f"{_status_header(info)}\n\n" + "\n".join(results)

    if cmd in {"/tasks", "/tareas"}:
        tasks = list_scheduled_tasks(config)
        if not tasks:
            return f"{_status_header(info)}\n\nNo hay tareas programadas todavía."
        lines = [
            f"• {'🟢' if t.enabled else '⏸️'} **{t.title}** — "
            f"_{t.schedule_label}_ (`{t.schedule_expr}`)"
            for t in tasks[:20]
        ]
        return f"{_status_header(info)}\n\n**Tareas programadas ({len(tasks)}):**\n" + "\n".join(
            lines
        )

    if cmd == "/mcps":
        servers = load_mcp_servers(config)
        if not servers:
            return f"{_status_header(info)}\n\nNo hay conectores MCP configurados todavía."
        lines = [
            f"• {'🟢' if s.last_status in {'connected', 'ok'} else '⚪'} **{s.name}** "
            f"(`{s.transport}`, {len(s.cached_tools)} herramientas)"
            for s in servers[:20]
        ]
        return f"{_status_header(info)}\n\n**Conectores MCP ({len(servers)}):**\n" + "\n".join(
            lines
        )

    # Natural language assistant mode (Google Mini style) + custom `/` commands + skills
    _matched_cmd, effective_prompt = expand_custom_slash_command(config, clean_text)
    _matched_skill, skill_sys_block, effective_prompt = expand_skill_slash_command(
        config.skills_dir, effective_prompt
    )
    model_alias = _select_target_model(info, default_model)
    if not model_alias:
        return (
            f"{_status_header(info)}\n\n"
            "❌ No hay ningún modelo disponible para procesar la orden. "
            "Añade un modelo en `llmctl` o usa `/models`."
        )

    mcp_servers = load_mcp_servers(config)
    routed_mcp_tools, mcp_dispatch, all_mcp_tools_by_name, catalog_hint = route_mcp_tools(
        mcp_servers,
        effective_prompt,
        top_k=10,
    )
    active_pid = load_active_telegram_project_id(config)
    active_conv_id = _load_active_telegram_conv_id(config) if persist_history else ""
    tools = [
        *build_builtin_assistant_tools(),
        *(build_project_and_web_tools(project_id=active_pid) if active_pid else []),
        *routed_mcp_tools,
    ]
    allow_stdio_mcp = not (config.homelab_enabled and not config.homelab_allow_remote_stdio_mcp)

    user_mem_prompt = ""
    with contextlib.suppress(Exception):
        user_mem_prompt = build_user_context_prompt(config)
    project_ctx_prompt = ""
    if active_pid:
        with contextlib.suppress(Exception):
            project_ctx_prompt = build_project_context_prompt(
                config,
                active_pid,
                exclude_conv_id=active_conv_id or None,
                query=effective_prompt,
            )

    sys_parts = [
        "Eres el asistente local privado de llmctl respondiendo por Telegram en modo "
        "comandos rápidos (estilo Google Mini). Razona y responde siempre en el mismo idioma "
        "que el usuario (en español natural, gramaticalmente correcto, con tildes y formato "
        "limpio si te escribe en español), de forma clara, concisa y sin incluir razonamiento "
        "interno en la respuesta.",
        format_clock_context(config),
    ]
    if user_mem_prompt:
        sys_parts.append(user_mem_prompt)
    if project_ctx_prompt:
        sys_parts.append(project_ctx_prompt)
    if skill_sys_block:
        sys_parts.append(skill_sys_block)
    sys_parts.append(assistant_tools_system_hint())
    if catalog_hint:
        sys_parts.append(catalog_hint)
    sys_prompt = "\n\n".join(p for p in sys_parts if p)
    chat_messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
    ]
    effective_history = history
    if effective_history is None and persist_history:
        _, effective_history = load_telegram_conversation_history(config)
    if effective_history:
        for turn in effective_history[-10:]:
            role = str(turn.get("role") or "")
            content = str(turn.get("content") or "").strip()
            if role in {"user", "assistant"} and content:
                chat_messages.append({"role": role, "content": content})
    chat_messages.append({"role": "user", "content": effective_prompt})

    infer_cfg, infer_model, _infer_node = resolve_inference_target(config, model_alias)
    tg_ctx = resolve_model_ctx_size(infer_cfg, infer_model)
    from llmctl.context_budget import fit_tools_to_context, max_tool_result_chars
    from llmctl.troubleshoot import simplify_error_message

    if tools:
        tools = fit_tools_to_context(tools, tg_ctx)
    chat_messages, _ = fit_messages_to_context(
        infer_cfg,
        model=infer_model,
        messages=chat_messages,
        tools=tools or None,
        ctx_size=tg_ctx,
        requester=requester,
    )

    final_answer = ""
    for _round in range(4):
        resp: Any = None
        include_tg_tools = bool(tools)
        for ctx_retry in range(4):
            payload: dict[str, Any] = {
                "model": infer_model,
                "messages": chat_messages,
                "temperature": 0.4,
                "stream": False,
            }
            if include_tg_tools and tools:
                payload["tools"] = tools
                payload["tool_choice"] = "auto"
            try:
                resp = requester(
                    infer_cfg.chat_completions_url,
                    method="POST",
                    payload=payload,
                    token=infer_cfg.api_key,
                    timeout=120.0,
                )
                break
            except (HttpError, OSError, ValueError) as exc:
                ovf = parse_ctx_overflow_error(str(exc))
                if ovf is not None and ctx_retry < 3:
                    _req_t, avail_ctx = ovf
                    tg_ctx = avail_ctx
                    record_runtime_ctx_size(infer_cfg.api_root, infer_model, avail_ctx)
                    if ctx_retry == 0 and include_tg_tools:
                        tools = fit_tools_to_context(tools, avail_ctx, aggressive=True)
                    elif ctx_retry == 1 and include_tg_tools:
                        tools = fit_tools_to_context(
                            tools[:3], avail_ctx, max_fraction=0.18, aggressive=True
                        )
                    elif ctx_retry >= 2:
                        include_tg_tools = False
                    target_ctx = (
                        avail_ctx
                        if ctx_retry == 0
                        else max(1024, int(avail_ctx * (0.78 if ctx_retry == 1 else 0.65)))
                    )
                    chat_messages, _ = fit_messages_to_context(
                        infer_cfg,
                        model=infer_model,
                        messages=chat_messages,
                        tools=tools if include_tg_tools else None,
                        ctx_size=target_ctx,
                        force_compact=True,
                        requester=requester,
                    )
                    continue
                return (
                    f"{_status_header(info)}\n\n"
                    f"❌ Error al consultar el modelo `{model_alias}`: "
                    f"{simplify_error_message(str(exc))}"
                )

        choices = resp.get("choices") if isinstance(resp, dict) else None
        if not isinstance(choices, list) or not choices:
            break
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(msg, dict):
            break

        tool_calls = msg.get("tool_calls")
        content_txt = _strip_think_tags(str(msg.get("content") or ""))
        if not isinstance(tool_calls, list) or not tool_calls:
            final_answer = content_txt
            break

        chat_messages.append(
            {
                "role": "assistant",
                "content": str(msg.get("content") or ""),
                "tool_calls": tool_calls,
            }
        )
        for tc in tool_calls:
            if not isinstance(tc, dict):
                continue
            tc_id = str(tc.get("id") or f"call_{int(time.time() * 1000)}")
            fn_obj = tc.get("function") if isinstance(tc.get("function"), dict) else {}
            fn_name = str(fn_obj.get("name") or "").strip()
            fn_args = _parse_tool_args(fn_obj.get("arguments"))
            if fn_name in BUILTIN_ASSISTANT_FN_NAMES:
                result_str = execute_builtin_assistant_tool(
                    config,
                    fn_name,
                    fn_args,
                    default_model=model_alias,
                    allow_stdio_mcp=allow_stdio_mcp,
                    project_id=active_pid,
                    exclude_conv_id=active_conv_id,
                )
            elif fn_name == SEARCH_TOOLS_FN_NAME:
                result_str = execute_search_tools_call(
                    str(fn_args.get("query") or ""),
                    all_mcp_tools_by_name,
                    tools,
                    limit=int(fn_args.get("limit") or 8),
                )
            elif fn_name in mcp_dispatch:
                srv_obj, real_tool = mcp_dispatch[fn_name]
                try:
                    result_str = call_mcp_tool(srv_obj, real_tool, fn_args)
                except McpError as exc:
                    result_str = json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
            else:
                result_str = json.dumps(
                    {"ok": False, "error": f"Herramienta desconocida: {fn_name}"},
                    ensure_ascii=False,
                )
            chat_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": result_str[: max_tool_result_chars(tg_ctx)],
                }
            )
    if not final_answer:
        final_answer = "Acción completada."
    if history is not None:
        history.append({"role": "user", "content": clean_text})
        history.append({"role": "assistant", "content": final_answer})
        if len(history) > 12:
            del history[:-12]
    if persist_history:
        with contextlib.suppress(Exception):
            append_telegram_conversation_turn(
                config,
                model=model_alias,
                user_text=clean_text,
                assistant_text=final_answer,
            )
    return f"{_status_header(info)}\n\n{final_answer}"


def _telegram_api_call(
    bot_token: str,
    method_name: str,
    *,
    payload: dict[str, Any] | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Call a Telegram Bot API method safely over HTTPS using pure stdlib urllib."""
    base = _telegram_api_base(bot_token)
    url = f"{base}/{method_name}"
    if payload is not None:
        raw_body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=raw_body,
            headers=default_headers(extra={"Content-Type": "application/json"}),
            method="POST",
        )
    else:
        req = urllib.request.Request(url, headers=default_headers(), method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return data if isinstance(data, dict) else {}


def register_telegram_commands(
    bot_token: str,
    *,
    config: AppConfig | None = None,
    timeout: float = 6.0,
) -> bool:
    """Register native `/` quick commands menu (plus custom commands) via `setMyCommands`."""
    commands = list(TELEGRAM_BOT_COMMANDS)
    if config is not None:
        seen = {c["command"] for c in commands}
        for custom in load_custom_slash_commands(config):
            tg_cmd = custom.name.replace("-", "_")[:32]
            if tg_cmd and tg_cmd not in seen and len(commands) < 80:
                seen.add(tg_cmd)
                commands.append(
                    {"command": tg_cmd, "description": (custom.description or custom.name)[:256]}
                )
    try:
        data = _telegram_api_call(
            bot_token,
            "setMyCommands",
            payload={"commands": commands},
            timeout=timeout,
        )
        return bool(data.get("ok"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return False


def delete_telegram_webhook(bot_token: str, *, timeout: float = 6.0) -> bool:
    """Clear any conflicting webhook so long-polling `getUpdates` works cleanly."""
    try:
        data = _telegram_api_call(
            bot_token,
            "deleteWebhook",
            payload={"drop_pending_updates": False},
            timeout=timeout,
        )
        return bool(data.get("ok"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return False


def detect_local_stt_backend() -> tuple[str, str]:
    """Detect an installed local offline speech-to-text CLI (`whisper-cli` / `whisper`).

    Returns `(kind, binary_or_model_info)` or `("", "")` if none is available.
    """
    env_cmd = os.environ.get("LLMCTL_WHISPER_CMD", "").strip()
    if env_cmd:
        resolved = shutil.which(env_cmd)
        if resolved:
            return "custom", resolved
    for bin_name in ("whisper-cli", "whisper-cpp"):
        resolved = shutil.which(bin_name)
        if resolved:
            model_env = os.environ.get("LLMCTL_WHISPER_MODEL", "").strip()
            if model_env and Path(model_env).expanduser().is_file():
                return "whisper-cpp", resolved
            for folder in (
                Path.home() / ".local" / "share" / "whisper",
                Path.home() / ".cache" / "whisper",
            ):
                if folder.is_dir() and any(folder.glob("*.bin")):
                    return "whisper-cpp", resolved
    whisper_py = shutil.which("whisper")
    if whisper_py:
        return "whisper", whisper_py
    return "", ""


def _find_whisper_cpp_model() -> Path | None:
    model_env = os.environ.get("LLMCTL_WHISPER_MODEL", "").strip()
    if model_env:
        cand = Path(model_env).expanduser()
        if cand.is_file():
            return cand
    for folder in (
        Path.home() / ".local" / "share" / "whisper",
        Path.home() / ".cache" / "whisper",
    ):
        if folder.is_dir():
            bins = sorted(folder.glob("*.bin"))
            if bins:
                return bins[0]
    return None


def transcribe_telegram_voice(
    bot_token: str,
    file_id: str,
    *,
    timeout: float = 45.0,
) -> tuple[str, str]:
    """Download a Telegram voice/audio message and transcribe it locally if STT is installed.

    Returns `(transcript_text, error_detail)`.
    """
    stt_kind, stt_bin = detect_local_stt_backend()
    if not stt_kind or not stt_bin:
        return "", "no_stt"

    try:
        info = _telegram_api_call(
            bot_token,
            f"getFile?{urllib.parse.urlencode({'file_id': file_id})}",
            timeout=10.0,
        )
        file_path = str((info.get("result") or {}).get("file_path") or "").strip().lstrip("/")
        if not file_path or ".." in file_path:
            return "", "No se pudo obtener la ruta del audio desde Telegram."

        tok = bot_token.strip()
        if not _BOT_TOKEN_RE.match(tok):
            return "", "Token de Telegram inválido."
        dl_url = f"https://api.telegram.org/file/bot{tok}/{urllib.parse.quote(file_path, safe='/')}"
        req = urllib.request.Request(dl_url, headers=default_headers(), method="GET")
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            audio_bytes = resp.read(20 * 1024 * 1024)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        return "", f"No se pudo descargar la nota de voz: {exc}"

    try:
        with tempfile.TemporaryDirectory(prefix="llmctl-tg-voice-") as tmp_dir:
            tmp = Path(tmp_dir)
            ext = Path(file_path).suffix or ".ogg"
            in_file = tmp / f"voice{ext}"
            in_file.write_bytes(audio_bytes)
            audio_input = in_file

            ffmpeg_bin = shutil.which("ffmpeg")
            if ffmpeg_bin and in_file.suffix.lower() != ".wav":
                wav_file = tmp / "voice.wav"
                conv = subprocess.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-i",
                        str(in_file),
                        "-ar",
                        "16000",
                        "-ac",
                        "1",
                        str(wav_file),
                    ],
                    check=False,
                    capture_output=True,
                    timeout=20.0,
                )
                if conv.returncode == 0 and wav_file.is_file():
                    audio_input = wav_file

            if stt_kind == "whisper-cpp":
                model_path = _find_whisper_cpp_model()
                if model_path is None:
                    return "", "no_stt"
                cmd = [
                    stt_bin,
                    "-m",
                    str(model_path),
                    "-f",
                    str(audio_input),
                    "-l",
                    "auto",
                    "--no-timestamps",
                ]
                proc = subprocess.run(
                    cmd, check=False, capture_output=True, text=True, timeout=timeout
                )
                if proc.returncode != 0:
                    return "", f"Error en {stt_kind}: {(proc.stderr or proc.stdout).strip()[:160]}"
                return proc.stdout.strip(), ""

            if stt_kind == "whisper":
                proc = subprocess.run(
                    [
                        stt_bin,
                        str(audio_input),
                        "--output_format",
                        "txt",
                        "--output_dir",
                        str(tmp),
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                txt_file = tmp / f"{audio_input.stem}.txt"
                if proc.returncode == 0 and txt_file.is_file():
                    return txt_file.read_text(encoding="utf-8", errors="replace").strip(), ""
                return "", f"Error en whisper: {(proc.stderr or proc.stdout).strip()[:160]}"

            proc = subprocess.run(
                [stt_bin, str(audio_input)],
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if proc.returncode != 0:
                return "", f"Error en STT local: {(proc.stderr or proc.stdout).strip()[:160]}"
            return proc.stdout.strip(), ""
    except subprocess.TimeoutExpired:
        return "", "Tiempo de espera agotado al transcribir la nota de voz."
    except OSError as exc:
        return "", f"Error ejecutando STT local: {exc}"


def inspect_telegram_bot(
    bot_token: str,
    *,
    clear_webhook: bool = False,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Validate token (`getMe`), register `/` menu, check webhook, and auto-detect Chat ID."""
    tok = bot_token.strip()
    if not tok:
        return {"ok": False, "error": "Introduce primero el Bot Token de @BotFather."}
    try:
        me_data = _telegram_api_call(tok, "getMe", timeout=timeout)
    except ValueError:
        return {
            "ok": False,
            "error": "Formato de Bot Token inválido (debe ser del tipo 123456:ABC-DEF...).",
        }
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"Telegram rechazó el token (HTTP {exc.code})."}
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"No se pudo conectar con Telegram: {exc}"}

    raw_me = me_data.get("result")
    me: dict[str, Any] = raw_me if isinstance(raw_me, dict) else {}
    if not me_data.get("ok") or not me.get("is_bot"):
        return {"ok": False, "error": "El token no corresponde a un bot válido de Telegram."}

    username = str(me.get("username") or "").strip()
    bot_name = str(me.get("first_name") or username or "Telegram Bot").strip()
    bot_link = f"https://t.me/{username}" if username else ""

    has_webhook = False
    with contextlib.suppress(Exception):
        wh_data = _telegram_api_call(tok, "getWebhookInfo", timeout=timeout)
        raw_wh = wh_data.get("result")
        wh_res: dict[str, Any] = raw_wh if isinstance(raw_wh, dict) else {}
        has_webhook = bool(wh_res.get("url"))
        if has_webhook and clear_webhook and delete_telegram_webhook(tok, timeout=timeout):
            has_webhook = False

    commands_registered = register_telegram_commands(tok, timeout=timeout)

    detected_chat_id = ""
    detected_chat_label = ""
    if not has_webhook:
        with contextlib.suppress(Exception):
            updates = fetch_telegram_updates(tok, offset=0, poll_timeout=0)
            for upd in reversed(updates):
                msg = upd.get("message")
                if not isinstance(msg, dict):
                    continue
                chat = msg.get("chat")
                if not isinstance(chat, dict):
                    continue
                cid = str(chat.get("id") or "").strip()
                if cid:
                    detected_chat_id = cid
                    detected_chat_label = str(
                        chat.get("username") or chat.get("first_name") or chat.get("title") or cid
                    ).strip()
                    break

    stt_kind, _ = detect_local_stt_backend()
    return {
        "ok": True,
        "bot_username": username,
        "bot_name": bot_name,
        "bot_link": bot_link,
        "has_webhook": has_webhook,
        "commands_registered": commands_registered,
        "detected_chat_id": detected_chat_id,
        "detected_chat_label": detected_chat_label,
        "stt_available": bool(stt_kind),
        "stt_backend": stt_kind,
    }


def _send_typing_action(bot_token: str, chat_id: str, *, timeout: float = 4.0) -> None:
    try:
        base = _telegram_api_base(bot_token)
    except ValueError:
        return
    url = f"{base}/sendChatAction"
    payload = json.dumps({"chat_id": chat_id, "action": "typing"}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers=default_headers(extra={"Content-Type": "application/json"}),
        method="POST",
    )
    with contextlib.suppress(Exception), urllib.request.urlopen(req, timeout=timeout):
        pass


def fetch_telegram_updates(
    bot_token: str,
    *,
    offset: int = 0,
    poll_timeout: int = 15,
) -> list[dict[str, Any]]:
    """Call Telegram Bot API `getUpdates` using pure stdlib urllib."""
    base = _telegram_api_base(bot_token)
    query = urllib.parse.urlencode(
        {
            "offset": str(max(0, int(offset))),
            "timeout": str(max(0, int(poll_timeout))),
            "allowed_updates": json.dumps(["message"]),
        }
    )
    url = f"{base}/getUpdates?{query}"
    req = urllib.request.Request(url, headers=default_headers(), method="GET")
    with urllib.request.urlopen(req, timeout=float(poll_timeout) + 10.0) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    data = json.loads(raw)
    if not isinstance(data, dict) or not data.get("ok"):
        return []
    result = data.get("result")
    return [u for u in result if isinstance(u, dict)] if isinstance(result, list) else []


class TelegramAssistantDaemon:
    """Background Telegram long-polling loop for authorized voice/text commands (multi-user)."""

    def __init__(self, config: AppConfig, *, poll_timeout: int = 15) -> None:
        self._config = config
        self._poll_timeout = max(2, int(poll_timeout))
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._offset = 0
        self._bootstrapped_token = ""
        self._offsets: dict[str, int] = {}
        self._bootstrapped_tokens: dict[str, str] = {}
        self._chat_histories: dict[str, list[dict[str, str]]] = {}
        self._status_lock = threading.Lock()
        self._bot_username = ""
        self._last_poll_ok = False
        self._last_poll_at = 0.0
        self._last_error = ""
        self._messages_handled = 0
        self._bot_usernames: dict[str, str] = {}
        self._poll_ok_by_user: dict[str, bool] = {}
        self._poll_at_by_user: dict[str, float] = {}
        self._err_by_user: dict[str, str] = {}
        self._handled_by_user: dict[str, int] = {}

    def _user_configs(self) -> list[AppConfig]:
        """Return base config plus all isolated multi-user AppConfigs."""
        configs: list[AppConfig] = [self._config]
        seen = {str(self._config.state_dir)}
        with contextlib.suppress(Exception):
            for profile in list_users(self._config):
                ucfg = config_for_user(self._config, profile.id)
                key = str(ucfg.state_dir)
                if key not in seen:
                    seen.add(key)
                    configs.append(ucfg)
        return configs

    def _key_for(self, config: AppConfig) -> str:
        return str(config.state_dir)

    def start(self) -> None:
        global _ACTIVE_DAEMON
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="llmctl-telegram-bot", daemon=True
        )
        self._thread.start()
        with _ACTIVE_DAEMON_LOCK:
            _ACTIVE_DAEMON = self

    def stop(self) -> None:
        global _ACTIVE_DAEMON
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        with _ACTIVE_DAEMON_LOCK:
            if _ACTIVE_DAEMON is self:
                _ACTIVE_DAEMON = None

    def status_snapshot(self, config: AppConfig | None = None) -> dict[str, Any]:
        """Return thread-safe live status of the Telegram assistant polling daemon for `config`."""
        target_cfg = config or self._config
        key = self._key_for(target_cfg)
        base_key = self._key_for(self._config)
        settings = load_notification_settings(target_cfg)
        configured = bool(
            settings.telegram_enabled
            and settings.telegram_assistant_enabled
            and settings.telegram_bot_token.strip()
            and settings.telegram_chat_id.strip()
        )
        stt_kind, _ = detect_local_stt_backend()
        with self._status_lock:
            username = self._bot_usernames.get(key, self._bot_username if key == base_key else "")
            last_ok = self._poll_ok_by_user.get(
                key, self._last_poll_ok if key == base_key else False
            )
            last_at = self._poll_at_by_user.get(key, self._last_poll_at if key == base_key else 0.0)
            last_err = self._err_by_user.get(key, self._last_error if key == base_key else "")
            handled = self._handled_by_user.get(
                key, self._messages_handled if key == base_key else 0
            )
            return {
                "running": bool(self._thread is not None and self._thread.is_alive()),
                "configured": configured,
                "bot_username": username,
                "bot_link": f"https://t.me/{username}" if username else "",
                "last_poll_ok": last_ok,
                "last_poll_at": last_at,
                "last_error": last_err,
                "messages_handled": handled,
                "stt_available": bool(stt_kind),
                "stt_backend": stt_kind,
            }

    def process_update(
        self,
        update: dict[str, Any],
        *,
        allowed_chat_id: str,
        bot_token: str,
        user_config: AppConfig | None = None,
        reply_fn: Callable[..., tuple[bool, str]] = send_telegram_reply,
        command_fn: Callable[..., str] = handle_telegram_command,
        voice_transcriber: Callable[..., tuple[str, str]] = transcribe_telegram_voice,
    ) -> bool:
        """Process one Telegram update if and only if it originates from `allowed_chat_id`."""
        target_cfg = user_config or self._config
        ukey = self._key_for(target_cfg)
        base_key = self._key_for(self._config)
        msg = update.get("message")
        if not isinstance(msg, dict):
            return False
        chat = msg.get("chat")
        if not isinstance(chat, dict):
            return False
        chat_id = str(chat.get("id") or "").strip()
        if not chat_id or chat_id != allowed_chat_id.strip():
            return False

        text = str(msg.get("text") or msg.get("caption") or "").strip()
        voice_prefix = ""
        if not text:
            voice_obj = msg.get("voice") or msg.get("audio")
            if isinstance(voice_obj, dict) and voice_obj.get("file_id"):
                _send_typing_action(bot_token, chat_id)
                transcript, stt_err = voice_transcriber(bot_token, str(voice_obj["file_id"]))
                if not transcript:
                    if stt_err == "no_stt":
                        reply_fn(
                            bot_token,
                            chat_id,
                            "🎙️ He recibido tu nota de voz, pero no hay ningún motor de "
                            "transcripción local (`whisper-cli` o `whisper`) instalado "
                            "todavía en el servidor.\n\n"
                            "💡 **Truco inmediato:** pulsa el icono de micrófono del "
                            "teclado de tu móvil para dictar el mensaje a texto y enviarlo "
                            "— funcionará al instante en modo Google Mini.",
                        )
                    else:
                        reply_fn(bot_token, chat_id, f"❌ {stt_err}")
                    with self._status_lock:
                        self._handled_by_user[ukey] = self._handled_by_user.get(ukey, 0) + 1
                        if ukey == base_key:
                            self._messages_handled += 1
                    return True
                text = transcript
                voice_prefix = f"🎙️ _«{transcript}»_\n\n"
            else:
                return False

        _send_typing_action(bot_token, chat_id)
        if command_fn is handle_telegram_command:
            hist_key = f"{ukey}:{chat_id}"
            hist = self._chat_histories.get(hist_key)
            if hist is None:
                _, loaded_turns = load_telegram_conversation_history(target_cfg)
                hist = list(loaded_turns)
                self._chat_histories[hist_key] = hist
            reply = command_fn(target_cfg, text, history=hist, persist_history=True)
        else:
            reply = command_fn(target_cfg, text)
        if reply:
            reply_fn(bot_token, chat_id, f"{voice_prefix}{reply}")
            with self._status_lock:
                self._handled_by_user[ukey] = self._handled_by_user.get(ukey, 0) + 1
                if ukey == base_key:
                    self._messages_handled += 1
            return True
        return False

    def _set_user_poll_status(
        self,
        ukey: str,
        *,
        ok: bool,
        error: str = "",
        username: str | None = None,
        touch_at: bool = False,
    ) -> None:
        base_key = self._key_for(self._config)
        now = time.time() if touch_at else None
        with self._status_lock:
            self._poll_ok_by_user[ukey] = ok
            self._err_by_user[ukey] = error
            if now is not None:
                self._poll_at_by_user[ukey] = now
            if username:
                self._bot_usernames[ukey] = username
            if ukey == base_key:
                self._last_poll_ok = ok
                self._last_error = error
                if now is not None:
                    self._last_poll_at = now
                if username:
                    self._bot_username = username

    def _run_loop(self) -> None:
        backoffs: dict[str, float] = {}
        while not self._stop_event.is_set():
            active_targets: list[tuple[AppConfig, str, str, str]] = []
            for ucfg in self._user_configs():
                ukey = self._key_for(ucfg)
                settings = load_notification_settings(ucfg)
                token = settings.telegram_bot_token.strip()
                chat_id = settings.telegram_chat_id.strip()
                if (
                    settings.telegram_enabled
                    and settings.telegram_assistant_enabled
                    and token
                    and chat_id
                ):
                    active_targets.append((ucfg, ukey, token, chat_id))
                else:
                    self._set_user_poll_status(ukey, ok=False, error="")

            if not active_targets:
                self._stop_event.wait(5.0)
                continue

            # Group targets sharing the same bot token so getUpdates is only polled once per token
            by_token: dict[str, list[tuple[AppConfig, str, str]]] = {}
            for ucfg, ukey, token, chat_id in active_targets:
                by_token.setdefault(token, []).append((ucfg, ukey, chat_id))

            per_token_timeout = (
                self._poll_timeout if len(by_token) == 1 else max(2, min(self._poll_timeout, 5))
            )
            base_key = self._key_for(self._config)

            for token, listeners in by_token.items():
                if self._stop_event.is_set():
                    break
                primary_cfg, primary_key, _ = listeners[0]
                token_key = f"tok:{token[:16]}"
                backoff = backoffs.get(token_key, 3.0)

                if self._bootstrapped_tokens.get(token_key) != token:
                    try:
                        uname = ""
                        with contextlib.suppress(Exception):
                            me_data = _telegram_api_call(token, "getMe", timeout=6.0)
                            raw_me = me_data.get("result")
                            me: dict[str, Any] = raw_me if isinstance(raw_me, dict) else {}
                            uname = str(me.get("username") or "").strip()
                        register_telegram_commands(token, config=primary_cfg, timeout=6.0)
                        try:
                            initial = fetch_telegram_updates(token, offset=0, poll_timeout=0)
                        except urllib.error.HTTPError as exc:
                            if exc.code == 409 and delete_telegram_webhook(token, timeout=6.0):
                                initial = fetch_telegram_updates(token, offset=0, poll_timeout=0)
                            else:
                                raise
                        if initial:
                            nxt_off = max(int(u.get("update_id", 0)) for u in initial) + 1
                            self._offsets[token_key] = nxt_off
                            if primary_key == base_key:
                                self._offset = nxt_off
                        self._bootstrapped_tokens[token_key] = token
                        if primary_key == base_key:
                            self._bootstrapped_token = token
                        for _, lkey, _ in listeners:
                            self._set_user_poll_status(
                                lkey, ok=True, error="", username=uname or None, touch_at=True
                            )
                        backoffs[token_key] = 3.0
                    except (
                        urllib.error.URLError,
                        TimeoutError,
                        OSError,
                        ValueError,
                        json.JSONDecodeError,
                    ) as exc:
                        err_msg = str(exc)[:180]
                        for _, lkey, _ in listeners:
                            self._set_user_poll_status(lkey, ok=False, error=err_msg)
                        self._stop_event.wait(min(30.0, backoff))
                        backoffs[token_key] = min(30.0, backoff * 1.5)
                        continue

                try:
                    cur_off = self._offsets.get(token_key, 0)
                    updates = fetch_telegram_updates(
                        token, offset=cur_off, poll_timeout=per_token_timeout
                    )
                    for _, lkey, _ in listeners:
                        self._set_user_poll_status(lkey, ok=True, error="", touch_at=True)
                    backoffs[token_key] = 3.0
                except (
                    urllib.error.URLError,
                    TimeoutError,
                    OSError,
                    ValueError,
                    json.JSONDecodeError,
                ) as exc:
                    err_msg = str(exc)[:180]
                    for _, lkey, _ in listeners:
                        self._set_user_poll_status(lkey, ok=False, error=err_msg)
                    self._stop_event.wait(min(30.0, backoff))
                    backoffs[token_key] = min(30.0, backoff * 1.5)
                    continue

                for upd in updates:
                    uid = int(upd.get("update_id", 0))
                    if uid >= self._offsets.get(token_key, 0):
                        self._offsets[token_key] = uid + 1
                        if primary_key == base_key:
                            self._offset = uid + 1
                    for ucfg, _, chat_id in listeners:
                        with contextlib.suppress(Exception):
                            self.process_update(
                                upd,
                                allowed_chat_id=chat_id,
                                bot_token=token,
                                user_config=ucfg,
                            )


def get_active_telegram_status(config: AppConfig) -> dict[str, Any]:
    """Return live status of the running Telegram daemon for `config`, or an idle summary."""
    with _ACTIVE_DAEMON_LOCK:
        daemon = _ACTIVE_DAEMON
    if daemon is not None:
        return daemon.status_snapshot(config)
    settings = load_notification_settings(config)
    configured = bool(
        settings.telegram_enabled
        and settings.telegram_assistant_enabled
        and settings.telegram_bot_token.strip()
        and settings.telegram_chat_id.strip()
    )
    stt_kind, _ = detect_local_stt_backend()
    return {
        "running": False,
        "configured": configured,
        "bot_username": "",
        "bot_link": "",
        "last_poll_ok": False,
        "last_poll_at": 0.0,
        "last_error": "",
        "messages_handled": 0,
        "stt_available": bool(stt_kind),
        "stt_backend": stt_kind,
    }
