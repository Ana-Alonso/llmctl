"""Tests for v0.10.0: Homelab, Login auth, SSH tunnel, Slash MCPs, no duplicates & Project files."""

from __future__ import annotations

import base64
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from llmctl import cli, mcp_client, web_ui
from llmctl.config import (
    AppConfig,
    hash_web_password,
    load_config,
    set_config_homelab,
    verify_web_password,
)
from llmctl.service.base import build_web_proxy_argv


def _make_config(tmp_path: Path, **overrides: Any) -> AppConfig:
    models_ini = tmp_path / "models.ini"
    models_ini.write_text(
        "[gemma-4]\nmodel = /tmp/gemma.gguf\nctx-size = 32768\n",
        encoding="utf-8",
    )
    cfg = load_config(
        config_path=tmp_path / "config.toml",
        ini_override=models_ini,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )
    cfg.api_root = "http://127.0.0.1:18081"
    for k, v in overrides.items():
        setattr(cfg, k, v)
    return cfg


def test_pbkdf2_password_hash_and_verify() -> None:
    digest = hash_web_password("homelab-pass-2026")
    assert digest.startswith("pbkdf2_sha256$")
    assert "homelab-pass-2026" not in digest
    assert verify_web_password("homelab-pass-2026", digest) is True
    assert verify_web_password("wrong-password", digest) is False
    assert verify_web_password("homelab-pass-2026", "") is False
    assert verify_web_password("homelab-pass-2026", "malformed-hash") is False


