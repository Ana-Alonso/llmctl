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
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from llmctl.assistant_tools import (
    BUILTIN_ASSISTANT_FN_NAMES,
    assistant_tools_system_hint,
    build_builtin_assistant_tools,
    execute_builtin_assistant_tool,
)
from llmctl.config import AppConfig
from llmctl.http_client import HttpError, check_json_endpoint, default_headers, request_json
from llmctl.mcp_client import (
    SEARCH_TOOLS_FN_NAME,
    McpError,
    call_mcp_tool,
    execute_search_tools_call,
    load_mcp_servers,
    route_mcp_tools,
)
from llmctl.notifications import load_notification_settings, publish_live_event, send_telegram_reply
from llmctl.scheduler import format_clock_context, list_scheduled_tasks
from llmctl.service.base import list_router_models, load_model_via_api, unload_model_via_api

_THINK_RE = re.compile(
    r"<(?:think|thought|thinking|reasoning)>[\s\S]*?</(?:think|thought|thinking|reasoning)>\s*"
    r"|<\|channel>thought[\s\S]*?<channel\|>\s*"
    r"|<\|thought\|>[\s\S]*?<\|/thought\|>\s*",
    re.IGNORECASE,
)
_ORPHAN_THINK_RE = re.compile(r"^[\s\S]*?</(?:think|thought|thinking|reasoning)>\s*", re.IGNORECASE)
_BOT_TOKEN_RE = re.compile(r"^[0-9]{5,15}:[A-Za-z0-9_-]{20,80}$")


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
    """Verify live that the server/device hosting `llmctl` (`llama-server`) is active."""
    ok, _body = check_json_endpoint(
        config.health_url,
        token=config.api_key,
        timeout=timeout,
    )
    host_label = socket.gethostname() or "servidor"
    if not ok:
        return False, {
            "active": False,
            "host": host_label,
            "endpoint": config.api_root,
            "loaded_models": [],
            "available_models": [],
            "error": (
                "El servidor o dispositivo donde vive llmctl no está activo "
                "o no responde en este momento."
            ),
        }

    _ok_m, rows = list_router_models(config, timeout=max(2.0, timeout))
    loaded = [
        str(r.get("id") or "")
        for r in rows
        if str(r.get("status") or "").lower() == "loaded" and r.get("id")
    ]
    available = [str(r.get("id") or "") for r in rows if r.get("id")]
    return True, {
        "active": True,
        "host": host_label,
        "endpoint": config.api_root,
        "loaded_models": loaded,
        "available_models": available,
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
    loaded_txt = f" · Modelo: `{loaded[0]}`" if loaded else " · Sin modelo en VRAM"
    return f"🟢 **Servidor llmctl activo**{loaded_txt}"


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
        "• `/mcps` — Listar conectores MCP"
    )


