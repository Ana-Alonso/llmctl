"""Regression tests for PR B: smart stop conditions on scheduled tasks & Enterprise Teams."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from llmctl import scheduler
from llmctl.config import AppConfig
from llmctl.schedules_store import (
    create_scheduled_task,
    get_scheduled_task,
    list_scheduled_runs,
)
from llmctl.users import (
    create_team,
    create_user,
    delete_team,
    list_teams,
    resolve_recipient_user_ids,
    update_team,
)
from llmctl.web_spa import SPA_JS, list_js_module_names
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg = AppConfig(
        config_file=tmp_path / "cfg" / "config.toml",
        models_ini=tmp_path / "cfg" / "models.ini",
        hf_cache=tmp_path / "hf_cache",
        log_dir=tmp_path / "logs",
        state_dir=tmp_path / "state",
        skills_dir=tmp_path / "skills",
    )
    for d in (cfg.config_file.parent, cfg.hf_cache, cfg.log_dir, cfg.state_dir, cfg.skills_dir):
        d.mkdir(parents=True, exist_ok=True)
    return cfg


def test_evaluate_stop_condition_contains_regex_and_llm(tmp_path: Path) -> None:
    """evaluate_stop_condition handles contains:, regex:, and LLM JSON verdicts."""
    cfg = _make_cfg(tmp_path)

    hit, reason = scheduler.evaluate_stop_condition(
        cfg, "demo", "contains:APROBADO", "El estado actual es Aprobado hoy."
    )
    assert hit is True
    assert "APROBADO" in reason

    miss, _ = scheduler.evaluate_stop_condition(
        cfg, "demo", "contains:APROBADO", "Todavía pendiente."
    )
    assert miss is False

    rx_hit, _ = scheduler.evaluate_stop_condition(
        cfg, "demo", r"regex:precio:\s*[1-4]\d€", "Alerta precio: 39€ en tienda."
    )
    assert rx_hit is True

    def _fake_requester(_url: str, **_kwargs: Any) -> dict[str, Any]:
        return {
            "choices": [
                {"message": {"content": '{"stop": true, "reason": "El precio bajó de 50€"}'}}
            ]
        }

    llm_hit, llm_reason = scheduler.evaluate_stop_condition(
        cfg,
        "demo",
        "cuando el precio baje de 50€",
        "El producto cuesta 42€.",
        requester=_fake_requester,
    )
    assert llm_hit is True
    assert "50€" in llm_reason


def test_execute_scheduled_task_auto_disables_when_stop_condition_met(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When stop_condition is met, task is auto-disabled with stopped_by_condition status."""
    cfg = _make_cfg(tmp_path)
    task = create_scheduled_task(
        cfg,
        title="Monitor stock",
        prompt="Comprueba stock",
        schedule_expr="0 9 * * *",
        schedule_label="Diario 09:00",
        model="demo",
        stop_condition="contains:EN_STOCK",
    )

    monkeypatch.setattr(
        scheduler,
        "_run_single_prompt_inference",
        lambda *_a, **_kw: ("ok", "Producto disponible: EN_STOCK ahora mismo.", ""),
    )

    run = scheduler.execute_scheduled_task(cfg, task.id, notify=False)
    assert run.status == "stopped_by_condition"
    assert "detenida automáticamente" in run.output_md.lower()

    updated = get_scheduled_task(cfg, task.id)
    assert updated is not None
    assert updated.enabled is False
    assert updated.last_status == "stopped_by_condition"
    assert "EN_STOCK" in updated.stop_triggered_reason


def test_enterprise_teams_crud_and_multi_user_task_fanout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Teams CRUD + scope='users' executes once and delivers notifications to all recipients."""
    cfg = _make_cfg(tmp_path)
    u_alice = create_user(cfg, username="alice", display_name="Alice")
    u_bob = create_user(cfg, username="bob", display_name="Bob")
    u_carol = create_user(cfg, username="carol", display_name="Carol")

    team = create_team(
        cfg,
        name="Ingeniería",
        description="Equipo técnico",
        member_ids=[u_alice.id, u_bob.id],
    )
    assert len(list_teams(cfg)) == 1
    assert team.member_ids == [u_alice.id, u_bob.id]

    updated_team = update_team(cfg, team.id, description="Core Eng")
    assert updated_team is not None
    assert updated_team.description == "Core Eng"

    # Resolve team + extra individual user (deduplicated)
    recips = resolve_recipient_user_ids(
        cfg,
        target_users=[u_bob.id, u_carol.id],
        target_teams=[team.id],
    )
    assert recips == [u_bob.id, u_carol.id, u_alice.id]

    task = create_scheduled_task(
        cfg,
        title="Resumen semanal",
        prompt="Genera resumen",
        schedule_expr="0 9 * * 1",
        schedule_label="Semanal",
        model="demo",
        scope="users",
        target_users=[u_carol.id],
        target_teams=[team.id],
    )
    assert task.scope == "users"

    infer_calls = {"n": 0}

    def _fake_infer(*_a: Any, **_kw: Any) -> tuple[str, str, str]:
        infer_calls["n"] += 1
        return ("ok", "Resumen semanal generado.", "")

    notified_users: list[str] = []

    def _fake_notify(_ucfg: Any, **kwargs: Any) -> None:
        notified_users.append(str(kwargs.get("user_id") or ""))

    monkeypatch.setattr(scheduler, "_run_single_prompt_inference", _fake_infer)
    monkeypatch.setattr(scheduler, "dispatch_task_notifications", _fake_notify)

    run = scheduler.execute_global_scheduled_task(cfg, task.id, notify=True)
    assert run.status == "ok"
    assert infer_calls["n"] == 1  # Executed only once!
    assert set(notified_users) == {u_alice.id, u_bob.id, u_carol.id}
    assert len(list_scheduled_runs(cfg, task.id, is_global=True)) == 1

    assert delete_team(cfg, team.id) is True
    assert list_teams(cfg) == []


def test_api_teams_and_spa_teams_module(tmp_path: Path) -> None:
    """REST /api/teams CRUD works end-to-end and SPA loads teams_and_stop.js."""
    cfg = _make_cfg(tmp_path)
    srv = create_web_server(cfg, host="127.0.0.1", port=0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        req = urllib.request.Request(
            f"{base}/api/teams",
            data=json.dumps({"name": "Dirección", "member_ids": ["default"]}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Origin": base},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as r:
            created = json.loads(r.read().decode("utf-8"))
        assert created["team"]["name"] == "Dirección"
        tid = created["team"]["id"]

        with urllib.request.urlopen(f"{base}/api/teams", timeout=5.0) as r:
            listed = json.loads(r.read().decode("utf-8"))
        assert any(t["id"] == tid for t in listed["teams"])

        del_req = urllib.request.Request(
            f"{base}/api/teams/{tid}",
            headers={"Origin": base},
            method="DELETE",
        )
        with urllib.request.urlopen(del_req, timeout=5.0) as r:
            deleted = json.loads(r.read().decode("utf-8"))
        assert deleted["ok"] is True
    finally:
        srv.shutdown()
        srv.server_close()

    assert "teams_and_stop.js" in list_js_module_names()
    assert "async function loadTeams(" in SPA_JS
