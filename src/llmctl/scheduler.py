"""Zero-dependency scheduled tasks engine (5-field cron, SQLite store, background runner)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import threading
import time
from collections.abc import Generator, Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from datetime import timezone as dt_timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from llmctl.config import AppConfig, parse_rigor_level
from llmctl.history import history_db_path
from llmctl.http_client import HttpError, request_json
from llmctl.i18n import tr
from llmctl.nodes import (
    InferenceNode,
    config_for_node,
    load_node_link,
    load_nodes,
    probe_node_models,
    resolve_inference_target,
)
from llmctl.notifications import dispatch_task_notifications
from llmctl.presets import list_presets
from llmctl.research import run_deep_research, strip_thinking_tags
from llmctl.service.base import load_model_via_api
from llmctl.top import fetch_server_slots

DEFAULT_MAX_RUNS_PER_TASK = 50
DEFAULT_SCHEDULER_CONCURRENCY = 1
DEFAULT_SCHEDULER_TIMEOUT_S = 300
MIN_SCHEDULER_TIMEOUT_S = 10
MAX_SCHEDULER_TIMEOUT_S = 7200
DEFAULT_SCHEDULER_MCP_TOP_K_CPU = 5
DEFAULT_SCHEDULER_MCP_TOP_K_GPU = 6
DEFAULT_SCHEDULER_DIRECT_LIMIT_CPU = 8
DEFAULT_SCHEDULER_DIRECT_LIMIT_GPU = 10
VALID_OFFLINE_POLICIES = frozenset({"fallback", "defer", "skip"})
VALID_TASK_SCOPES = frozenset({"user", "global"})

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
    last_error TEXT NOT NULL DEFAULT '',
    max_runs INTEGER NOT NULL DEFAULT 50,
    offline_policy TEXT NOT NULL DEFAULT 'fallback',
    fallback_model TEXT NOT NULL DEFAULT '',
    timeout_s INTEGER NOT NULL DEFAULT 0,
    scope TEXT NOT NULL DEFAULT 'user',
    target_user TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS scheduled_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    ran_at TEXT NOT NULL,
    status TEXT NOT NULL,
    output_md TEXT NOT NULL,
    elapsed_s REAL NOT NULL DEFAULT 0.0
);

CREATE INDEX IF NOT EXISTS idx_scheduled_runs_task_id
    ON scheduled_runs (task_id, id DESC);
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
    max_runs: int = DEFAULT_MAX_RUNS_PER_TASK
    offline_policy: str = "fallback"
    fallback_model: str = ""
    timeout_s: int = 0
    scope: str = "user"
    target_user: str = ""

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


def global_schedules_db_path(config: AppConfig) -> Path:
    """Dedicated SQLite path for unassigned global central-server tasks (runs on all nodes)."""
    base = config.config_file.parent
    # Unwrap per-user scoped configs (`<cfg>/users/<uid>/config.toml`) so global tasks always
    # land in the single root DB polled by TaskSchedulerDaemon.
    if base.parent.name == "users":
        base = base.parent.parent
    return base / "global_schedules.db"


def schedules_db_path(config: AppConfig, *, is_global: bool = False) -> Path:
    """Dedicated persistent SQLite path for scheduled tasks (independent of history.db)."""
    if is_global:
        return global_schedules_db_path(config)
    return config.config_file.parent / "schedules.db"


def _ensure_schedules_db(config: AppConfig, *, is_global: bool = False) -> Path:
    """Return `schedules.db` (or `global_schedules.db`), migrating legacy `history.db` rows once."""
    if is_global:
        return global_schedules_db_path(config)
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


_INIT_SCHED_LOCK = threading.Lock()
_INIT_SCHED_DBS: set[tuple[str, int, int]] = set()


def _sched_cache_key(db_path: Path) -> tuple[str, int, int] | None:
    try:
        st = db_path.stat()
    except OSError:
        return None
    if st.st_size <= 0:
        return None
    return (str(db_path.resolve()), int(st.st_ino), int(st.st_ctime_ns))


@contextlib.contextmanager
def _connect(db_path: Path) -> Generator[sqlite3.Connection, None, None]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    existed = db_path.exists()
    cache_key = _sched_cache_key(db_path) if existed else None
    needs_init = cache_key is None or cache_key not in _INIT_SCHED_DBS
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    try:
        conn.execute("PRAGMA busy_timeout = 10000")
        if needs_init:
            with _INIT_SCHED_LOCK:
                cur_key = _sched_cache_key(db_path) if db_path.exists() else None
                if cur_key is None or cur_key not in _INIT_SCHED_DBS:
                    conn.execute("PRAGMA journal_mode = WAL")
                    conn.execute("PRAGMA secure_delete = ON")
                    conn.executescript(_SCHED_SCHEMA)
                    cols = {
                        str(r[1])
                        for r in conn.execute("PRAGMA table_info(scheduled_tasks)").fetchall()
                    }
                    if "max_runs" not in cols:
                        conn.execute(
                            f"ALTER TABLE scheduled_tasks ADD COLUMN max_runs INTEGER NOT NULL "
                            f"DEFAULT {DEFAULT_MAX_RUNS_PER_TASK}"
                        )
                    if "offline_policy" not in cols:
                        conn.execute(
                            "ALTER TABLE scheduled_tasks ADD COLUMN offline_policy TEXT NOT NULL "
                            "DEFAULT 'fallback'"
                        )
                    if "fallback_model" not in cols:
                        conn.execute(
                            "ALTER TABLE scheduled_tasks ADD COLUMN fallback_model TEXT NOT NULL "
                            "DEFAULT ''"
                        )
                    if "timeout_s" not in cols:
                        conn.execute(
                            "ALTER TABLE scheduled_tasks ADD COLUMN timeout_s INTEGER NOT NULL "
                            "DEFAULT 0"
                        )
                    if "scope" not in cols:
                        conn.execute(
                            "ALTER TABLE scheduled_tasks ADD COLUMN scope TEXT NOT NULL "
                            "DEFAULT 'user'"
                        )
                    if "target_user" not in cols:
                        conn.execute(
                            "ALTER TABLE scheduled_tasks ADD COLUMN target_user TEXT NOT NULL "
                            "DEFAULT ''"
                        )
                    conn.commit()
                    if not existed and os.name != "nt":
                        with contextlib.suppress(OSError):
                            os.chmod(db_path, 0o600)
                    new_key = _sched_cache_key(db_path)
                    if new_key is not None:
                        _INIT_SCHED_DBS.add(new_key)
        else:
            conn.execute("PRAGMA secure_delete = ON")
        yield conn
        if conn.in_transaction:
            conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def _parse_cron_field(expr: str, min_val: int, max_val: int, *, dow: bool = False) -> set[int]:
    values: set[int] = set()
    max_input = 7 if dow else max_val
    parts = [p.strip() for p in expr.split(",")]
    if not parts or any(not p for p in parts):
        raise ValueError(f"Campo cron vacío en '{expr}'.")
    for tok in parts:
        step = 1
        if "/" in tok:
            tok, step_raw = tok.split("/", 1)
            step = int(step_raw)
            if step <= 0:
                raise ValueError(f"Paso cron inválido (<= 0): '{step_raw}'.")
        if tok == "*":
            lo, hi = min_val, max_val
        elif "-" in tok:
            lo_s, hi_s = tok.split("-", 1)
            lo, hi = int(lo_s), int(hi_s)
            if lo < min_val or hi > max_input or lo > hi:
                raise ValueError(f"Rango cron fuera de límites ({min_val}-{max_val}): '{tok}'.")
        else:
            val = int(tok)
            if val < min_val or val > max_input:
                raise ValueError(f"Valor cron fuera de límites ({min_val}-{max_val}): '{tok}'.")
            lo = hi = 0 if (dow and val == 7) else val
        for v in range(lo, hi + 1, step):
            norm = 0 if (dow and v == 7) else v
            if min_val <= norm <= max_val:
                values.add(norm)
    if not values:
        raise ValueError(f"Expresión cron sin coincidencias válidas: '{expr}'.")
    return values


_ONCE_EXPR_RE = re.compile(r"^@once\s+(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})$")

COMMON_TIMEZONES: tuple[str, ...] = (
    "",
    "Europe/Madrid",
    "Europe/London",
    "Europe/Paris",
    "Europe/Berlin",
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "America/Mexico_City",
    "America/Bogota",
    "America/Argentina/Buenos_Aires",
    "Asia/Tokyo",
    "UTC",
)


_FALLBACK_TZ_OFFSETS_MIN: dict[str, int] = {
    "UTC": 0,
    "GMT": 0,
    "Etc/UTC": 0,
    "Europe/London": 0,
    "Europe/Madrid": 60,
    "Europe/Paris": 60,
    "Europe/Berlin": 60,
    "America/New_York": -300,
    "America/Chicago": -360,
    "America/Denver": -420,
    "America/Los_Angeles": -480,
    "America/Mexico_City": -360,
    "America/Bogota": -300,
    "America/Argentina/Buenos_Aires": -180,
    "Asia/Tokyo": 540,
}

_UTC_OFFSET_RE = re.compile(r"^(?:UTC|GMT)?\s*([+-])(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)


def _resolve_tzinfo(tz_name: str) -> tzinfo | None:
    """Resolve an IANA timezone or UTC offset (zero-dep fallback for Windows without tzdata)."""
    clean = tz_name.strip()
    if not clean or clean.lower() == "local":
        return None
    if clean.upper() in {"UTC", "GMT", "ETC/UTC", "Z"}:
        return UTC
    m_off = _UTC_OFFSET_RE.match(clean)
    if m_off:
        sign = 1 if m_off.group(1) == "+" else -1
        hrs = int(m_off.group(2))
        mins = int(m_off.group(3) or 0)
        if 0 <= hrs <= 14 and 0 <= mins < 60:
            return dt_timezone(timedelta(minutes=sign * (hrs * 60 + mins)), name=clean.upper())
        raise ValueError(f"Zona horaria inválida: '{clean}'.")
    try:
        return ZoneInfo(clean)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        if clean in _FALLBACK_TZ_OFFSETS_MIN:
            return dt_timezone(timedelta(minutes=_FALLBACK_TZ_OFFSETS_MIN[clean]), name=clean)
        raise ValueError(f"Zona horaria inválida: '{clean}'.") from exc


def clock_settings_path(config: AppConfig) -> Path:
    """Return the JSON file storing scheduler timezone & clock offset preferences."""
    return config.state_dir / "clock.json"


def _compute_effective_now(tz_name: str, offset_minutes: int) -> datetime:
    if tz_name:
        try:
            tz = _resolve_tzinfo(tz_name)
            base = datetime.now(tz) if tz is not None else datetime.now().astimezone()
        except ValueError:
            base = datetime.now().astimezone()
    else:
        base = datetime.now().astimezone()
    return base + timedelta(minutes=offset_minutes)


def get_clock_settings(config: AppConfig) -> dict[str, Any]:
    """Load scheduler timezone/offset settings and current effective clock."""
    tz_name = ""
    offset_min = 0
    path = clock_settings_path(config)
    if path.is_file():
        with contextlib.suppress(OSError, json.JSONDecodeError, ValueError):
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                tz_name = str(raw.get("timezone") or "").strip()
                if tz_name.lower() == "local":
                    tz_name = ""
                offset_min = max(-527040, min(527040, int(raw.get("offset_minutes") or 0)))
    now_dt = _compute_effective_now(tz_name, offset_min)
    eff_tz = tz_name or (str(now_dt.tzname() or "local"))
    return {
        "timezone": tz_name,
        "effective_timezone": eff_tz,
        "offset_minutes": offset_min,
        "effective_now": now_dt.strftime("%Y-%m-%d %H:%M"),
        "now_iso": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "now_date": now_dt.strftime("%Y-%m-%d"),
        "now_time": now_dt.strftime("%H:%M"),
        "weekday": now_dt.weekday(),
        "common_timezones": list(COMMON_TIMEZONES),
    }


def save_clock_settings(
    config: AppConfig,
    *,
    timezone: str | None = None,
    offset_minutes: int | None = None,
    target_iso: str | None = None,
) -> dict[str, Any]:
    """Persist scheduler timezone and/or clock offset (or align directly to *target_iso*)."""
    cur = get_clock_settings(config)
    tz_name = cur["timezone"] if timezone is None else timezone.strip()
    if tz_name.lower() == "local":
        tz_name = ""
    if tz_name:
        _resolve_tzinfo(tz_name)

    offset_min = int(cur["offset_minutes"])
    if target_iso and target_iso.strip():
        clean_iso = target_iso.strip().replace("T", " ")[:16]
        try:
            desired = datetime.strptime(clean_iso, "%Y-%m-%d %H:%M")
        except ValueError as exc:
            raise ValueError("Formato de fecha/hora inválido. Usa YYYY-MM-DD HH:MM.") from exc
        base_now = _compute_effective_now(tz_name, 0).replace(tzinfo=None, second=0, microsecond=0)
        diff_min = round((desired - base_now).total_seconds() / 60.0)
        offset_min = max(-527040, min(527040, int(diff_min)))
    elif offset_minutes is not None:
        offset_min = max(-527040, min(527040, int(offset_minutes)))

    from llmctl.fs_atomic import atomic_write_text

    path = clock_settings_path(config)
    atomic_write_text(
        path,
        json.dumps({"timezone": tz_name, "offset_minutes": offset_min}, indent=2) + "\n",
        mode=0o600,
    )
    return get_clock_settings(config)


def now_for_scheduler(config: AppConfig) -> datetime:
    """Return the effective current datetime using the user's configured timezone and offset."""
    cur = get_clock_settings(config)
    return _compute_effective_now(str(cur["timezone"]), int(cur["offset_minutes"]))


