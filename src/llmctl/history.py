"""Zero-dependency SQLite prompt & benchmark history store (`llmctl history`)."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import uuid
from collections.abc import Generator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.i18n import tr
from llmctl.ui import Console

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    alias TEXT NOT NULL,
    prompt TEXT NOT NULL,
    response TEXT NOT NULL,
    tokens INTEGER NOT NULL DEFAULT 0,
    tps REAL NOT NULL DEFAULT 0.0,
    elapsed_s REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS bench_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    alias TEXT NOT NULL,
    runs INTEGER NOT NULL,
    max_tokens INTEGER NOT NULL,
    prompt_tokens INTEGER,
    ttft_s REAL NOT NULL,
    prompt_tps REAL NOT NULL,
    gen_tps REAL NOT NULL,
    vram_used_gb REAL
);

CREATE TABLE IF NOT EXISTS research_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    alias TEXT NOT NULL,
    topic TEXT NOT NULL,
    depth TEXT NOT NULL,
    rigor_level INTEGER NOT NULL DEFAULT 3,
    provider TEXT NOT NULL,
    attachments_json TEXT NOT NULL DEFAULT '[]',
    plan_json TEXT NOT NULL,
    sources_json TEXT NOT NULL,
    report_md TEXT NOT NULL,
    elapsed_s REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS web_conversations (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    title TEXT NOT NULL,
    model TEXT NOT NULL,
    messages_json TEXT NOT NULL DEFAULT '[]'
);
"""

CONVERSATION_RETENTION_DAYS = 90


@dataclass
class ChatHistoryEntry:
    """One recorded chat prompt/response turn."""

    id: int
    created_at: str
    alias: str
    prompt: str
    response: str
    tokens: int
    tps: float
    elapsed_s: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class BenchHistoryEntry:
    """One recorded benchmark run for regression tracking."""

    id: int
    created_at: str
    alias: str
    runs: int
    max_tokens: int
    prompt_tokens: int | None
    ttft_s: float
    prompt_tps: float
    gen_tps: float
    vram_used_gb: float | None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class ResearchHistoryEntry:
    """One recorded Deep Research report stored in SQLite."""

    id: int
    created_at: str
    alias: str
    topic: str
    depth: str
    rigor_level: int
    provider: str
    attachments_json: str
    plan_json: str
    sources_json: str
    report_md: str
    elapsed_s: float

    def to_dict(self, *, include_report: bool = True) -> dict[str, object]:
        data = asdict(self)
        if not include_report:
            data["report_md"] = self.report_md[:240]
        return data


@dataclass
class WebConversation:
    """One persistent multi-turn Web UI chat conversation (auto-pruned after 90 days)."""

    id: str
    created_at: str
    updated_at: str
    title: str
    model: str
    messages: list[dict[str, Any]]

    def to_dict(self, *, include_messages: bool = True) -> dict[str, object]:
        data: dict[str, object] = {
            "id": self.id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "title": self.title,
            "model": self.model,
            "message_count": len(self.messages),
        }
        if include_messages:
            data["messages"] = self.messages
        return data


def history_db_path(config: AppConfig) -> Path:
    return config.state_dir / "history.db"


def history_enabled() -> bool:
    return os.environ.get("LLMCTL_NO_HISTORY", "").strip().lower() not in {"1", "true", "yes"}


@contextlib.contextmanager
def _connect(db_path: Path) -> Generator[sqlite3.Connection, None, None]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    existed = db_path.exists()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(_SCHEMA)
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


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def record_chat_turn(
    config: AppConfig,
    *,
    alias: str,
    prompt: str,
    response: str,
    tokens: int = 0,
    tps: float = 0.0,
    elapsed_s: float = 0.0,
) -> None:
    """Persist one chat turn in `<state_dir>/history.db` (best-effort)."""
    if not history_enabled():
        return
    try:
        with _connect(history_db_path(config)) as conn:
            conn.execute(
                "INSERT INTO chat_history "
                "(created_at, alias, prompt, response, tokens, tps, elapsed_s) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (_utc_now(), alias, prompt, response, int(tokens), float(tps), float(elapsed_s)),
            )
    except (sqlite3.Error, OSError):
        pass


def record_bench_result(
    config: AppConfig,
    *,
    alias: str,
    runs: int,
    max_tokens: int,
    prompt_tokens: int | None,
    ttft_s: float,
    prompt_tps: float,
    gen_tps: float,
    vram_used_gb: float | None,
) -> None:
    """Persist one benchmark measurement for longitudinal regression comparison."""
    if not history_enabled():
        return
    try:
        with _connect(history_db_path(config)) as conn:
            conn.execute(
                "INSERT INTO bench_history "
                "(created_at, alias, runs, max_tokens, prompt_tokens, "
                "ttft_s, prompt_tps, gen_tps, vram_used_gb) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    _utc_now(),
                    alias,
                    int(runs),
                    int(max_tokens),
                    prompt_tokens,
                    float(ttft_s),
                    float(prompt_tps),
                    float(gen_tps),
                    vram_used_gb,
                ),
            )
    except (sqlite3.Error, OSError):
        pass