def test_set_config_homelab_and_web_proxy_argv(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    lan_bind = "0.0.0.0"  # noqa: S104
    set_config_homelab(
        cfg.config_file,
        enabled=True,
        bind_host=lan_bind,
        server_address="http://192.168.1.50:8080",
        require_login=True,
        password="secret-1234",
        allow_remote_stdio_mcp=False,
        ssh_enabled=True,
        ssh_target="usuario@192.168.1.50",
        ssh_port=2222,
    )
    reloaded = load_config(config_path=cfg.config_file, home=tmp_path)
    assert reloaded.homelab_enabled is True
    assert reloaded.homelab_bind_host == lan_bind
    assert reloaded.homelab_address == "http://192.168.1.50:8080"
    assert reloaded.homelab_require_login is True
    assert verify_web_password("secret-1234", reloaded.homelab_password_hash) is True
    assert reloaded.homelab_ssh_enabled is True
    assert reloaded.homelab_ssh_target == "usuario@192.168.1.50"
    assert reloaded.homelab_ssh_port == 2222
    assert reloaded.web_proxy is True

    # Password hash must never leak into to_dict()
    pub = reloaded.to_dict()
    assert "homelab_password_hash" not in pub
    assert pub["homelab_enabled"] is True
    assert pub["homelab_require_login"] is True
    assert pub["homelab_has_password"] is True

    # Web proxy argv uses homelab_bind_host when homelab is enabled
    argv = build_web_proxy_argv(reloaded)
    assert "--host" in argv
    assert argv[argv.index("--host") + 1] == lan_bind


def test_cli_set_homelab_and_tunnel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "state"))
    lan_bind = "0.0.0.0"  # noqa: S104

    rc = cli.main(
        [
            "--json",
            "config",
            "--set-homelab",
            "--bind-host",
            lan_bind,
            "--address",
            "http://100.64.0.10:8080",
            "--login",
            "--password",
            "my-strong-pw",
            "--ssh",
            "--ssh-target",
            "usuario@100.64.0.10",
            "--ssh-port",
            "2200",
            "--no-restart",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["homelab"]["enabled"] is True
    assert payload["homelab"]["require_login"] is True
    assert payload["homelab"]["ssh_target"] == "usuario@100.64.0.10"

    # Root flag `llmctl --set-homelab --disable-homelab --no-restart` works too
    rc_off = cli.main(["--json", "--set-homelab", "--disable-homelab", "--no-restart"])
    assert rc_off == 0
    off_payload = json.loads(capsys.readouterr().out)
    assert off_payload["ok"] is True
    assert off_payload["homelab_enabled"] is False

    # Re-enable with ssh target to test `llmctl tunnel`
    cli.main(
        [
            "config",
            "--set-homelab",
            "--no-login",
            "--ssh",
            "--ssh-target",
            "usuario@homelab.local",
            "--ssh-port",
            "2222",
            "--no-restart",
        ]
    )
    capsys.readouterr()

    seen_cmd: list[str] = []

    class _FakeCompleted:
        returncode = 0

    def _fake_run(cmd: list[str], **_kwargs: Any) -> _FakeCompleted:
        seen_cmd.extend(cmd)
        return _FakeCompleted()

    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ssh" if name == "ssh" else None)
    monkeypatch.setattr("subprocess.run", _fake_run)
    rc_t = cli.main(["tunnel", "--local-port", "18080", "--remote-port", "8080"])
    assert rc_t == 0
    assert seen_cmd == [
        "/usr/bin/ssh",
        "-N",
        "-L",
        "127.0.0.1:18080:127.0.0.1:8080",
        "-p",
        "2222",
        "usuario@homelab.local",
    ]


def test_mcp_catalog_refocused_duplicates_and_slash_parser(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    cat = mcp_client.list_popular_mcp_catalog()
    names = {c["name"] for c in cat}
    # Coding/dev MCPs removed; personal/productivity/homelab MCPs present
    for removed in ("GitHub", "Git", "Context7 Docs", "Playwright Browser", "SQLite", "PostgreSQL"):
        assert removed not in names
    for expected in ("Fetch Web", "Obsidian Vault", "Notion", "Todoist", "Home Assistant"):
        assert expected in names

    # Duplicate server detection by name or slug
    s1 = mcp_client.save_mcp_server(
        cfg,
        mcp_client.McpServerConfig(
            id="srv_fetch_1",
            name="Fetch Web",
            transport="stdio",
            command="uvx",
            args=["mcp-server-fetch"],
        ),
    )
    assert s1.to_public_dict()["slug"] == "fetch-web"
    with pytest.raises(mcp_client.McpDuplicateError):
        mcp_client.save_mcp_server(
            cfg,
            mcp_client.McpServerConfig(
                id="srv_fetch_2",
                name="fetch web",
                transport="stdio",
                command="uvx",
                args=["mcp-server-fetch"],
            ),
        )
    with pytest.raises(mcp_client.McpDuplicateError):
        mcp_client.save_mcp_server(
            cfg,
            mcp_client.McpServerConfig(
                id="srv_fetch_3",
                name="Fetch-Web",
                transport="http",
                url="http://127.0.0.1:9999/mcp",
            ),
        )

    # Slash parser for /slug and /slug:tool
    s1.last_status = "connected"
    s1.cached_tools = [{"name": "fetch", "description": "Fetch URL"}]
    srv, tool, rest = mcp_client.parse_slash_mcp_command("/fetch-web lee https://example.com", [s1])
    assert srv is s1 and tool is None and rest == "lee https://example.com"

    srv2, tool2, rest2 = mcp_client.parse_slash_mcp_command(
        "/fetch-web:fetch resume https://example.com", [s1]
    )
    assert srv2 is s1 and tool2 == "fetch" and rest2 == "resume https://example.com"

    srv3, tool3, rest3 = mcp_client.parse_slash_mcp_command("/unknown hola", [s1])
    assert srv3 is None and tool3 is None and rest3 == "/unknown hola"


def test_web_ui_homelab_login_slash_mcp_duplicates_and_project_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web_ui, "check_json_endpoint", lambda *_a, **_k: (True, {"status": "ok"}))
    pw_hash = hash_web_password("homelab-secret")
    cfg = _make_config(
        tmp_path,
        homelab_enabled=True,
        homelab_require_login=True,
        homelab_password_hash=pw_hash,
        homelab_address="http://192.168.1.50:8080",
        api_key="bearer-key-xyz",
    )
    srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0, default_model="gemma-4")
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def _req(
        path: str,
        *,
        method: str = "GET",
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, Any, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        hdrs = dict(headers or {})
        if data is not None:
            hdrs.setdefault("Content-Type", "application/json")
        r = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(r, timeout=5.0) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw), resp.headers
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            return exc.code, json.loads(raw), exc.headers

    try:
        # 1. SPA HTML contains v0.10.0 markers (login, slash menu, editable project & file input)
        with urllib.request.urlopen(f"{base}/", timeout=5.0) as resp:
            html_out = resp.read().decode("utf-8")
            assert "loginOverlay" in html_out
            assert "slashMenu" in html_out
            assert "projEditName" in html_out
            assert "projEditFileInput" in html_out
            assert "proj-folder" in html_out

        # 2. Auth status requires login; protected /api/config returns 401
        st_as, auth_st, _ = _req("/api/auth/status")
        assert st_as == 200
        assert auth_st["require_login"] is True
        assert auth_st["authenticated"] is False

        st_unauth, _, _ = _req("/api/config")
        assert st_unauth == 401

        # 3. Wrong password returns 401; correct password returns 200 + HttpOnly cookie
        st_bad, _, _ = _req("/api/auth/login", method="POST", body={"password": "wrong"})
        assert st_bad == 401

        st_ok, login_data, login_hdrs = _req(
            "/api/auth/login", method="POST", body={"password": "homelab-secret"}
        )
        assert st_ok == 200 and login_data["authenticated"] is True
        set_cookie = login_hdrs.get("Set-Cookie", "")
        assert "llmctl_session=" in set_cookie
        assert "HttpOnly" in set_cookie
        cookie_pair = set_cookie.split(";", 1)[0]
        auth_hdr = {"Cookie": cookie_pair}

        # 4. Authenticated cookie unlocks /api/config and exposes public homelab info
        st_cfg, cfg_data, _ = _req("/api/config", headers=auth_hdr)
        assert st_cfg == 200
        assert cfg_data["homelab"]["enabled"] is True
        assert cfg_data["homelab"]["require_login"] is True

        # Bearer API key also works for CLI / automation clients
        st_cfg_b, _, _ = _req("/api/config", headers={"Authorization": "Bearer bearer-key-xyz"})
        assert st_cfg_b == 200

        # 5. Duplicate MCP creation returns 409 Conflict
        st_m1, m1, _ = _req(
            "/api/mcps",
            method="POST",
            headers=auth_hdr,
            body={
                "name": "Home Assistant",
                "transport": "http",
                "url": "http://127.0.0.1:8123/mcp_server/sse",
                "auto_connect": False,
            },
        )
        assert st_m1 == 201 and m1["server"]["slug"] == "home-assistant"
        st_m2, m2_err, _ = _req(
            "/api/mcps",
            method="POST",
            headers=auth_hdr,
            body={
                "name": "home assistant",
                "transport": "http",
                "url": "http://127.0.0.1:8123/mcp_server/sse",
                "auto_connect": False,
            },
        )
        assert st_m2 == 409
        assert "existe" in m2_err["error"].lower() or "home assistant" in m2_err["error"].lower()

        # 6. Project instructions file extraction with include_text=True, store=False
        b64_md = base64.b64encode("# Reglas\nResponde siempre en español claro.\n".encode()).decode(
            "ascii"
        )
        st_ext, ext_data, _ = _req(
            "/api/attachments/extract",
            method="POST",
            headers=auth_hdr,
            body={
                "filename": "instrucciones.md",
                "content_b64": b64_md,
                "include_text": True,
                "store": False,
            },
        )
        assert st_ext == 200
        assert "Responde siempre en español claro." in ext_data["attachments"][0]["text"]
        assert "id" not in ext_data["attachments"][0]

        # 7. Slash `/slug:tool` in /api/chat narrows MCP tools & strips prefix
        fake_server = mcp_client.McpServerConfig(
            id="srv_ha",
            name="Home Assistant",
            transport="http",
            url="http://127.0.0.1:8123/mcp",
            enabled=True,
            last_status="connected",
            cached_tools=[
                {"name": "turn_on", "description": "Enciende una luz"},
                {"name": "get_temp", "description": "Lee temperatura"},
            ],
        )
        other_server = mcp_client.McpServerConfig(
            id="srv_web",
            name="Fetch Web",
            transport="stdio",
            command="uvx",
            args=["mcp-server-fetch"],
            enabled=True,
            last_status="connected",
            cached_tools=[{"name": "fetch", "description": "Descarga URL"}],
        )
        monkeypatch.setattr(web_ui, "load_mcp_servers", lambda _c: [fake_server, other_server])

        captured_tool_payloads: list[dict[str, Any]] = []

        def _fake_req_json(_url: str, *, payload: dict[str, Any] | None = None, **_k: Any) -> Any:
            if payload is not None:
                captured_tool_payloads.append(payload)
            return {
                "choices": [
                    {"message": {"role": "assistant", "content": "Luz del salón encendida."}}
                ]
            }

        def _fake_stream(_url: str, *, payload: dict[str, Any], **_k: Any) -> Any:
            return iter([{"choices": [{"delta": {"content": "Luz del salón encendida."}}]}])

        monkeypatch.setattr(web_ui, "request_json", _fake_req_json)
        monkeypatch.setattr(web_ui, "stream_sse_json", _fake_stream)

        chat_req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "gemma-4",
                    "messages": [{"role": "user", "content": "/home-assistant:turn_on luz salón"}],
                    "ephemeral": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json", **auth_hdr},
            method="POST",
        )
        with urllib.request.urlopen(chat_req, timeout=5.0) as resp:
            sse_out = resp.read().decode("utf-8")
        assert "Luz del salón encendida." in sse_out
        assert len(captured_tool_payloads) == 1
        sent_tools = captured_tool_payloads[0].get("tools") or []
        assert len(sent_tools) == 1
        assert sent_tools[0]["function"]["name"].endswith("_turn_on")
        sent_msgs = captured_tool_payloads[0]["messages"]
        assert sent_msgs[-1]["content"] == "luz salón"
        assert any("Home Assistant" in str(m.get("content", "")) for m in sent_msgs)

        # 8. Logout revokes cookie session
        st_lo, _, _ = _req("/api/auth/logout", method="POST", headers=auth_hdr, body={})
        assert st_lo == 200
        st_after, _, _ = _req("/api/config", headers=auth_hdr)
        assert st_after == 401
    finally:
        srv.shutdown()
        srv.server_close()
