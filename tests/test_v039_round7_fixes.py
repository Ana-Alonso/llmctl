"""Tests for v0.39.4 Round 7 fixes: detached update restart, MCP stdio hardening,
Telegram hybrid `@node` support, multi-user admin guards, and Web UI model persistence.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from llmctl.config import AppConfig
from llmctl.live_sync import NodeSyncDaemon
from llmctl.mcp_client import McpError, McpServerConfig, _stdio_mcp_session
from llmctl.nodes import InferenceNode, save_node
from llmctl.notifications import NotificationBus
from llmctl.telegram_bot import (
    _select_target_model,
    check_llmctl_host_active,
    handle_telegram_command,
)
from llmctl.updater import (
    NodeUpdateResult,
    UpdateActionResult,
    schedule_detached_restart,
    update_local_llmctl,
)
from llmctl.users import create_user
from llmctl.web_ui import create_web_server


def _cfg(tmp_path: Path) -> AppConfig:
    cfg = AppConfig(
        config_file=tmp_path / "config.toml",
        models_ini=tmp_path / "models.ini",
        hf_cache=tmp_path / "hf_cache",
        skills_dir=tmp_path / "skills",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
        backend="local",
        port=18080,
    )
    cfg.models_ini.write_text("[demo]\nmodel = /tmp/demo.gguf\n", encoding="utf-8")
    return cfg


def _http_req(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    cookie: str = "",
) -> tuple[int, dict[str, Any], dict[str, str]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers: dict[str, str] = {}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, json.loads(resp.read().decode("utf-8")), hdrs
    except urllib.error.HTTPError as exc:
        hdrs = {k.lower(): v for k, v in exc.headers.items()}
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"raw": body}
        return exc.code, parsed, hdrs


# ---------------------------------------------------------------------------
# 1. Detached update restart & POST /api/update/apply ordering
# ---------------------------------------------------------------------------


def test_schedule_detached_restart_spawns_detached_process() -> None:
    spawned: list[tuple[list[str], dict[str, Any]]] = []

    def _fake_popen(argv: list[str], **kwargs: Any) -> Any:
        spawned.append((argv, kwargs))
        return object()

    with (
        patch("llmctl.updater.shutil.which", return_value="/usr/local/bin/llmctl"),
        patch("llmctl.updater.subprocess.Popen", side_effect=_fake_popen),
    ):
        assert schedule_detached_restart(delay_seconds=1.5) is True

    assert len(spawned) == 1
    argv, kwargs = spawned[0]
    assert argv[0] == sys.executable
    assert "/usr/local/bin/llmctl" in argv
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["stdout"] is subprocess.DEVNULL
    assert kwargs["stderr"] is subprocess.DEVNULL
    if sys.platform != "win32":
        assert kwargs.get("start_new_session") is True


def test_update_local_llmctl_detached_restart_mode() -> None:
    fake_done = subprocess.CompletedProcess(
        args=["uv", "tool", "upgrade", "llmctl-cli"],
        returncode=0,
        stdout="Updated llmctl-cli",
        stderr="",
    )
    with (
        patch("llmctl.updater.detect_install_method", return_value="uv"),
        patch("llmctl.updater.subprocess.run", return_value=fake_done) as run_mock,
        patch("llmctl.updater._probe_installed_version", return_value="0.39.4"),
        patch("llmctl.updater.schedule_detached_restart", return_value=True) as sched_mock,
    ):
        res = update_local_llmctl(restart=True, detached_restart=True)
    assert res.ok is True
    assert res.restarted is True
    assert run_mock.call_count == 1  # only the upgrade command, NOT synchronous restart
    sched_mock.assert_called_once()


def test_web_update_apply_propagates_before_detached_restart(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    srv = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    call_order: list[str] = []
    try:

        def _fake_local(*, restart: bool = False, **_kw: Any) -> UpdateActionResult:
            call_order.append(f"local(restart={restart})")
            return UpdateActionResult(
                ok=True,
                method="uv",
                previous_version="0.39.3",
                new_version="0.39.4",
                restarted=restart,
            )

        def _fake_prop(*_a: Any, **_kw: Any) -> list[NodeUpdateResult]:
            call_order.append("propagate")
            return [
                NodeUpdateResult(
                    node_id="node-fed",
                    node_name="fedora",
                    slug="fedora",
                    ok=True,
                    status="queued",
                    detail="Encolado",
                )
            ]

        sched_ev = threading.Event()

        def _fake_sched(*, delay_seconds: float = 1.0) -> bool:
            call_order.append(f"detached_restart({delay_seconds})")
            sched_ev.set()
            return True

        with (
            patch("llmctl.web_ui.update_local_llmctl", side_effect=_fake_local),
            patch("llmctl.web_ui.propagate_update_to_nodes", side_effect=_fake_prop),
            patch("llmctl.web_ui.schedule_detached_restart", side_effect=_fake_sched),
            patch("llmctl.web_ui.shutil.which", return_value="/usr/bin/llmctl"),
        ):
            code, data, _ = _http_req(
                f"http://127.0.0.1:{port}/api/update/apply",
                method="POST",
                payload={"scope": "all", "restart": True},
            )
            assert sched_ev.wait(timeout=3.0)
    finally:
        srv.shutdown()
        srv.server_close()

    assert code == 200
    assert data["ok"] is True
    assert data["restart_scheduled"] is True
    assert data["local"]["restarted"] is True
    assert len(data["nodes"]) == 1
    assert call_order == ["local(restart=False)", "propagate", "detached_restart(1.2)"]


def test_node_sync_daemon_queued_update_uses_detached_restart(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    bus = NotificationBus()
    daemon = NodeSyncDaemon(cfg, bus=bus)
    called_kwargs: list[dict[str, Any]] = []
    done_ev = threading.Event()

    def _fake_upd(**kwargs: Any) -> UpdateActionResult:
        called_kwargs.append(kwargs)
        done_ev.set()
        return UpdateActionResult(
            ok=True, method="uv", previous_version="0.39.3", new_version="9.9.9"
        )

    with patch("llmctl.updater.update_local_llmctl", side_effect=_fake_upd):
        started = daemon._maybe_trigger_queued_update(
            {"update_requested": True, "target_version": "9.9.9"}
        )
        assert started is True
        assert done_ev.wait(timeout=3.0)

    assert called_kwargs == [{"restart": True, "detached_restart": True}]


# ---------------------------------------------------------------------------
# 2. MCP stdio transport hardening
# ---------------------------------------------------------------------------


def test_stdio_mcp_handles_sigterm_timeout_by_killing_child() -> None:
    class _StubbornProc:
        def __init__(self) -> None:
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(
                (json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}) + "\n").encode("utf-8")
                + (json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"tools": []}}) + "\n").encode(
                    "utf-8"
                )
            )
            self.stderr = io.BytesIO(b"")
            self.terminated = False
            self.killed = False
            self.wait_calls = 0

        def terminate(self) -> None:
            self.terminated = True

        def kill(self) -> None:
            self.killed = True

        def wait(self, timeout: float | None = None) -> int:
            self.wait_calls += 1
            if self.wait_calls == 1:
                raise subprocess.TimeoutExpired(cmd="fake-mcp", timeout=timeout or 3.0)
            return -9

    stub = _StubbornProc()
    srv = McpServerConfig(id="stub", name="Stub", transport="stdio", command="fake-mcp")
    with patch("llmctl.mcp_client.subprocess.Popen", return_value=stub):
        res = _stdio_mcp_session(srv, [("tools/list", {})], timeout=3.0)

    assert res == [{"tools": []}]
    assert stub.terminated is True
    assert stub.killed is True


def test_stdio_mcp_drains_large_stderr_without_deadlock() -> None:
    # Real tiny python subprocess writing >128 KB to stderr before answering JSON-RPC
    script = (
        "import json, sys\n"
        "sys.stderr.write(('log-line-' + 'x'*100 + '\\n') * 1500)\n"
        "sys.stderr.flush()\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    if 'id' in msg:\n"
        "        res = {'jsonrpc': '2.0', 'id': msg['id'], 'result': {'ok': True}}\n"
        "        sys.stdout.write(json.dumps(res) + '\\n')\n"
        "        sys.stdout.flush()\n"
        "        if msg['id'] == 2:\n"
        "            break\n"
    )
    srv = McpServerConfig(
        id="noisy", name="Noisy", transport="stdio", command=sys.executable, args=["-c", script]
    )
    res = _stdio_mcp_session(srv, [("tools/list", {})], timeout=8.0)
    assert res == [{"ok": True}]


def test_stdio_mcp_enforces_monotonic_timeout_with_notifications() -> None:
    # Emits a notification every 0.15s forever, never answers id=1 -> must hit ~0.6s timeout
    script = (
        "import json, sys, time\n"
        "note = json.dumps({'jsonrpc': '2.0', 'method': 'notifications/progress'}) + '\\n'\n"
        "while True:\n"
        "    sys.stdout.write(note)\n"
        "    sys.stdout.flush()\n"
        "    time.sleep(0.12)\n"
    )
    srv = McpServerConfig(
        id="chatty", name="Chatty", transport="stdio", command=sys.executable, args=["-c", script]
    )
    t0 = time.monotonic()
    with pytest.raises(McpError, match=r"Timeout|Timed out"):
        _stdio_mcp_session(srv, [("tools/list", {})], timeout=0.6)
    elapsed = time.monotonic() - t0
    assert elapsed < 3.5


# ---------------------------------------------------------------------------
# 3. Telegram bot hybrid `@node` support & `default_model` priority
# ---------------------------------------------------------------------------


def test_telegram_host_active_accepts_hybrid_nodes_when_local_offline(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    with (
        patch("llmctl.telegram_bot.check_json_endpoint", return_value=(False, "")),
        patch(
            "llmctl.telegram_bot.collect_hybrid_models",
            return_value=([{"alias": "qwen3.6-35b-vision@fedora", "is_hybrid_node": True}], []),
        ),
    ):
        ok, info = check_llmctl_host_active(cfg)

    assert ok is True
    assert info["local_active"] is False
    assert "qwen3.6-35b-vision@fedora" in info["available_models"]
    assert info["hybrid_models"] == ["qwen3.6-35b-vision@fedora"]


def test_telegram_select_target_model_respects_explicit_default_model() -> None:
    info = {
        "loaded_models": ["small-local"],
        "available_models": ["small-local", "big-local", "qwen3.6-35b@fedora"],
    }
    assert _select_target_model(info, "qwen3.6-35b@fedora") == "qwen3.6-35b@fedora"
    assert _select_target_model(info, "big-local") == "big-local"
    assert _select_target_model(info, "") == "small-local"


def test_telegram_routes_hybrid_node_chat_and_load(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    save_node(
        cfg,
        InferenceNode(
            id="node-fed",
            name="Fedora",
            api_url="http://127.0.0.1:18081",
            api_key="fed-secret",
            enabled=True,
            last_status="online",
            cached_models=["qwen3.6-35b"],
        ),
    )

    def _hybrid_health(_cfg: AppConfig) -> tuple[bool, dict[str, Any]]:
        return True, {
            "active": True,
            "local_active": False,
            "loaded_models": [],
            "available_models": ["qwen3.6-35b@fedora"],
            "hybrid_models": ["qwen3.6-35b@fedora"],
        }

    captured: list[tuple[str, str | None, dict[str, Any]]] = []

    def _fake_req(
        url: str,
        *,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
        token: str | None = None,
        **_kw: Any,
    ) -> dict[str, Any]:
        captured.append((url, token, payload or {}))
        return {"choices": [{"message": {"content": "Hola desde Fedora"}}]}

    reply = handle_telegram_command(
        cfg,
        "Hola nodo",
        default_model="qwen3.6-35b@fedora",
        health_checker=_hybrid_health,
        requester=_fake_req,
        persist_history=False,
    )
    assert "Hola desde Fedora" in reply
    assert any(
        url.startswith("http://127.0.0.1:18081/")
        and tok == "fed-secret"
        and pl.get("model") == "qwen3.6-35b"
        for url, tok, pl in captured
    )

    loaded_targets: list[tuple[str, str]] = []

    def _fake_load(target_cfg: AppConfig, alias: str, **_kw: Any) -> tuple[bool, str]:
        loaded_targets.append((target_cfg.api_root, alias))
        return True, f"Cargado {alias}"

    with patch("llmctl.telegram_bot.load_model_via_api", side_effect=_fake_load):
        load_reply = handle_telegram_command(
            cfg, "/load qwen3.6-35b@fedora", health_checker=_hybrid_health
        )
    assert "Cargado qwen3.6-35b" in load_reply
    assert loaded_targets == [("http://127.0.0.1:18081", "qwen3.6-35b")]


# ---------------------------------------------------------------------------
# 4. Multi-user admin checks & active user deletion cookie reset
# ---------------------------------------------------------------------------


def test_web_users_admin_permissions_and_active_user_delete(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    alice = create_user(cfg, username="alice", display_name="Alice", role="member")
    bob = create_user(cfg, username="bob", display_name="Bob", role="member")

    srv = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        # Non-admin member cannot create users
        code_c, data_c, _ = _http_req(
            f"http://127.0.0.1:{port}/api/users",
            method="POST",
            payload={"username": "eve", "role": "admin"},
            cookie=f"llmctl_user={alice.id}",
        )
        assert code_c == 403
        assert "administrador" in data_c["error"].lower()

        # Non-admin member cannot delete another user
        code_d, data_d, _ = _http_req(
            f"http://127.0.0.1:{port}/api/users/{bob.id}",
            method="DELETE",
            cookie=f"llmctl_user={alice.id}",
        )
        assert code_d == 403
        assert "administrador" in data_d["error"].lower()

        # Self-deleting active user succeeds, clears cookie to default, and flags switch
        code_self, data_self, hdrs_self = _http_req(
            f"http://127.0.0.1:{port}/api/users/{alice.id}?purge_data=1",
            method="DELETE",
            cookie=f"llmctl_user={alice.id}",
        )
        assert code_self == 200
        assert data_self["deleted"] is True
        assert data_self["switched_to_default"] is True
        assert "llmctl_user=default" in hdrs_self.get("set-cookie", "")

        # Admin (default) can create and delete users normally
        code_adm, data_adm, _ = _http_req(
            f"http://127.0.0.1:{port}/api/users",
            method="POST",
            payload={"username": "carol", "display_name": "Carol", "role": "member"},
            cookie="llmctl_user=default",
        )
        assert code_adm == 201
        carol_id = data_adm["user"]["id"]
        code_del, data_del, _ = _http_req(
            f"http://127.0.0.1:{port}/api/users/{carol_id}",
            method="DELETE",
            cookie="llmctl_user=default",
        )
        assert code_del == 200
        assert data_del["deleted"] is True
        assert data_del["switched_to_default"] is False
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------------------
# 5. Web UI persisted model selection hooks
# ---------------------------------------------------------------------------


def test_app_js_persists_selected_model_and_handles_restart_scheduled() -> None:
    from llmctl.web_spa import SPA_JS

    assert "llmctl_selected_model:" in SPA_JS
    assert "persistSelectedModel(" in SPA_JS
    assert "loadPersistedModel()" in SPA_JS
    assert "d.restart_scheduled" in SPA_JS
    assert "ed.switched_to_default" in SPA_JS
