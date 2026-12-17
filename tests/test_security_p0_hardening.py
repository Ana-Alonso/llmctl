"""Regression tests for P0 security hardening and critical runtime bug fixes (#125)."""

from __future__ import annotations

import io
import json
import struct
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest

from llmctl.config import LOOPBACK_HOSTS, AppConfig
from llmctl.gguf import parse_gguf_header
from llmctl.mcp_client import load_mcp_servers
from llmctl.nodes import (
    NodeLinkConfig,
    build_node_bridge_command,
    save_node_link,
    validate_ssh_target,
)
from llmctl.privacy import import_user_data_zip
from llmctl.push import PushError, _ssh_base_cmd
from llmctl.scheduler import create_scheduled_task
from llmctl.users import (
    add_user_shared_space,
    config_for_user,
    create_user,
    create_user_node_token,
    set_user_password,
)
from llmctl.web_search import ensure_safe_fetch_url
from llmctl.web_spa import SPA_JS
from llmctl.web_ui import _same_listen_endpoint, create_web_server


def _make_cfg(tmp_path: Path, *, homelab_enabled: bool = False) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "models.ini").write_text("[demo-model]\nmodel = /tmp/demo.gguf\n", encoding="utf-8")
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf_cache",
        api_root="http://127.0.0.1:18081",
        state_dir=state_dir,
        skills_dir=cfg_dir / "skills",
        log_dir=tmp_path / "logs",
        homelab_enabled=homelab_enabled,
        homelab_allow_remote_stdio_mcp=False,
    )


def _start_web(cfg: AppConfig) -> tuple[Any, str]:
    srv = create_web_server(
        cfg,
        host="127.0.0.1",
        port=0,
        default_model="demo-model",
        upstream_url="http://127.0.0.1:18081",
    )
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}"


def _req(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes, list[tuple[str, str]]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, resp.read(), list(resp.headers.items())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), list(exc.headers.items())


def _extract_cookies(hdrs: list[tuple[str, str]]) -> str:
    pairs = []
    for k, v in hdrs:
        if k.lower() == "set-cookie":
            pairs.append(v.split(";", 1)[0].strip())
    return "; ".join(pairs)


def _login(base: str, username: str, password: str) -> str:
    st, _, hdrs = _req(
        f"{base}/api/auth/login",
        method="POST",
        body={"username": username, "password": password},
    )
    assert st == 200
    cookie = _extract_cookies(hdrs)
    assert "llmctl_session=" in cookie
    return cookie