def format_clock_context(config: AppConfig) -> str:
    """Format a compact current date/time line for LLM prompt context."""
    cur = get_clock_settings(config)
    now_dt = _compute_effective_now(str(cur["timezone"]), int(cur["offset_minutes"]))
    days_es = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    day_name = days_es[now_dt.weekday()]
    tz_lbl = cur["effective_timezone"]
    return (
        f"Fecha y hora actual del servidor: {day_name} {now_dt.strftime('%Y-%m-%d %H:%M')} "
        f"(zona horaria: {tz_lbl})."
    )


def validate_cron_expression(expr: str) -> str:
    """Validate a 5-field cron expression (`min hour dom mon dow`) or `@once YYYY-MM-DD HH:MM`."""
    clean = expr.strip()
    m_once = _ONCE_EXPR_RE.match(clean)
    if m_once:
        date_s, time_s = m_once.group(1), m_once.group(2)
        try:
            datetime.strptime(f"{date_s} {time_s}", "%Y-%m-%d %H:%M")
        except ValueError as exc:
            raise ValueError(f"Fecha/hora inválida en '{expr}'.") from exc
        return f"@once {date_s} {time_s}"

    parts = clean.split()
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
    """Return True when *dt* matches a 5-field cron expression or `@once YYYY-MM-DD HH:MM`."""
    clean = expr.strip()
    m_once = _ONCE_EXPR_RE.match(clean)
    if m_once:
        return dt.strftime("%Y-%m-%d") == m_once.group(1) and dt.strftime("%H:%M") == m_once.group(
            2
        )

    parts = clean.split()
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
    run_date: str = "",
) -> tuple[str, str]:
    """Convert UI schedule preset, one-shot date/time, or custom cron into `(expr, label)`."""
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

    if clean == "once":
        clean_date = run_date.strip()
        if not clean_date:
            clean_date = datetime.now().strftime("%Y-%m-%d")
        expr = validate_cron_expression(f"@once {clean_date} {hh:02d}:{mm:02d}")
        return expr, tr(
            f"Una vez · {clean_date} {hh:02d}:{mm:02d}",
            f"Once · {clean_date} {hh:02d}:{mm:02d}",
        )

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


