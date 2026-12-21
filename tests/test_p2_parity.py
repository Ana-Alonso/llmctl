"""Regression tests for P2 cross-platform parity, service backends, MCP HTTP+SSE, and UI."""

from __future__ import annotations

import json
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from llmctl.config import AppConfig
from llmctl.mcp_client import (
    McpServerConfig,
    _http_mcp_session,
    load_mcp_servers,
    save_mcp_server,
)
from llmctl.service.launchd import LaunchdBackend
from llmctl.ssh_sessions import _safe_split_cmd
from llmctl.web_spa import SPA_CSS, SPA_HTML

ROOT = Path(__file__).resolve().parents[1]


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    st_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    st_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf",
        skills_dir=tmp_path / "skills",
        log_dir=tmp_path / "logs",
        state_dir=st_dir,
        web_proxy=True,
    )


def test_save_mcp_server_allows_clearing_secrets_with_replace_flags(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    srv = McpServerConfig(
        id="ha",
        name="Home Assistant",
        transport="http",
        url="http://127.0.0.1:8123/mcp_server/sse",
        headers={"Authorization": "Bearer secret"},
    )
    save_mcp_server(cfg, srv)

    # Default (toggle/edit without replace_headers) preserves existing headers
    toggled = McpServerConfig(
        id="ha",
        name="Home Assistant",
        transport="http",
        url="http://127.0.0.1:8123/mcp_server/sse",
        headers={},
        enabled=False,
    )
    save_mcp_server(cfg, toggled)
    assert load_mcp_servers(cfg)[0].headers == {"Authorization": "Bearer secret"}

    # Explicit replace_headers=True clears headers
    cleared = McpServerConfig(
        id="ha",
        name="Home Assistant",
        transport="http",
        url="http://127.0.0.1:8123/mcp_server/sse",
        headers={},
    )
    save_mcp_server(cfg, cleared, replace_headers=True)
    assert load_mcp_servers(cfg)[0].headers == {}

    # Same for stdio env
    stdio_srv = McpServerConfig(
        id="fs", name="FS", transport="stdio", command="echo", env={"TOKEN": "abc"}
    )
    save_mcp_server(cfg, stdio_srv)
    save_mcp_server(
        cfg,
        McpServerConfig(id="fs", name="FS", transport="stdio", command="echo", env={}),
        replace_env=True,
    )
    by_id = {s.id: s for s in load_mcp_servers(cfg)}
    assert by_id["fs"].env == {}


def test_http_mcp_session_falls_back_to_legacy_sse_on_405() -> None:
    """Home Assistant `/mcp_server/sse` rejects POST with 405 and speaks legacy MCP HTTP+SSE."""
    sse_events: queue.Queue[str | None] = queue.Queue()

    class _LegacySseHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            if self.path != "/mcp_server/sse":
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(b"event: endpoint\ndata: /mcp_server/messages?sid=1\n\n")
            self.wfile.flush()
            while True:
                try:
                    item = sse_events.get(timeout=5.0)
                except queue.Empty:
                    break
                if item is None:
                    break
                try:
                    self.wfile.write(f"event: message\ndata: {item}\n\n".encode())
                    self.wfile.flush()
                except OSError:
                    break

        def do_POST(self) -> None:
            if self.path == "/mcp_server/sse":
                self.send_response(405)
                self.end_headers()
                return
            if self.path.startswith("/mcp_server/messages"):
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                self.send_response(202)
                self.end_headers()
                req_id = payload.get("id")
                method = payload.get("method")
                if req_id is not None:
                    if method == "initialize":
                        res = {"protocolVersion": "2024-11-05", "capabilities": {}}
                    elif method == "tools/list":
                        res = {"tools": [{"name": "turn_on", "description": "Turn on entity"}]}
                    else:
                        res = {}
                    sse_events.put(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": res}))
                return
            self.send_response(404)
            self.end_headers()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _LegacySseHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        srv = McpServerConfig(
            id="ha",
            name="Home Assistant",
            transport="http",
            url=f"http://127.0.0.1:{port}/mcp_server/sse",
        )
        out = _http_mcp_session(srv, [("tools/list", {})], timeout=5.0)
        assert len(out) == 1
        assert out[0]["tools"][0]["name"] == "turn_on"
    finally:
        sse_events.put(None)
        httpd.shutdown()
        httpd.server_close()


def test_windows_safe_split_cmd_preserves_backslashes() -> None:
    cmd = r'"C:\Windows\System32\OpenSSH\ssh.exe" -N -R 18081:127.0.0.1:8081 user@host'
    with patch("llmctl.ssh_sessions.os.name", "nt"):
        parts = _safe_split_cmd(cmd)
    assert parts[0] == r"C:\Windows\System32\OpenSSH\ssh.exe"
    assert "-R" in parts and "user@host" in parts


def test_launchd_restart_restarts_web_proxy_agent(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    agents_dir = tmp_path / "LaunchAgents"
    agents_dir.mkdir(parents=True)
    backend = LaunchdBackend(cfg, agents_dir=agents_dir)
    backend.plist_path.write_text("<plist/>", encoding="utf-8")
    backend.web_plist_path.write_text("<plist/>", encoding="utf-8")

    calls: list[tuple[str, ...]] = []

    def _fake_launchctl(*args: str) -> SimpleNamespace:
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    with patch.object(backend, "_run_launchctl", side_effect=_fake_launchctl):
        res = backend.restart()

    assert res.ok is True
    assert ("kickstart", "-k", backend.service_target) in calls
    assert ("kickstart", "-k", backend.web_service_target) in calls


def test_installers_keep_ollama_by_default() -> None:
    sh_src = (ROOT / "install.sh").read_text(encoding="utf-8")
    ps_src = (ROOT / "install.ps1").read_text(encoding="utf-8")
    assert "--stop-ollama" in sh_src
    assert 'STOP_OLLAMA="${LLMCTL_STOP_OLLAMA:-0}"' in sh_src
    assert "[switch]$StopOllama" in ps_src


def test_node_card_css_and_mono_variable() -> None:
    for cls in (
        ".item-row",
        ".item-row-head",
        ".item-row-title",
        ".item-row-actions",
        ".tool-list",
    ):
        assert cls in SPA_CSS
    assert "var(--mono)" not in SPA_HTML