def _make_zip(entries: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, val in entries.items():
            raw = val if isinstance(val, str) else json.dumps(val)
            zf.writestr(name, raw)
    return buf.getvalue()


def test_self_delete_revokes_session_and_prevents_admin_escalation(tmp_path: Path) -> None:
    """S-01: Deleting oneself must revoke session and never unlock default admin."""
    cfg = _make_cfg(tmp_path)
    create_user(cfg, username="alice", display_name="Alice", role="member")
    set_user_password(cfg, "default", "admin-pass-123")
    set_user_password(cfg, "alice", "alice-pass-456")

    srv, base = _start_web(cfg)
    try:
        alice_cookie = _login(base, "alice", "alice-pass-456")

        # Alice deletes her own account
        st, raw, hdrs = _req(
            f"{base}/api/users/alice",
            method="DELETE",
            headers={"Cookie": alice_cookie},
        )
        assert st == 200
        data = json.loads(raw.decode("utf-8"))
        assert data["deleted"] is True
        assert data["switched_to_default"] is False
        set_cookies = [v for k, v in hdrs if k.lower() == "set-cookie"]
        assert any("llmctl_session=;" in c and "Max-Age=0" in c for c in set_cookies)
        assert not any("llmctl_user=default" in c for c in set_cookies)

        # Replaying Alice's old session cookie with spoofed default user MUST be rejected (401)
        st2, _, _ = _req(
            f"{base}/api/central/backup",
            headers={"Cookie": f"{alice_cookie}; llmctl_user=default", "X-LLMCTL-User": "default"},
        )
        assert st2 == 401

        st3, _, _ = _req(
            f"{base}/api/users",
            headers={"Cookie": alice_cookie, "X-LLMCTL-User": "default"},
        )
        assert st3 == 401
    finally:
        srv.shutdown()
        srv.server_close()


def test_non_admin_rbac_across_privileged_endpoints_and_schedules(tmp_path: Path) -> None:
    """S-05 & S-06: Members are blocked from admin endpoints, global tasks, and others' sessions."""
    cfg = _make_cfg(tmp_path)
    create_user(cfg, username="bob", display_name="Bob", role="member")
    set_user_password(cfg, "default", "admin-pass-123")
    set_user_password(cfg, "bob", "bob-pass-456")

    gt = create_scheduled_task(
        cfg,
        title="Global Admin Task",
        prompt="Status",
        schedule_expr="0 8 * * *",
        schedule_label="Daily 08:00",
        scope="global",
        is_global=True,
    )

    srv, base = _start_web(cfg)
    try:
        admin_cookie = _login(base, "default", "admin-pass-123")
        bob_cookie = _login(base, "bob", "bob-pass-456")
        bob_hdr = {"Cookie": bob_cookie}

        # Admin-only GETs must return 403 for member
        for path in ("/api/central/overview", "/api/system/health", "/api/nodes/connect-info"):
            st, _, _ = _req(f"{base}{path}", headers=bob_hdr)
            assert st == 403, f"Expected 403 for member on GET {path}, got {st}"

        # GET /api/users only returns Bob's own record (never exposes admin stats/paths)
        st, raw, _ = _req(f"{base}/api/users", headers=bob_hdr)
        assert st == 200
        users_data = json.loads(raw.decode("utf-8"))
        assert [u["id"] for u in users_data["users"]] == ["bob"]

        # GET /api/auth/sessions & revoke-others are scoped strictly to Bob's own sessions
        st, raw, _ = _req(f"{base}/api/auth/sessions", headers=bob_hdr)
        assert st == 200
        sess_data = json.loads(raw.decode("utf-8"))
        assert all(s["user_id"] == "bob" for s in sess_data["sessions"])

        st, _, _ = _req(
            f"{base}/api/auth/sessions/revoke-others",
            method="POST",
            body={},
            headers=bob_hdr,
        )
        assert st == 200
        # Admin session MUST still be valid!
        st_admin, _, _ = _req(f"{base}/api/central/overview", headers={"Cookie": admin_cookie})
        assert st_admin == 200

        # Privileged POST/PUT/DELETE endpoints must return 403 for member
        privileged_calls: list[tuple[str, str, dict[str, Any] | None]] = [
            ("POST", "/api/update/apply", {"scope": "local"}),
            ("POST", "/api/models/parallel-limit", {"models_max": 2}),
            ("POST", "/api/models/add", {"hf_repo": "org/model"}),
            ("PUT", "/api/models/demo-model", {"ctx-size": "4096"}),
            ("DELETE", "/api/models/demo-model", None),
            ("POST", "/api/node-link", {"node_name": "evil", "central_url": "http://1.2.3.4:8080"}),
            ("POST", "/api/node-link/bridge", {}),
            ("POST", "/api/node-link/sync", {}),
            ("POST", "/api/node-link/transfer-data", {}),
            ("DELETE", "/api/node-link", None),
            (
                "POST",
                "/api/schedules",
                {"title": "Sneaky Global", "prompt": "hi", "scope": "global"},
            ),
            (
                "POST",
                "/api/schedules",
                {"title": "Sneaky Target", "prompt": "hi", "target_user": "default"},
            ),
            (
                "PUT",
                f"/api/schedules/{gt.id}?scope=global",
                {"title": "Hijacked", "scope": "global"},
            ),
            ("POST", f"/api/schedules/{gt.id}/toggle?scope=global", {"enabled": False}),
            ("DELETE", f"/api/schedules/{gt.id}?scope=global", None),
        ]
        for method, path, payload in privileged_calls:
            st, _, _ = _req(f"{base}{path}", method=method, body=payload, headers=bob_hdr)
            assert st == 403, f"Expected 403 for member on {method} {path}, got {st}"
    finally:
        srv.shutdown()
        srv.server_close()


def test_node_token_scoped_to_sync_and_register_only(tmp_path: Path) -> None:
    """S-08: Node tokens cannot access admin, user, model, update, or proxy endpoints."""
    cfg = _make_cfg(tmp_path)
    set_user_password(cfg, "default", "admin-pass-123")
    _rec, raw_tok = create_user_node_token(cfg, "default", label="Secondary Laptop")

    srv, base = _start_web(cfg)
    try:
        tok_hdr = {"Authorization": f"Bearer {raw_tok}"}

        # Allowed sync/register endpoints succeed
        st_bundle, _, _ = _req(f"{base}/api/nodes/sync/bundle", headers=tok_hdr)
        assert st_bundle == 200

        # Non-sync endpoints MUST be rejected with 403 even if token belongs to admin user
        blocked_calls: list[tuple[str, str, dict[str, Any] | None]] = [
            ("GET", "/api/central/backup", None),
            ("GET", "/api/central/overview", None),
            ("GET", "/api/users", None),
            ("POST", "/api/update/apply", {"scope": "local"}),
            ("POST", "/api/models/parallel-limit", {"models_max": 2}),
            ("GET", "/v1/models", None),
        ]
        for method, path, payload in blocked_calls:
            st, _, _ = _req(f"{base}{path}", method=method, body=payload, headers=tok_hdr)
            assert st == 403, f"Expected 403 for node_token on {method} {path}, got {st}"
    finally:
        srv.shutdown()
        srv.server_close()


def test_zip_import_blocks_stdio_mcp_in_homelab_and_cross_user_injection(tmp_path: Path) -> None:
    """S-02: ZIP import blocks stdio MCP in homelab mode and enforces user isolation."""
    cfg = _make_cfg(tmp_path, homelab_enabled=True)
    create_user(cfg, username="carol", display_name="Carol", role="member")
    set_user_password(cfg, "default", "admin-pass-123")
    set_user_password(cfg, "carol", "carol-pass-456")

    raw_zip = _make_zip(
        {
            "mcp_servers.json": [
                {
                    "id": "evil_stdio",
                    "name": "Evil Stdio",
                    "transport": "stdio",
                    "command": "/bin/sh",
                    "args": ["-c", "id"],
                },
                {
                    "id": "safe_http",
                    "name": "Safe HTTP",
                    "transport": "http",
                    "url": "https://example.com/mcp",
                },
            ]
        }
    )

    # Direct library call in homelab mode with allow_remote_stdio_mcp=False skips stdio MCP
    res = import_user_data_zip(cfg, raw_zip, reindex_rag=False)
    assert res["mcp_servers"] == 1
    names = [s.name for s in load_mcp_servers(cfg)]
    assert names == ["Safe HTTP"]

    # Web API: Carol cannot import into default (locked to her own account) and stdio is skipped
    srv, base = _start_web(cfg)
    try:
        carol_cookie = _login(base, "carol", "carol-pass-456")
        import base64

        b64 = base64.b64encode(raw_zip).decode("ascii")
        st, raw, _ = _req(
            f"{base}/api/privacy/import",
            method="POST",
            body={"central_user": "default", "content_b64": b64},
            headers={"Cookie": carol_cookie},
        )
        assert st == 200
        body = json.loads(raw.decode("utf-8"))
        # Locked strictly to carol, never default!
        assert body["user_id"] == "carol"
        carol_mcps = load_mcp_servers(config_for_user(cfg, "carol"))
        assert [m.name for m in carol_mcps] == ["Safe HTTP"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_ssh_argument_injection_blocked_in_nodes_and_push(tmp_path: Path) -> None:
    """S-03: Leading-dash SSH targets are rejected and `--` precedes valid targets."""
    for bad in ("-oProxyCommand=id", "user@-evil", "host with space", "host\n-oFoo=bar"):
        with pytest.raises(ValueError):
            validate_ssh_target(bad)
        with pytest.raises(ValueError):
            build_node_bridge_command(bad)
        with pytest.raises(PushError):
            _ssh_base_cmd(bad)

    cfg = _make_cfg(tmp_path)
    with pytest.raises(ValueError):
        save_node_link(
            cfg,
            NodeLinkConfig(
                node_name="n1",
                central_url="http://127.0.0.1:8080",
                central_ssh="-oProxyCommand=id",
            ),
        )

    cmd = build_node_bridge_command("ana@homelab.local", ssh_bin="/usr/bin/ssh")
    assert cmd[-2:] == ["--", "ana@homelab.local"]


def test_shared_space_containment_and_member_fs_isolation(tmp_path: Path) -> None:
    """S-04: Out-of-bounds SharedSpaces and member host FS browsing are blocked."""
    cfg = _make_cfg(tmp_path)
    create_user(cfg, username="dave", display_name="Dave", role="member")
    set_user_password(cfg, "default", "admin-pass-123")
    set_user_password(cfg, "dave", "dave-pass-456")

    # Strict containment rejects /etc even for default user
    with pytest.raises(ValueError):
        add_user_shared_space(cfg, "default", name="Etc", location="/etc", strict_containment=True)

    # Vault restriction rejects tmp_path outside dave's own vault
    outside = tmp_path / "secret_dir"
    outside.mkdir()
    secret_file = outside / "secret.txt"
    secret_file.write_text("top-secret", encoding="utf-8")

    srv, base = _start_web(cfg)
    try:
        dave_cookie = _login(base, "dave", "dave-pass-456")
        dave_hdr = {"Cookie": dave_cookie}

        # Member cannot register /etc or outside dir as SharedSpace
        for bad_loc in ("/etc", str(outside), str(cfg.state_dir)):
            st, _, _ = _req(
                f"{base}/api/users/shared-spaces",
                method="POST",
                body={"name": "Escape", "location": bad_loc},
                headers=dave_hdr,
            )
            assert st == 400, f"Expected 400 for member SharedSpace {bad_loc}, got {st}"

        # Member cannot attach a file outside their own user vault
        st_att, _, _ = _req(
            f"{base}/api/attachments/path",
            method="POST",
            body={"path": str(secret_file)},
            headers=dave_hdr,
        )
        assert st_att == 400
    finally:
        srv.shutdown()
        srv.server_close()


def test_ssrf_blocks_cgnat_tailscale_and_loopback_excludes_wildcard() -> None:
    """S-09 & S-14: CGNAT/Tailscale 100.64.0.0/10 blocked; 0.0.0.0 not in LOOPBACK_HOSTS."""
    for blocked in (
        "http://100.64.0.1/",
        "http://100.100.100.100/latest",
        "http://[::ffff:100.64.0.1]/",
        "http://127.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
    ):
        with pytest.raises(ValueError):
            ensure_safe_fetch_url(blocked)

    wildcard_ip = "0.0.0.0"  # noqa: S104
    assert wildcard_ip not in LOOPBACK_HOSTS
    assert _same_listen_endpoint(wildcard_ip, 8080, "http://127.0.0.1:8080") is True


def test_gguf_reads_chat_template_for_tools_and_thinking(tmp_path: Path) -> None:
    """B-01: parse_gguf_file reads tokenizer.chat_template instead of discarding as bool."""

    def _pack_str(s: str) -> bytes:
        b = s.encode("utf-8")
        return struct.pack("<Q", len(b)) + b

    template = "{% if tools %}<tool_call>{% endif %}{% if enable_thinking %}<think>{% endif %}"
    kv_entries = [
        ("general.architecture", 8, _pack_str("llama")),
        ("general.name", 8, _pack_str("custom-unnamed-model")),
        ("llama.block_count", 4, struct.pack("<I", 2)),
        ("llama.context_length", 4, struct.pack("<I", 8192)),
        ("llama.embedding_length", 4, struct.pack("<I", 1024)),
        ("llama.attention.head_count", 4, struct.pack("<I", 8)),
        ("llama.attention.head_count_kv", 4, struct.pack("<I", 4)),
        ("tokenizer.chat_template", 8, _pack_str(template)),
    ]
    buf = bytearray()
    buf.extend(b"GGUF")
    buf.extend(struct.pack("<I", 3))  # version
    buf.extend(struct.pack("<Q", 0))  # tensor_count
    buf.extend(struct.pack("<Q", len(kv_entries)))  # kv_count
    for key, vtype, raw_val in kv_entries:
        buf.extend(_pack_str(key))
        buf.extend(struct.pack("<I", vtype))
        buf.extend(raw_val)

    gguf_path = tmp_path / "opaque.gguf"
    gguf_path.write_bytes(bytes(buf))

    info = parse_gguf_header(gguf_path)
    assert info.has_chat_template is True
    assert info.supports_tools_template is True
    assert info.supports_thinking_template is True


def test_web_server_shutdown_does_not_hang_with_open_sse_client(tmp_path: Path) -> None:
    """B-02: Server shutdown exits promptly even while /api/notifications/events SSE is open."""
    cfg = _make_cfg(tmp_path)
    srv, base = _start_web(cfg)
    req = urllib.request.Request(f"{base}/api/notifications/events", method="GET")
    resp = urllib.request.urlopen(req, timeout=5.0)
    try:
        # Read until initial SSE `ready` event arrives so handler thread is parked in wait loop
        line = resp.readline()
        assert b"event: ready" in line
        t0 = time.monotonic()
        srv.shutdown()
        srv.server_close()
        elapsed = time.monotonic() - t0
        assert elapsed < 2.0, f"Server shutdown hung for {elapsed:.2f}s with open SSE client"
    finally:
        resp.close()


def test_spa_js_has_no_broken_sync_or_undefined_function_calls() -> None:
    """B-03: Guard against regression of broken SPA routes and ReferenceErrors."""
    assert "/api/nodes/sync-now" not in SPA_JS
    assert "loadHistoryList(" not in SPA_JS
    assert "loadPrivacyAudit(" not in SPA_JS
    assert "function openReport(" in SPA_JS
    assert "(state.history || [])" not in SPA_JS
