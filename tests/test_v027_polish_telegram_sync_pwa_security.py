"""Tests for v0.27.0: journalctl logs, models_max, reload, Telegram history sync, PWA, auth."""

from __future__ import annotations

import json
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from llmctl.config import AppConfig, hash_web_password, load_config
from llmctl.history import get_web_conversation, list_web_conversations
from llmctl.presets import add_preset
from llmctl.telegram_bot import (
    handle_telegram_command,
    load_telegram_conversation_history,
    reset_telegram_conversation,
)
from llmctl.web_models import _read_recent_logs, update_models_max_from_web
from llmctl.web_sessions import (
    LoginRateLimiter,
    create_persistent_session,
    list_persistent_sessions,
    revoke_other_persistent_sessions,
)
from llmctl.web_spa import SPA_CSS, SPA_HTML, SPA_JS
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path, *, require_login: bool = False, password_hash: str = "") -> AppConfig:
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
        models_max=1,
        homelab_enabled=require_login,
        homelab_require_login=require_login,
        homelab_password_hash=password_hash,
    )


def test_read_recent_logs_falls_back_to_systemd_journalctl(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    fake_proc = subprocess.CompletedProcess(
        args=["journalctl"],
        returncode=0,
        stdout="Dec 06 19:00:00 host llama-server[1]: listening\nDec 06 19:00:01 host ready\n",
        stderr="",
    )
    with (
        patch("llmctl.web_models.sys.platform", "linux"),
        patch("llmctl.web_models.shutil.which", return_value="/usr/bin/journalctl"),
        patch("llmctl.web_models.subprocess.run", return_value=fake_proc),
    ):
        source, lines = _read_recent_logs(cfg, max_lines=50)
    assert source == "journalctl --user -u llama-server"
    assert len(lines) == 2
    assert "listening" in lines[0]


def test_telegram_conversations_persist_to_history_db_and_reset(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)

    def _ok_health(_c: AppConfig) -> tuple[bool, dict[str, Any]]:
        return True, {
            "active": True,
            "host": "demo",
            "endpoint": "http://127.0.0.1:18081",
            "loaded_models": ["demo-llm"],
            "available_models": ["demo-llm"],
        }

    calls = {"n": 0}

    def _fake_req(_url: str, *, payload: dict[str, Any], **_kw: Any) -> dict[str, Any]:
        calls["n"] += 1
        return {"choices": [{"message": {"content": f"Respuesta persistida #{calls['n']}"}}]}

    r1 = handle_telegram_command(
        cfg,
        "Anota que mañana tengo cita médica",
        persist_history=True,
        requester=_fake_req,
        health_checker=_ok_health,
    )
    assert "Respuesta persistida #1" in r1

    cid, turns = load_telegram_conversation_history(cfg)
    assert cid
    assert len(turns) == 2
    saved = get_web_conversation(cfg, cid)
    assert saved is not None
    assert saved.title.startswith("Telegram ·")

    # Follow-up appends to the SAME persisted conversation
    r2 = handle_telegram_command(
        cfg,
        "¿A qué hora me recomiendas salir?",
        persist_history=True,
        requester=_fake_req,
        health_checker=_ok_health,
    )
    assert "Respuesta persistida #2" in r2
    cid2, turns2 = load_telegram_conversation_history(cfg)
    assert cid2 == cid
    assert len(turns2) == 4

    # /nueva detaches active thread while keeping previous conversation archived in history DB
    handle_telegram_command(cfg, "/nueva", persist_history=True, health_checker=_ok_health)
    cid3, turns3 = load_telegram_conversation_history(cfg)
    assert cid3 == ""
    assert turns3 == []
    all_convs = list_web_conversations(cfg)
    assert any(c.id == cid for c in all_convs)
    reset_telegram_conversation(cfg)


def test_login_rate_limiter_and_session_management_helpers(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    limiter = LoginRateLimiter(max_attempts=3, window_seconds=120.0)
    assert limiter.check("10.0.0.5") == (True, 0)
    limiter.record_failure("10.0.0.5")
    limiter.record_failure("10.0.0.5")
    assert limiter.check("10.0.0.5")[0] is True
    limiter.record_failure("10.0.0.5")
    allowed, retry_after = limiter.check("10.0.0.5")
    assert allowed is False
    assert retry_after >= 1
    limiter.reset("10.0.0.5")
    assert limiter.check("10.0.0.5") == (True, 0)

    t1 = create_persistent_session(cfg)
    t2 = create_persistent_session(cfg)
    sessions = list_persistent_sessions(cfg, current_token=t1)
    assert len(sessions) == 2
    assert sum(1 for s in sessions if s["is_current"]) == 1

    revoked = revoke_other_persistent_sessions(cfg, keep_token=t1)
    assert revoked == 1
    remaining = list_persistent_sessions(cfg, current_token=t1)
    assert len(remaining) == 1
    assert remaining[0]["is_current"] is True
    assert t2 != t1


def test_web_api_manifest_models_max_reload_and_auth_hardening(tmp_path: Path) -> None:
    pw_hash = hash_web_password("super-secret-pass")
    cfg = _make_cfg(tmp_path, require_login=True, password_hash=pw_hash)
    add_preset(
        cfg.models_ini,
        "alpha",
        "org/Alpha-GGUF:Q4_K_M",
        extra_options={"ctx-size": "4096", "n-gpu-layers": "0"},
    )

    server = create_web_server(cfg, host="127.0.0.1", port=0, default_model="alpha")
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        # 1) Public PWA manifest served even when login is enabled
        with urllib.request.urlopen(f"{base}/manifest.webmanifest", timeout=5.0) as r:
            assert r.status == 200
            manifest = json.loads(r.read().decode("utf-8"))
        assert manifest["short_name"] == "llmctl"
        assert manifest["display"] == "standalone"

        # 2) Login successfully twice (2 devices)
        req_ok = urllib.request.Request(
            f"{base}/api/auth/login",
            data=json.dumps({"password": "super-secret-pass"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_ok, timeout=5.0) as r_login:
            cookie1 = r_login.headers.get("Set-Cookie", "").split(";", 1)[0]
        with urllib.request.urlopen(req_ok, timeout=5.0) as r_login2:
            assert r_login2.status == 200

        # List sessions + revoke other sessions
        req_sess = urllib.request.Request(
            f"{base}/api/auth/sessions", headers={"Cookie": cookie1}, method="GET"
        )
        with urllib.request.urlopen(req_sess, timeout=5.0) as r_s:
            s_data = json.loads(r_s.read().decode("utf-8"))
        assert s_data["count"] == 2

        req_rev = urllib.request.Request(
            f"{base}/api/auth/sessions/revoke-others",
            data=b"{}",
            headers={"Content-Type": "application/json", "Cookie": cookie1},
            method="POST",
        )
        with urllib.request.urlopen(req_rev, timeout=5.0) as r_rev:
            rev_data = json.loads(r_rev.read().decode("utf-8"))
        assert rev_data["revoked"] == 1

        # 3) POST /api/models/parallel-limit updates models_max in config.toml
        req_par = urllib.request.Request(
            f"{base}/api/models/parallel-limit",
            data=json.dumps({"models_max": 3}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Cookie": cookie1},
            method="POST",
        )
        with urllib.request.urlopen(req_par, timeout=5.0) as r_par:
            par_data = json.loads(r_par.read().decode("utf-8"))
        assert par_data["models_max"] == 3
        reloaded_cfg = load_config(config_path=cfg.config_file)
        assert reloaded_cfg.models_max == 3

        # 4) PUT /api/models/alpha with reload=true calls unload + load
        with (
            patch("llmctl.web_models.unload_model_via_api", return_value=(True, "unloaded")),
            patch("llmctl.web_models.load_model_via_api", return_value=(True, "loaded")),
        ):
            req_put = urllib.request.Request(
                f"{base}/api/models/alpha",
                data=json.dumps({"options": {"temp": "0.6"}, "reload": True}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Cookie": cookie1},
                method="PUT",
            )
            with urllib.request.urlopen(req_put, timeout=5.0) as r_put:
                put_data = json.loads(r_put.read().decode("utf-8"))
        assert put_data["reloaded"] is True

        # 5) Login rate limit returns 429 after 8 failed attempts
        for _ in range(8):
            req_bad = urllib.request.Request(
                f"{base}/api/auth/login",
                data=json.dumps({"password": "wrong"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(req_bad, timeout=5.0)
            assert exc.value.code == 401

        req_blocked = urllib.request.Request(
            f"{base}/api/auth/login",
            data=json.dumps({"password": "wrong"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_429:
            urllib.request.urlopen(req_blocked, timeout=5.0)
        assert exc_429.value.code == 429
    finally:
        server.shutdown()
        server.server_close()

    # Invalid models_max rejected cleanly
    with pytest.raises(ValueError):
        update_models_max_from_web(cfg, 99)


def test_frontend_custom_modals_pwa_mcp_search_and_telegram_shortcut() -> None:
    assert 'rel="manifest" href="/manifest.webmanifest"' in SPA_HTML
    assert 'id="uiModalOverlay"' in SPA_HTML
    assert 'id="navNotifications"' in SPA_HTML
    assert 'id="mcpCatalogSearch"' in SPA_HTML
    assert 'id="modelsMaxSelect"' in SPA_HTML
    assert ".ui-modal-overlay" in SPA_CSS
    assert "function uiConfirm(" in SPA_JS
    assert "function uiPrompt(" in SPA_JS
    assert "window.confirm(" not in SPA_JS
    assert "mod-ed-save-reload" in SPA_JS