def _select_target_model(info: dict[str, Any], default_model: str) -> str:
    loaded = info.get("loaded_models") or []
    if loaded:
        return str(loaded[0])
    if default_model.strip():
        return default_model.strip()
    available = info.get("available_models") or []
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
        return (
            f"{_status_header(info)}\n\n"
            f"• **Modelos cargados:** {loaded_str}\n"
            f"• **Modelos configurados:** {len(avail)}\n"
            f"• **Tareas programadas:** {active_tasks} activas / {len(tasks)} totales\n"
            f"• **Conectores MCP:** {active_mcps} activos / {len(mcps)} totales\n"
            f"• **Reloj:** {clock_line}"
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
        ok_load, detail = load_model_via_api(config, arg)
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
            ok_u, detail = unload_model_via_api(config, alias)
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
            f"• {'🟢' if s.last_status == 'ok' else '⚪'} **{s.name}** "
            f"(`{s.transport}`, {len(s.cached_tools)} herramientas)"
            for s in servers[:20]
        ]
        return f"{_status_header(info)}\n\n**Conectores MCP ({len(servers)}):**\n" + "\n".join(
            lines
        )

    # Natural language assistant mode (Google Mini style)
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
        clean_text,
        top_k=10,
    )
    tools = [*build_builtin_assistant_tools(), *routed_mcp_tools]
    allow_stdio_mcp = not (config.homelab_enabled and not config.homelab_allow_remote_stdio_mcp)

    sys_prompt = (
        "Eres el asistente local privado de llmctl respondiendo por Telegram en modo "
        "comandos rápidos (estilo Google Mini). Razona y responde siempre en el mismo idioma "
        "que el usuario (en español natural, gramaticalmente correcto, con tildes y formato "
        "limpio si te escribe en español), de forma clara, concisa y sin incluir razonamiento "
        "interno en la respuesta.\n\n"
        f"{format_clock_context(config)}\n\n"
        f"{assistant_tools_system_hint()}" + (f"\n\n{catalog_hint}" if catalog_hint else "")
    )
    chat_messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": clean_text},
    ]

    final_answer = ""
    for _round in range(4):
        payload: dict[str, Any] = {
            "model": model_alias,
            "messages": chat_messages,
            "temperature": 0.4,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        try:
            resp = requester(
                config.chat_completions_url,
                method="POST",
                payload=payload,
                token=config.api_key,
                timeout=120.0,
            )
        except (HttpError, OSError, ValueError) as exc:
            return (
                f"{_status_header(info)}\n\n❌ Error al consultar el modelo `{model_alias}`: {exc}"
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
                    "content": result_str[:8000],
                }
            )
    if not final_answer:
        final_answer = "Acción completada."
    return f"{_status_header(info)}\n\n{final_answer}"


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
    """Background Telegram long-polling loop for authorized voice/text commands."""

    def __init__(self, config: AppConfig, *, poll_timeout: int = 15) -> None:
        self._config = config
        self._poll_timeout = max(2, int(poll_timeout))
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._offset = 0
        self._bootstrapped_token = ""

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="llmctl-telegram-bot", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def process_update(
        self,
        update: dict[str, Any],
        *,
        allowed_chat_id: str,
        bot_token: str,
        reply_fn: Callable[..., tuple[bool, str]] = send_telegram_reply,
        command_fn: Callable[..., str] = handle_telegram_command,
    ) -> bool:
        """Process one Telegram update if and only if it originates from `allowed_chat_id`."""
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
        if not text:
            return False

        _send_typing_action(bot_token, chat_id)
        reply = command_fn(self._config, text)
        if reply:
            reply_fn(bot_token, chat_id, reply)
            return True
        return False

    def _run_loop(self) -> None:
        backoff = 3.0
        while not self._stop_event.is_set():
            settings = load_notification_settings(self._config)
            token = settings.telegram_bot_token.strip()
            chat_id = settings.telegram_chat_id.strip()
            if not (
                settings.telegram_enabled
                and settings.telegram_assistant_enabled
                and token
                and chat_id
            ):
                self._stop_event.wait(5.0)
                continue

            # Skip stale backlog on first startup for this token
            if self._bootstrapped_token != token:
                try:
                    initial = fetch_telegram_updates(token, offset=0, poll_timeout=0)
                    if initial:
                        self._offset = max(int(u.get("update_id", 0)) for u in initial) + 1
                    self._bootstrapped_token = token
                    backoff = 3.0
                except (
                    urllib.error.URLError,
                    TimeoutError,
                    OSError,
                    ValueError,
                    json.JSONDecodeError,
                ):
                    self._stop_event.wait(min(30.0, backoff))
                    backoff = min(30.0, backoff * 1.5)
                    continue

            try:
                updates = fetch_telegram_updates(
                    token, offset=self._offset, poll_timeout=self._poll_timeout
                )
                backoff = 3.0
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
                self._stop_event.wait(min(30.0, backoff))
                backoff = min(30.0, backoff * 1.5)
                continue

            for upd in updates:
                uid = int(upd.get("update_id", 0))
                if uid >= self._offset:
                    self._offset = uid + 1
                with contextlib.suppress(Exception):
                    self.process_update(upd, allowed_chat_id=chat_id, bot_token=token)
