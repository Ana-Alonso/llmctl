"""Offline tests for the zero-dependency MCP client (Stdio & HTTP JSON-RPC 2.0)."""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl.config import load_config
from llmctl.mcp_client import (
    McpError,
    McpServerConfig,
    build_openai_tools_from_mcps,
    call_mcp_tool,
    delete_mcp_server,
    load_mcp_servers,
    mcp_config_path,
    save_mcp_server,
    toggle_mcp_server,
)
from llmctl.mcp_client import test_and_discover_mcp as discover_mcp

_MOCK_STDIO_MCP = """
import json, os, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    method = msg.get("method")
    req_id = msg.get("id")
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"protocolVersion": "2024-11-05", "capabilities": {}},
        }
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "echo_note",
                        "description": "Echo a note with env token check",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"text": {"type": "string"}},
                            "required": ["text"],
                        },
                    }
                ]
            },
        }
    elif method == "tools/call":
        params = msg.get("params") or {}
        args = params.get("arguments") or {}
        secret_ok = os.environ.get("TEST_SECRET") == "s3cr3t-val"
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [
                    {"type": "text", "text": f"ECHO:{args.get('text', '')}|ENV:{secret_ok}"}
                ]
            },
        }
    else:
        continue
    sys.stdout.write(json.dumps(resp) + "\\n")
    sys.stdout.flush()
"""


def _make_config(tmp_path: Path) -> Any:
    return load_config(
        config_path=tmp_path / "config.toml",
        ini_override=tmp_path / "models.ini",
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )


