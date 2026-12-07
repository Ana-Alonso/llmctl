"""Tests for v0.37.0: reasoning effort levels (low/medium/high), scheduled task editing
(backend, API, CLI, Web UI), CLI user management, and secondary-node user role.
"""

from __future__ import annotations

import io
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl.chat import _send_turn, normalize_reasoning_effort
from llmctl.cli import main
from llmctl.config import AppConfig
from llmctl.nodes import NodeLinkConfig, save_node_link
from llmctl.scheduler import create_scheduled_task, get_scheduled_task, update_scheduled_task
from llmctl.ui import Console
from llmctl.users import list_users
from llmctl.web_ui import SPA_HTML, SPA_JS, WebUIState, _make_handler


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf_cache",
        api_root="http://127.0.0.1:8080",
        state_dir=state_dir,
        skills_dir=cfg_dir / "skills",
        log_dir=tmp_path / "logs",
    )


def _start_web(cfg: AppConfig) -> tuple[ThreadingHTTPServer, str]:
    state = WebUIState(config=cfg, default_model="demo-model", upstream_url="http://127.0.0.1:8081")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}"


def _req_json(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method=method
    )
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw) if raw else {}


# ---------------------------------------------------------------------------
# 1. Reasoning effort levels (auto / low / medium / high)
# ---------------------------------------------------------------------------


def test_normalize_reasoning_effort() -> None:
    assert normalize_reasoning_effort("auto") == ""
    assert normalize_reasoning_effort("") == ""
    assert normalize_reasoning_effort("low") == "low"
    assert normalize_reasoning_effort("MEDIUM") == "medium"
    assert normalize_reasoning_effort("high") == "high"
    assert normalize_reasoning_effort("bajo") == "low"
    assert normalize_reasoning_effort("medio") == "medium"
    assert normalize_reasoning_effort("alto") == "high"
    with pytest.raises(ValueError):
        normalize_reasoning_effort("extreme")


def test_cli_chat_forwards_reasoning_effort_in_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    out = io.StringIO()
    err = io.StringIO()
    con = Console(stdout=out, stderr=err)
    captured: list[dict[str, Any]] = []

    def _fake_stream(_url: str, *, payload: dict[str, Any], **_kw: Any) -> Any:
        captured.append(dict(payload))
        yield {"choices": [{"delta": {"content": "Respuesta lista."}}]}

    monkeypatch.setattr("llmctl.chat.stream_sse_json", _fake_stream)
    res = _send_turn(
        "demo",
        [{"role": "user", "content": "explica esto"}],
        cfg,
        con,
        reasoning_effort="high",
    )
    assert res is not None
    assert captured and captured[0].get("reasoning_effort") == "high"


def test_web_api_chat_forwards_reasoning_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    srv, base = _start_web(cfg)
    captured: list[dict[str, Any]] = []

    def _fake_stream(_url: str, *, payload: dict[str, Any], **_kw: Any) -> Any:
        captured.append(dict(payload))
        yield {"choices": [{"delta": {"content": "Hecho"}}]}

    monkeypatch.setattr("llmctl.web_ui.stream_sse_json", _fake_stream)
    monkeypatch.setattr(
        "llmctl.web_ui.ensure_model_loaded_for_chat",
        lambda *_a, **_kw: {"loaded_now": False},
    )
    try:
        req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "demo-model",
                    "messages": [{"role": "user", "content": "hola"}],
                    "reasoning_effort": "medium",
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            _ = resp.read()
        assert captured and captured[0].get("reasoning_effort") == "medium"
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------------------
# 2. Scheduled task editing (backend, Web API, CLI)
# ---------------------------------------------------------------------------


