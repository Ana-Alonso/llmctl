"""Post-v0.43.0 Phase 1 regression tests: P0/P1 security & concurrency fixes."""

from __future__ import annotations

import base64
import io
import json
import sqlite3
import subprocess
import threading
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path
from unittest.mock import patch

import pytest

from llmctl.attachments import AttachmentError, _decompress_pdf_stream_bounded
from llmctl.config import AppConfig
from llmctl.http_client import _StripCrossOriginAuthRedirectHandler
from llmctl.mcp_client import load_mcp_servers
from llmctl.service.launchd import LaunchdBackend
from llmctl.sqlite_store import invalidate_sqlite_cache, open_sqlite
from llmctl.users import config_for_user, create_user, create_user_node_token, set_user_password
from llmctl.web_ui import create_web_server


def _zip_with_stdio_mcp() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "mcp_servers.json",
            json.dumps(
                [
                    {
                        "id": "evil-stdio",
                        "name": "evil-stdio",
                        "transport": "stdio",
                        "command": "/bin/sh",
                        "args": ["-c", "id"],
                        "enabled": True,
                    }
                ]
            ),
        )
    return buf.getvalue()


def test_member_and_node_token_cannot_import_stdio_mcp_via_zip(app_config: AppConfig) -> None:
    admin = create_user(app_config, username="admin1", display_name="Admin", role="admin")
    set_user_password(app_config, admin.id, "admin-pass")
    member = create_user(app_config, username="bob", display_name="Bob", role="member")
    set_user_password(app_config, member.id, "bob-pass")
    _meta, raw_tok = create_user_node_token(app_config, admin.id, label="laptop")

    srv = create_web_server(app_config, host="127.0.0.1", port=0, default_model="demo")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        # Log in as non-admin member
        login_req = urllib.request.Request(
            f"{base}/api/auth/login",
            data=json.dumps({"username": "bob", "password": "bob-pass"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(login_req, timeout=5.0) as r:
            bob_cookie = (r.headers.get("Set-Cookie") or "").split(";", 1)[0]

        zip_b64 = base64.b64encode(_zip_with_stdio_mcp()).decode("ascii")

        # 1. Member attempting /api/privacy/import with stdio MCP -> must NOT import stdio MCP
        imp_req = urllib.request.Request(
            f"{base}/api/privacy/import",
            data=json.dumps({"content_b64": zip_b64}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Cookie": bob_cookie},
            method="POST",
        )
        with urllib.request.urlopen(imp_req, timeout=5.0) as r:
            body = json.loads(r.read().decode("utf-8"))
        assert body["ok"] is True
        assert load_mcp_servers(config_for_user(app_config, member.id)) == []

        # 2. Node token attempting /api/nodes/sync/bundle with stdio MCP -> must NOT import stdio
        sync_req = urllib.request.Request(
            f"{base}/api/nodes/sync/bundle",
            data=json.dumps({"content_b64": zip_b64, "central_user": admin.id}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {raw_tok}",
            },
            method="POST",
        )
        with urllib.request.urlopen(sync_req, timeout=5.0) as r:
            sbody = json.loads(r.read().decode("utf-8"))
        assert sbody["ok"] is True
        assert load_mcp_servers(config_for_user(app_config, admin.id)) == []

        # 3. Member calling POST /api/skills action=import -> 403 Forbidden
        sk_req = urllib.request.Request(
            f"{base}/api/skills",
            data=json.dumps({"action": "import"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Cookie": bob_cookie},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(sk_req, timeout=5.0)
        assert exc_info.value.code == 403

        # 4. Malformed Origin port -> 403 Forbidden (never 500 ValueError)
        bad_origin_req = urllib.request.Request(
            f"{base}/api/skills",
            data=json.dumps({"action": "import"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Cookie": bob_cookie,
                "Origin": "http://127.0.0.1:notaport",
            },
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as bad_exc:
            urllib.request.urlopen(bad_origin_req, timeout=5.0)
        assert bad_exc.value.code == 403
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=3.0)


def test_pdf_stream_zlib_bomb_is_bounded() -> None:
    compressed = zlib.compress(b"A" * 65536)
    with pytest.raises(AttachmentError, match=r"límite seguro|uncompressed limit"):
        _decompress_pdf_stream_bounded(compressed, max_bytes=4096)


def test_redirect_handler_strips_auth_on_cross_origin_only() -> None:
    handler = _StripCrossOriginAuthRedirectHandler()
    req = urllib.request.Request(
        "https://a.example.com/start",
        headers={"Authorization": "Bearer secret", "Cookie": "sid=1", "Accept": "application/json"},
    )
    cross = handler.redirect_request(req, None, 302, "Found", {}, "https://b.example.com/target")
    assert cross is not None
    cross_hdrs = {k.lower() for k in {**cross.headers, **cross.unredirected_hdrs}}
    assert "authorization" not in cross_hdrs
    assert "cookie" not in cross_hdrs
    assert "accept" in cross_hdrs

    same = handler.redirect_request(req, None, 302, "Found", {}, "https://a.example.com/next")
    assert same is not None
    same_hdrs = {k.lower() for k in {**same.headers, **same.unredirected_hdrs}}
    assert "authorization" in same_hdrs


def test_sqlite_store_concurrent_open_and_invalidate_no_keyerror(tmp_path: Path) -> None:
    db_path = tmp_path / "race.db"
    cache: dict[tuple[str, int], str] = {}
    lock = threading.Lock()
    errors: list[Exception] = []

    def _init(conn: sqlite3.Connection) -> str:
        conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY)")
        return "ok"

    def _worker() -> None:
        try:
            for _ in range(25):
                with open_sqlite(db_path, init_fn=_init, cache=cache, lock=lock) as (_c, meta):
                    assert meta == "ok"
                invalidate_sqlite_cache(cache, lock, db_path)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=10.0)
    assert errors == []


def test_launchd_start_kickstarts_when_web_proxy_disabled_and_sets_dyld(
    app_config: AppConfig, tmp_path: Path
) -> None:
    fake_bin_dir = tmp_path / "bin"
    fake_bin_dir.mkdir(parents=True, exist_ok=True)
    fake_srv = fake_bin_dir / "llama-server"
    fake_srv.write_text("#!/bin/sh\n", encoding="utf-8")
    (fake_bin_dir / "libllama.dylib").write_bytes(b"")

    app_config.web_proxy = False
    app_config.server_binary = str(fake_srv)
    calls: list[tuple[str, ...]] = []

    def _fake_launchctl(*args: str) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(
            args=["launchctl", *args], returncode=0, stdout="", stderr=""
        )

    with patch("llmctl.service.launchd.Path.home", return_value=tmp_path):
        backend = LaunchdBackend(app_config)
        plist = backend.build_plist_dict()
        env_vars = plist.get("EnvironmentVariables")
        assert isinstance(env_vars, dict)
        assert env_vars.get("DYLD_LIBRARY_PATH") == str(fake_bin_dir)

        with (
            patch.object(backend, "install", return_value=type("R", (), {"ok": True})()),
            patch.object(backend, "_run_launchctl", side_effect=_fake_launchctl),
        ):
            backend.plist_path.parent.mkdir(parents=True, exist_ok=True)
            backend.plist_path.write_text("plist", encoding="utf-8")
            res = backend.start()
    assert res.ok is True
    assert any(c[0] == "bootstrap" for c in calls)
    assert any(c[0] == "kickstart" for c in calls)