def get_previous_bench(config: AppConfig, alias: str) -> BenchHistoryEntry | None:
    """Return the most recent prior benchmark entry for *alias*, or None."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return None
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                "SELECT id, created_at, alias, runs, max_tokens, prompt_tokens, "
                "ttft_s, prompt_tps, gen_tps, vram_used_gb "
                "FROM bench_history WHERE alias = ? ORDER BY id DESC LIMIT 1",
                (alias,),
            ).fetchone()
    except (sqlite3.Error, OSError):
        return None
    if not row:
        return None
    return BenchHistoryEntry(*row)


def query_chat_history(
    config: AppConfig,
    *,
    limit: int = 20,
    alias: str | None = None,
    search: str | None = None,
) -> list[ChatHistoryEntry]:
    """Query recent chat history entries with optional model and substring filters."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return []
    like = f"%{search}%" if search else None
    try:
        with _connect(db_path) as conn:
            rows = conn.execute(
                "SELECT id, created_at, alias, prompt, response, tokens, tps, elapsed_s "
                "FROM chat_history "
                "WHERE (? IS NULL OR alias = ?) "
                "AND (? IS NULL OR prompt LIKE ? OR response LIKE ?) "
                "ORDER BY id DESC LIMIT ?",
                (alias, alias, like, like, like, max(1, int(limit))),
            ).fetchall()
    except (sqlite3.Error, OSError):
        return []
    return [ChatHistoryEntry(*r) for r in rows]


def query_bench_history(
    config: AppConfig,
    *,
    limit: int = 20,
    alias: str | None = None,
) -> list[BenchHistoryEntry]:
    """Query recent benchmark runs stored in SQLite."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return []
    try:
        with _connect(db_path) as conn:
            rows = conn.execute(
                "SELECT id, created_at, alias, runs, max_tokens, prompt_tokens, "
                "ttft_s, prompt_tps, gen_tps, vram_used_gb "
                "FROM bench_history "
                "WHERE (? IS NULL OR alias = ?) "
                "ORDER BY id DESC LIMIT ?",
                (alias, alias, max(1, int(limit))),
            ).fetchall()
    except (sqlite3.Error, OSError):
        return []
    return [BenchHistoryEntry(*r) for r in rows]


def record_research_report(
    config: AppConfig,
    *,
    alias: str,
    topic: str,
    depth: str,
    rigor_level: int,
    provider: str,
    attachments_json: str,
    plan_json: str,
    sources_json: str,
    report_md: str,
    elapsed_s: float = 0.0,
) -> int | None:
    """Persist one Deep Research report in history.db and return its row id."""
    if not history_enabled():
        return None
    try:
        with _connect(history_db_path(config)) as conn:
            cur = conn.execute(
                "INSERT INTO research_history "
                "(created_at, alias, topic, depth, rigor_level, provider, "
                "attachments_json, plan_json, sources_json, report_md, elapsed_s) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    _utc_now(),
                    alias,
                    topic,
                    depth,
                    int(rigor_level),
                    provider,
                    attachments_json,
                    plan_json,
                    sources_json,
                    report_md,
                    float(elapsed_s),
                ),
            )
            return int(cur.lastrowid) if cur.lastrowid is not None else None
    except (sqlite3.Error, OSError):
        return None


def list_research_reports(
    config: AppConfig,
    *,
    limit: int = 25,
    offset: int = 0,
    alias: str | None = None,
    search: str | None = None,
) -> list[ResearchHistoryEntry]:
    """Query saved Deep Research reports ordered newest first."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return []
    like = f"%{search.strip()}%" if (search and search.strip()) else None
    try:
        with _connect(db_path) as conn:
            rows = conn.execute(
                "SELECT id, created_at, alias, topic, depth, rigor_level, provider, "
                "attachments_json, plan_json, sources_json, report_md, elapsed_s "
                "FROM research_history "
                "WHERE (? IS NULL OR alias = ?) "
                "AND (? IS NULL OR topic LIKE ? OR report_md LIKE ?) "
                "ORDER BY id DESC LIMIT ? OFFSET ?",
                (alias, alias, like, like, like, max(1, int(limit)), max(0, int(offset))),
            ).fetchall()
    except (sqlite3.Error, OSError):
        return []
    return [ResearchHistoryEntry(*r) for r in rows]