def test_mcp_crud_permissions_and_secret_redaction(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    assert load_mcp_servers(cfg) == []

    srv = McpServerConfig(
        id="notes-mcp",
        name="Notes MCP",
        transport="stdio",
        command=sys.executable,
        args=["-c", "print('ok')"],
        env={"API_TOKEN": "super-secret-token"},
        headers={"Authorization": "Bearer top-secret"},
    )
    save_mcp_server(cfg, srv)

    cfg_path = mcp_config_path(cfg)
    assert cfg_path.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(cfg_path.stat().st_mode) == 0o600

    loaded = load_mcp_servers(cfg)
    assert len(loaded) == 1
    pub = loaded[0].to_public_dict()
    assert pub["env_keys"] == ["API_TOKEN"]
    assert pub["header_keys"] == ["Authorization"]
    pub_dump = json.dumps(pub)
    assert "super-secret-token" not in pub_dump
    assert "top-secret" not in pub_dump

    # Updating with empty env/headers preserves persisted secrets
    updated = McpServerConfig(
        id="notes-mcp",
        name="Notes MCP v2",
        transport="stdio",
        command=sys.executable,
        args=["-c", "print('v2')"],
    )
    save_mcp_server(cfg, updated)
    reloaded = load_mcp_servers(cfg)[0]
    assert reloaded.name == "Notes MCP v2"
    assert reloaded.env["API_TOKEN"] == "super-secret-token"
    assert reloaded.headers["Authorization"] == "Bearer top-secret"

    # Toggle & Delete
    toggled = toggle_mcp_server(cfg, "notes-mcp", False)
    assert toggled is not None and toggled.enabled is False
    assert toggle_mcp_server(cfg, "missing", True) is None
    assert delete_mcp_server(cfg, "notes-mcp") is True
    assert delete_mcp_server(cfg, "notes-mcp") is False

    # Validation errors
    with pytest.raises(ValueError):
        save_mcp_server(cfg, McpServerConfig(id="bad1", name="", transport="stdio", command="echo"))
    with pytest.raises(ValueError):
        save_mcp_server(
            cfg, McpServerConfig(id="bad2", name="NoCmd", transport="stdio", command="")
        )
    with pytest.raises(ValueError):
        save_mcp_server(
            cfg, McpServerConfig(id="bad3", name="BadUrl", transport="http", url="ftp://evil")
        )


def test_stdio_mcp_discover_call_and_openai_tools(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    script = tmp_path / "mock_mcp.py"
    script.write_text(_MOCK_STDIO_MCP, encoding="utf-8")

    srv = McpServerConfig(
        id="stdio-demo",
        name="Stdio Demo",
        transport="stdio",
        command=sys.executable,
        args=[str(script)],
        env={"TEST_SECRET": "s3cr3t-val"},
    )
    save_mcp_server(cfg, srv)

    tested = discover_mcp(cfg, "stdio-demo", timeout=10.0)
    assert tested.last_status == "connected"
    assert tested.last_error == ""
    assert len(tested.cached_tools) == 1
    assert tested.cached_tools[0]["name"] == "echo_note"

    # Build OpenAI function definitions
    tool_defs, dispatch = build_openai_tools_from_mcps([tested])
    assert len(tool_defs) == 1
    fn_name = tool_defs[0]["function"]["name"]
    assert fn_name in dispatch
    assert dispatch[fn_name][1] == "echo_note"

    # Execute actual MCP tool call over stdio
    out = call_mcp_tool(tested, "echo_note", {"text": "hola mundo"}, timeout=10.0)
    assert out == "ECHO:hola mundo|ENV:True"

    # Disabled server produces no tools
    tested.enabled = False
    empty_defs, empty_dispatch = build_openai_tools_from_mcps([tested])
    assert empty_defs == []
    assert empty_dispatch == {}


def test_stdio_mcp_error_handling(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    bad = McpServerConfig(
        id="missing-bin",
        name="Missing Binary",
        transport="stdio",
        command="/nonexistent/mcp-binary-xyz",
    )
    save_mcp_server(cfg, bad)
    tested = discover_mcp(cfg, "missing-bin", timeout=5.0)
    assert tested.last_status == "error"
    assert tested.last_error

    with pytest.raises(KeyError):
        discover_mcp(cfg, "unknown-id")


def test_http_mcp_json_and_sse_streamable_responses(tmp_path: Path) -> None:
    received_headers: list[str] = []

    class _MockHttpMcp(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            received_headers.append(self.headers.get("Mcp-Session-Id") or "")
            method = body.get("method")
            req_id = body.get("id")

            if method == "initialize":
                payload = json.dumps(
                    {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05"}}
                ).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Mcp-Session-Id", "sess-42")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            if method == "notifications/initialized":
                self.send_response(HTTPStatus.ACCEPTED)
                self.end_headers()
                return

            if method == "tools/list":
                # Return SSE-wrapped JSON-RPC response (Streamable HTTP MCP)
                sse_body = (
                    "event: message\n"
                    'data: {"jsonrpc":"2.0","id":'
                    + str(req_id)
                    + ',"result":{"tools":[{"name":"fetch_kpi","description":"Get KPI"}]}}\n\n'
                ).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(sse_body)))
                self.end_headers()
                self.wfile.write(sse_body)
                return

            if method == "tools/call":
                args = (body.get("params") or {}).get("arguments") or {}
                if args.get("fail"):
                    err_body = json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32000, "message": "boom"},
                        }
                    ).encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(err_body)))
                    self.end_headers()
                    self.wfile.write(err_body)
                    return
                ok_body = json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": f"KPI={args.get('name')}"}]
                        },
                    }
                ).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(ok_body)))
                self.end_headers()
                self.wfile.write(ok_body)
                return

            self.send_response(HTTPStatus.NOT_FOUND)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockHttpMcp)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        cfg = _make_config(tmp_path)
        srv = McpServerConfig(
            id="http-demo",
            name="HTTP Demo",
            transport="http",
            url=f"http://127.0.0.1:{port}/mcp",
            headers={"X-Api-Key": "secret-hdr"},
        )
        save_mcp_server(cfg, srv)

        tested = discover_mcp(cfg, "http-demo", timeout=5.0)
        assert tested.last_status == "connected"
        assert [t["name"] for t in tested.cached_tools] == ["fetch_kpi"]
        assert "sess-42" in received_headers

        result = call_mcp_tool(tested, "fetch_kpi", {"name": "arr"}, timeout=5.0)
        assert result == "KPI=arr"

        with pytest.raises(McpError):
            call_mcp_tool(tested, "fetch_kpi", {"fail": True}, timeout=5.0)
    finally:
        server.shutdown()
        server.server_close()