_TASK_SELECT_COLS = (
    "id, created_at, title, prompt, schedule_expr, schedule_label, mode, model, "
    "rigor_level, depth, enabled, last_run_at, last_status, last_error, max_runs, "
    "offline_policy, fallback_model, timeout_s, scope, target_user"
)


def _sanitize_task_timeout_s(raw: int | None) -> int:
    if raw is None:
        return 0
    val = int(raw)
    if val <= 0:
        return 0
    return max(MIN_SCHEDULER_TIMEOUT_S, min(MAX_SCHEDULER_TIMEOUT_S, val))


def resolve_task_timeout_s(config: AppConfig, task: ScheduledTask) -> float:
    """Resolve effective LLM request timeout (seconds): per-task override > config.toml > 300s."""
    if task.timeout_s and int(task.timeout_s) > 0:
        return float(_sanitize_task_timeout_s(task.timeout_s))
    cfg_timeout = int(getattr(config, "scheduler_timeout", DEFAULT_SCHEDULER_TIMEOUT_S) or 0)
    if cfg_timeout > 0:
        return float(_sanitize_task_timeout_s(cfg_timeout))
    return float(DEFAULT_SCHEDULER_TIMEOUT_S)


def resolve_scheduler_mcp_limits(
    config: AppConfig,
    *,
    is_remote_node: bool = False,
) -> tuple[int, int]:
    """Return `(direct_limit, top_k)` for scheduled MCP routing (adaptive on CPU-only hosts)."""
    configured = int(getattr(config, "scheduler_mcp_top_k", 0) or 0)
    if configured > 0:
        top_k = max(1, min(20, configured))
        direct_limit = max(top_k, min(16, top_k + 3))
        return direct_limit, top_k
    if is_remote_node:
        return DEFAULT_SCHEDULER_DIRECT_LIMIT_GPU, DEFAULT_SCHEDULER_MCP_TOP_K_GPU
    is_cpu_only = True
    try:
        from llmctl.hardware import detect_hardware

        hw = detect_hardware(sys_platform=config.sys_platform)
        is_cpu_only = hw.vram_total_gb <= 0
    except Exception:
        is_cpu_only = True
    if is_cpu_only:
        return DEFAULT_SCHEDULER_DIRECT_LIMIT_CPU, DEFAULT_SCHEDULER_MCP_TOP_K_CPU
    return DEFAULT_SCHEDULER_DIRECT_LIMIT_GPU, DEFAULT_SCHEDULER_MCP_TOP_K_GPU


def _row_to_task(row: tuple[Any, ...]) -> ScheduledTask:
    raw_pol = str(row[15]).strip().lower() if len(row) > 15 and row[15] is not None else "fallback"
    pol = raw_pol if raw_pol in VALID_OFFLINE_POLICIES else "fallback"
    fb = str(row[16]).strip() if len(row) > 16 and row[16] is not None else ""
    t_out = _sanitize_task_timeout_s(int(row[17])) if len(row) > 17 and row[17] is not None else 0
    raw_scope = str(row[18]).strip().lower() if len(row) > 18 and row[18] is not None else "user"
    scope = raw_scope if raw_scope in VALID_TASK_SCOPES else "user"
    target_user = str(row[19]).strip() if len(row) > 19 and row[19] is not None else ""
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
        max_runs=(
            max(1, int(row[14]))
            if len(row) > 14 and row[14] is not None
            else DEFAULT_MAX_RUNS_PER_TASK
        ),
        offline_policy=pol,
        fallback_model=fb,
        timeout_s=t_out,
        scope=scope,
        target_user=target_user,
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
    max_runs: int = DEFAULT_MAX_RUNS_PER_TASK,
    offline_policy: str = "fallback",
    fallback_model: str = "",
    timeout_s: int = 0,
    scope: str = "user",
    target_user: str = "",
    is_global: bool = False,
) -> ScheduledTask:
    clean_prompt = prompt.strip()
    if not clean_prompt:
        raise ValueError(tr("Describe la tarea a programar.", "Task description is required."))
    clean_title = title.strip() or clean_prompt[:64]
    valid_cron = validate_cron_expression(schedule_expr)
    clean_mode = "research" if mode.strip().lower() == "research" else "chat"
    clean_depth = depth.strip().lower() if depth in {"quick", "standard", "deep"} else "quick"
    clean_rigor = parse_rigor_level(rigor_level, default=3)
    clean_max_runs = max(1, min(500, int(max_runs or DEFAULT_MAX_RUNS_PER_TASK)))
    clean_pol = offline_policy.strip().lower()
    if clean_pol not in VALID_OFFLINE_POLICIES:
        clean_pol = "fallback"
    clean_fb = fallback_model.strip()
    clean_timeout = _sanitize_task_timeout_s(timeout_s)
    use_global = bool(is_global) or scope.strip().lower() == "global"
    eff_scope = "global" if use_global else "user"
    eff_target_user = "" if use_global else target_user.strip()
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with _connect(_ensure_schedules_db(config, is_global=use_global)) as conn:
        cur = conn.execute(
            "INSERT INTO scheduled_tasks "
            "(created_at, title, prompt, schedule_expr, schedule_label, mode, model, "
            "rigor_level, depth, enabled, max_runs, offline_policy, fallback_model, timeout_s, "
            "scope, target_user) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                clean_max_runs,
                clean_pol,
                clean_fb,
                clean_timeout,
                eff_scope,
                eff_target_user,
            ),
        )
        tid = int(cur.lastrowid or 0)
        row = conn.execute(
            f"SELECT {_TASK_SELECT_COLS} FROM scheduled_tasks WHERE id = ?",  # noqa: S608
            (tid,),
        ).fetchone()
    return _row_to_task(row)


def rename_node_slug_in_schedules(
    config: AppConfig, old_slug: str, new_slug: str, *, is_global: bool = False
) -> int:
    """Update scheduled tasks referencing `model@old_slug` to `model@new_slug`."""
    old_clean = old_slug.strip().lower()
    new_clean = new_slug.strip().lower()
    if not old_clean or not new_clean or old_clean == new_clean:
        return 0
    db = _ensure_schedules_db(config, is_global=is_global)
    if not db.is_file():
        return 0
    updated = 0
    suffix = f"@{old_clean}"
    with _connect(db) as conn:
        rows = conn.execute("SELECT id, model FROM scheduled_tasks").fetchall()
        for tid, raw_model in rows:
            m_str = str(raw_model or "").strip()
            if m_str.lower().endswith(suffix):
                prefix = m_str[: len(m_str) - len(suffix)]
                conn.execute(
                    "UPDATE scheduled_tasks SET model = ? WHERE id = ?",
                    (f"{prefix}@{new_clean}", int(tid)),
                )
                updated += 1
    return updated


def list_scheduled_tasks(config: AppConfig, *, is_global: bool = False) -> list[ScheduledTask]:
    db = _ensure_schedules_db(config, is_global=is_global)
    if not db.is_file():
        return []
    with _connect(db) as conn:
        rows = conn.execute(
            f"SELECT {_TASK_SELECT_COLS} FROM scheduled_tasks ORDER BY id DESC"  # noqa: S608
        ).fetchall()
    return [_row_to_task(r) for r in rows]


def get_scheduled_task(
    config: AppConfig, task_id: int, *, is_global: bool = False
) -> ScheduledTask | None:
    db = _ensure_schedules_db(config, is_global=is_global)
    if not db.is_file():
        return None
    with _connect(db) as conn:
        row = conn.execute(
            f"SELECT {_TASK_SELECT_COLS} FROM scheduled_tasks WHERE id = ?",  # noqa: S608
            (int(task_id),),
        ).fetchone()
    return _row_to_task(row) if row else None


