"""Zero-dependency SQLite store, cron parser, clock settings, and CRUD for scheduled tasks.

Extracted from `scheduler.py` so modules needing schedule persistence (`assistant_tools`,
`privacy`) do not import the execution runner, keeping the module import graph acyclic.
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import threading
from collections.abc import Generator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from datetime import timezone as dt_timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from llmctl.config import AppConfig, parse_rigor_level
from llmctl.history import history_db_path
from llmctl.i18n import tr
from llmctl.sqlite_store import open_sqlite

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
VALID_TASK_SCOPES = frozenset({"user", "users", "global"})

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
    target_user TEXT NOT NULL DEFAULT '',
    stop_condition TEXT NOT NULL DEFAULT '',
    stop_triggered_reason TEXT NOT NULL DEFAULT '',
    target_users TEXT NOT NULL DEFAULT '[]',
    target_teams TEXT NOT NULL DEFAULT '[]'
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
    stop_condition: str = ""
    stop_triggered_reason: str = ""
    target_users: list[str] = field(default_factory=list)
    target_teams: list[str] = field(default_factory=list)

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
_INIT_SCHED_DBS: dict[tuple[str, int], None] = {}


def _init_schedules_db(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHED_SCHEMA)
    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(scheduled_tasks)").fetchall()}
    if "max_runs" not in cols:
        conn.execute(
            f"ALTER TABLE scheduled_tasks ADD COLUMN max_runs INTEGER NOT NULL "
            f"DEFAULT {DEFAULT_MAX_RUNS_PER_TASK}"
        )
    if "offline_policy" not in cols:
        conn.execute(
            "ALTER TABLE scheduled_tasks ADD COLUMN offline_policy TEXT NOT NULL DEFAULT 'fallback'"
        )
    if "fallback_model" not in cols:
        conn.execute(
            "ALTER TABLE scheduled_tasks ADD COLUMN fallback_model TEXT NOT NULL DEFAULT ''"
        )
    if "timeout_s" not in cols:
        conn.execute("ALTER TABLE scheduled_tasks ADD COLUMN timeout_s INTEGER NOT NULL DEFAULT 0")
    if "scope" not in cols:
        conn.execute("ALTER TABLE scheduled_tasks ADD COLUMN scope TEXT NOT NULL DEFAULT 'user'")
    if "target_user" not in cols:
        conn.execute("ALTER TABLE scheduled_tasks ADD COLUMN target_user TEXT NOT NULL DEFAULT ''")
    if "stop_condition" not in cols:
        conn.execute(
            "ALTER TABLE scheduled_tasks ADD COLUMN stop_condition TEXT NOT NULL DEFAULT ''"
        )
    if "stop_triggered_reason" not in cols:
        conn.execute(
            "ALTER TABLE scheduled_tasks ADD COLUMN stop_triggered_reason TEXT NOT NULL DEFAULT ''"
        )
    if "target_users" not in cols:
        conn.execute(
            "ALTER TABLE scheduled_tasks ADD COLUMN target_users TEXT NOT NULL DEFAULT '[]'"
        )
    if "target_teams" not in cols:
        conn.execute(
            "ALTER TABLE scheduled_tasks ADD COLUMN target_teams TEXT NOT NULL DEFAULT '[]'"
        )


@contextlib.contextmanager
def _connect(db_path: Path) -> Generator[sqlite3.Connection, None, None]:
    with open_sqlite(
        db_path,
        init_fn=_init_schedules_db,
        cache=_INIT_SCHED_DBS,
        lock=_INIT_SCHED_LOCK,
    ) as (conn, _meta):
        yield conn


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
    "offline_policy, fallback_model, timeout_s, scope, target_user, "
    "stop_condition, stop_triggered_reason, target_users, target_teams"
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


def _parse_json_str_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            items = parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            items = []
    else:
        items = []
    out: list[str] = []
    for it in items:
        s = str(it).strip()
        if s and s not in out:
            out.append(s)
    return out


def _row_to_task(row: tuple[Any, ...]) -> ScheduledTask:
    raw_pol = str(row[15]).strip().lower() if len(row) > 15 and row[15] is not None else "fallback"
    pol = raw_pol if raw_pol in VALID_OFFLINE_POLICIES else "fallback"
    fb = str(row[16]).strip() if len(row) > 16 and row[16] is not None else ""
    t_out = _sanitize_task_timeout_s(int(row[17])) if len(row) > 17 and row[17] is not None else 0
    raw_scope = str(row[18]).strip().lower() if len(row) > 18 and row[18] is not None else "user"
    scope = raw_scope if raw_scope in VALID_TASK_SCOPES else "user"
    target_user = str(row[19]).strip() if len(row) > 19 and row[19] is not None else ""
    stop_cond = str(row[20]).strip() if len(row) > 20 and row[20] is not None else ""
    stop_reason = str(row[21]).strip() if len(row) > 21 and row[21] is not None else ""
    target_users = _parse_json_str_list(row[22]) if len(row) > 22 else []
    target_teams = _parse_json_str_list(row[23]) if len(row) > 23 else []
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
        stop_condition=stop_cond,
        stop_triggered_reason=stop_reason,
        target_users=target_users,
        target_teams=target_teams,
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
    stop_condition: str = "",
    target_users: list[str] | None = None,
    target_teams: list[str] | None = None,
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
    clean_stop_cond = (stop_condition or "").strip()[:500]
    clean_target_users = _parse_json_str_list(target_users)
    clean_target_teams = _parse_json_str_list(target_teams)
    raw_scope = scope.strip().lower()
    if raw_scope == "users" or clean_target_users or clean_target_teams:
        eff_scope = "users"
        use_global = True
        eff_target_user = ""
    elif bool(is_global) or raw_scope == "global":
        eff_scope = "global"
        use_global = True
        eff_target_user = ""
    else:
        eff_scope = "user"
        use_global = False
        eff_target_user = target_user.strip()
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with _connect(_ensure_schedules_db(config, is_global=use_global)) as conn:
        cur = conn.execute(
            "INSERT INTO scheduled_tasks "
            "(created_at, title, prompt, schedule_expr, schedule_label, mode, model, "
            "rigor_level, depth, enabled, max_runs, offline_policy, fallback_model, timeout_s, "
            "scope, target_user, stop_condition, stop_triggered_reason, "
            "target_users, target_teams) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?)",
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
                clean_stop_cond,
                json.dumps(clean_target_users, ensure_ascii=False),
                json.dumps(clean_target_teams, ensure_ascii=False),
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
    stop_condition: str | None = None,
    target_users: list[str] | None = None,
    target_teams: list[str] | None = None,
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
    next_stop_cond = (
        stop_condition.strip()[:500] if stop_condition is not None else existing.stop_condition
    )
    next_stop_reason = (
        "" if (enabled is True or stop_condition is not None) else existing.stop_triggered_reason
    )
    next_target_users = (
        _parse_json_str_list(target_users) if target_users is not None else existing.target_users
    )
    next_target_teams = (
        _parse_json_str_list(target_teams) if target_teams is not None else existing.target_teams
    )

    with _connect(_ensure_schedules_db(config, is_global=is_global)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET title = ?, prompt = ?, schedule_expr = ?, "
            "schedule_label = ?, model = ?, max_runs = ?, offline_policy = ?, "
            "fallback_model = ?, enabled = ?, timeout_s = ?, stop_condition = ?, "
            "stop_triggered_reason = ?, target_users = ?, target_teams = ? WHERE id = ?",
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
                next_stop_cond,
                next_stop_reason,
                json.dumps(next_target_users, ensure_ascii=False),
                json.dumps(next_target_teams, ensure_ascii=False),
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
    if not from_global:
        with contextlib.suppress(Exception):
            from llmctl.tombstones import record_tombstone

            record_tombstone(src_cfg, "schedules", existing.title)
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
