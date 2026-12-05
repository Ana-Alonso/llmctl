"""Zero-dependency scheduled tasks engine (5-field cron, SQLite store, background runner)."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import threading
import time
from collections.abc import Generator
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig, parse_rigor_level
from llmctl.history import history_db_path
from llmctl.http_client import HttpError, request_json
from llmctl.i18n import tr
from llmctl.notifications import dispatch_task_notifications
from llmctl.research import CapabilityGateError, run_deep_research, strip_thinking_tags

_SCHED_SCHEMA = """
CREATE TABLE IF NOT EXISTS scheduled_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    title TEXT NOT NULL,
    prompt TEXT NOT NULL,
    schedule_expr TEXT NOT NULL,
    schedule_label TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'chat',
    model TEXT NOT NULL,
    rigor_level INTEGER NOT NULL DEFAULT 3,
    depth TEXT NOT NULL DEFAULT 'quick',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT NOT NULL DEFAULT '',
    last_status TEXT NOT NULL DEFAULT 'idle',
    last_error TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS scheduled_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    ran_at TEXT NOT NULL,
    status TEXT NOT NULL,
    output_md TEXT NOT NULL,
    elapsed_s REAL NOT NULL DEFAULT 0.0
);
"""

SUGGESTED_TASK_TEMPLATES: list[dict[str, object]] = [
    {
        "title": "Crear resumen de noticias",
        "subtitle": "Resumen diario sobre los temas tecnológicos o sectoriales que sigues",
        "prompt": (
            "Genera un resumen estructurado con los avances y puntos clave del día "
            "en IA y LLMs locales."
        ),
        "preset": "daily",
        "time": "09:00",
    },
    {
        "title": "Crear cuestionario de estudio",
        "subtitle": "Pon a prueba tus conocimientos a diario con preguntas y soluciones",
        "prompt": (
            "Crea un cuestionario diario de 5 preguntas técnicas con respuestas explicadas "
            "sobre arquitectura de software y Python."
        ),
        "preset": "daily",
        "time": "19:00",
    },
    {
        "title": "Revisión semanal de prioridades",
        "subtitle": "Lista de foco, objetivos y recordatorios para arrancar la semana",
        "prompt": (
            "Prepara una plantilla práctica de revisión semanal con objetivos clave, "
            "bloqueos a vigilar y checklist de cierre."
        ),
        "preset": "weekly",
        "time": "08:30",
    },
    {
        "title": "Crear plan de comidas",
        "subtitle": "Menú equilibrado semanal con lista de la compra organizada",
        "prompt": (
            "Prepara un plan de comidas saludable y variado para toda la semana junto con "
            "una lista de la compra agrupada por secciones."
        ),
        "preset": "weekly",
        "time": "10:00",
    },
    {
        "title": "Resumen de métricas y aprendizajes",
        "subtitle": "Síntesis periódica con tus conectores MCP o notas activas",
        "prompt": (
            "Genera un resumen claro de estado, pendientes prioritarios y próximos pasos "
            "en formato ejecutivo."
        ),
        "preset": "weekly",
        "time": "09:00",
    },
]


@dataclass
class ScheduledTask:
    """One recurring or scheduled AI task stored in SQLite."""

    id: int
    created_at: str
    title: str
    prompt: str
    schedule_expr: str
    schedule_label: str
    mode: str
    model: str
    rigor_level: int
    depth: str
    enabled: bool
    last_run_at: str
    last_status: str
    last_error: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class ScheduledRun:
    """Execution output of one scheduled task run."""

    id: int
    task_id: int
    ran_at: str
    status: str
    output_md: str
    elapsed_s: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def schedules_db_path(config: AppConfig) -> Path:
    """Dedicated persistent SQLite path for scheduled tasks (independent of history.db)."""
    return config.config_file.parent / "schedules.db"


def _ensure_schedules_db(config: AppConfig) -> Path:
    """Return `schedules.db`, migrating any legacy rows from `history.db` once if present."""
    target = schedules_db_path(config)
    if target.is_file():
        return target
    legacy = history_db_path(config)
    if not legacy.is_file():
        return target
    try:
        src_conn = sqlite3.connect(str(legacy))
        try:
            tbl = src_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='scheduled_tasks'"
            ).fetchone()
            if not tbl:
                return target
            tasks = src_conn.execute(
                "SELECT id, created_at, title, prompt, schedule_expr, schedule_label, mode, model, "
                "rigor_level, depth, enabled, last_run_at, last_status, last_error "
                "FROM scheduled_tasks"
            ).fetchall()
            runs = src_conn.execute(
                "SELECT id, task_id, ran_at, status, output_md, elapsed_s FROM scheduled_runs"
            ).fetchall()
        finally:
            src_conn.close()
        if tasks or runs:
            with _connect(target) as dst:
                dst.executemany(
                    "INSERT OR IGNORE INTO scheduled_tasks "
                    "(id, created_at, title, prompt, schedule_expr, schedule_label, mode, model, "
                    "rigor_level, depth, enabled, last_run_at, last_status, last_error) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    tasks,
                )
                dst.executemany(
                    "INSERT OR IGNORE INTO scheduled_runs "
                    "(id, task_id, ran_at, status, output_md, elapsed_s) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    runs,
                )
    except (sqlite3.Error, OSError):
        pass
    return target


@contextlib.contextmanager
def _connect(db_path: Path) -> Generator[sqlite3.Connection, None, None]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    existed = db_path.exists()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA secure_delete = ON")
        conn.executescript(_SCHED_SCHEMA)
        if not existed and os.name != "nt":
            with contextlib.suppress(OSError):
                os.chmod(db_path, 0o600)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _parse_cron_field(expr: str, min_val: int, max_val: int, *, dow: bool = False) -> set[int]:
    values: set[int] = set()
    for part in expr.split(","):
        tok = part.strip()
        if not tok:
            continue
        step = 1
        if "/" in tok:
            tok, step_raw = tok.split("/", 1)
            step = max(1, int(step_raw))
        if tok == "*":
            lo, hi = min_val, max_val
        elif "-" in tok:
            lo_s, hi_s = tok.split("-", 1)
            lo, hi = int(lo_s), int(hi_s)
        else:
            val = int(tok)
            lo = hi = 0 if (dow and val == 7) else val
        for v in range(lo, hi + 1, step):
            norm = 0 if (dow and v == 7) else v
            if min_val <= norm <= max_val:
                values.add(norm)
    return values


def validate_cron_expression(expr: str) -> str:
    """Validate a standard 5-field cron expression (`min hour dom mon dow`)."""
    parts = expr.strip().split()
    if len(parts) != 5:
        raise ValueError(
            tr(
                "Expresión cron inválida: '{e}' (se esperan 5 campos: min hora día mes díasem).",
                "Invalid cron expression: '{e}' (expected 5 fields: min hour dom mon dow).",
                e=expr,
            )
        )
    try:
        _parse_cron_field(parts[0], 0, 59)
        _parse_cron_field(parts[1], 0, 23)
        _parse_cron_field(parts[2], 1, 31)
        _parse_cron_field(parts[3], 1, 12)
        _parse_cron_field(parts[4], 0, 7, dow=True)
    except ValueError as exc:
        raise ValueError(f"Expresión cron inválida '{expr}': {exc}") from exc
    return " ".join(parts)


def cron_matches(expr: str, dt: datetime) -> bool:
    """Return True when *dt* matches the 5-field cron expression *expr*."""
    parts = expr.strip().split()
    if len(parts) != 5:
        return False
    try:
        mins = _parse_cron_field(parts[0], 0, 59)
        hours = _parse_cron_field(parts[1], 0, 23)
        doms = _parse_cron_field(parts[2], 1, 31)
        months = _parse_cron_field(parts[3], 1, 12)
        dows = _parse_cron_field(parts[4], 0, 7, dow=True)
    except ValueError:
        return False
    # Python weekday(): Monday=0..Sunday=6 -> cron: Sunday=0, Monday=1..Saturday=6
    cron_dow = (dt.weekday() + 1) % 7
    return (
        dt.minute in mins
        and dt.hour in hours
        and dt.day in doms
        and dt.month in months
        and cron_dow in dows
    )


def build_schedule_expr(
    preset: str,
    *,
    time_hhmm: str = "09:00",
    weekday: int = 1,
    custom_cron: str = "",
) -> tuple[str, str]:
    """Convert UI schedule preset or custom cron into `(cron_expr, human_label)`."""
    clean = preset.strip().lower()
    if clean == "custom":
        expr = validate_cron_expression(custom_cron)
        return expr, f"Cron ({expr})"

    hh, mm = 9, 0
    if ":" in time_hhmm:
        h_s, m_s = time_hhmm.split(":", 1)
        if h_s.isdigit() and m_s.isdigit():
            hh = max(0, min(23, int(h_s)))
            mm = max(0, min(59, int(m_s)))

    if clean == "hourly":
        return f"{mm} * * * *", tr(f"Cada hora (:{mm:02d})", f"Hourly (:{mm:02d})")
    if clean == "weekly":
        dow = max(0, min(6, int(weekday)))
        day_names = ["Dom", "Lun", "Mar", "Mié", "Jue", "Vie", "Sáb"]
        return (
            f"{mm} {hh} * * {dow}",
            tr(
                f"Semanal ({day_names[dow]} {hh:02d}:{mm:02d})",
                f"Weekly ({day_names[dow]} {hh:02d}:{mm:02d})",
            ),
        )
    # Default: daily
    return f"{mm} {hh} * * *", tr(f"Diario · {hh:02d}:{mm:02d}", f"Daily · {hh:02d}:{mm:02d}")


def _row_to_task(row: tuple[Any, ...]) -> ScheduledTask:
    return ScheduledTask(
        id=int(row[0]),
        created_at=str(row[1]),
        title=str(row[2]),
        prompt=str(row[3]),
        schedule_expr=str(row[4]),
        schedule_label=str(row[5]),
        mode=str(row[6]),
        model=str(row[7]),
        rigor_level=int(row[8]),
        depth=str(row[9]),
        enabled=bool(row[10]),
        last_run_at=str(row[11]),
        last_status=str(row[12]),
        last_error=str(row[13]),
    )


def create_scheduled_task(
    config: AppConfig,
    *,
    title: str,
    prompt: str,
    schedule_expr: str,
    schedule_label: str,
    mode: str = "chat",
    model: str = "",
    rigor_level: int = 3,
    depth: str = "quick",
    enabled: bool = True,
) -> ScheduledTask:
    clean_prompt = prompt.strip()
    if not clean_prompt:
        raise ValueError(tr("Describe la tarea a programar.", "Task description is required."))
    clean_title = title.strip() or clean_prompt[:64]
    valid_cron = validate_cron_expression(schedule_expr)
    clean_mode = "research" if mode.strip().lower() == "research" else "chat"
    clean_depth = depth.strip().lower() if depth in {"quick", "standard", "deep"} else "quick"
    clean_rigor = parse_rigor_level(rigor_level, default=3)
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with _connect(_ensure_schedules_db(config)) as conn:
        cur = conn.execute(
            "INSERT INTO scheduled_tasks "
            "(created_at, title, prompt, schedule_expr, schedule_label, mode, model, "
            "rigor_level, depth, enabled) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                now_iso,
                clean_title,
                clean_prompt,
                valid_cron,
                schedule_label.strip() or valid_cron,
                clean_mode,
                model.strip(),
                clean_rigor,
                clean_depth,
                1 if enabled else 0,
            ),
        )
        tid = int(cur.lastrowid or 0)
        row = conn.execute(
            "SELECT id, created_at, title, prompt, schedule_expr, schedule_label, mode, model, "
            "rigor_level, depth, enabled, last_run_at, last_status, last_error "
            "FROM scheduled_tasks WHERE id = ?",
            (tid,),
        ).fetchone()
    return _row_to_task(row)


def list_scheduled_tasks(config: AppConfig) -> list[ScheduledTask]:
    db = _ensure_schedules_db(config)
    if not db.is_file():
        return []
    with _connect(db) as conn:
        rows = conn.execute(
            "SELECT id, created_at, title, prompt, schedule_expr, schedule_label, mode, model, "
            "rigor_level, depth, enabled, last_run_at, last_status, last_error "
            "FROM scheduled_tasks ORDER BY id DESC"
        ).fetchall()
    return [_row_to_task(r) for r in rows]


def get_scheduled_task(config: AppConfig, task_id: int) -> ScheduledTask | None:
    db = _ensure_schedules_db(config)
    if not db.is_file():
        return None
    with _connect(db) as conn:
        row = conn.execute(
            "SELECT id, created_at, title, prompt, schedule_expr, schedule_label, mode, model, "
            "rigor_level, depth, enabled, last_run_at, last_status, last_error "
            "FROM scheduled_tasks WHERE id = ?",
            (int(task_id),),
        ).fetchone()
    return _row_to_task(row) if row else None


def toggle_scheduled_task(config: AppConfig, task_id: int, enabled: bool) -> ScheduledTask | None:
    with _connect(_ensure_schedules_db(config)) as conn:
        cur = conn.execute(
            "UPDATE scheduled_tasks SET enabled = ? WHERE id = ?",
            (1 if enabled else 0, int(task_id)),
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT id, created_at, title, prompt, schedule_expr, schedule_label, mode, model, "
            "rigor_level, depth, enabled, last_run_at, last_status, last_error "
            "FROM scheduled_tasks WHERE id = ?",
            (int(task_id),),
        ).fetchone()
    return _row_to_task(row) if row else None


def delete_scheduled_task(config: AppConfig, task_id: int) -> bool:
    with _connect(_ensure_schedules_db(config)) as conn:
        conn.execute("DELETE FROM scheduled_runs WHERE task_id = ?", (int(task_id),))
        cur = conn.execute("DELETE FROM scheduled_tasks WHERE id = ?", (int(task_id),))
        return cur.rowcount > 0


def list_scheduled_runs(config: AppConfig, task_id: int, *, limit: int = 15) -> list[ScheduledRun]:
    db = _ensure_schedules_db(config)
    if not db.is_file():
        return []
    with _connect(db) as conn:
        rows = conn.execute(
            "SELECT id, task_id, ran_at, status, output_md, elapsed_s "
            "FROM scheduled_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?",
            (int(task_id), max(1, int(limit))),
        ).fetchall()
    return [ScheduledRun(*r) for r in rows]


def delete_scheduled_run(config: AppConfig, run_id: int) -> bool:
    """Delete a single execution run from `schedules.db` by its numeric id."""
    db = _ensure_schedules_db(config)
    if not db.is_file():
        return False
    with _connect(db) as conn:
        cur = conn.execute("DELETE FROM scheduled_runs WHERE id = ?", (int(run_id),))
        return cur.rowcount > 0


def clear_scheduled_runs(config: AppConfig, task_id: int) -> int:
    """Delete all recorded execution runs for a scheduled task (keeping the task itself)."""
    db = _ensure_schedules_db(config)
    if not db.is_file():
        return 0
    with _connect(db) as conn:
        cur = conn.execute("DELETE FROM scheduled_runs WHERE task_id = ?", (int(task_id),))
        return max(0, int(cur.rowcount))


def clear_all_schedules(config: AppConfig) -> tuple[int, int]:
    """Physically delete all scheduled tasks and their run histories, then VACUUM."""
    db = schedules_db_path(config)
    if not db.is_file():
        return 0, 0
    with _connect(db) as conn:
        r_cur = conn.execute("DELETE FROM scheduled_runs")
        t_cur = conn.execute("DELETE FROM scheduled_tasks")
        tasks_del = max(0, int(t_cur.rowcount))
        runs_del = max(0, int(r_cur.rowcount))
    try:
        conn = sqlite3.connect(str(db))
        try:
            conn.execute("PRAGMA secure_delete = ON")
            conn.execute("VACUUM")
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        pass
    return tasks_del, runs_del


def execute_scheduled_task(config: AppConfig, task_id: int, *, notify: bool = True) -> ScheduledRun:
    """Run one scheduled task immediately, persist output, and dispatch notifications."""
    task = get_scheduled_task(config, task_id)
    if task is None:
        raise KeyError(f"Tarea programada #{task_id} no encontrada.")

    t0 = time.monotonic()
    ran_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    with _connect(_ensure_schedules_db(config)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET last_status = 'running', last_error = '' WHERE id = ?",
            (task.id,),
        )

    status = "ok"
    output_md = ""
    err_msg = ""
    try:
        if task.mode == "research":
            report = run_deep_research(
                task.model,
                task.prompt,
                config,
                depth=task.depth,
                rigor_level=task.rigor_level,
                stream=False,
                check_hf=False,
            )
            output_md = report.markdown
        else:
            data = request_json(
                config.chat_completions_url,
                method="POST",
                payload={
                    "model": task.model,
                    "messages": [{"role": "user", "content": task.prompt}],
                    "stream": False,
                },
                token=config.api_key,
                timeout=300.0,
            )
            choices = data.get("choices") if isinstance(data, dict) else None
            msg = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
            raw = str(msg.get("content") or "")
            output_md, _ = strip_thinking_tags(raw)
    except (HttpError, CapabilityGateError, ValueError, RuntimeError) as exc:
        status = "error"
        err_msg = str(exc)
        output_md = f"**Error ejecutando tarea:** {err_msg}"

    elapsed = round(max(0.01, time.monotonic() - t0), 2)
    with _connect(_ensure_schedules_db(config)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET last_run_at = ?, last_status = ?, last_error = ? "
            "WHERE id = ?",
            (ran_at, status, err_msg, task.id),
        )
        cur = conn.execute(
            "INSERT INTO scheduled_runs (task_id, ran_at, status, output_md, elapsed_s) "
            "VALUES (?, ?, ?, ?, ?)",
            (task.id, ran_at, status, output_md, elapsed),
        )
        run_id = int(cur.lastrowid or 0)
    run_obj = ScheduledRun(
        id=run_id,
        task_id=task.id,
        ran_at=ran_at,
        status=status,
        output_md=output_md,
        elapsed_s=elapsed,
    )
    if notify:
        with contextlib.suppress(Exception):
            dispatch_task_notifications(
                config,
                task_id=task.id,
                title=task.title,
                output_md=output_md,
                status=status,
                ran_at=ran_at,
            )
    return run_obj


class TaskSchedulerDaemon:
    """Lightweight background scheduler thread started inside `llmctl web`."""

    def __init__(self, config: AppConfig, *, poll_interval_s: float = 30.0) -> None:
        self.config = config
        self.poll_interval_s = poll_interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ran_keys: set[tuple[int, str]] = set()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="llmctl-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def tick(self, now: datetime | None = None) -> list[int]:
        """Evaluate due tasks for *now* and launch them in worker threads."""
        current = now or datetime.now()
        minute_key = current.strftime("%Y-%m-%d %H:%M")
        triggered: list[int] = []
        for task in list_scheduled_tasks(self.config):
            if not task.enabled or not task.model:
                continue
            if task.last_status == "running" or task.last_run_at == minute_key:
                continue
            sig = (task.id, minute_key)
            if sig in self._ran_keys:
                continue
            if cron_matches(task.schedule_expr, current):
                self._ran_keys.add(sig)
                triggered.append(task.id)
                threading.Thread(
                    target=self._safe_run,
                    args=(task.id,),
                    daemon=True,
                ).start()
        # Keep memory bounded
        if len(self._ran_keys) > 200:
            self._ran_keys = {k for k in self._ran_keys if k[1] == minute_key}
        return triggered

    def _safe_run(self, task_id: int) -> None:
        with contextlib.suppress(Exception):
            execute_scheduled_task(self.config, task_id)

    def _loop(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(Exception):
                self.tick()
            self._stop.wait(self.poll_interval_s)
