"""Tests for Block 1 (v0.18.0): streaming MCP chat, deep cancel, MCP edit API & rich SPA."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl import http_client, web_ui
from llmctl.config import AppConfig, load_config
from llmctl.mcp_client import McpServerConfig, load_mcp_servers, save_mcp_server
from llmctl.web_spa import SPA_HTML


def _make_cfg(tmp_path: Path) -> AppConfig:
    ini = tmp_path / "models.ini"
    ini.write_text("[demo]\nhf-repo = org/demo:Q4_K_M\nctx-size = 16384\n", encoding="utf-8")
    cfg = load_config(
        config_path=tmp_path / "config.toml",
        ini_override=ini,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )
    cfg.api_root = "http://127.0.0.1:18081"
    return cfg


def test_stream_sse_json_closes_upstream_on_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    closed = {"flag": False}

    class FakeResp:
        def __iter__(self) -> Any:
            yield b'data: {"choices": [{"delta": {"content": "uno"}}]}\n'
            yield b'data: {"choices": [{"delta": {"content": "dos"}}]}\n'
            yield b'data: {"choices": [{"delta": {"content": "tres"}}]}\n'

        def __enter__(self) -> FakeResp:
            return self

        def __exit__(self, *args: object) -> None:
            closed["flag"] = True

    monkeypatch.setattr(http_client.urllib.request, "urlopen", lambda req, timeout=None: FakeResp())
    seen: list[str] = []
    for chunk in http_client.stream_sse_json(
        "http://127.0.0.1:8081/v1/chat/completions",
        payload={"model": "demo", "messages": [], "stream": True},
        cancel_check=lambda: len(seen) >= 1,
    ):
        txt = chunk["choices"][0]["delta"]["content"]
        if txt:
            seen.append(txt)
    assert seen == ["uno"]
    assert closed["flag"] is True


def test_put_api_mcps_updates_server_and_preserves_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    srv = McpServerConfig.from_dict(
        {
            "id": "srv_edit1",
            "name": "Mi Servidor",
            "transport": "stdio",
            "command": "uvx",
            "args": ["pkg-a", "/tmp/dir1"],
            "env": {"SECRET_KEY": "keep-me"},
            "enabled": True,
        }
    )
    save_mcp_server(cfg, srv)

    state = web_ui.WebUIState(cfg, proxy_enabled=False)
    http_srv = ThreadingHTTPServer(("127.0.0.1", 0), web_ui._make_handler(state))
    port = http_srv.server_address[1]
    threading.Thread(target=http_srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/mcps/srv_edit1",
            data=json.dumps(
                {
                    "name": "Mi Servidor Editado",
                    "transport": "stdio",
                    "command": "uvx",
                    "args": "pkg-a /tmp/dir1 /tmp/dir2",
                    "env": {"EXTRA": "val2"},
                    "auto_connect": False,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="PUT",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        assert data["server"]["name"] == "Mi Servidor Editado"
        assert data["server"]["args"] == ["pkg-a", "/tmp/dir1", "/tmp/dir2"]

        stored = load_mcp_servers(cfg)[0]
        assert stored.env["SECRET_KEY"] == "keep-me"
        assert stored.env["EXTRA"] == "val2"

        # Non-existent ID returns 404
        req_missing = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/mcps/no_existe",
            data=json.dumps({"name": "X"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="PUT",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_missing, timeout=5)
        assert exc_info.value.code == 404
    finally:
        http_srv.shutdown()
        http_srv.server_close()


def test_chat_with_mcp_tools_streams_directly_when_no_tool_called(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    srv = McpServerConfig.from_dict(
        {
            "id": "srv_s1",
            "name": "Notas",
            "transport": "stdio",
            "command": "echo",
            "args": ["ok"],
            "enabled": True,
            "last_status": "connected",
            "cached_tools": [
                {"name": "list_notes", "description": "List notes", "input_schema": {}}
            ],
        }
    )
    save_mcp_server(cfg, srv)

    def fail_if_non_streaming(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("Should stream directly instead of calling request_json")

    monkeypatch.setattr(web_ui, "request_json", fail_if_non_streaming)
    monkeypatch.setattr(
        web_ui,
        "stream_sse_json",
        lambda *_a, **_k: iter(
            [
                {"choices": [{"delta": {"content": "Hola "}}]},
                {"choices": [{"delta": {"content": "en vivo!"}}]},
            ]
        ),
    )

    state = web_ui.WebUIState(cfg, proxy_enabled=False)
    http_srv = ThreadingHTTPServer(("127.0.0.1", 0), web_ui._make_handler(state))
    port = http_srv.server_address[1]
    threading.Thread(target=http_srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/chat",
            data=json.dumps(
                {
                    "model": "demo",
                    "messages": [{"role": "user", "content": "Saluda"}],
                    "ephemeral": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            out = resp.read().decode("utf-8")
        assert "Hola " in out
        assert "en vivo!" in out
        assert "event: done" in out
    finally:
        http_srv.shutdown()
        http_srv.server_close()


def test_spa_block1_rich_markdown_smart_scroll_mcp_edit_and_no_fase2() -> None:
    assert "code-copy-btn" in SPA_HTML
    assert "<blockquote>" in SPA_HTML
    assert "<ol>" in SPA_HTML
    assert "<hr />" in SPA_HTML
    assert "<del>" in SPA_HTML
    assert "isFeedNearBottom" in SPA_HTML
    assert "requestAnimationFrame" in SPA_HTML
    assert "mcp-edit-panel" in SPA_HTML
    assert "method: 'PUT'" in SPA_HTML
    assert "Fase 2" not in SPA_HTML
    assert "Aprendizaje guiado" not in SPA_HTML