def count_research_reports(
    config: AppConfig,
    *,
    alias: str | None = None,
    search: str | None = None,
) -> int:
    """Count matching saved Deep Research reports in SQLite."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return 0
    like = f"%{search.strip()}%" if (search and search.strip()) else None
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM research_history "
                "WHERE (? IS NULL OR alias = ?) "
                "AND (? IS NULL OR topic LIKE ? OR report_md LIKE ?)",
                (alias, alias, like, like, like),
            ).fetchone()
            return int(row[0]) if row else 0
    except (sqlite3.Error, OSError):
        return 0


def get_research_report(config: AppConfig, report_id: int) -> ResearchHistoryEntry | None:
    """Fetch a single saved Deep Research report by numeric id."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return None
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                "SELECT id, created_at, alias, topic, depth, rigor_level, provider, "
                "attachments_json, plan_json, sources_json, report_md, elapsed_s "
                "FROM research_history WHERE id = ?",
                (int(report_id),),
            ).fetchone()
    except (sqlite3.Error, OSError):
        return None
    return ResearchHistoryEntry(*row) if row else None


def delete_research_report(config: AppConfig, report_id: int) -> bool:
    """Delete a saved Deep Research report by id."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return False
    try:
        with _connect(db_path) as conn:
            cur = conn.execute("DELETE FROM research_history WHERE id = ?", (int(report_id),))
            return cur.rowcount > 0
    except (sqlite3.Error, OSError):
        return False


def prune_old_web_conversations(
    config: AppConfig, *, retention_days: int = CONVERSATION_RETENTION_DAYS
) -> int:
    """Delete persistent Web UI conversations older than *retention_days* (default: 90)."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return 0
    cutoff = (datetime.now(UTC) - timedelta(days=max(1, int(retention_days)))).isoformat(
        timespec="seconds"
    )
    try:
        with _connect(db_path) as conn:
            cur = conn.execute("DELETE FROM web_conversations WHERE updated_at < ?", (cutoff,))
            return max(0, int(cur.rowcount))
    except (sqlite3.Error, OSError):
        return 0


def _decode_conv_messages(raw_json: str) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError:
        return []
    return [m for m in parsed if isinstance(m, dict)] if isinstance(parsed, list) else []


def save_web_conversation(
    config: AppConfig,
    *,
    conv_id: str | None = None,
    title: str,
    model: str,
    messages: list[dict[str, Any]],
    retention_days: int = CONVERSATION_RETENTION_DAYS,
) -> WebConversation:
    """Create or update a persistent Web UI conversation and enforce 90-day retention."""
    cid = (conv_id or "").strip() or uuid.uuid4().hex[:12]
    now_iso = _utc_now()
    clean_title = title.strip()[:120] or "Conversación"
    clean_msgs = [
        {
            "role": str(m.get("role") or "user"),
            "content": str(m.get("content") or ""),
            **({"thinking": str(m["thinking"])} if m.get("thinking") else {}),
            **({"model": str(m["model"])} if m.get("model") else {}),
        }
        for m in messages
        if isinstance(m, dict)
    ]
    payload = json.dumps(clean_msgs, ensure_ascii=False)
    cutoff = (datetime.now(UTC) - timedelta(days=max(1, int(retention_days)))).isoformat(
        timespec="seconds"
    )
    with _connect(history_db_path(config)) as conn:
        conn.execute("DELETE FROM web_conversations WHERE updated_at < ?", (cutoff,))
        row = conn.execute(
            "SELECT created_at FROM web_conversations WHERE id = ?", (cid,)
        ).fetchone()
        created_at = str(row[0]) if row else now_iso
        conn.execute(
            "INSERT INTO web_conversations "
            "(id, created_at, updated_at, title, model, messages_json) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "updated_at = excluded.updated_at, "
            "title = excluded.title, "
            "model = excluded.model, "
            "messages_json = excluded.messages_json",
            (cid, created_at, now_iso, clean_title, model.strip(), payload),
        )
    return WebConversation(
        id=cid,
        created_at=created_at,
        updated_at=now_iso,
        title=clean_title,
        model=model.strip(),
        messages=clean_msgs,
    )