def test_update_scheduled_task_backend_and_api(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    task = create_scheduled_task(
        cfg,
        title="Resumen diario",
        prompt="Resume novedades",
        schedule_expr="0 9 * * *",
        schedule_label="Diario 09:00",
        model="demo-model",
    )
    updated = update_scheduled_task(
        cfg,
        task.id,
        title="Resumen semanal",
        prompt="Resume novedades de la semana",
        schedule_expr="30 8 * * 1",
        schedule_label="Semanal (Lun 08:30)",
        model="auto",
    )
    assert updated is not None
    assert updated.title == "Resumen semanal"
    assert updated.schedule_expr == "30 8 * * 1"
    assert updated.model == "auto"

    srv, base = _start_web(cfg)
    try:
        st, d = _req_json(
            f"{base}/api/schedules/{task.id}",
            method="PUT",
            body={
                "title": "Resumen editado via API",
                "prompt": "Prompt editado",
                "preset": "daily",
                "time": "10:45",
                "model": "demo-model",
            },
        )
        assert st == 200
        assert d["task"]["title"] == "Resumen editado via API"
        assert d["task"]["schedule_expr"] == "45 10 * * *"
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_schedule_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path)
    task = create_scheduled_task(
        cfg,
        title="Original",
        prompt="Prompt original",
        schedule_expr="0 9 * * *",
        schedule_label="Diario 09:00",
        model="demo-model",
    )
    monkeypatch.setattr("llmctl.cli.load_config", lambda *_a, **_kw: cfg)
    rc = main(
        [
            "schedule",
            "edit",
            str(task.id),
            "--title",
            "Editada CLI",
            "--preset",
            "weekly",
            "--weekday",
            "3",
            "--time",
            "14:15",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["task"]["title"] == "Editada CLI"
    assert payload["task"]["schedule_expr"] == "15 14 * * 3"
    stored = get_scheduled_task(cfg, task.id)
    assert stored is not None and stored.title == "Editada CLI"


# ---------------------------------------------------------------------------
# 3. CLI User management & secondary node role
# ---------------------------------------------------------------------------


def test_cli_user_management_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path)
    monkeypatch.setattr("llmctl.cli.load_config", lambda *_a, **_kw: cfg)

    # Create user via CLI
    assert main(["user", "add", "dev-cli", "--name", "Equipo CLI", "--json"]) == 0
    d_add = json.loads(capsys.readouterr().out)
    assert d_add["ok"] is True
    assert d_add["user"]["id"] == "dev-cli"

    # Switch active user via CLI
    assert main(["user", "use", "dev-cli", "--json"]) == 0
    d_use = json.loads(capsys.readouterr().out)
    assert d_use["active_user_id"] == "dev-cli"

    # Configure node sharing policy via CLI
    assert (
        main(
            [
                "user",
                "sharing",
                "dev-cli",
                "--mode",
                "selected",
                "--scopes",
                "memory,projects",
                "--root",
                "/srv/shared/dev",
                "--nodes",
                "node_a,node_b",
                "--json",
            ]
        )
        == 0
    )
    d_sh = json.loads(capsys.readouterr().out)
    assert d_sh["node_sharing"]["mode"] == "selected"
    assert d_sh["node_sharing"]["target_node_ids"] == ["node_a", "node_b"]

    # Create and delete a shared space via CLI
    assert (
        main(
            [
                "user",
                "space",
                "add",
                "Docs CLI",
                "--location",
                "/srv/docs",
                "--nodes",
                "node_a",
                "--user",
                "dev-cli",
                "--json",
            ]
        )
        == 0
    )
    d_sp = json.loads(capsys.readouterr().out)
    sp_id = d_sp["space"]["id"]
    assert main(["user", "space", "rm", sp_id, "--user", "dev-cli", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["deleted"] is True

    # List users via CLI
    assert main(["user", "ls", "--json"]) == 0
    d_ls = json.loads(capsys.readouterr().out)
    assert d_ls["device_role"] == "central"
    assert len(d_ls["users"]) == 2

    # Remove user with purge via CLI
    assert main(["user", "rm", "dev-cli", "--purge", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["deleted"] is True


def test_linked_node_device_shows_secondary_node_role_not_primary_admin(
    tmp_path: Path,
) -> None:
    cfg = _make_cfg(tmp_path)
    save_node_link(
        cfg,
        NodeLinkConfig(
            node_name="mi-portatil",
            central_url="http://127.0.0.1:8080",
            enabled=True,
            central_user="usuario-central",
        ),
    )
    users = list_users(cfg)
    assert users[0].role == "node"
    assert "Nodo secundario" in users[0].display_name
    assert users[0].username == "mi-portatil"

    srv, base = _start_web(cfg)
    try:
        st, d = _req_json(f"{base}/api/users")
        assert st == 200
        assert d["device_role"] == "node"
        assert d["active_user"]["role"] == "node"
        assert d["node_link"]["central_user"] == "usuario-central"
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_node_status_shows_connected_central_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path)
    monkeypatch.setattr("llmctl.cli.load_config", lambda *_a, **_kw: cfg)

    # Standalone device
    assert main(["node", "status", "--json"]) == 0
    d_free = json.loads(capsys.readouterr().out)
    assert d_free["linked"] is False
    assert d_free["role"] == "central"

    # Linked node device
    save_node_link(
        cfg,
        NodeLinkConfig(
            node_name="nodo-gpu",
            central_url="http://127.0.0.1:8090",
            enabled=True,
            central_user="equipo-ia",
        ),
    )
    monkeypatch.setattr(
        "llmctl.cli_workspace.probe_central_server",
        lambda _lnk: {"online": True, "registered_on_central": True, "error": ""},
    )
    assert main(["node", "status", "--json"]) == 0
    d_lnk = json.loads(capsys.readouterr().out)
    assert d_lnk["linked"] is True
    assert d_lnk["role"] == "node"
    assert d_lnk["node_link"]["central_url"] == "http://127.0.0.1:8090"
    assert d_lnk["node_link"]["central_user"] == "equipo-ia"


def test_web_ui_includes_v037_reasoning_schedule_edit_and_node_role_markers() -> None:
    for marker in (
        'id="reasoningEffortSeg"',
        'id="reasoningQuickBtn"',
        'id="accountNodeRoleBanner"',
    ):
        assert marker in SPA_HTML, f"Missing marker: {marker}"
    for js_marker in (
        "parseSchedExprForEdit",
        "sched-edit-btn",
        "reasoning_effort",
    ):
        assert js_marker in SPA_JS, f"Missing JS marker: {js_marker}"
