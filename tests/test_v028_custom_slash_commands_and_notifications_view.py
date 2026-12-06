"""Tests for v0.28.0: chat-created custom / slash commands & Gestión de notificaciones view."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from llmctl.assistant_tools import (
    CREATE_SLASH_CMD_FN,
    DELETE_SLASH_CMD_FN,
    LIST_SLASH_CMDS_FN,
    execute_builtin_assistant_tool,
    should_enable_assistant_tools,
)
from llmctl.config import AppConfig
from llmctl.live_sync import StateWatcherDaemon
from llmctl.notifications import NotificationBus
from llmctl.slash_commands import (
    delete_custom_slash_command,
    expand_custom_slash_command,
    load_custom_slash_commands,
    normalize_command_name,
    save_custom_slash_command,
)
from llmctl.telegram_bot import handle_telegram_command, register_telegram_commands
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


def test_slash_commands_store_normalization_and_expansion(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)

    # Normalizes leading slash and Spanish accents
    assert normalize_command_name("/Resúmen") == "resumen"
    with pytest.raises(ValueError):
        normalize_command_name("/status")
    with pytest.raises(ValueError):
        normalize_command_name("/learn")

    c1 = save_custom_slash_command(
        cfg,
        name="/resúmen",
        description="Resume en 5 puntos clave",
        prompt_template="Resume el siguiente texto en 5 puntos clave:\n{{input}}",
    )
    assert c1.name == "resumen"

    c2 = save_custom_slash_command(
        cfg,
        name="correo",
        description="Redacta correo formal",
        prompt_template="Redacta un correo profesional en español sobre el tema indicado.",
    )
    assert len(load_custom_slash_commands(cfg)) == 2

    matched, expanded = expand_custom_slash_command(cfg, "/resumen Texto largo de prueba")
    assert matched is not None and matched.name == "resumen"
    assert "5 puntos clave" in expanded and "Texto largo de prueba" in expanded

    matched2, expanded2 = expand_custom_slash_command(cfg, "/correo Pedir reunión el lunes")
    assert matched2 is not None and matched2.name == c2.name
    assert "Entrada del usuario:\nPedir reunión el lunes" in expanded2

    none_match, untouched = expand_custom_slash_command(cfg, "/inexistente hola")
    assert none_match is None and untouched == "/inexistente hola"

    assert delete_custom_slash_command(cfg, "/resumen") is True
    assert delete_custom_slash_command(cfg, "resumen") is False
    assert [c.name for c in load_custom_slash_commands(cfg)] == ["correo"]


def test_conversational_assistant_tools_create_list_delete_slash_commands(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    assert should_enable_assistant_tools(
        [{"role": "user", "content": "Crea un comando /traducir que traduzca al inglés"}]
    )

    res_create = json.loads(
        execute_builtin_assistant_tool(
            cfg,
            CREATE_SLASH_CMD_FN,
            {
                "name": "/traducir",
                "description": "Traduce al inglés natural",
                "prompt_template": "Traduce al inglés con tono natural:\n{{input}}",
            },
        )
    )
    assert res_create["ok"] is True
    assert res_create["command"]["cmd"] == "/traducir"

    res_list = json.loads(execute_builtin_assistant_tool(cfg, LIST_SLASH_CMDS_FN, {}))
    assert res_list["ok"] is True
    assert len(res_list["commands"]) == 1

    res_del = json.loads(
        execute_builtin_assistant_tool(cfg, DELETE_SLASH_CMD_FN, {"name": "/traducir"})
    )
    assert res_del["ok"] is True
    assert res_del["removed"] == "traducir"


def test_telegram_and_live_sync_custom_slash_commands(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    bus = NotificationBus()
    watcher = StateWatcherDaemon(cfg, bus=bus)
    watcher.poll_once(check_router=False)

    save_custom_slash_command(
        cfg,
        name="tldr",
        description="Resumen ultra corto",
        prompt_template="Haz un TL;DR de 1 frase:\n{{input}}",
    )
    emitted = watcher.poll_once(check_router=False)
    assert "commands_updated" in emitted

    # Telegram expands /tldr before calling the LLM
    seen: list[dict[str, Any]] = []

    def _fake_req(_url: str, *, payload: dict[str, Any], **_kw: Any) -> dict[str, Any]:
        seen.append(payload)
        return {"choices": [{"message": {"content": "Resumen breve."}}]}

    def _ok_health(_c: AppConfig) -> tuple[bool, dict[str, Any]]:
        return True, {
            "active": True,
            "host": "demo",
            "endpoint": "http://127.0.0.1:18081",
            "loaded_models": ["demo-llm"],
            "available_models": ["demo-llm"],
        }

    reply = handle_telegram_command(
        cfg, "/tldr Artículo extenso", requester=_fake_req, health_checker=_ok_health
    )
    assert "Resumen breve." in reply
    assert any("TL;DR" in str(m.get("content")) for m in seen[0]["messages"])

    # register_telegram_commands includes custom commands when config is passed
    captured_payload: dict[str, Any] = {}

    def _fake_tg(_tok: str, _method: str, *, payload: dict[str, Any] | None = None, **_kw: Any):
        if payload:
            captured_payload.update(payload)
        return {"ok": True}

    with patch("llmctl.telegram_bot._telegram_api_call", side_effect=_fake_tg):
        assert register_telegram_commands("123456:ABCDEFGHIJKLMNOPQRSTUVWX", config=cfg) is True
    cmd_names = {c["command"] for c in captured_payload.get("commands", [])}
    assert "tldr" in cmd_names


def test_web_api_commands_and_notifications_dedicated_view(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    server = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo")
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        req_post = urllib.request.Request(
            f"{base}/api/commands",
            data=json.dumps(
                {
                    "name": "ideas",
                    "description": "Genera 3 ideas rápidas",
                    "prompt_template": "Propón 3 ideas originales sobre: {{input}}",
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_post, timeout=5.0) as r1:
            assert r1.status == 200
            d1 = json.loads(r1.read().decode("utf-8"))
        assert d1["command"]["cmd"] == "/ideas"

        with urllib.request.urlopen(f"{base}/api/commands", timeout=5.0) as r2:
            d2 = json.loads(r2.read().decode("utf-8"))
        assert len(d2["commands"]) == 1

        req_del = urllib.request.Request(f"{base}/api/commands/ideas", method="DELETE")
        with urllib.request.urlopen(req_del, timeout=5.0) as r3:
            assert r3.status == 200

        with pytest.raises(urllib.error.HTTPError) as exc_404:
            urllib.request.urlopen(req_del, timeout=5.0)
        assert exc_404.value.code == 404
    finally:
        server.shutdown()
        server.server_close()

    # Dedicated "Gestión de notificaciones" sidebar view & removed from Programado
    assert 'id="navNotifications"' in SPA_HTML
    assert "Gestión de notificaciones" in SPA_HTML
    assert 'id="notificationsView"' in SPA_HTML
    assert 'id="navTelegram"' not in SPA_HTML

    sched_start = SPA_HTML.index('id="scheduledView"')
    sched_end = SPA_HTML.index('id="notificationsView"')
    sched_html = SPA_HTML[sched_start:sched_end]
    assert 'id="notifCard"' not in sched_html

    notif_start = SPA_HTML.index('id="notificationsView"')
    notif_end = SPA_HTML.index('id="mcpsView"')
    notif_html = SPA_HTML[notif_start:notif_end]
    assert 'id="notifCard"' in notif_html
    assert 'id="notifTgToken"' in notif_html

    assert "loadCustomCommands" in SPA_JS
    assert "commands_updated" in SPA_JS
