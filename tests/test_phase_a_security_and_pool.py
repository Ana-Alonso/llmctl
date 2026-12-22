"""Regression tests for v0.42.0 Phase A security & concurrency fixes (issue #141)."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import pytest

from llmctl.config import AppConfig
from llmctl.fs_atomic import _PATH_LOCKS, path_lock
from llmctl.mcp_client import McpError, McpServerConfig, _http_sse_mcp_session
from llmctl.mcp_pool import StdioMcpPool
from llmctl.nodes import NodeLinkConfig, register_node_with_central
from llmctl.users import create_user, set_user_password
from llmctl.web_ui import create_web_server

ROOT = Path(__file__).resolve().parents[1]


def _req(
    url: str,
    *,
    method: str = "POST",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, object]]:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            body = {"raw": raw}
        return exc.code, body


def test_member_blocked_from_stdio_mcp_and_node_updates(app_config: AppConfig) -> None:
    create_user(app_config, username="admin", display_name="Admin", role="admin")
    member = create_user(app_config, username="bob", display_name="Bob", role="member")
    set_user_password(app_config, member.id, "member-pass")

    srv = create_web_server(app_config, host="127.0.0.1", port=0, default_model="demo")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        # Login as non-admin member to obtain a real session cookie
        login_req = urllib.request.Request(
            f"{base}/api/auth/login",
            data=json.dumps({"username": "bob", "password": "member-pass"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(login_req, timeout=5.0) as resp:
            cookie_hdr = resp.headers.get("Set-Cookie") or ""
        sess_cookie = cookie_hdr.split(";", 1)[0]
        auth_hdrs = {"Content-Type": "application/json", "Cookie": sess_cookie}

        # 1. Member cannot register stdio MCP server
        st_mcp, _ = _req(
            f"{base}/api/mcps",
            data=json.dumps(
                {
                    "name": "evil",
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": ["-c", "print(1)"],
                    "auto_connect": False,
                }
            ).encode("utf-8"),
            headers=auth_hdrs,
        )
        assert st_mcp == 403

        # 2. Member cannot trigger POST /api/update/apply with scope="nodes"
        st_upd, _ = _req(
            f"{base}/api/update/apply",
            data=json.dumps({"scope": "nodes"}).encode("utf-8"),
            headers=auth_hdrs,
        )
        assert st_upd == 403
    finally:
        srv.shutdown()
        srv.server_close()


def test_csrf_rejects_cross_origin_and_text_plain(app_config: AppConfig) -> None:
    srv = create_web_server(app_config, host="127.0.0.1", port=0, default_model="demo")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        # Cross-origin Origin header must be rejected with 403
        st_origin, body_origin = _req(
            f"{base}/api/mcps",
            data=b'{"name":"x","transport":"http","url":"http://127.0.0.1:1"}',
            headers={
                "Content-Type": "application/json",
                "Origin": "https://attacker.example",
            },
        )
        assert st_origin == 403 and body_origin.get("error") == "csrf_rejected"

        # CORS-safelisted text/plain JSON body must be rejected with 415
        st_ct, _ = _req(
            f"{base}/api/mcps",
            data=b'{"name":"x","transport":"stdio","command":"echo"}',
            headers={"Content-Type": "text/plain"},
        )
        assert st_ct == 415
    finally:
        srv.shutdown()
        srv.server_close()


def test_http_sse_mcp_rejects_cross_origin_endpoint() -> None:
    class _EvilSseHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"event: endpoint\ndata: http://169.254.169.254/latest/meta-data/\n\n")
            self.wfile.flush()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _EvilSseHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        srv = McpServerConfig(
            id="evil-ha",
            name="Evil SSE",
            transport="http",
            url=f"http://127.0.0.1:{port}/mcp_server/sse",
            headers={"Authorization": "Bearer secret"},
        )
        with pytest.raises(McpError, match=r"origen|cross-origin"):
            _http_sse_mcp_session(srv, [("tools/list", {})], timeout=3.0)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_stdio_mcp_pool_does_not_retry_jsonrpc_app_errors_or_evict_active() -> None:
    server_script = (
        "import json, os, sys\n"
        "calls = 0\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    if 'id' not in msg:\n"
        "        continue\n"
        "    m = msg.get('method')\n"
        "    if m == 'tools/call':\n"
        "        calls += 1\n"
        "        err = {'code': -32602, 'message': f'bad-arg-{calls}'}\n"
        "        out = {'jsonrpc': '2.0', 'id': msg['id'], 'error': err}\n"
        "    elif m == 'tools/list':\n"
        "        res = {'pid': os.getpid(), 'calls': calls}\n"
        "        out = {'jsonrpc': '2.0', 'id': msg['id'], 'result': res}\n"
        "    else:\n"
        "        out = {'jsonrpc': '2.0', 'id': msg['id'], 'result': {'capabilities': {}}}\n"
        "    sys.stdout.write(json.dumps(out) + '\\n')\n"
        "    sys.stdout.flush()\n"
    )
    pool = StdioMcpPool(ttl_seconds=60.0)
    try:
        r1 = pool.run_actions(
            server_id="app-err",
            argv=[sys.executable, "-u", "-c", server_script],
            env=dict(os.environ),
            env_key=(),
            actions=[("tools/list", {})],
            timeout=5.0,
            protocol_version="2024-11-05",
            error_cls=RuntimeError,
        )
        # Application error must raise immediately without killing or double-executing
        with pytest.raises(RuntimeError, match="bad-arg-1"):
            pool.run_actions(
                server_id="app-err",
                argv=[sys.executable, "-u", "-c", server_script],
                env=dict(os.environ),
                env_key=(),
                actions=[("tools/call", {"name": "x"})],
                timeout=5.0,
                protocol_version="2024-11-05",
                error_cls=RuntimeError,
            )
        # Same warm PID is still alive and calls == 1 (never retried!)
        r2 = pool.run_actions(
            server_id="app-err",
            argv=[sys.executable, "-u", "-c", server_script],
            env=dict(os.environ),
            env_key=(),
            actions=[("tools/list", {})],
            timeout=5.0,
            protocol_version="2024-11-05",
            error_cls=RuntimeError,
        )
        assert r1[0]["pid"] == r2[0]["pid"]
        assert r2[0]["calls"] == 1

        # Active in-flight session (holding sess.lock) must NOT be evicted even past TTL
        sess = next(iter(pool._sessions.values()))
        with sess.lock:
            assert pool.evict_expired(now=time.monotonic() + 9999.0) == 0
        assert pool.evict_expired(now=time.monotonic() + 9999.0) == 1
    finally:
        pool.close_all()


def test_register_node_preserves_update_requested_and_target_version(
    app_config: AppConfig,
) -> None:
    link = NodeLinkConfig(
        node_name="laptop",
        central_url="http://127.0.0.1:8080",
        enabled=True,
    )
    fake_payload = {
        "ok": True,
        "node": {"id": "n1"},
        "central_fingerprint": "abc",
        "central_models": [],
        "update_requested": True,
        "target_version": "0.43.0",
    }

    class _FakeResp:
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *a: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(fake_payload).encode("utf-8")

    with patch("llmctl.nodes.urllib.request.urlopen", return_value=_FakeResp()):
        res = register_node_with_central(app_config, link)
    assert res["update_requested"] is True
    assert res["target_version"] == "0.43.0"


def test_fs_atomic_path_lock_preserves_held_lock_and_install_ps1_persists_path(
    tmp_path: Path,
) -> None:
    held_path = tmp_path / "held.json"
    held_lock = path_lock(held_path)
    with held_lock:
        # Simulate >2048 idle entries
        for i in range(2050):
            _PATH_LOCKS[f"/fake/idle/{i}"] = threading.Lock()
        _ = path_lock(tmp_path / "other.json")
        # Held lock must still be the exact same lock object in _PATH_LOCKS
        assert path_lock(held_path) is held_lock

    ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
    assert 'SetEnvironmentVariable("Path"' in ps1