def toggle_scheduled_task(
    config: AppConfig, task_id: int, enabled: bool, *, is_global: bool = False
) -> ScheduledTask | None:
    with _connect(_ensure_schedules_db(config, is_global=is_global)) as conn:
        cur = conn.execute(
            "UPDATE scheduled_tasks SET enabled = ? WHERE id = ?",
            (1 if enabled else 0, int(task_id)),
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            f"SELECT {_TASK_SELECT_COLS} FROM scheduled_tasks WHERE id = ?",  # noqa: S608
            (int(task_id),),
        ).fetchone()
    return _row_to_task(row) if row else None


def update_scheduled_task(
    config: AppConfig,
    task_id: int,
    *,
    title: str | None = None,
    prompt: str | None = None,
    schedule_expr: str | None = None,
    schedule_label: str | None = None,
    model: str | None = None,
    max_runs: int | None = None,
    offline_policy: str | None = None,
    fallback_model: str | None = None,
    enabled: bool | None = None,
    timeout_s: int | None = None,
    is_global: bool = False,
) -> ScheduledTask | None:
    """Update an existing scheduled task atomically in SQLite."""
    existing = get_scheduled_task(config, task_id, is_global=is_global)
    if existing is None:
        return None

    next_prompt = prompt.strip() if prompt is not None else existing.prompt
    if not next_prompt:
        raise ValueError(tr("Describe la tarea a programar.", "Task description is required."))
    next_title = (title.strip() or next_prompt[:64]) if title is not None else existing.title
    next_expr = (
        validate_cron_expression(schedule_expr)
        if schedule_expr is not None
        else existing.schedule_expr
    )
    next_label = (
        (schedule_label.strip() or next_expr)
        if schedule_label is not None
        else existing.schedule_label
    )
    next_model = model.strip() if model is not None else existing.model
    next_max_runs = max(1, min(500, int(max_runs))) if max_runs is not None else existing.max_runs
    next_pol = existing.offline_policy
    if offline_policy is not None:
        cand_pol = offline_policy.strip().lower()
        next_pol = cand_pol if cand_pol in VALID_OFFLINE_POLICIES else "fallback"
    next_fb = fallback_model.strip() if fallback_model is not None else existing.fallback_model
    next_enabled = bool(enabled) if enabled is not None else existing.enabled
    next_timeout = (
        _sanitize_task_timeout_s(timeout_s) if timeout_s is not None else existing.timeout_s
    )

    with _connect(_ensure_schedules_db(config, is_global=is_global)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET title = ?, prompt = ?, schedule_expr = ?, "
            "schedule_label = ?, model = ?, max_runs = ?, offline_policy = ?, "
            "fallback_model = ?, enabled = ?, timeout_s = ? WHERE id = ?",
            (
                next_title,
                next_prompt,
                next_expr,
                next_label,
                next_model,
                next_max_runs,
                next_pol,
                next_fb,
                1 if next_enabled else 0,
                next_timeout,
                int(task_id),
            ),
        )
        row = conn.execute(
            f"SELECT {_TASK_SELECT_COLS} FROM scheduled_tasks WHERE id = ?",  # noqa: S608
            (int(task_id),),
        ).fetchone()
    return _row_to_task(row) if row else None


def delete_scheduled_task(config: AppConfig, task_id: int, *, is_global: bool = False) -> bool:
    existing = get_scheduled_task(config, task_id, is_global=is_global)
    with _connect(_ensure_schedules_db(config, is_global=is_global)) as conn:
        conn.execute("DELETE FROM scheduled_runs WHERE task_id = ?", (int(task_id),))
        cur = conn.execute("DELETE FROM scheduled_tasks WHERE id = ?", (int(task_id),))
        deleted = cur.rowcount > 0
    if deleted and existing is not None and not is_global:
        with contextlib.suppress(Exception):
            from llmctl.tombstones import record_tombstone

            record_tombstone(config, "schedules", existing.title)
    return deleted


def reassign_scheduled_task(
    base_config: AppConfig,
    task_id: int,
    *,
    from_global: bool,
    from_user_id: str,
    to_global: bool,
    to_user_id: str,
) -> ScheduledTask | None:
    """Move a scheduled task and its run history between Global and a user vault."""
    from llmctl.users import config_for_user, resolve_active_user_id

    src_uid = "" if from_global else resolve_active_user_id(base_config, from_user_id)
    dst_uid = "" if to_global else resolve_active_user_id(base_config, to_user_id)
    if from_global == to_global and src_uid == dst_uid:
        src_cfg = base_config if from_global else config_for_user(base_config, src_uid)
        return get_scheduled_task(src_cfg, task_id, is_global=from_global)

    src_cfg = base_config if from_global else config_for_user(base_config, src_uid)
    dst_cfg = base_config if to_global else config_for_user(base_config, dst_uid)
    existing = get_scheduled_task(src_cfg, task_id, is_global=from_global)
    if existing is None:
        return None
    runs = list_scheduled_runs(src_cfg, task_id, limit=500, is_global=from_global)

    moved = create_scheduled_task(
        dst_cfg,
        title=existing.title,
        prompt=existing.prompt,
        schedule_expr=existing.schedule_expr,
        schedule_label=existing.schedule_label,
        mode=existing.mode,
        model=existing.model,
        rigor_level=existing.rigor_level,
        depth=existing.depth,
        enabled=existing.enabled,
        max_runs=existing.max_runs,
        offline_policy=existing.offline_policy,
        fallback_model=existing.fallback_model,
        timeout_s=existing.timeout_s,
        scope="global" if to_global else "user",
        target_user="" if to_global else dst_uid,
        is_global=to_global,
    )
    with _connect(_ensure_schedules_db(dst_cfg, is_global=to_global)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET last_run_at = ?, last_status = ?, last_error = ? "
            "WHERE id = ?",
            (existing.last_run_at, existing.last_status, existing.last_error, moved.id),
        )
        for r in reversed(runs):
            conn.execute(
                "INSERT INTO scheduled_runs (task_id, ran_at, status, output_md, elapsed_s) "
                "VALUES (?, ?, ?, ?, ?)",
                (moved.id, r.ran_at, r.status, r.output_md, r.elapsed_s),
            )
    with _connect(_ensure_schedules_db(src_cfg, is_global=from_global)) as conn:
        conn.execute("DELETE FROM scheduled_runs WHERE task_id = ?", (int(task_id),))
        conn.execute("DELETE FROM scheduled_tasks WHERE id = ?", (int(task_id),))
    return get_scheduled_task(dst_cfg, moved.id, is_global=to_global)


def list_scheduled_runs(
    config: AppConfig, task_id: int, *, limit: int = 15, is_global: bool = False
) -> list[ScheduledRun]:
    db = _ensure_schedules_db(config, is_global=is_global)
    if not db.is_file():
        return []
    with _connect(db) as conn:
        rows = conn.execute(
            "SELECT id, task_id, ran_at, status, output_md, elapsed_s "
            "FROM scheduled_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?",
            (int(task_id), max(1, int(limit))),
        ).fetchall()
    return [ScheduledRun(*r) for r in rows]


def delete_scheduled_run(config: AppConfig, run_id: int, *, is_global: bool = False) -> bool:
    """Delete a single execution run from `schedules.db` by its numeric id."""
    db = _ensure_schedules_db(config, is_global=is_global)
    if not db.is_file():
        return False
    with _connect(db) as conn:
        cur = conn.execute("DELETE FROM scheduled_runs WHERE id = ?", (int(run_id),))
        return cur.rowcount > 0


def clear_scheduled_runs(config: AppConfig, task_id: int, *, is_global: bool = False) -> int:
    """Delete all recorded execution runs for a scheduled task (keeping the task itself)."""
    db = _ensure_schedules_db(config, is_global=is_global)
    if not db.is_file():
        return 0
    with _connect(db) as conn:
        cur = conn.execute("DELETE FROM scheduled_runs WHERE task_id = ?", (int(task_id),))
        return max(0, int(cur.rowcount))


