"""Regression tests for v0.42.0 Phase B hardening, runtime edge cases, and WCAG 2.2 (issue #143)."""

from __future__ import annotations

import io
import json
import threading
import urllib.error
import urllib.request
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from llmctl.attachments import AttachmentError, _read_zip_member_safely
from llmctl.config import AppConfig
from llmctl.live_sync import StateWatcherDaemon
from llmctl.service.process import ProcessBackend
from llmctl.turn_engine import ContextOverflowController
from llmctl.users import create_user, set_user_password
from llmctl.web_spa import SPA_CSS, SPA_HTML, SPA_JS
from llmctl.web_ui import create_web_server


def test_read_zip_member_safely_enforces_actual_decompressed_cap() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", b"A" * 4096)
    buf.seek(0)
    with (
        zipfile.ZipFile(buf, "r") as zf,
        pytest.raises(AttachmentError, match=r"límite seguro|uncompressed limit"),
    ):
        _read_zip_member_safely(zf, "word/document.xml", "bomb.docx", max_bytes=1024)


def test_secure_cookie_under_https_and_session_revocation_on_password_change(
    app_config: AppConfig,
) -> None:
    user = create_user(app_config, username="alice", display_name="Alice", role="admin")
    set_user_password(app_config, user.id, "initial-pass")

    srv = create_web_server(app_config, host="127.0.0.1", port=0, default_model="demo")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        # Login #1 with X-Forwarded-Proto: https -> cookie must include "; Secure"
        req1 = urllib.request.Request(
            f"{base}/api/auth/login",
            data=json.dumps({"username": "alice", "password": "initial-pass"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Forwarded-Proto": "https"},
            method="POST",
        )
        with urllib.request.urlopen(req1, timeout=5.0) as r1:
            sc1 = r1.headers.get("Set-Cookie") or ""
        assert "; Secure" in sc1
        cookie1 = sc1.split(";", 1)[0]

        # Login #2 (another device)
        req2 = urllib.request.Request(
            f"{base}/api/auth/login",
            data=json.dumps({"username": "alice", "password": "initial-pass"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req2, timeout=5.0) as r2:
            cookie2 = (r2.headers.get("Set-Cookie") or "").split(";", 1)[0]

        # Change password from session 2 -> session 1 must be revoked
        pw_req = urllib.request.Request(
            f"{base}/api/users/{user.id}/password",
            data=json.dumps({"password": "new-strong-pass"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Cookie": cookie2},
            method="PUT",
        )
        with urllib.request.urlopen(pw_req, timeout=5.0) as rp:
            assert rp.status == 200

        # Session 1 is now unauthorized (401)
        chk1 = urllib.request.Request(f"{base}/api/config", headers={"Cookie": cookie1})
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(chk1, timeout=5.0)
        assert exc_info.value.code == 401
    finally:
        srv.shutdown()
        srv.server_close()


def test_turn_engine_low_avail_ctx_never_exceeds_avail_ctx(app_config: AppConfig) -> None:
    seen_ctxs: list[int] = []

    def _fake_fit(_cfg: object, *, ctx_size: int, messages: list[dict[str, object]], **_k: object):
        seen_ctxs.append(ctx_size)
        return messages, 0

    ctrl = ContextOverflowController(ctx_size=1024, tools=[], tools_enabled=False, max_retries=3)
    err = "request (900 tokens) exceeds the available context size (600 tokens)"
    with patch("llmctl.turn_engine.fit_messages_to_context", side_effect=_fake_fit):
        for _ in range(3):
            ok, _ = ctrl.recover(
                err, config=app_config, model="tiny", messages=[], requester=lambda *a: {}
            )
            assert ok is True
    assert all(c <= 600 for c in seen_ctxs), seen_ctxs


def test_state_watcher_tracks_schedule_wal_sidecars(app_config: AppConfig) -> None:
    watcher = StateWatcherDaemon(app_config)
    names = {p.name for _k, p, _ev, _uid in watcher._watched_files()}
    assert "global_schedules.db-wal" in names
    assert "schedules.db-wal" in names


def test_process_backend_cleans_server_if_web_proxy_spawn_fails(app_config: AppConfig) -> None:
    app_config.web_proxy = True
    backend = ProcessBackend(app_config)
    terminated: list[int] = []
    calls = {"n": 0}

    def _spawn(_argv: list[str], _fh: object) -> SimpleNamespace:
        calls["n"] += 1
        if calls["n"] == 1:
            return SimpleNamespace(pid=42424)
        raise OSError("web proxy failed")

    with (
        patch(
            "llmctl.service.process.ensure_available_server_ports", return_value=(False, 8080, 8081)
        ),
        patch("llmctl.service.process.build_server_argv", return_value=["llama-server"]),
        patch("llmctl.service.process.build_web_proxy_argv", return_value=["llmctl", "web"]),
        patch.object(backend, "_spawn_detached", side_effect=_spawn),
        patch(
            "llmctl.service.process.terminate_pid",
            side_effect=lambda pid, **_k: terminated.append(pid) or True,
        ),
    ):
        res = backend.start()

    assert res.ok is False
    assert terminated == [42424]


def test_phase_b_wcag_markers() -> None:
    assert 'id="sidebar" aria-label=' in SPA_HTML
    assert 'id="nodeNav" aria-label=' in SPA_HTML
    assert 'id="promptInput" aria-label=' in SPA_HTML
    assert 'id="convFilter" aria-label=' in SPA_HTML
    assert "conv-mgr-grid" in SPA_HTML and ".conv-mgr-grid" in SPA_CSS
    assert "animation-iteration-count: 1 !important" in SPA_CSS
    assert "safeRawUrl(link.central_url)" in SPA_JS
    for marker in (
        'class="btn btn-sm btn-danger del-btn" title=',
        'aria-label="Eliminar conector MCP"',
        'aria-label="Cambiar usuario activo"',
    ):
        assert marker in SPA_JS
