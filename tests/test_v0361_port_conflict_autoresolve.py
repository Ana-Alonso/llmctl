"""Tests for v0.36.1: wildcard port conflict detection, foreign /health filtering,
auto port reassignment on systemd start/restart, and couldn't-bind diagnosis.
"""

from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl.config import AppConfig, is_llmctl_listening_on, is_port_free
from llmctl.service.systemd import SystemdBackend, _diagnose_systemd_failure

WILDCARD_IPV4 = "0.0.0.0"  # noqa: S104


def _make_cfg(tmp_path: Path, *, port: int = 8080, host: str = WILDCARD_IPV4) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    bin_path = tmp_path / "llama-server"
    bin_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bin_path.chmod(0o755)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf_cache",
        api_root=f"http://127.0.0.1:{port}",
        host=host,
        port=port,
        web_upstream_port=port + 1,
        server_binary=bin_path,
        state_dir=state_dir,
        skills_dir=cfg_dir / "skills",
        log_dir=tmp_path / "logs",
    )


def test_is_port_free_detects_wildcard_socket_listener() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        busy_port = holder.getsockname()[1]
        assert is_port_free(WILDCARD_IPV4, busy_port) is False
        assert is_port_free("127.0.0.1", busy_port) is False


def test_is_llmctl_listening_on_ignores_foreign_generic_health_server() -> None:
    class _ForeignHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/health":
                payload = json.dumps({"status": "ok"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_response(404)
            self.end_headers()

    srv = HTTPServer(("127.0.0.1", 0), _ForeignHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        assert is_llmctl_listening_on(port) is False
    finally:
        srv.shutdown()
        srv.server_close()


def test_diagnose_systemd_failure_recognizes_couldnt_bind_socket() -> None:
    log_tail = "\n".join(
        [
            "0.00.232.342 W srv server_setup: security: no API key is set",
            (
                "0.00.232.554 E srv start: couldn't bind HTTP server socket, "
                "hostname: 0.0.0.0, port: 8080"
            ),
            "0.00.232.559 I srv operator(): cleaning up before exit...",
            "0.00.233.287 E srv server_run_r: exiting due to HTTP server error",
        ]
    )
    msg = _diagnose_systemd_failure("llama-server", log_tail, 8080, "http://127.0.0.1:8080")
    assert "ocupado" in msg.lower()
    assert "llmctl config --port" in msg
    assert "couldn't bind HTTP server socket" in msg


def test_systemd_restart_auto_reassigns_occupied_foreign_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        busy_port = holder.getsockname()[1]

        cfg = _make_cfg(tmp_path, port=busy_port, host=WILDCARD_IPV4)
        unit_dir = tmp_path / "systemd-user"
        sysd = SystemdBackend(cfg, unit_dir=unit_dir)

        class _FakeProc:
            def __init__(self, rc: int = 0, out: str = "") -> None:
                self.returncode = rc
                self.stdout = out
                self.stderr = ""

        # Before restart, service is NOT healthy (crash loop on busy_port)
        probe_calls = {"n": 0}

        def _fake_probe(_cfg: Any) -> tuple[bool, list[str]]:
            probe_calls["n"] += 1
            return (probe_calls["n"] >= 2, [])

        monkeypatch.setattr("llmctl.service.systemd.probe_api_status", _fake_probe)
        monkeypatch.setattr(
            sysd,
            "_run_systemctl",
            lambda *args: _FakeProc(3 if "is-active" in args else 0, "inactive"),
        )

        # Install stale unit with busy_port first, then restart
        sysd.install()
        res = sysd.restart()
        assert res.ok is True
        assert cfg.port != busy_port
        assert f"puerto {busy_port} ocupado" in res.message.lower()
        unit_text = sysd.unit_path.read_text(encoding="utf-8")
        assert f"--port {cfg.port}" in unit_text


def test_resolve_probe_bind_host_never_returns_wildcard() -> None:
    from llmctl.config import _resolve_probe_bind_host

    for raw in ("", WILDCARD_IPV4, "::", "*"):
        bind_host, is_wild = _resolve_probe_bind_host(raw)
        assert bind_host == "127.0.0.1"
        assert is_wild is True

    assert _resolve_probe_bind_host("127.0.0.1") == ("127.0.0.1", False)
    assert _resolve_probe_bind_host("localhost") == ("127.0.0.1", False)
    assert _resolve_probe_bind_host("192.168.1.42") == ("192.168.1.42", False)