def clear_all_schedules(config: AppConfig, *, is_global: bool = False) -> tuple[int, int]:
    """Physically delete all scheduled tasks and their run histories, then VACUUM."""
    db = schedules_db_path(config, is_global=is_global)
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


def _pick_server_fallback_model(config: AppConfig, explicit_fallback: str = "") -> str:
    """Pick a safe main-server model (explicit fallback -> loaded in VRAM -> first preset)."""
    clean_fb = explicit_fallback.strip()
    if clean_fb and clean_fb.lower() != "auto" and "@" not in clean_fb:
        return clean_fb
    loaded = sorted(detect_loaded_router_models(config))
    if loaded:
        return loaded[0]
    presets = list_presets(config.models_ini)
    return presets[0].name if presets else ""


def _is_local_chat_busy(config: AppConfig) -> bool:
    """Return True if any llama-server slot is actively processing a user chat turn."""
    try:
        slots = fetch_server_slots(config, timeout=1.0)
    except Exception:
        return False
    return any(bool(s.get("is_processing")) for s in slots if isinstance(s, dict))


def _run_single_prompt_inference(
    config: AppConfig,
    task: ScheduledTask,
    *,
    infer_cfg: AppConfig,
    infer_model: str,
    infer_node: InferenceNode | None,
    prefix_note: str = "",
) -> tuple[str, str, str]:
    """Execute one task prompt against *infer_cfg*/*infer_model* returning `(status, md, err)`."""
    status = "ok"
    output_md = ""
    err_msg = ""
    try:
        if not infer_model.strip():
            raise ValueError(
                "No hay ningún modelo disponible en el servidor ni en el nodo configurado."
            )
        if task.mode == "research":
            report = run_deep_research(
                infer_model,
                task.prompt,
                infer_cfg,
                depth=task.depth,
                rigor_level=task.rigor_level,
                stream=False,
                check_hf=False,
                ignore_capabilities=infer_node is not None,
            )
            output_md = f"{prefix_note}{report.markdown}"
        else:
            from llmctl.assistant_tools import (
                WEB_SEARCH_FN,
                build_project_and_web_tools,
                execute_builtin_assistant_tool,
            )
            from llmctl.context_budget import (
                fit_messages_to_context,
                fit_tools_to_context,
                max_tool_result_chars,
                parse_ctx_overflow_error,
                record_runtime_ctx_size,
                resolve_model_ctx_size,
            )
            from llmctl.mcp_client import (
                SEARCH_TOOLS_FN_NAME,
                McpError,
                call_mcp_tool,
                execute_search_tools_call,
                load_mcp_servers,
                route_mcp_tools,
            )
            from llmctl.user_context import build_user_context_prompt

            sys_parts: list[str] = [format_clock_context(config)]
            user_ctx = build_user_context_prompt(config, query=task.prompt)
            if user_ctx:
                sys_parts.append(user_ctx)

            mcp_servers = load_mcp_servers(config)
            direct_limit, mcp_top_k = resolve_scheduler_mcp_limits(
                config, is_remote_node=infer_node is not None
            )
            sched_tools, mcp_dispatch, all_mcp_by_name, catalog_hint = route_mcp_tools(
                mcp_servers, task.prompt, direct_limit=direct_limit, top_k=mcp_top_k
            )
            if catalog_hint:
                sys_parts.append(catalog_hint)

            existing_tool_names = {
                str((t.get("function") or {}).get("name") or "")
                for t in sched_tools
                if isinstance(t, dict)
            }
            for nt in build_project_and_web_tools(project_id=""):
                n_name = str((nt.get("function") or {}).get("name") or "")
                if n_name and n_name not in existing_tool_names:
                    sched_tools.append(nt)

            sched_ctx = resolve_model_ctx_size(infer_cfg, infer_model, requester=request_json)
            sched_tools = fit_tools_to_context(sched_tools, sched_ctx)

            sched_msgs: list[dict[str, Any]] = [
                {"role": "system", "content": "\n\n".join(p for p in sys_parts if p)},
                {"role": "user", "content": task.prompt},
            ]
            sched_msgs, _ = fit_messages_to_context(
                infer_cfg,
                model=infer_model,
                messages=sched_msgs,
                tools=sched_tools or None,
                ctx_size=sched_ctx,
                requester=request_json,
            )

            raw = ""
            tools_enabled = bool(sched_tools)
            task_timeout_s = resolve_task_timeout_s(config, task)
            for _tool_round in range(5):
                if _tool_round > 0:
                    sched_msgs, _ = fit_messages_to_context(
                        infer_cfg,
                        model=infer_model,
                        messages=sched_msgs,
                        tools=sched_tools if tools_enabled else None,
                        ctx_size=sched_ctx,
                        requester=request_json,
                    )
                data: Any = None
                for ctx_retry in range(4):
                    payload: dict[str, Any] = {
                        "model": infer_model,
                        "messages": sched_msgs,
                        "stream": False,
                    }
                    if tools_enabled and sched_tools:
                        payload["tools"] = sched_tools
                        payload["tool_choice"] = "auto"
                    try:
                        data = request_json(
                            infer_cfg.chat_completions_url,
                            method="POST",
                            payload=payload,
                            token=infer_cfg.api_key,
                            timeout=task_timeout_s,
                        )
                        break
                    except HttpError as ctx_exc:
                        err_lower = str(ctx_exc).lower()
                        if tools_enabled and ctx_exc.status == 400 and "tool" in err_lower:
                            tools_enabled = False
                            continue
                        ovf = parse_ctx_overflow_error(str(ctx_exc))
                        if ovf is not None and ctx_retry < 3:
                            _req_t, avail_ctx = ovf
                            sched_ctx = avail_ctx
                            record_runtime_ctx_size(infer_cfg.api_root, infer_model, avail_ctx)
                            if ctx_retry == 0 and tools_enabled:
                                sched_tools = fit_tools_to_context(
                                    sched_tools, avail_ctx, aggressive=True
                                )
                            elif ctx_retry == 1 and tools_enabled:
                                sched_tools = fit_tools_to_context(
                                    sched_tools[:3], avail_ctx, max_fraction=0.18, aggressive=True
                                )
                            elif ctx_retry >= 2:
                                tools_enabled = False
                            target_ctx = (
                                avail_ctx
                                if ctx_retry == 0
                                else max(1024, int(avail_ctx * (0.78 if ctx_retry == 1 else 0.65)))
                            )
                            sched_msgs, _ = fit_messages_to_context(
                                infer_cfg,
                                model=infer_model,
                                messages=sched_msgs,
                                tools=sched_tools if tools_enabled else None,
                                ctx_size=target_ctx,
                                force_compact=True,
                                requester=request_json,
                            )
                            continue
                        raise
                choices = data.get("choices") if isinstance(data, dict) else None
                msg = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
                tcalls = msg.get("tool_calls") if isinstance(msg, dict) else None
                if tools_enabled and isinstance(tcalls, list) and tcalls:
                    sched_msgs.append(
                        {
                            "role": "assistant",
                            "content": str(msg.get("content") or ""),
                            "tool_calls": tcalls,
                        }
                    )
                    for tc in tcalls:
                        if not isinstance(tc, dict):
                            continue
                        tc_id = str(tc.get("id") or "call_1")
                        fn = tc.get("function") or {}
                        fn_name = str(fn.get("name") or "")
                        raw_args = fn.get("arguments") or "{}"
                        try:
                            parsed_args = (
                                json.loads(raw_args)
                                if isinstance(raw_args, str)
                                else dict(raw_args)
                            )
                        except (json.JSONDecodeError, TypeError, ValueError):
                            parsed_args = {}
                        if fn_name == WEB_SEARCH_FN:
                            tool_out = execute_builtin_assistant_tool(
                                config, fn_name, parsed_args, default_model=infer_model
                            )
                        elif fn_name == SEARCH_TOOLS_FN_NAME:
                            tool_out = execute_search_tools_call(
                                str(parsed_args.get("query") or ""),
                                all_mcp_by_name,
                                sched_tools,
                                limit=int(parsed_args.get("limit") or 8),
                            )
                        else:
                            target = mcp_dispatch.get(fn_name)
                            if target is None:
                                tool_out = f"Error: herramienta '{fn_name}' no disponible."
                            else:
                                srv_obj, real_tool = target
                                try:
                                    tool_out = call_mcp_tool(srv_obj, real_tool, parsed_args)
                                except McpError as exc:
                                    tool_out = f"Error MCP ({srv_obj.name}): {exc}"
                        tool_cap = max_tool_result_chars(sched_ctx)
                        sched_msgs.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc_id,
                                "content": str(tool_out)[:tool_cap],
                            }
                        )
                    continue
                raw = str(msg.get("content") or "") if isinstance(msg, dict) else ""
                break
            cleaned_out, _ = strip_thinking_tags(raw)
            output_md = f"{prefix_note}{cleaned_out}"
    except Exception as exc:
        from llmctl.troubleshoot import simplify_error_message

        status = "error"
        err_msg = simplify_error_message(str(exc))
        output_md = f"**Error ejecutando tarea:** {err_msg}"
    return status, output_md, err_msg