def list_web_conversations(
    config: AppConfig,
    *,
    limit: int = 80,
    offset: int = 0,
    search: str | None = None,
    retention_days: int = CONVERSATION_RETENTION_DAYS,
) -> list[WebConversation]:
    """List persistent Web UI conversations (newest first), pruning entries > 90 days old."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return []
    prune_old_web_conversations(config, retention_days=retention_days)
    like = f"%{search.strip()}%" if (search and search.strip()) else None
    try:
        with _connect(db_path) as conn:
            rows = conn.execute(
                "SELECT id, created_at, updated_at, title, model, messages_json "
                "FROM web_conversations "
                "WHERE (? IS NULL OR title LIKE ? OR messages_json LIKE ?) "
                "ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                (like, like, like, max(1, int(limit)), max(0, int(offset))),
            ).fetchall()
    except (sqlite3.Error, OSError):
        return []
    return [
        WebConversation(
            id=str(r[0]),
            created_at=str(r[1]),
            updated_at=str(r[2]),
            title=str(r[3]),
            model=str(r[4]),
            messages=_decode_conv_messages(str(r[5])),
        )
        for r in rows
    ]


def count_web_conversations(
    config: AppConfig,
    *,
    search: str | None = None,
    retention_days: int = CONVERSATION_RETENTION_DAYS,
) -> int:
    """Count persistent Web UI conversations after enforcing 90-day retention."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return 0
    prune_old_web_conversations(config, retention_days=retention_days)
    like = f"%{search.strip()}%" if (search and search.strip()) else None
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM web_conversations "
                "WHERE (? IS NULL OR title LIKE ? OR messages_json LIKE ?)",
                (like, like, like),
            ).fetchone()
            return int(row[0]) if row else 0
    except (sqlite3.Error, OSError):
        return 0


def get_web_conversation(config: AppConfig, conv_id: str) -> WebConversation | None:
    """Fetch one persistent Web UI conversation by id."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return None
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                "SELECT id, created_at, updated_at, title, model, messages_json "
                "FROM web_conversations WHERE id = ?",
                (conv_id.strip(),),
            ).fetchone()
    except (sqlite3.Error, OSError):
        return None
    if not row:
        return None
    return WebConversation(
        id=str(row[0]),
        created_at=str(row[1]),
        updated_at=str(row[2]),
        title=str(row[3]),
        model=str(row[4]),
        messages=_decode_conv_messages(str(row[5])),
    )


def delete_web_conversation(config: AppConfig, conv_id: str) -> bool:
    """Delete one persistent Web UI conversation by id."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return False
    try:
        with _connect(db_path) as conn:
            cur = conn.execute("DELETE FROM web_conversations WHERE id = ?", (conv_id.strip(),))
            return cur.rowcount > 0
    except (sqlite3.Error, OSError):
        return False


def clear_history(config: AppConfig) -> bool:
    """Delete the local history database if present."""
    db_path = history_db_path(config)
    if db_path.is_file():
        db_path.unlink()
        return True
    return False


def run_history(
    config: AppConfig,
    console: Console,
    *,
    limit: int = 20,
    alias: str | None = None,
    search: str | None = None,
    show_bench: bool = False,
    clear: bool = False,
) -> int:
    """CLI handler for `llmctl history`."""
    if clear:
        removed = clear_history(config)
        if console.json_mode:
            console.emit_json({"cleared": removed, "db": str(history_db_path(config))})
        else:
            console.ok(
                tr("Historial eliminado.", "History cleared.")
                if removed
                else tr("No había historial guardado.", "No history database found.")
            )
        return 0

    if show_bench:
        entries = query_bench_history(config, limit=limit, alias=alias)
        if console.json_mode:
            console.emit_json({"benchmarks": [e.to_dict() for e in entries]})
            return 0
        if not entries:
            console.info(tr("No hay benchmarks registrados aún.", "No benchmark history yet."))
            return 0
        console.header(tr("Historial de benchmarks", "Benchmark history"))
        rows = [
            [
                e.created_at[:16].replace("T", " "),
                e.alias,
                f"{e.ttft_s:.2f}s",
                f"{e.prompt_tps:.1f}",
                f"{e.gen_tps:.1f}",
                f"{e.vram_used_gb:.2f} GiB" if e.vram_used_gb is not None else "N/A",
            ]
            for e in entries
        ]
        console.print_table(["DATE (UTC)", "ALIAS", "TTFT", "PROMPT t/s", "GEN t/s", "VRAM"], rows)
        return 0

    chats = query_chat_history(config, limit=limit, alias=alias, search=search)
    if console.json_mode:
        console.emit_json({"chats": [c.to_dict() for c in chats]})
        return 0
    if not chats:
        console.info(tr("No hay historial de chat todavía.", "No chat history recorded yet."))
        return 0

    console.header(tr("Historial local de chat", "Local chat history"))
    rows = [
        [
            str(c.id),
            c.created_at[:16].replace("T", " "),
            c.alias,
            c.prompt.replace("\n", " ")[:44],
            f"{c.tps:.1f} t/s" if c.tps > 0 else f"{c.tokens} tok",
        ]
        for c in chats
    ]
    console.print_table(["ID", "DATE (UTC)", "MODEL", "PROMPT", "SPEED"], rows)
    return 0
