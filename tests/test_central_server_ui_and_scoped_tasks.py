"""Tests for central server unassigned (global / all-nodes) vs user-assigned scheduled tasks,
per-user notification isolation, central overview API, CLI flags, and Central Server Console UI.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl.cli import main as cli_main
from llmctl.config import AppConfig
from llmctl.nodes import InferenceNode, NodeLinkConfig, save_node, save_node_link
from llmctl.notifications import (
    get_notification_bus,
    save_notification_settings,
)
from llmctl.scheduler import (
    TaskSchedulerDaemon,
    create_scheduled_task,
    execute_global_scheduled_task,
    execute_scheduled_task,
    global_schedules_db_path,
    list_scheduled_runs,
    list_scheduled_tasks,
)
from llmctl.users import config_for_user, create_user
from llmctl.web_ui import SPA_CSS, SPA_HTML, SPA_JS, WebUIState, _make_handler


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "models.ini").write_text("[demo-model]\nmodel = /tmp/demo.gguf\n", encoding="utf-8")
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
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw) if raw else {}


def test_global_vs_user_task_storage_isolation(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana")
    ana_cfg = config_for_user(cfg, ana.id)

    gt = create_scheduled_task(
        cfg,
        title="Chequeo global",
        prompt="Verifica salud",
        schedule_expr="0 9 * * *",
        schedule_label="Diario · 09:00",
        scope="global",
        is_global=True,
    )
    ut = create_scheduled_task(
        ana_cfg,
        title="Resumen de Ana",
        prompt="Resume mis notas",
        schedule_expr="0 10 * * *",
        schedule_label="Diario · 10:00",
        scope="user",
        target_user=ana.id,
    )

    assert gt.scope == "global"
    assert gt.target_user == ""
    assert global_schedules_db_path(cfg).is_file()
    assert ut.scope == "user"
    assert ut.target_user == "ana"

    # Strict isolation: default user's DB has 0 tasks, global DB has 1, ana's DB has 1
    assert list_scheduled_tasks(cfg, is_global=False) == []
    assert [t.title for t in list_scheduled_tasks(cfg, is_global=True)] == ["Chequeo global"]
    assert [t.title for t in list_scheduled_tasks(ana_cfg, is_global=False)] == ["Resumen de Ana"]


def test_execute_global_task_runs_on_all_nodes_and_notifies_all_users(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana")
    bob = create_user(cfg, username="bob", display_name="Bob")
    ana_cfg = config_for_user(cfg, ana.id)
    bob_cfg = config_for_user(cfg, bob.id)

    save_node(
        ana_cfg,
        InferenceNode(
            id="n-ana",
            name="ana-laptop",
            api_url="http://127.0.0.1:19101",
            cached_models=["qwen-ana"],
            enabled=True,
        ),
    )
    save_node(
        bob_cfg,
        InferenceNode(
            id="n-bob",
            name="bob-pc",
            api_url="http://127.0.0.1:19102",
            cached_models=["llama-bob"],
            enabled=True,
        ),
    )

    gt = create_scheduled_task(
        cfg,
        title="Auditoría global",
        prompt="Genera estado del nodo",
        schedule_expr="0 9 * * *",
        schedule_label="Diario · 09:00",
        model="auto",
        offline_policy="skip",
        scope="global",
        is_global=True,
    )

    called_urls: list[tuple[str, str]] = []
    notified_users: list[str] = []

    def _fake_probe(node: InferenceNode, timeout: float = 2.0) -> tuple[bool, list[str], str]:
        if node.slug == "ana-laptop":
            return True, ["qwen-ana"], ""
        return False, [], "offline"

    def _fake_request_json(
        url: str,
        *,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
        token: str | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        if url.endswith("/v1/chat/completions"):
            model = str((payload or {}).get("model") or "")
            called_urls.append((url, model))
            return {"choices": [{"message": {"content": f"OK desde {model}"}}]}
        return {"data": []}

    def _fake_notify(
        u_cfg: AppConfig,
        *,
        task_id: int,
        title: str,
        output_md: str,
        status: str,
        ran_at: str,
        user_id: str = "",
        bus: Any = None,
    ) -> dict[str, dict[str, object]]:
        notified_users.append(user_id)
        return {}

    monkeypatch.setattr("llmctl.scheduler.probe_node_models", _fake_probe)
    monkeypatch.setattr("llmctl.scheduler.request_json", _fake_request_json)
    monkeypatch.setattr("llmctl.scheduler.dispatch_task_notifications", _fake_notify)

    run = execute_global_scheduled_task(cfg, gt.id)
    assert run.status == "ok"
    # Executed on central server + online child node (ana-laptop), while bob-pc was skipped
    assert any(u.startswith("http://127.0.0.1:8080") for u, _ in called_urls)
    assert any(u.startswith("http://127.0.0.1:19101") and m == "qwen-ana" for u, m in called_urls)
    assert "Servidor central" in run.output_md
    assert "Nodo @ana-laptop" in run.output_md
    assert "Nodo @bob-pc" in run.output_md
    assert "Omitido" in run.output_md
    # All registered users notified via their own configs
    assert set(notified_users) == {"default", "ana", "bob"}
    assert len(list_scheduled_runs(cfg, gt.id, is_global=True)) == 1


def test_user_assigned_task_only_runs_and_notifies_that_user(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana")
    create_user(cfg, username="bob", display_name="Bob")
    ana_cfg = config_for_user(cfg, ana.id)

    ut = create_scheduled_task(
        ana_cfg,
        title="Alerta privada de Ana",
        prompt="Solo para Ana",
        schedule_expr="0 8 * * *",
        schedule_label="Diario · 08:00",
        model="demo-model",
        scope="user",
        target_user=ana.id,
    )

    notified_users: list[str] = []

    def _fake_request_json(url: str, **_kw: Any) -> dict[str, Any]:
        if url.endswith("/v1/chat/completions"):
            return {"choices": [{"message": {"content": "Hola Ana"}}]}
        return {"data": []}

    def _fake_notify(_cfg: AppConfig, **kw: Any) -> dict[str, dict[str, object]]:
        notified_users.append(str(kw.get("user_id") or ""))
        return {}

    monkeypatch.setattr("llmctl.scheduler.request_json", _fake_request_json)
    monkeypatch.setattr("llmctl.scheduler.dispatch_task_notifications", _fake_notify)

    run = execute_scheduled_task(ana_cfg, ut.id)
    assert run.status == "ok"
    assert notified_users == ["ana"]


def test_scheduler_daemon_ticks_global_on_central_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana")
    ana_cfg = config_for_user(cfg, ana.id)

    gt = create_scheduled_task(
        cfg,
        title="Global 09:00",
        prompt="Ping",
        schedule_expr="0 9 * * *",
        schedule_label="Diario · 09:00",
        scope="global",
        is_global=True,
    )
    ut = create_scheduled_task(
        ana_cfg,
        title="Ana 09:00",
        prompt="Ping Ana",
        schedule_expr="0 9 * * *",
        schedule_label="Diario · 09:00",
        scope="user",
        target_user="ana",
    )

    ran: list[tuple[str, int]] = []
    monkeypatch.setattr(
        "llmctl.scheduler.execute_global_scheduled_task",
        lambda _c, tid, **_kw: ran.append(("global", tid)),
    )
    monkeypatch.setattr(
        "llmctl.scheduler.execute_scheduled_task",
        lambda _c, tid, **_kw: ran.append(("user", tid)),
    )

    daemon = TaskSchedulerDaemon(cfg)
    triggered = daemon.tick(now=datetime(2026, 6, 1, 9, 0))
    deadline = time.monotonic() + 2.0
    while len(ran) < 2 and time.monotonic() < deadline:
        time.sleep(0.02)

    assert gt.id in triggered
    assert ut.id in triggered
    assert ("global", gt.id) in ran
    assert ("user", ut.id) in ran

    # If configured as a secondary node, global tasks on local disk are NOT run as central
    ran.clear()
    save_node_link(
        cfg,
        NodeLinkConfig(
            enabled=True,
            node_name="sec-node",
            central_url="http://10.0.0.1:8080",
        ),
    )
    daemon2 = TaskSchedulerDaemon(cfg)
    daemon2.tick(now=datetime(2026, 6, 2, 9, 0))
    time.sleep(0.1)
    assert all(kind != "global" for kind, _ in ran)


def test_web_api_global_vs_user_schedules_overview_and_notif_isolation(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana")
    ana_cfg = config_for_user(cfg, ana.id)
    save_notification_settings(
        ana_cfg,
        {
            "browser_push_enabled": True,
            "telegram_enabled": True,
            "telegram_bot_token": "123:tok",
            "telegram_chat_id": "999",
        },
    )
    srv, base = _start_web(cfg)
    try:
        # 1. Create unassigned global task (target_user = "")
        st, d_glob = _req_json(
            f"{base}/api/schedules",
            method="POST",
            body={
                "title": "Mantenimiento global",
                "prompt": "Comprueba todos los nodos",
                "preset": "daily",
                "time": "07:00",
                "target_user": "",
            },
        )
        assert st == 201
        assert d_glob["task"]["scope"] == "global"
        assert d_glob["task"]["target_user"] == ""
        gid = d_glob["task"]["id"]

        # 2. Create user-assigned task for Ana directly from central
        st, d_ana = _req_json(
            f"{base}/api/schedules",
            method="POST",
            body={
                "title": "Briefing Ana",
                "prompt": "Resumen para Ana",
                "preset": "daily",
                "time": "08:30",
                "target_user": "ana",
            },
        )
        assert st == 201
        assert d_ana["task"]["scope"] == "user"
        assert d_ana["task"]["owner_user_id"] == "ana"

        # 3. GET /api/schedules shows global_tasks + user isolation
        st, listing = _req_json(f"{base}/api/schedules?include_all_users=1")
        assert st == 200
        assert listing["device_role"] == "central"
        assert [t["title"] for t in listing["global_tasks"]] == ["Mantenimiento global"]
        assert listing["tasks"] == []  # default user has no personal tasks
        assert [t["title"] for t in listing["all_user_tasks"]] == ["Briefing Ana"]

        # 4. Toggle & edit global task via ?scope=global without colliding with user tasks
        st, tog = _req_json(
            f"{base}/api/schedules/{gid}/toggle?scope=global",
            method="POST",
            body={"enabled": False, "scope": "global"},
        )
        assert st == 200
        assert tog["task"]["enabled"] is False

        st, ed = _req_json(
            f"{base}/api/schedules/{gid}?scope=global",
            method="PUT",
            body={"title": "Mantenimiento global v2", "scope": "global"},
        )
        assert st == 200
        assert ed["task"]["title"] == "Mantenimiento global v2"

        # 5. GET /api/central/overview aggregates all users, notifications, schedules & models
        st, ov = _req_json(f"{base}/api/central/overview")
        assert st == 200
        assert ov["device_role"] == "central"
        assert ov["totals"]["users"] == 2
        assert ov["schedules"]["global_total"] == 1
        assert ov["schedules"]["user_total"] == 1
        ana_row = next(u for u in ov["users"] if u["id"] == "ana")
        assert ana_row["stats"]["schedules"] == 1
        assert ana_row["notifications"]["telegram_enabled"] is True
        def_row = next(u for u in ov["users"] if u["id"] == "default")
        assert def_row["notifications"]["telegram_enabled"] is False

        # 6. Browser test notification is strictly tagged with active user_id
        q = get_notification_bus().subscribe()
        try:
            st, _ = _req_json(
                f"{base}/api/notifications/test",
                method="POST",
                body={"channel": "browser"},
                headers={"X-LLMCTL-User": "ana"},
            )
            assert st == 200
            ev = q.get(timeout=2.0)
            assert ev["event"] == "scheduled_done"
            assert ev["user_id"] == "ana"
        finally:
            get_notification_bus().unsubscribe(q)

        # 7. Delete global task
        st, d_del = _req_json(f"{base}/api/schedules/{gid}?scope=global", method="DELETE")
        assert st == 200
        assert d_del["deleted"] is True
        assert list_scheduled_tasks(cfg, is_global=True) == []
        # Ana's task remains intact
        assert len(list_scheduled_tasks(ana_cfg)) == 1
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_schedule_global_and_user_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg_state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg_cfg"))
    cfg = _make_cfg(tmp_path)
    create_user(cfg, username="ana", display_name="Ana")

    rc1 = cli_main(
        [
            "--config",
            str(cfg.config_file),
            "--json",
            "schedule",
            "add",
            "--global",
            "--title",
            "CLI Global",
            "--prompt",
            "Ejecutar en todos los nodos",
        ]
    )
    assert rc1 == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["task"]["scope"] == "global"
    assert out1["task"]["target_user"] == ""

    rc2 = cli_main(
        [
            "--config",
            str(cfg.config_file),
            "--json",
            "schedule",
            "add",
            "--user",
            "ana",
            "--title",
            "CLI Ana",
            "--prompt",
            "Solo para Ana",
        ]
    )
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["task"]["scope"] == "user"
    assert out2["task"]["target_user"] == "ana"

    rc3 = cli_main(["--config", str(cfg.config_file), "--json", "schedule", "ls", "--global"])
    assert rc3 == 0
    out3 = json.loads(capsys.readouterr().out)
    assert [t["title"] for t in out3["global_tasks"]] == ["CLI Global"]


def test_central_server_console_ui_assets_present() -> None:
    for marker in (
        'id="centralDashboardView"',
        'id="centralNav"',
        'id="centralGlobalUserSelect"',
        'id="centralUsersMatrix"',
        'id="centralControlDeck"',
        'id="conversationsView"',
        'id="projOverviewGrid"',
        'id="schedTargetUser"',
        "data-scope-ribbon",
    ):
        assert marker in SPA_HTML
    assert "body.role-central" in SPA_CSS
    assert "loadCentralOverview" in SPA_JS
    assert "switchUserContext" in SPA_JS
    assert "renderConversationsManager" in SPA_JS
    assert "renderProjectsOverview" in SPA_JS