def _collect_all_enabled_central_nodes(
    base_config: AppConfig,
) -> list[tuple[str, str, AppConfig, InferenceNode]]:
    """Return `(owner_uid, owner_display, owner_cfg, node)` for all enabled nodes across users."""
    from llmctl.users import config_for_user, list_users

    entries: list[tuple[str, str, AppConfig, InferenceNode]] = []
    seen_ids: set[str] = set()
    for usr in list_users(base_config):
        ucfg = config_for_user(base_config, usr.id)
        for node in load_nodes(ucfg):
            if not node.enabled or node.id in seen_ids:
                continue
            seen_ids.add(node.id)
            entries.append((usr.id, usr.display_name or usr.username, ucfg, node))
    return entries


def _pick_node_model(
    task_model: str, node_models: Sequence[str], fallback_models: Sequence[str]
) -> str:
    """Resolve the best model alias on a child node for a global scheduled task."""
    avail = [m.strip() for m in (node_models or fallback_models) if m and m.strip()]
    req = task_model.strip()
    if req and req.lower() != "auto":
        base_req = req.split("@", 1)[0].strip()
        if base_req in avail:
            return base_req
    return avail[0] if avail else ""


def execute_global_scheduled_task(
    base_config: AppConfig,
    task_id: int,
    *,
    notify: bool = True,
    wait_for_idle_s: float = 0.0,
) -> ScheduledRun:
    """Run an unassigned central-server task across ALL registered nodes and notify all users."""
    from llmctl.users import config_for_user, list_users

    task = get_scheduled_task(base_config, task_id, is_global=True)
    if task is None:
        raise KeyError(f"Tarea global #{task_id} no encontrada.")

    t0 = time.monotonic()
    ran_at = now_for_scheduler(base_config).strftime("%Y-%m-%d %H:%M")
    policy = task.offline_policy if task.offline_policy in VALID_OFFLINE_POLICIES else "fallback"

    with _connect(_ensure_schedules_db(base_config, is_global=True)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET last_status = 'running', last_error = '' WHERE id = ?",
            (task.id,),
        )

    child_nodes = _collect_all_enabled_central_nodes(base_config)
    sections: list[str] = []
    errors: list[str] = []
    ok_count = 0
    total_targets = 0
    deferred_count = 0
    skipped_count = 0

    # 1. Execute on central server itself when it has a local model or no child nodes exist
    central_req_model = task.model.strip()
    if "@" in central_req_model or not central_req_model or central_req_model.lower() == "auto":
        central_model = _pick_server_fallback_model(base_config, task.fallback_model)
    else:
        central_model = central_req_model

    if central_model or not child_nodes:
        total_targets += 1
        if wait_for_idle_s > 0:
            deadline = time.monotonic() + wait_for_idle_s
            while _is_local_chat_busy(base_config) and time.monotonic() < deadline:
                time.sleep(min(2.0, max(0.2, deadline - time.monotonic())))
        c_status, c_md, c_err = _run_single_prompt_inference(
            base_config,
            task,
            infer_cfg=base_config,
            infer_model=central_model,
            infer_node=None,
        )
        if c_status == "ok":
            ok_count += 1
            sections.append(f"### Servidor central (`{central_model}`)\n\n{c_md}")
        else:
            errors.append(f"Servidor central: {c_err}")
            sections.append(f"### Servidor central\n\n{c_md}")

    # 2. Execute across every enabled registered child node
    for _owner_uid, owner_display, owner_cfg, node in child_nodes:
        total_targets += 1
        node_label = f"Nodo @{node.slug} ({owner_display})"
        node_ok, probed_models, _node_err = probe_node_models(node, timeout=2.0)
        if not node_ok:
            if policy == "defer":
                deferred_count += 1
                sections.append(
                    f"### {node_label}\n\n"
                    "⏳ En espera: nodo apagado; se reintentará al volver online."
                )
                continue
            if policy == "skip":
                skipped_count += 1
                sections.append(
                    f"### {node_label}\n\n⏭️ Omitido: el nodo estaba apagado a las {ran_at}."
                )
                continue
            fb_model = _pick_server_fallback_model(base_config, task.fallback_model)
            if fb_model:
                fb_note = (
                    f"> ⚡ Nodo «{node.name}» apagado — respaldo en servidor (`{fb_model}`).\n\n"
                )
                n_status, n_md, n_err = _run_single_prompt_inference(
                    owner_cfg,
                    task,
                    infer_cfg=base_config,
                    infer_model=fb_model,
                    infer_node=None,
                    prefix_note=fb_note,
                )
                if n_status == "ok":
                    ok_count += 1
                else:
                    errors.append(f"{node_label}: {n_err}")
                sections.append(f"### {node_label}\n\n{n_md}")
            else:
                errors.append(f"{node_label}: nodo apagado y sin modelo de respaldo.")
                sections.append(
                    f"### {node_label}\n\n**Error:** nodo apagado y sin modelo de respaldo."
                )
            continue

        node_model = _pick_node_model(task.model, probed_models, node.cached_models)
        if not node_model:
            errors.append(f"{node_label}: sin modelos disponibles.")
            sections.append(f"### {node_label}\n\n**Error:** sin modelos disponibles en el nodo.")
            continue

        n_status, n_md, n_err = _run_single_prompt_inference(
            owner_cfg,
            task,
            infer_cfg=config_for_node(owner_cfg, node),
            infer_model=node_model,
            infer_node=node,
        )
        if n_status == "ok":
            ok_count += 1
            sections.append(f"### {node_label} (`{node_model}@{node.slug}`)\n\n{n_md}")
        else:
            errors.append(f"{node_label}: {n_err}")
            sections.append(f"### {node_label}\n\n{n_md}")

    if ok_count > 0:
        status = "ok"
    elif deferred_count > 0 and not errors:
        status = "waiting_node"
    elif skipped_count > 0 and not errors:
        status = "skipped"
    else:
        status = "error"

    err_msg = " · ".join(errors)[:500]
    summary_header = (
        f"> 🌐 **Ejecución global (todos los nodos):** {ok_count}/{total_targets} completados\n\n"
    )
    output_md = summary_header + "\n\n---\n\n".join(sections)

    elapsed = round(max(0.01, time.monotonic() - t0), 2)
    keep_runs = max(1, int(task.max_runs or DEFAULT_MAX_RUNS_PER_TASK))
    with _connect(_ensure_schedules_db(base_config, is_global=True)) as conn:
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
        conn.execute(
            "DELETE FROM scheduled_runs WHERE task_id = ? AND id NOT IN ("
            "SELECT id FROM scheduled_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?"
            ")",
            (task.id, task.id, keep_runs),
        )
    run_obj = ScheduledRun(
        id=run_id,
        task_id=task.id,
        ran_at=ran_at,
        status=status,
        output_md=output_md,
        elapsed_s=elapsed,
    )
    if notify:
        for usr in list_users(base_config):
            ucfg = config_for_user(base_config, usr.id)
            with contextlib.suppress(Exception):
                dispatch_task_notifications(
                    ucfg,
                    task_id=task.id,
                    title=f"[Global] {task.title}",
                    output_md=output_md,
                    status=status,
                    ran_at=ran_at,
                    user_id=usr.id,
                )
    return run_obj


