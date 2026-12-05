"""Offline tests for the zero-dependency scheduled tasks engine (`llmctl.scheduler`)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from llmctl import scheduler
from llmctl.config import load_config
from llmctl.research import ResearchPlan, ResearchReport


def _make_config(tmp_path: Path) -> Any:
    return load_config(
        config_path=tmp_path / "config.toml",
        ini_override=tmp_path / "models.ini",
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )


def test_cron_validation_matching_and_presets() -> None:
    assert scheduler.validate_cron_expression("  */15 9-17 * * 1-5 ") == "*/15 9-17 * * 1-5"
    with pytest.raises(ValueError):
        scheduler.validate_cron_expression("0 9 * *")
    with pytest.raises(ValueError):
        scheduler.validate_cron_expression("abc 9 * * *")

    # 2026-12-07 is a Monday (weekday=0 -> cron dow=1)
    monday_0915 = datetime(2026, 12, 7, 9, 15)
    sunday_0800 = datetime(2026, 12, 6, 8, 0)

    assert scheduler.cron_matches("*/15 9-17 * * 1-5", monday_0915) is True
    assert scheduler.cron_matches("*/15 9-17 * * 1-5", sunday_0800) is False
    # Sunday supports both 0 and 7
    assert scheduler.cron_matches("0 8 * * 0", sunday_0800) is True
    assert scheduler.cron_matches("0 8 * * 7", sunday_0800) is True
    assert scheduler.cron_matches("bad", monday_0915) is False

    expr_h, label_h = scheduler.build_schedule_expr("hourly", time_hhmm="10:30")
    assert expr_h == "30 * * * *"
    assert ":30" in label_h

    expr_d, label_d = scheduler.build_schedule_expr("daily", time_hhmm="08:45")
    assert expr_d == "45 8 * * *"
    assert "08:45" in label_d

    expr_w, label_w = scheduler.build_schedule_expr("weekly", time_hhmm="09:00", weekday=1)
    assert expr_w == "0 9 * * 1"
    assert "09:00" in label_w

    expr_c, label_c = scheduler.build_schedule_expr("custom", custom_cron="0 */2 * * *")
    assert expr_c == "0 */2 * * *"
    assert "0 */2 * * *" in label_c


def test_scheduler_crud_execution_and_daemon_tick(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_config(tmp_path)
    assert scheduler.list_scheduled_tasks(cfg) == []
    assert scheduler.get_scheduled_task(cfg, 999) is None

    with pytest.raises(ValueError):
        scheduler.create_scheduled_task(
            cfg,
            title="Empty",
            prompt="   ",
            schedule_expr="0 9 * * *",
            schedule_label="Diario",
        )

    t_chat = scheduler.create_scheduled_task(
        cfg,
        title="Resumen diario",
        prompt="Resume las novedades",
        schedule_expr="30 9 * * *",
        schedule_label="Diario · 09:30",
        mode="chat",
        model="gemma-4",
    )
    t_res = scheduler.create_scheduled_task(
        cfg,
        title="Informe semanal",
        prompt="Analiza la competencia",
        schedule_expr="0 8 * * 1",
        schedule_label="Semanal",
        mode="research",
        model="qwen3.6-35b-vision",
        rigor_level=4,
        depth="quick",
    )

    assert len(scheduler.list_scheduled_tasks(cfg)) == 2
    assert scheduler.get_scheduled_task(cfg, t_chat.id) is not None

    # Execute chat task
    monkeypatch.setattr(
        scheduler,
        "request_json",
        lambda *_a, **_k: {
            "choices": [{"message": {"content": "<think>razonamiento</think>Resumen limpio."}}]
        },
    )
    run_chat = scheduler.execute_scheduled_task(cfg, t_chat.id)
    assert run_chat.status == "ok"
    assert run_chat.output_md == "Resumen limpio."

    # Execute research task
    monkeypatch.setattr(
        scheduler,
        "run_deep_research",
        lambda *_a, **_k: ResearchReport(
            topic="Analiza",
            alias="qwen3.6-35b-vision",
            plan=ResearchPlan(
                topic="Analiza", title="Informe", objective="Obj", sections=[], queries=[]
            ),
            sources=[],
            markdown="# Informe\n\nContenido verificado.",
            elapsed_s=1.2,
            provider="duckduckgo",
            rigor_level=4,
            depth="quick",
        ),
    )
    run_res = scheduler.execute_scheduled_task(cfg, t_res.id)
    assert run_res.status == "ok"
    assert "# Informe" in run_res.output_md

    runs = scheduler.list_scheduled_runs(cfg, t_chat.id)
    assert len(runs) == 1
    assert runs[0].output_md == "Resumen limpio."

    # Execute error path
    def _boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("backend caído")

    monkeypatch.setattr(scheduler, "request_json", _boom)
    run_err = scheduler.execute_scheduled_task(cfg, t_chat.id)
    assert run_err.status == "error"
    assert "backend caído" in run_err.output_md

    with pytest.raises(KeyError):
        scheduler.execute_scheduled_task(cfg, 99999)

    # Daemon tick deduplication
    executed: list[int] = []
    monkeypatch.setattr(scheduler, "execute_scheduled_task", lambda _c, tid: executed.append(tid))
    daemon = scheduler.TaskSchedulerDaemon(cfg, poll_interval_s=60.0)
    due_time = datetime(2026, 12, 7, 9, 30)  # matches t_chat (30 9 * * *)
    first_triggered = daemon.tick(now=due_time)
    assert first_triggered == [t_chat.id]
    # Calling tick again in the exact same minute must not double-trigger
    assert daemon.tick(now=due_time) == []

    # Toggle & Delete
    paused = scheduler.toggle_scheduled_task(cfg, t_chat.id, False)
    assert paused is not None and paused.enabled is False
    assert scheduler.toggle_scheduled_task(cfg, 99999, True) is None
    assert scheduler.delete_scheduled_task(cfg, t_chat.id) is True
    assert scheduler.delete_scheduled_task(cfg, t_chat.id) is False
    assert scheduler.list_scheduled_runs(cfg, t_chat.id) == []


def test_scheduler_persistent_db_survives_history_clear_and_migrates_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import contextlib
    import sqlite3

    from llmctl import history

    cfg = _make_config(tmp_path)
    # Seed legacy scheduled rows inside history.db before schedules.db exists
    legacy_db = history.history_db_path(cfg)
    legacy_db.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(legacy_db)) as conn:
        conn.executescript(scheduler._SCHED_SCHEMA)
        conn.execute(
            """
            INSERT INTO scheduled_tasks (
                id, title, prompt, schedule_expr, schedule_label, mode, model,
                rigor_level, depth, enabled, created_at
            ) VALUES (
                10, 'Tarea heredada', 'Hola legacy', '0 9 * * *', 'Diario · 09:00',
                'chat', 'gemma-4', 3, 'standard', 1, '2026-12-01 09:00:00'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO scheduled_runs (id, task_id, ran_at, status, output_md, elapsed_s)
            VALUES (20, 10, '2026-12-01 09:00:05', 'ok', 'Salida heredada', 0.4)
            """
        )
        conn.commit()

    assert not scheduler.schedules_db_path(cfg).exists()
    tasks = scheduler.list_scheduled_tasks(cfg)
    assert scheduler.schedules_db_path(cfg).exists()
    assert len(tasks) == 1
    assert tasks[0].title == "Tarea heredada"
    runs = scheduler.list_scheduled_runs(cfg, tasks[0].id)
    assert len(runs) == 1 and runs[0].output_md == "Salida heredada"

    # Clearing history.db must NOT touch scheduled tasks or runs in schedules.db
    history.clear_history(cfg)
    assert len(scheduler.list_scheduled_tasks(cfg)) == 1
    assert len(scheduler.list_scheduled_runs(cfg, tasks[0].id)) == 1
