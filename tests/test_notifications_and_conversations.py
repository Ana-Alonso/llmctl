"""Offline tests for 90-day persistent conversations and multi-channel notifications."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl import history, notifications, web_ui
from llmctl.config import load_config
from llmctl.presets import add_preset


def _make_config(tmp_path: Path) -> Any:
    ini = tmp_path / "models.ini"
    add_preset(ini, "gemma-4", "google/gemma-4:Q4_K_M")
    return load_config(
        config_path=tmp_path / "config.toml",
        ini_override=ini,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )


def test_persistent_conversations_crud_and_90_day_cleanup(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    assert history.list_web_conversations(cfg) == []

    c1 = history.save_web_conversation(
        cfg,
        title="Charla reciente",
        model="gemma-4",
        messages=[
            {"role": "user", "content": "Hola"},
            {"role": "assistant", "content": "¡Hola!", "thinking": "saludar", "model": "gemma-4"},
        ],
    )
    c2 = history.save_web_conversation(
        cfg,
        title="Charla antigua",
        model="gemma-4",
        messages=[{"role": "user", "content": "Mensaje viejo"}],
    )

    # Backdate c2 to 95 days ago directly in SQLite to verify automatic 90-day pruning
    old_ts = (datetime.now(UTC) - timedelta(days=95)).isoformat(timespec="seconds")
    conn = sqlite3.connect(str(history.history_db_path(cfg)))
    conn.execute("UPDATE web_conversations SET updated_at = ? WHERE id = ?", (old_ts, c2.id))
    conn.commit()
    conn.close()

    remaining = history.list_web_conversations(cfg)
    assert [c.id for c in remaining] == [c1.id]
    assert history.get_web_conversation(cfg, c2.id) is None

    loaded = history.get_web_conversation(cfg, c1.id)
    assert loaded is not None
    assert len(loaded.messages) == 2
    assert loaded.messages[1]["thinking"] == "saludar"

    # Update existing conversation in-place
    updated = history.save_web_conversation(
        cfg,
        conv_id=c1.id,
        title="Charla reciente actualizada",
        model="gemma-4",
        messages=[*loaded.messages, {"role": "user", "content": "Seguimos"}],
    )
    assert updated.id == c1.id
    assert len(updated.messages) == 3

    assert history.delete_web_conversation(cfg, c1.id) is True
    assert history.delete_web_conversation(cfg, c1.id) is False


def test_notifications_settings_redaction_and_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_config(tmp_path)
    received_discord: list[dict[str, Any]] = []

    class _MockDiscord(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or "0")
            received_discord.append(json.loads(self.rfile.read(length).decode("utf-8")))
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockDiscord)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        saved = notifications.save_notification_settings(
            cfg,
            {
                "browser_push_enabled": True,
                "telegram_enabled": True,
                "telegram_bot_token": "123456:SUPER-SECRET-BOT-TOKEN",
                "telegram_chat_id": "998877",
                "discord_enabled": True,
                "discord_webhook_url": f"http://127.0.0.1:{port}/api/webhooks/secret-hook",
            },
        )
        cfg_path = notifications.notifications_config_path(cfg)
        assert cfg_path.is_file()
        if os.name != "nt":
            assert stat.S_IMODE(cfg_path.stat().st_mode) == 0o600

        # Public summary must NEVER leak raw tokens or webhook URLs
        pub = saved.to_public_dict()
        pub_dump = json.dumps(pub)
        assert "SUPER-SECRET-BOT-TOKEN" not in pub_dump
        assert "secret-hook" not in pub_dump
        assert pub["telegram_has_token"] is True
        assert pub["discord_has_webhook"] is True

        # Saving blank token preserves existing token
        preserved = notifications.save_notification_settings(
            cfg, {"telegram_bot_token": "", "discord_webhook_url": ""}
        )
        assert preserved.telegram_bot_token == "123456:SUPER-SECRET-BOT-TOKEN"
        assert "secret-hook" in preserved.discord_webhook_url

        # Mock Telegram HTTP call, use real local Discord mock + real NotificationBus
        tg_calls: list[dict[str, Any]] = []

        class _FakeResp:
            status = 200

            def __enter__(self) -> _FakeResp:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def read(self) -> bytes:
                return b'{"ok": true}'

        orig_urlopen = notifications.urllib.request.urlopen

        def _intercept_urlopen(req: Any, *args: Any, **kwargs: Any) -> Any:
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if "api.telegram.org" in url:
                tg_calls.append(json.loads(req.data.decode("utf-8")))
                return _FakeResp()
            return orig_urlopen(req, *args, **kwargs)

        monkeypatch.setattr(notifications.urllib.request, "urlopen", _intercept_urlopen)

        bus = notifications.NotificationBus()
        sub_q = bus.subscribe()
        res = notifications.dispatch_task_notifications(
            cfg,
            task_id=7,
            title="Resumen Diario",
            output_md="Todo completado sin incidencias.",
            status="ok",
            ran_at="2026-12-05 09:00",
            bus=bus,
        )
        assert res["browser"]["ok"] is True
        assert res["browser"]["subscribers"] == 1
        assert res["telegram"]["ok"] is True
        assert res["discord"]["ok"] is True
        assert tg_calls[0]["chat_id"] == "998877"
        assert received_discord[0]["embeds"][0]["title"] == "Resumen Diario"

        ev = sub_q.get_nowait()
        assert ev["event"] == "scheduled_done"
        assert ev["title"] == "Resumen Diario"
        bus.unsubscribe(sub_q)
    finally:
        srv.shutdown()
        srv.server_close()


def test_web_ui_conversations_and_notifications_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web_ui, "check_json_endpoint", lambda *_a, **_k: (True, {"status": "ok"}))
    cfg = _make_config(tmp_path)
    srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0, default_model="gemma-4")
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def _req(
        path: str, *, method: str = "GET", body: dict[str, Any] | None = None
    ) -> tuple[int, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        hdrs = {"Content-Type": "application/json"} if data is not None else {}
        r = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(r, timeout=5.0) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    try:
        st_s, saved = _req(
            "/api/conversations",
            method="POST",
            body={
                "title": "Conversación Web",
                "model": "gemma-4",
                "messages": [{"role": "user", "content": "Hola"}],
            },
        )
        assert st_s == 200
        cid = saved["conversation"]["id"]

        st_l, listed = _req("/api/conversations")
        assert st_l == 200
        assert listed["retention_days"] == 90
        assert listed["conversations"][0]["id"] == cid

        st_g, full = _req(f"/api/conversations/{cid}")
        assert st_g == 200 and full["messages"][0]["content"] == "Hola"

        st_d, deleted = _req(f"/api/conversations/{cid}", method="DELETE")
        assert st_d == 200 and deleted["deleted"] is True

        # Notifications API config & browser test
        st_nc, ncfg = _req(
            "/api/notifications/config",
            method="POST",
            body={
                "browser_push_enabled": True,
                "telegram_enabled": True,
                "telegram_bot_token": "tok-secret-999",
                "telegram_chat_id": "111",
            },
        )
        assert st_nc == 200
        assert "tok-secret-999" not in json.dumps(ncfg)
        assert ncfg["notifications"]["telegram_has_token"] is True

        st_nt, ntest = _req("/api/notifications/test", method="POST", body={"channel": "browser"})
        assert st_nt == 200 and ntest["ok"] is True
    finally:
        srv.shutdown()
        srv.server_close()