def execute_scheduled_task(
    config: AppConfig,
    task_id: int,
    *,
    notify: bool = True,
    wait_for_idle_s: float = 0.0,
) -> ScheduledRun:
    """Run one user-scoped scheduled task with chat-safe VRAM protection & offline resilience."""
    task = get_scheduled_task(config, task_id)
    if task is None:
        raise KeyError(f"Tarea programada #{task_id} no encontrada.")

    t0 = time.monotonic()
    ran_at = now_for_scheduler(config).strftime("%Y-%m-%d %H:%M")

    infer_cfg, infer_model, infer_node = resolve_inference_target(config, task.model)
    prefix_note = ""
    policy = task.offline_policy if task.offline_policy in VALID_OFFLINE_POLICIES else "fallback"

    # 1. Offline hybrid node resilience: probe before failing or disrupting anything
    if infer_node is not None:
        node_ok, _node_models, _node_err = probe_node_models(infer_node, timeout=2.0)
        if not node_ok:
            if policy == "defer":
                msg = (
                    f"Esperando a que el nodo «{infer_node.name}» vuelva a estar online "
                    "para ejecutar esta tarea."
                )
                with _connect(_ensure_schedules_db(config)) as conn:
                    conn.execute(
                        "UPDATE scheduled_tasks SET last_status = 'waiting_node', "
                        "last_error = ? WHERE id = ?",
                        (msg, task.id),
                    )
                return ScheduledRun(
                    id=0,
                    task_id=task.id,
                    ran_at=ran_at,
                    status="waiting_node",
                    output_md=msg,
                    elapsed_s=0.0,
                )
            if policy == "skip":
                skip_md = (
                    f"⏭️ Tarea omitida: el nodo «{infer_node.name}» estaba apagado a las {ran_at}."
                )
                keep_runs = max(1, int(task.max_runs or DEFAULT_MAX_RUNS_PER_TASK))
                with _connect(_ensure_schedules_db(config)) as conn:
                    conn.execute(
                        "UPDATE scheduled_tasks SET last_run_at = ?, last_status = 'skipped', "
                        "last_error = '' WHERE id = ?",
                        (ran_at, task.id),
                    )
                    cur = conn.execute(
                        "INSERT INTO scheduled_runs "
                        "(task_id, ran_at, status, output_md, elapsed_s) "
                        "VALUES (?, ?, 'skipped', ?, 0.0)",
                        (task.id, ran_at, skip_md),
                    )
                    run_id = int(cur.lastrowid or 0)
                    conn.execute(
                        "DELETE FROM scheduled_runs WHERE task_id = ? AND id NOT IN ("
                        "SELECT id FROM scheduled_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?"
                        ")",
                        (task.id, task.id, keep_runs),
                    )
                return ScheduledRun(
                    id=run_id,
                    task_id=task.id,
                    ran_at=ran_at,
                    status="skipped",
                    output_md=skip_md,
                    elapsed_s=0.0,
                )
            # Default: fallback to main server model
            fb_model = _pick_server_fallback_model(config, task.fallback_model)
            if fb_model:
                prefix_note = (
                    f"> ⚡ Nodo «{infer_node.name}» apagado — ejecutado con respaldo en el "
                    f"servidor (`{fb_model}`).\n\n"
                )
                infer_cfg = config
                infer_model = fb_model
                infer_node = None

    # 2. Local server protection: never interrupt an active chat & support Auto/VRAM restore
    restore_prev_model = ""
    if infer_node is None:
        if wait_for_idle_s > 0:
            deadline = time.monotonic() + wait_for_idle_s
            while _is_local_chat_busy(config) and time.monotonic() < deadline:
                time.sleep(min(2.0, max(0.2, deadline - time.monotonic())))
        if not infer_model.strip() or infer_model.strip().lower() == "auto":
            infer_model = _pick_server_fallback_model(config, task.fallback_model)
        pre_loaded = detect_loaded_router_models(config)
        if pre_loaded and infer_model and infer_model not in pre_loaded and config.models_max <= 1:
            restore_prev_model = sorted(pre_loaded)[0]
        # Safety-first: if >1 model is loaded and RAM/VRAM spikes, unload idle models first
        with contextlib.suppress(Exception):
            from llmctl.web_models import enforce_memory_safety_before_run

            safety = enforce_memory_safety_before_run(config, infer_model)
            if safety.get("reason"):
                prefix_note += f"> 🛡️ {safety['reason']}\n\n"

    with _connect(_ensure_schedules_db(config)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET last_status = 'running', last_error = '' WHERE id = ?",
            (task.id,),
        )

    try:
        status, output_md, err_msg = _run_single_prompt_inference(
            config,
            task,
            infer_cfg=infer_cfg,
            infer_model=infer_model,
            infer_node=infer_node,
            prefix_note=prefix_note,
        )
    finally:
        # Restore user's previously loaded VRAM model if this task evicted it
        if restore_prev_model and not _is_local_chat_busy(config):
            with contextlib.suppress(Exception):
                post_loaded = detect_loaded_router_models(config)
                if restore_prev_model not in post_loaded:
                    load_model_via_api(config, restore_prev_model)

    elapsed = round(max(0.01, time.monotonic() - t0), 2)
    keep_runs = max(1, int(task.max_runs or DEFAULT_MAX_RUNS_PER_TASK))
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
        conn.execute(
            "DELETE FROM scheduled_runs WHERE task_id = ? AND id NOT IN ("
            "SELECT id FROM scheduled_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?"
            ")",
            (task.id, task.id, keep_runs),
        )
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
                user_id=task.target_user or "",
            )
    return run_obj


def detect_loaded_router_models(config: AppConfig, *, timeout: float = 1.2) -> set[str]:
    """Return aliases currently loaded in llama-server VRAM (best-effort, never raises)."""
    try:
        data = request_json(config.router_models_url, token=config.api_key, timeout=timeout)
    except Exception:
        return set()
    items = data.get("data", []) if isinstance(data, dict) else []
    if not isinstance(items, list):
        return set()
    loaded: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        status_obj = item.get("status")
        st_val = (
            str(status_obj.get("value") or "").lower()
            if isinstance(status_obj, dict)
            else str(status_obj or "").lower()
        )
        if mid and st_val == "loaded":
            loaded.add(mid)
    return loaded


def order_tasks_by_model(
    tasks: Sequence[ScheduledTask],
    *,
    loaded_models: Iterable[str] = (),
) -> list[ScheduledTask]:
    """Group due tasks by `model` (VRAM-loaded models first) to avoid redundant VRAM swaps."""
    loaded_set = {m.strip() for m in loaded_models if m and m.strip()}
    groups: dict[str, list[ScheduledTask]] = {}
    for task in tasks:
        key = task.model.strip()
        groups.setdefault(key, []).append(task)
    for bucket in groups.values():
        bucket.sort(key=lambda t: t.id)
    ordered_keys = sorted(
        groups.keys(),
        key=lambda m: (0 if m in loaded_set else 1, -len(groups[m]), m.lower()),
    )
    ordered: list[ScheduledTask] = []
    for key in ordered_keys:
        ordered.extend(groups[key])
    return ordered


