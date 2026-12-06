"""Tests for v0.26.0: expanded MCP catalog and upgraded Telegram conversational assistant."""

from __future__ import annotations

import io
import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from llmctl.config import AppConfig
from llmctl.mcp_client import (
    POPULAR_MCP_CATALOG,
    McpServerConfig,
    list_popular_mcp_catalog,
    save_mcp_server,
)
from llmctl.notifications import save_notification_settings
from llmctl.telegram_bot import (
    TELEGRAM_BOT_COMMANDS,
    TelegramAssistantDaemon,
    delete_telegram_webhook,
    detect_local_stt_backend,
    get_active_telegram_status,
    handle_telegram_command,
    inspect_telegram_bot,
    register_telegram_commands,
    transcribe_telegram_voice,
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


def _ok_health(_cfg: AppConfig) -> tuple[bool, dict[str, Any]]:
    return True, {
        "active": True,
        "host": "demo-host",
        "endpoint": "http://127.0.0.1:18081",
        "loaded_models": ["demo-llm"],
        "available_models": ["demo-llm"],
    }


def test_expanded_mcp_catalog_personal_and_homelab() -> None:
    catalog = list_popular_mcp_catalog()
    ids = {str(item["id"]) for item in catalog}
    categories = {str(item["category"]) for item in catalog}

    assert len(POPULAR_MCP_CATALOG) >= 21
    assert len(ids) == len(POPULAR_MCP_CATALOG), "MCP catalog IDs must be unique"
    for expected_id in (
        "docker",
        "n8n",
        "grafana",
        "tavily",
        "wikipedia",
        "youtube-transcript",
        "zotero",
        "sequential-thinking",
        "time",
        "google-calendar",
        "slack",
    ):
        assert expected_id in ids
    assert {"Homelab", "Web", "Notas", "Productividad", "Archivos"}.issubset(categories)


def test_telegram_multiturn_history_reset_and_mcps_connected_icon(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    srv = McpServerConfig(
        id="srv1",
        name="Wikipedia",
        transport="stdio",
        command="uvx",
        args=["wikipedia-mcp"],
        enabled=True,
        last_status="connected",
        cached_tools=[{"name": "search", "description": "Search Wikipedia"}],
    )
    save_mcp_server(cfg, srv)

    # /mcps must show green dot for last_status == "connected"
    mcps_reply = handle_telegram_command(cfg, "/mcps", health_checker=_ok_health)
    assert "🟢 **Wikipedia**" in mcps_reply

    # Multi-turn conversation preserves previous turns and /nueva clears them
    seen_payloads: list[dict[str, Any]] = []

    def _fake_requester(_url: str, *, payload: dict[str, Any], **_kw: Any) -> dict[str, Any]:
        seen_payloads.append(payload)
        turn_no = len(seen_payloads)
        return {"choices": [{"message": {"content": f"Respuesta turno {turn_no}"}}]}

    history: list[dict[str, str]] = []
    r1 = handle_telegram_command(
        cfg,
        "Hola, estoy preparando un viaje",
        history=history,
        requester=_fake_requester,
        health_checker=_ok_health,
    )
    assert "Respuesta turno 1" in r1
    assert len(history) == 2

    r2 = handle_telegram_command(
        cfg,
        "¿Qué debería llevar en la maleta?",
        history=history,
        requester=_fake_requester,
        health_checker=_ok_health,
    )
    assert "Respuesta turno 2" in r2
    msgs2 = seen_payloads[1]["messages"]
    assert any(m["role"] == "user" and "viaje" in m["content"] for m in msgs2)
    assert any(m["role"] == "assistant" and "Respuesta turno 1" in m["content"] for m in msgs2)

    r_reset = handle_telegram_command(cfg, "/nueva", history=history, health_checker=_ok_health)
    assert "reiniciada" in r_reset
    assert history == []


def test_telegram_voice_note_and_local_stt_helpers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    daemon = TelegramAssistantDaemon(cfg)
    sent: list[tuple[str, str]] = []

    def _capture_reply(_tok: str, cid: str, body: str) -> tuple[bool, str]:
        sent.append((cid, body))
        return True, "ok"

    voice_update = {
        "update_id": 101,
        "message": {
            "chat": {"id": 555000},
            "voice": {"file_id": "AwACAgQAAxkBAA"},
        },
    }

    # 1) No local STT installed -> helpful reply instead of silent drop
    ok1 = daemon.process_update(
        voice_update,
        allowed_chat_id="555000",
        bot_token="123456:ABCDEFGHIJKLMNOPQRSTUVWX",
        reply_fn=_capture_reply,
        voice_transcriber=lambda _tok, _fid: ("", "no_stt"),
    )
    assert ok1 is True
    assert "nota de voz" in sent[0][1]
    assert "micrófono" in sent[0][1]

    # 2) Local STT succeeds -> echoes transcript and executes spoken command
    ok2 = daemon.process_update(
        voice_update,
        allowed_chat_id="555000",
        bot_token="123456:ABCDEFGHIJKLMNOPQRSTUVWX",
        reply_fn=_capture_reply,
        command_fn=lambda _c, txt: f"Ejecutado: {txt}",
        voice_transcriber=lambda _tok, _fid: ("pon una alarma a las ocho", ""),
    )
    assert ok2 is True
    assert "🎙️ _«pon una alarma a las ocho»_" in sent[1][1]
    assert "Ejecutado: pon una alarma a las ocho" in sent[1][1]
    assert daemon.status_snapshot()["messages_handled"] == 2

    # 3) detect_local_stt_backend + transcribe_telegram_voice with mocked whisper-cpp
    fake_model = tmp_path / "ggml-base.bin"
    fake_model.write_bytes(b"model")
    monkeypatch.setenv("LLMCTL_WHISPER_MODEL", str(fake_model))
    monkeypatch.delenv("LLMCTL_WHISPER_CMD", raising=False)

    def _fake_which(name: str) -> str | None:
        if name == "whisper-cli":
            return "/usr/bin/whisper-cli"
        return None

    class _FakeResp:
        def __init__(self, payload: bytes) -> None:
            self._buf = io.BytesIO(payload)

        def read(self, n: int = -1) -> bytes:
            return self._buf.read(n)

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

    with (
        patch("llmctl.telegram_bot.shutil.which", side_effect=_fake_which),
        patch(
            "llmctl.telegram_bot._telegram_api_call",
            return_value={"ok": True, "result": {"file_path": "voice/file_0.ogg"}},
        ),
        patch("llmctl.telegram_bot.urllib.request.urlopen", return_value=_FakeResp(b"OggS")),
        patch(
            "llmctl.telegram_bot.subprocess.run",
            return_value=subprocess.CompletedProcess(
                args=["whisper-cli"], returncode=0, stdout="hola llmctl\n", stderr=""
            ),
        ),
    ):
        kind, binary = detect_local_stt_backend()
        assert kind == "whisper-cpp"
        assert binary == "/usr/bin/whisper-cli"
        transcript, err = transcribe_telegram_voice("123456:ABCDEFGHIJKLMNOPQRSTUVWX", "file_0")
        assert err == ""
        assert transcript == "hola llmctl"


def test_telegram_inspect_daemon_loop_and_web_api_detect(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    demo_token = "123456:ABCDEFGHIJKLMNOPQRSTUVWX"
    save_notification_settings(
        cfg,
        {
            "telegram_enabled": True,
            "telegram_assistant_enabled": True,
            "telegram_bot_token": demo_token,
            "telegram_chat_id": "987654321",
        },
    )

    # Error branches of inspect_telegram_bot
    assert inspect_telegram_bot("")["ok"] is False
    assert inspect_telegram_bot("bad-token-format")["ok"] is False

    def _fake_api(
        _tok: str, method: str, *, payload: dict[str, Any] | None = None, **_kw: Any
    ) -> dict[str, Any]:
        if method == "getMe":
            return {"ok": True, "result": {"is_bot": True, "username": "demo_llm_bot"}}
        if method == "getWebhookInfo":
            return {"ok": True, "result": {"url": "https://old.example/hook"}}
        if method == "deleteWebhook":
            return {"ok": True, "result": True}
        if method == "setMyCommands":
            assert payload is not None
            assert len(payload["commands"]) == len(TELEGRAM_BOT_COMMANDS)
            return {"ok": True, "result": True}
        return {"ok": True, "result": {}}

    fake_updates = [
        {
            "update_id": 77,
            "message": {"chat": {"id": 987654321, "username": "demo_user"}, "text": "/start"},
        }
    ]

    with (
        patch("llmctl.telegram_bot._telegram_api_call", side_effect=_fake_api),
        patch("llmctl.telegram_bot.fetch_telegram_updates", return_value=fake_updates),
    ):
        assert register_telegram_commands(demo_token) is True
        assert delete_telegram_webhook(demo_token) is True
        res = inspect_telegram_bot(demo_token, clear_webhook=True)
        assert res["ok"] is True
        assert res["bot_username"] == "demo_llm_bot"
        assert res["bot_link"] == "https://t.me/demo_llm_bot"
        assert res["has_webhook"] is False
        assert res["commands_registered"] is True
        assert res["detected_chat_id"] == "987654321"
        assert res["detected_chat_label"] == "demo_user"

    # Exercise TelegramAssistantDaemon start/run_loop bootstrap + 409 webhook recovery + stop
    daemon = TelegramAssistantDaemon(cfg, poll_timeout=2)
    poll_calls = {"n": 0}

    def _fake_poll(_tok: str, *, offset: int = 0, poll_timeout: int = 15) -> list[dict[str, Any]]:
        poll_calls["n"] += 1
        if poll_calls["n"] == 1:
            raise urllib.error.HTTPError("https://api.telegram.org", 409, "Conflict", None, None)
        if poll_calls["n"] == 2:
            return fake_updates
        daemon._stop_event.set()
        return []

    with (
        patch("llmctl.telegram_bot._telegram_api_call", side_effect=_fake_api),
        patch("llmctl.telegram_bot.fetch_telegram_updates", side_effect=_fake_poll),
    ):
        daemon.start()
        deadline = time.time() + 3.0
        while daemon._thread and daemon._thread.is_alive() and time.time() < deadline:
            time.sleep(0.05)
        snap = get_active_telegram_status(cfg)
        assert snap["bot_username"] == "demo_llm_bot"
        assert snap["last_poll_ok"] is True
        daemon.stop()

    # Web API exposes telegram_status on GET /api/notifications/config and POST detect endpoint
    server = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo")
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(f"{base}/api/notifications/config", timeout=5.0) as r:
            cfg_data = json.loads(r.read().decode("utf-8"))
        assert "telegram_status" in cfg_data
        assert cfg_data["telegram_status"] == get_active_telegram_status(cfg)

        with (
            patch("llmctl.telegram_bot._telegram_api_call", side_effect=_fake_api),
            patch("llmctl.telegram_bot.fetch_telegram_updates", return_value=fake_updates),
        ):
            req = urllib.request.Request(
                f"{base}/api/notifications/telegram/detect",
                data=json.dumps({"clear_webhook": True}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5.0) as r2:
                det = json.loads(r2.read().decode("utf-8"))
        assert det["ok"] is True
        assert det["detected_chat_id"] == "987654321"
        assert det["bot_username"] == "demo_llm_bot"
    finally:
        server.shutdown()
        server.server_close()

    # Frontend hooks exist
    assert 'id="detectTgBtn"' in SPA_HTML
    assert 'id="notifTgBotLink"' in SPA_HTML
    assert "/api/notifications/telegram/detect" in SPA_JS
