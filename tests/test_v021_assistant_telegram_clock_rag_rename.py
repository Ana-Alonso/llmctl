"""Tests for v0.21.0: chat tools, Telegram assistant, clock/tz, rename, RAG search, navHealth."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from llmctl.assistant_tools import (
    CREATE_MCP_FN,
    CREATE_TASK_FN,
    LIST_MCPS_FN,
    LIST_TASKS_FN,
    execute_builtin_assistant_tool,
    should_enable_assistant_tools,
)
from llmctl.config import AppConfig
from llmctl.history import (
    build_project_context_prompt,
    create_project,
    get_web_conversation,
    rename_web_conversation,
    save_web_conversation,
    search_web_conversations_rag,
)
from llmctl.notifications import (
    load_notification_settings,
    save_notification_settings,
    send_telegram_reply,
)
from llmctl.rag_indexer import reindex_workspace_rag
from llmctl.scheduler import (
    TaskSchedulerDaemon,
    build_schedule_expr,
    create_scheduled_task,
    cron_matches,
    format_clock_context,
    get_clock_settings,
    list_scheduled_tasks,
    save_clock_settings,
)
from llmctl.telegram_bot import (
    TelegramAssistantDaemon,
    check_llmctl_host_active,
    fetch_telegram_updates,
    handle_telegram_command,
)
from llmctl.web_spa import SPA_HTML, SPA_JS
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf",
        skills_dir=tmp_path / "skills",
        state_dir=state_dir,
        log_dir=tmp_path / "logs",
        api_root="http://127.0.0.1:18081",
    )


def test_clock_settings_and_once_schedule(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    default_clock = get_clock_settings(cfg)
    assert default_clock["timezone"] == ""
    assert default_clock["offset_minutes"] == 0

    updated = save_clock_settings(cfg, timezone="UTC", offset_minutes=15)
    assert updated["timezone"] == "UTC"
    assert updated["offset_minutes"] == 15
    assert "UTC" in format_clock_context(cfg)

    synced = save_clock_settings(cfg, timezone="UTC", target_iso="2026-12-20 14:30")
    assert synced["timezone"] == "UTC"
    assert str(synced["effective_now"]).startswith("2026-12-20 14:30")

    with pytest.raises(ValueError):
        save_clock_settings(cfg, timezone="Invalid/Not_A_Zone")

    # Simulate Windows without tzdata installed: UTC, Europe/Madrid & UTC+02:00 must still work
    from zoneinfo import ZoneInfoNotFoundError

    with patch("llmctl.schedules_store.ZoneInfo", side_effect=ZoneInfoNotFoundError("no tzdata")):
        win_utc = save_clock_settings(cfg, timezone="UTC", offset_minutes=0)
        assert win_utc["timezone"] == "UTC"
        win_mad = save_clock_settings(cfg, timezone="Europe/Madrid", offset_minutes=0)
        assert win_mad["timezone"] == "Europe/Madrid"
        win_off = save_clock_settings(cfg, timezone="UTC+02:00", offset_minutes=0)
        assert win_off["timezone"] == "UTC+02:00"
        with pytest.raises(ValueError):
            save_clock_settings(cfg, timezone="Invalid/Not_A_Zone")

    expr, label = build_schedule_expr("once", run_date="2026-12-20", time_hhmm="14:30")
    assert expr == "@once 2026-12-20 14:30"
    assert "2026-12-20" in label
    assert cron_matches(expr, datetime(2026, 12, 20, 14, 30)) is True
    assert cron_matches(expr, datetime(2026, 12, 20, 14, 31)) is False
    assert cron_matches(expr, datetime(2026, 12, 21, 14, 30)) is False

    task = create_scheduled_task(
        cfg,
        title="Recordatorio único",
        prompt="Avisar",
        schedule_expr=expr,
        schedule_label=label,
        model="demo-model",
    )
    daemon = TaskSchedulerDaemon(cfg)
    called_ev = threading.Event()

    def _fake_exec(*_a: Any, **_k: Any) -> None:
        called_ev.set()

    with patch("llmctl.scheduler.execute_scheduled_task", side_effect=_fake_exec) as mock_exec:
        ran = daemon.tick(now=datetime(2026, 12, 20, 14, 30))
        called_ev.wait(timeout=2.0)
        if daemon._drain_thread is not None:
            daemon._drain_thread.join(timeout=2.0)
    assert ran == [task.id]
    mock_exec.assert_called_once()
    refreshed = next(t for t in list_scheduled_tasks(cfg) if t.id == task.id)
    assert refreshed.enabled is False


def test_builtin_assistant_tools_tasks_and_mcps(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    assert should_enable_assistant_tools([{"role": "user", "content": "Hola, ¿qué tal?"}]) is False
    assert (
        should_enable_assistant_tools(
            [{"role": "user", "content": "Quiero programar una tarea diaria a las 9"}]
        )
        is True
    )
    assert (
        should_enable_assistant_tools([{"role": "user", "content": "Añade un conector MCP HTTP"}])
        is True
    )

    res_task = json.loads(
        execute_builtin_assistant_tool(
            cfg,
            CREATE_TASK_FN,
            {
                "title": "Resumen matutino",
                "prompt": "Resume mis notas del día",
                "preset": "daily",
                "time": "08:30",
            },
            default_model="local-qwen",
        )
    )
    assert res_task["ok"] is True
    assert res_task["task"]["title"] == "Resumen matutino"

    listed_tasks = json.loads(execute_builtin_assistant_tool(cfg, LIST_TASKS_FN, {}))
    assert listed_tasks["ok"] is True
    assert len(listed_tasks["tasks"]) == 1

    # Remote Homelab guard rejects stdio MCP creation
    blocked = json.loads(
        execute_builtin_assistant_tool(
            cfg,
            CREATE_MCP_FN,
            {"name": "LocalFS", "transport": "stdio", "command": "npx", "args": "-y demo"},
            allow_stdio_mcp=False,
        )
    )
    assert blocked["ok"] is False
    assert "Homelab" in blocked["error"]

    created_mcp = json.loads(
        execute_builtin_assistant_tool(
            cfg,
            CREATE_MCP_FN,
            {
                "name": "DemoAPI",
                "transport": "http",
                "url": "https://api.ejemplo.local/mcp",
                "auto_connect": False,
            },
        )
    )
    assert created_mcp["ok"] is True
    assert created_mcp["server"]["name"] == "DemoAPI"

    listed_mcps = json.loads(execute_builtin_assistant_tool(cfg, LIST_MCPS_FN, {}))
    assert listed_mcps["ok"] is True
    assert any(s["name"] == "DemoAPI" for s in listed_mcps["servers"])


def test_telegram_assistant_offline_error_and_active_commands(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)

    # Persistence of telegram_assistant_enabled
    ns = save_notification_settings(
        cfg,
        {
            "telegram_enabled": True,
            "telegram_assistant_enabled": True,
            "telegram_bot_token": "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ",
            "telegram_chat_id": "999888777",
        },
    )
    assert ns.telegram_assistant_enabled is True
    assert load_notification_settings(cfg).to_public_dict()["telegram_assistant_enabled"] is True

    # 1) Server offline -> must return explicit error
    def _offline_health(_c: AppConfig) -> tuple[bool, dict[str, Any]]:
        return False, {"active": False, "error": "Sin respuesta en puerto local"}

    err_reply = handle_telegram_command(cfg, "/status", health_checker=_offline_health)
    assert "no está activo" in err_reply.lower()
    assert "error" in err_reply.lower()

    # 2) Server active -> /status and natural-language tool-calling command
    def _online_health(_c: AppConfig) -> tuple[bool, dict[str, Any]]:
        return True, {
            "active": True,
            "host": "servidor-demo",
            "loaded_models": ["qwen-local"],
            "available_models": ["qwen-local", "coder-local"],
        }

    status_reply = handle_telegram_command(cfg, "/status", health_checker=_online_health)
    assert "Servidor llmctl activo" in status_reply
    assert "qwen-local" in status_reply

    models_reply = handle_telegram_command(cfg, "/models", health_checker=_online_health)
    assert "qwen-local" in models_reply
    assert "coder-local" in models_reply

    call_count = {"n": 0}

    def _fake_llm_requester(_url: str, **_kwargs: Any) -> dict[str, Any]:
        call_count["n"] += 1
        if call_count["n"] == 1:
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_tg_1",
                                    "type": "function",
                                    "function": {
                                        "name": CREATE_TASK_FN,
                                        "arguments": json.dumps(
                                            {
                                                "title": "Revisar backups",
                                                "prompt": "Comprobar copias de seguridad",
                                                "preset": "once",
                                                "run_date": "2026-12-25",
                                                "time": "10:00",
                                            }
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": (
                            "<think>verificando</think>Listo, he creado el recordatorio "
                            "para el 25 de diciembre a las 10:00."
                        ),
                    }
                }
            ]
        }

    nl_reply = handle_telegram_command(
        cfg,
        "Recuérdame el 25 de diciembre a las 10 revisar backups",
        requester=_fake_llm_requester,
        health_checker=_online_health,
    )
    assert "Servidor llmctl activo" in nl_reply
    assert "25 de diciembre" in nl_reply
    assert "<think>" not in nl_reply
    assert any(t.title == "Revisar backups" for t in list_scheduled_tasks(cfg))

    # 3) Daemon strictly rejects unauthorized chat IDs
    daemon = TelegramAssistantDaemon(cfg)
    sent: list[tuple[str, str]] = []

    def _capture_reply(_tok: str, cid: str, body: str) -> tuple[bool, str]:
        sent.append((cid, body))
        return True, "ok"

    unauth_update = {"message": {"chat": {"id": 111222}, "text": "/status"}}
    assert (
        daemon.process_update(
            unauth_update,
            allowed_chat_id="999888777",
            bot_token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ",
            reply_fn=_capture_reply,
            command_fn=lambda _c, _t: "OK",
        )
        is False
    )
    assert sent == []

    auth_update = {"message": {"chat": {"id": 999888777}, "text": "/status"}}
    with patch("llmctl.telegram_bot._send_typing_action"):
        assert (
            daemon.process_update(
                auth_update,
                allowed_chat_id="999888777",
                bot_token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                reply_fn=_capture_reply,
                command_fn=lambda _c, _t: "🟢 Activo",
            )
            is True
        )
    assert sent == [("999888777", "🟢 Activo")]


def test_telegram_extra_commands_health_probe_and_reply(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)

    # Live host health probe (online + offline)
    with patch("llmctl.telegram_bot.check_json_endpoint", return_value=(False, None)):
        ok_off, info_off = check_llmctl_host_active(cfg)
    assert ok_off is False
    assert info_off["active"] is False

    with (
        patch("llmctl.telegram_bot.check_json_endpoint", return_value=(True, {"status": "ok"})),
        patch(
            "llmctl.telegram_bot.list_router_models",
            return_value=(
                True,
                [
                    {"id": "qwen-local", "status": "loaded"},
                    {"id": "llama-mini", "status": "unloaded"},
                ],
            ),
        ),
    ):
        ok_on, info_on = check_llmctl_host_active(cfg)
    assert ok_on is True
    assert info_on["loaded_models"] == ["qwen-local"]
    assert "llama-mini" in info_on["available_models"]

    def _online(_c: AppConfig) -> tuple[bool, dict[str, Any]]:
        return True, info_on

    assert "Modo asistente" in handle_telegram_command(cfg, "/help", health_checker=_online)
    assert "Pong" in handle_telegram_command(cfg, "/ping", health_checker=_online)
    assert "No hay tareas" in handle_telegram_command(cfg, "/tasks", health_checker=_online)
    assert "No hay conectores" in handle_telegram_command(cfg, "/mcps", health_checker=_online)
    assert "Uso:" in handle_telegram_command(cfg, "/load", health_checker=_online)

    with patch("llmctl.telegram_bot.load_model_via_api", return_value=(True, "Modelo cargado")):
        assert "Modelo cargado" in handle_telegram_command(
            cfg, "/load qwen-local", health_checker=_online
        )
    with patch("llmctl.telegram_bot.unload_model_via_api", return_value=(True, "Liberado")):
        assert "Liberado" in handle_telegram_command(cfg, "/unload", health_checker=_online)

    # fetch_telegram_updates & send_telegram_reply with mocked urllib
    class _FakeResp:
        status = 200

        def __init__(self, payload: dict[str, Any]) -> None:
            self._raw = json.dumps(payload).encode("utf-8")

        def read(self) -> bytes:
            return self._raw

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

    with patch(
        "urllib.request.urlopen",
        return_value=_FakeResp({"ok": True, "result": [{"update_id": 42}]}),
    ):
        updates = fetch_telegram_updates("123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ", offset=10)
    assert updates == [{"update_id": 42}]

    with patch("urllib.request.urlopen", return_value=_FakeResp({"ok": True})):
        ok_rep, _msg = send_telegram_reply(
            "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ", "999888777", "**Hola** desde `llmctl`"
        )
    assert ok_rep is True
    ok_missing, _ = send_telegram_reply("", "", "hola")
    assert ok_missing is False


def test_chat_rename_and_rag_search_preserves_project_isolation(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    proj = create_project(cfg, name="Proyecto Alfa", instructions="Contexto exclusivo Alfa")

    general_conv = save_web_conversation(
        cfg,
        title="Notas sueltas",
        model="demo",
        messages=[
            {"role": "user", "content": "Hablemos de kubernetes ingress y certificados TLS"},
            {"role": "assistant", "content": "Puedes configurar cert-manager con Let's Encrypt."},
        ],
    )
    proj_conv = save_web_conversation(
        cfg,
        title="Arquitectura Alfa",
        model="demo",
        project_id=proj.id,
        messages=[
            {"role": "user", "content": "La clave interna de Alfa es protocolo-orion-42."},
        ],
    )

    renamed = rename_web_conversation(cfg, general_conv.id, "Cluster Kubernetes")
    assert renamed is not None
    assert renamed.title == "Cluster Kubernetes"
    assert get_web_conversation(cfg, general_conv.id).title == "Cluster Kubernetes"  # type: ignore[union-attr]

    with pytest.raises(ValueError):
        rename_web_conversation(cfg, general_conv.id, "   ")

    # Search by title
    by_title, total_t = search_web_conversations_rag(cfg, "Cluster Kubernetes")
    assert total_t >= 1
    assert by_title[0]["id"] == general_conv.id
    assert by_title[0]["match_source"] == "title"

    # Search by hidden message content via RAG
    by_content, total_c = search_web_conversations_rag(cfg, "cert-manager")
    assert total_c >= 1
    assert by_content[0]["id"] == general_conv.id
    assert by_content[0]["match_source"] in {"rag", "content"}
    assert "cert-manager" in str(by_content[0].get("match_snippet") or "").lower()

    # Project isolation: project Alfa RAG must NEVER leak general chat content
    proj_ctx = build_project_context_prompt(
        cfg, proj.id, query="cert-manager kubernetes", exclude_conv_id=proj_conv.id
    )
    assert "cert-manager" not in proj_ctx

    # Reindex covers both project and general conversations
    stats = reindex_workspace_rag(cfg)
    assert stats["conversation_chunks"] >= 2


def test_web_api_clock_rename_rag_search_and_chat_tool(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    conv = save_web_conversation(
        cfg,
        title="Chat inicial",
        model="demo",
        messages=[{"role": "user", "content": "Receta secreta de gazpacho andaluz tradicional"}],
    )

    server = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo")
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # 1) PUT /api/conversations/<id> rename
        req_put = urllib.request.Request(
            f"{base}/api/conversations/{conv.id}",
            data=json.dumps({"title": "Recetas de verano"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="PUT",
        )
        with urllib.request.urlopen(req_put, timeout=5.0) as resp:
            body_put = json.loads(resp.read().decode("utf-8"))
        assert body_put["conversation"]["title"] == "Recetas de verano"

        # 2) GET /api/conversations?q=gazpacho (RAG content search)
        with urllib.request.urlopen(f"{base}/api/conversations?q=gazpacho", timeout=5.0) as resp:
            body_search = json.loads(resp.read().decode("utf-8"))
        assert body_search["rag_search"] is True
        assert body_search["conversations"][0]["id"] == conv.id
        assert "gazpacho" in body_search["conversations"][0].get("match_snippet", "").lower()

        # 3) GET & POST /api/schedules/clock + POST /api/schedules (once)
        req_clk = urllib.request.Request(
            f"{base}/api/schedules/clock",
            data=json.dumps({"timezone": "Europe/Madrid", "offset_minutes": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_clk, timeout=5.0) as resp:
            clk_res = json.loads(resp.read().decode("utf-8"))
        assert clk_res["clock"]["timezone"] == "Europe/Madrid"

        req_sched = urllib.request.Request(
            f"{base}/api/schedules",
            data=json.dumps(
                {
                    "title": "Aviso puntual",
                    "prompt": "Revisar informe",
                    "preset": "once",
                    "run_date": "2026-12-28",
                    "time": "16:15",
                    "model": "demo",
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_sched, timeout=5.0) as resp:
            sched_res = json.loads(resp.read().decode("utf-8"))
        assert sched_res["task"]["schedule_expr"] == "@once 2026-12-28 16:15"

        # 4) Chat SSE stream invokes built-in assistant tool to create scheduled task
        stream_round = {"n": 0}

        def _fake_sse(*_args: Any, **_kwargs: Any):
            stream_round["n"] += 1
            if stream_round["n"] == 1:
                yield {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_chat_1",
                                        "type": "function",
                                        "function": {
                                            "name": CREATE_TASK_FN,
                                            "arguments": json.dumps(
                                                {
                                                    "title": "Tarea por chat",
                                                    "prompt": "Resumir noticias",
                                                    "preset": "daily",
                                                    "time": "09:15",
                                                }
                                            ),
                                        },
                                    }
                                ]
                            }
                        }
                    ]
                }
            else:
                yield {"choices": [{"delta": {"content": "Tarea creada correctamente."}}]}

        with (
            patch("llmctl.web_ui.stream_sse_json", side_effect=_fake_sse),
            patch("llmctl.web_ui.resolve_model_ctx_size", return_value=8192),
            patch(
                "llmctl.web_ui.fit_messages_to_context",
                side_effect=lambda _c, **kw: (kw["messages"], {}),
            ),
        ):
            req_chat = urllib.request.Request(
                f"{base}/api/chat",
                data=json.dumps(
                    {
                        "model": "demo",
                        "ephemeral": True,
                        "messages": [
                            {
                                "role": "user",
                                "content": "Crea una tarea programada diaria a las 09:15",
                            }
                        ],
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_chat, timeout=5.0) as resp:
                sse_raw = resp.read().decode("utf-8")
        assert "event: tool" in sse_raw
        assert "create_scheduled_task" in sse_raw
        assert "Tarea creada correctamente." in sse_raw
        assert any(t.title == "Tarea por chat" for t in list_scheduled_tasks(cfg))
    finally:
        server.shutdown()
        server.server_close()


def test_frontend_static_wiring_for_v021() -> None:
    # Bug #8 fix: every .nav-btn[data-view] (including navHealth & navModels) is wired dynamically
    assert "document.querySelectorAll('.nav-btn[data-view]')" in SPA_JS
    assert 'id="navHealth" data-view="health"' in SPA_HTML
    assert 'id="navModels" data-view="models"' in SPA_HTML
    # Markdown polish & inline <think> extraction
    assert "function splitThinkBlocks(" in SPA_JS
    assert '<div class="table-wrap"><table>' in SPA_JS
    # Clock, once schedule, rename, RAG search, Telegram assistant toggle
    for elem_id in (
        'id="schedClockCard"',
        'id="schedTzSelect"',
        'id="schedDate"',
        'id="syncBrowserClockBtn"',
        'id="notifTgAssistantChk"',
    ):
        assert elem_id in SPA_HTML
    for symbol in ("renameConversation(", "schedule_updated", "mcp_updated"):
        assert symbol in SPA_JS
