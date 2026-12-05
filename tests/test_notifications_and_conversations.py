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
    import urllib.parse

    cfg = _make_config(tmp_path)
    received_discord: list[dict[str, Any]] = []
    tg_calls: list[dict[str, Any]] = []

    saved = notifications.save_notification_settings(
        cfg,
        {
            "browser_push_enabled": True,
            "telegram_enabled": True,
            "telegram_bot_token": "123456:SUPER-SECRET-BOT-TOKEN",
            "telegram_chat_id": "998877",
            "discord_enabled": True,
            "discord_webhook_url": "https://discord.com/api/webhooks/123456789/secret-hook",
        },
    )
    cfg_path = notifications.notifications_config_path(cfg)
    assert cfg_path.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(cfg_path.stat().st_mode) == 0o600

    # Invalid non-Discord SSRF URLs must be rejected
    with pytest.raises(ValueError):
        notifications.validate_discord_webhook_url("http://127.0.0.1:8080/api/webhooks/1/a")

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

    class _FakeResp:
        status = 204

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"ok": true}'

    def _intercept_urlopen(req: Any, *args: Any, **kwargs: Any) -> Any:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        payload = json.loads(req.data.decode("utf-8"))
        if host == "api.telegram.org":
            tg_calls.append(payload)
            return _FakeResp()
        if host == "discord.com":
            received_discord.append(payload)
            return _FakeResp()
        raise AssertionError(f"Unexpected outbound host: {host}")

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


def test_telegram_html_formatting_chunking_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    sample_md = (
        "## Guía rápida\n\n"
        "Necesito saber **en qué ciudad estás** y *condiciones*.\n\n"
        "🌡️ **< 10 °C**\n"
        "- Abrigo grueso & bufanda\n"
        "- Botas ~~viejas~~ nuevas\n\n"
        "> Lleva paraguas si llovizna\n\n"
        "Usa `llmctl top` o visita [tiempo](https://example.com/clima).\n\n"
        "```bash\necho '<ok>'\n```\n\n"
        "---"
    )
    rendered = notifications.markdown_to_telegram_html(sample_md)
    assert "<b>Guía rápida</b>" in rendered
    assert "<b>en qué ciudad estás</b>" in rendered
    assert "<i>condiciones</i>" in rendered
    assert "🌡️ <b>&lt; 10 °C</b>" in rendered
    assert "• Abrigo grueso &amp; bufanda" in rendered
    assert "<s>viejas</s>" in rendered
    assert "<blockquote>Lleva paraguas si llovizna</blockquote>" in rendered
    assert "<code>llmctl top</code>" in rendered
    assert '<a href="https://example.com/clima">tiempo</a>' in rendered
    assert "<pre><code>echo '&lt;ok&gt;'</code></pre>" in rendered
    assert "**" not in rendered

    sent: list[dict[str, Any]] = []

    class _OkResp:
        status = 200

        def __enter__(self) -> _OkResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"ok": true}'

    def _capture(req: Any, *args: Any, **kwargs: Any) -> Any:
        sent.append(json.loads(req.data.decode("utf-8")))
        return _OkResp()

    monkeypatch.setattr(notifications.urllib.request, "urlopen", _capture)

    # 1. Clean HTML send without [OK]
    ok, _ = notifications.send_telegram_notification(
        "123:ABC", "999", title="Prueba", body=sample_md, status="ok"
    )
    assert ok is True
    assert len(sent) == 1
    assert sent[0]["parse_mode"] == "HTML"
    assert sent[0]["text"].startswith("<b>Prueba</b>\n\n")
    assert "[OK]" not in sent[0]["text"]

    # 2. Error message uses clean warning header (no [ERROR])
    sent.clear()
    ok_e, _ = notifications.send_telegram_notification(
        "123:ABC", "999", title="Prueba", body="Timeout", status="error"
    )
    assert ok_e is True
    assert "[ERROR]" not in sent[0]["text"]
    assert "⚠️ <b>Prueba</b>" in sent[0]["text"]

    # 3. Long message splits cleanly into multiple Telegram messages
    sent.clear()
    long_body = "\n\n".join(f"Párrafo **{idx}**: " + ("texto " * 60) for idx in range(15))
    ok_l, _ = notifications.send_telegram_notification(
        "123:ABC", "999", title="Informe largo", body=long_body, status="ok"
    )
    assert ok_l is True
    assert len(sent) >= 2
    assert all(len(m["text"]) <= 3950 for m in sent)

    # 4. HTTP 400 HTML error triggers clean plain-text fallback (no ** or [OK])
    sent.clear()
    attempt = {"n": 0}

    def _fail_html_once(req: Any, *args: Any, **kwargs: Any) -> Any:
        payload = json.loads(req.data.decode("utf-8"))
        sent.append(payload)
        attempt["n"] += 1
        if attempt["n"] == 1 and payload.get("parse_mode") == "HTML":
            raise urllib.error.HTTPError(
                req.full_url, 400, "Bad Request", {}, io.BytesIO(b"can't parse entities")
            )
        return _OkResp()

    monkeypatch.setattr(notifications.urllib.request, "urlopen", _fail_html_once)
    ok_fb, _ = notifications.send_telegram_notification(
        "123:ABC", "999", title="Prueba", body="Hola **mundo**\n- Uno", status="ok"
    )
    assert ok_fb is True
    assert len(sent) == 2
    assert sent[0].get("parse_mode") == "HTML"
    assert "parse_mode" not in sent[1]
    assert "**" not in sent[1]["text"]
    assert "[OK]" not in sent[1]["text"]
    assert "• Uno" in sent[1]["text"]