class TaskSchedulerDaemon:
    """Model-ordered, concurrency-bounded background scheduler started inside `llmctl web`."""

    def __init__(
        self,
        config: AppConfig,
        *,
        poll_interval_s: float = 30.0,
        max_concurrent: int = DEFAULT_SCHEDULER_CONCURRENCY,
    ) -> None:
        self.config = config
        self.poll_interval_s = poll_interval_s
        self.max_concurrent = max(1, int(max_concurrent))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ran_keys: set[tuple[str, int, str]] = set()
        self._sem = threading.Semaphore(self.max_concurrent)
        self._queue_lock = threading.Lock()
        self._pending_items: list[tuple[AppConfig, int, bool, tuple[str, int, bool]]] = []
        self._in_flight: set[tuple[str, int, bool]] = set()
        self._drain_thread: threading.Thread | None = None

    def _reset_stale_running_tasks(self) -> None:
        """Reset any tasks left stuck in `last_status = 'running'` after an unclean shutdown."""
        msg = "Reiniciada tras apagado inesperado del servidor."
        for _uid, ucfg in self._user_configs():
            with contextlib.suppress(sqlite3.Error, OSError):
                db_path = schedules_db_path(ucfg)
                if db_path.is_file():
                    with _connect(db_path) as conn:
                        conn.execute(
                            "UPDATE scheduled_tasks SET last_status = 'error', last_error = ? "
                            "WHERE last_status = 'running'",
                            (msg,),
                        )
        if self._is_central_server():
            with contextlib.suppress(sqlite3.Error, OSError):
                gdb = global_schedules_db_path(self.config)
                if gdb.is_file():
                    with _connect(gdb) as conn:
                        conn.execute(
                            "UPDATE scheduled_tasks SET last_status = 'error', last_error = ? "
                            "WHERE last_status = 'running'",
                            (msg,),
                        )

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._reset_stale_running_tasks()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="llmctl-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _is_central_server(self) -> bool:
        with contextlib.suppress(Exception):
            link = load_node_link(self.config)
            if link is not None and link.enabled:
                return False
        return True

    def _user_configs(self) -> list[tuple[str, AppConfig]]:
        """Return `(user_id, isolated_config)` for every registered user on this server."""
        from llmctl.users import config_for_user, list_users

        try:
            users = list_users(self.config)
            if users:
                return [(u.id, config_for_user(self.config, u.id)) for u in users]
        except Exception:
            pass
        return [("default", self.config)]

    def tick(self, now: datetime | None = None) -> list[int]:
        """Collect due tasks across all isolated users + central global tasks and enqueue."""
        due_entries: list[tuple[AppConfig, ScheduledTask, bool]] = []
        active_minute_keys: set[str] = set()
        for uid, ucfg in self._user_configs():
            current = now or now_for_scheduler(ucfg)
            minute_key = current.strftime("%Y-%m-%d %H:%M")
            active_minute_keys.add(minute_key)
            for task in list_scheduled_tasks(ucfg):
                if not task.enabled:
                    continue
                if task.last_status == "running" or task.last_run_at == minute_key:
                    continue
                # Resume deferred tasks automatically as soon as their target node is back online
                if task.last_status == "waiting_node":
                    _, _, target_node = resolve_inference_target(ucfg, task.model)
                    if target_node is not None:
                        node_ok, _, _ = probe_node_models(target_node, timeout=1.5)
                        if node_ok:
                            due_entries.append((ucfg, task, False))
                    continue
                sig = (uid, task.id, minute_key)
                if sig in self._ran_keys:
                    continue
                if cron_matches(task.schedule_expr, current):
                    self._ran_keys.add(sig)
                    due_entries.append((ucfg, task, False))
                    if task.schedule_expr.strip().startswith("@once "):
                        toggle_scheduled_task(ucfg, task.id, False)

        # Evaluate unassigned global central-server tasks (run across all nodes)
        if self._is_central_server():
            g_current = now or now_for_scheduler(self.config)
            g_minute_key = g_current.strftime("%Y-%m-%d %H:%M")
            active_minute_keys.add(g_minute_key)
            for gtask in list_scheduled_tasks(self.config, is_global=True):
                if not gtask.enabled:
                    continue
                if gtask.last_status == "running" or gtask.last_run_at == g_minute_key:
                    continue
                if gtask.last_status == "waiting_node":
                    nodes_all = _collect_all_enabled_central_nodes(self.config)
                    if any(probe_node_models(nd, timeout=1.5)[0] for _, _, _, nd in nodes_all):
                        due_entries.append((self.config, gtask, True))
                    continue
                gsig = ("__global__", gtask.id, g_minute_key)
                if gsig in self._ran_keys:
                    continue
                if cron_matches(gtask.schedule_expr, g_current):
                    self._ran_keys.add(gsig)
                    due_entries.append((self.config, gtask, True))
                    if gtask.schedule_expr.strip().startswith("@once "):
                        toggle_scheduled_task(self.config, gtask.id, False, is_global=True)

        if not due_entries:
            return []

        loaded = detect_loaded_router_models(self.config) if len(due_entries) > 1 else set()
        meta_by_key = {id(t): (ucfg, is_glob) for ucfg, t, is_glob in due_entries}
        ordered = order_tasks_by_model([t for _cfg, t, _g in due_entries], loaded_models=loaded)

        enqueued: list[tuple[AppConfig, int, bool, tuple[str, int, bool]]] = []
        triggered: list[int] = []
        with self._queue_lock:
            for t in ordered:
                t_cfg, is_glob = meta_by_key[id(t)]
                flight_key = (
                    "__global__" if is_glob else str(t_cfg.config_file.parent),
                    t.id,
                    is_glob,
                )
                if flight_key in self._in_flight:
                    continue
                self._in_flight.add(flight_key)
                enqueued.append((t_cfg, t.id, is_glob, flight_key))
                triggered.append(t.id)
            if enqueued:
                self._pending_items.extend(enqueued)
                if self._drain_thread is None or not self._drain_thread.is_alive():
                    self._drain_thread = threading.Thread(
                        target=self._drain_queue, name="llmctl-sched-queue", daemon=True
                    )
                    self._drain_thread.start()

        # Keep memory bounded
        if len(self._ran_keys) > 200:
            self._ran_keys = {k for k in self._ran_keys if k[2] in active_minute_keys}
        return triggered

    def _drain_queue(self) -> None:
        while not self._stop.is_set():
            with self._queue_lock:
                if not self._pending_items:
                    return
                task_cfg, task_id, is_global, flight_key = self._pending_items.pop(0)
            if self.max_concurrent == 1:
                try:
                    self._safe_run_for_config(task_cfg, task_id, is_global=is_global)
                finally:
                    with self._queue_lock:
                        self._in_flight.discard(flight_key)
            else:
                self._sem.acquire()
                threading.Thread(
                    target=self._run_and_release,
                    args=(task_cfg, task_id, is_global, flight_key),
                    daemon=True,
                ).start()

    def _run_and_release(
        self,
        task_cfg: AppConfig,
        task_id: int,
        is_global: bool = False,
        flight_key: tuple[str, int, bool] | None = None,
    ) -> None:
        try:
            self._safe_run_for_config(task_cfg, task_id, is_global=is_global)
        finally:
            if flight_key is not None:
                with self._queue_lock:
                    self._in_flight.discard(flight_key)
            self._sem.release()

    def _safe_run_for_config(
        self, task_cfg: AppConfig, task_id: int, *, is_global: bool = False
    ) -> None:
        if is_global:
            with contextlib.suppress(Exception):
                execute_global_scheduled_task(self.config, task_id, wait_for_idle_s=60.0)
            return
        if task_cfg is self.config:
            self._safe_run(task_id)
            return
        with contextlib.suppress(Exception):
            execute_scheduled_task(task_cfg, task_id, wait_for_idle_s=60.0)

    def _safe_run(self, task_id: int) -> None:
        with contextlib.suppress(Exception):
            execute_scheduled_task(self.config, task_id, wait_for_idle_s=60.0)

    def _loop(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(Exception):
                self.tick()
            self._stop.wait(self.poll_interval_s)
