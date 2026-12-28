"""Zero-dependency SQLite prompt & benchmark history store (`llmctl history`)."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import uuid
from collections.abc import Generator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.i18n import tr
from llmctl.sqlite_store import invalidate_sqlite_cache, open_sqlite, unlink_sqlite_sidecars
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
    messages_json TEXT NOT NULL DEFAULT '[]',
    project_id TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    instructions TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '#6ea8fe'
);

CREATE TABLE IF NOT EXISTS conversation_summaries (
    conv_id TEXT PRIMARY KEY,
    updated_at TEXT NOT NULL,
    compacted_count INTEGER NOT NULL DEFAULT 0,
    summary_text TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS project_files (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    filename TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    char_count INTEGER NOT NULL DEFAULT 0,
    content TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_project_files_proj ON project_files (project_id);
CREATE INDEX IF NOT EXISTS idx_web_conv_proj_updated
    ON web_conversations (project_id, updated_at DESC);
"""

CONVERSATION_RETENTION_DAYS = 90


@dataclass
class ProjectFile:
    """One persistent document attached to an isolated project (indexed into local RAG)."""

    id: str
    project_id: str
    created_at: str
    filename: str
    size_bytes: int
    char_count: int
    content: str = ""

    def to_dict(self, *, include_content: bool = False) -> dict[str, object]:
        data: dict[str, object] = {
            "id": self.id,
            "project_id": self.project_id,
            "created_at": self.created_at,
            "filename": self.filename,
            "size_bytes": self.size_bytes,
            "char_count": self.char_count,
        }
        if include_content:
            data["content"] = self.content
        return data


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
    project_id: str = ""

    def to_dict(self, *, include_messages: bool = True) -> dict[str, object]:
        data: dict[str, object] = {
            "id": self.id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "title": self.title,
            "model": self.model,
            "project_id": self.project_id,
            "message_count": len(self.messages),
        }
        if include_messages:
            data["messages"] = self.messages
        return data


@dataclass
class Project:
    """Isolated project workspace grouping conversations with shared intra-project context."""

    id: str
    created_at: str
    updated_at: str
    name: str
    description: str = ""
    instructions: str = ""
    color: str = "#6ea8fe"
    conversation_count: int = 0

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def history_db_path(config: AppConfig) -> Path:
    return config.state_dir / "history.db"


def history_enabled() -> bool:
    return os.environ.get("LLMCTL_NO_HISTORY", "").strip().lower() not in {"1", "true", "yes"}


_INIT_HISTORY_LOCK = threading.Lock()
_INIT_HISTORY_DBS: dict[tuple[str, int], None] = {}


def _unlink_sqlite_sidecars(db_path: Path) -> None:
    unlink_sqlite_sidecars(db_path)


def _init_history_db(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    # Idempotent migration for existing history.db files missing project_id
    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(web_conversations)").fetchall()}
    if "project_id" not in cols:
        conn.execute("ALTER TABLE web_conversations ADD COLUMN project_id TEXT NOT NULL DEFAULT ''")


@contextlib.contextmanager
def _connect(db_path: Path) -> Generator[sqlite3.Connection, None, None]:
    with open_sqlite(
        db_path,
        init_fn=_init_history_db,
        cache=_INIT_HISTORY_DBS,
        lock=_INIT_HISTORY_LOCK,
    ) as (conn, _meta):
        yield conn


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
            cur = conn.execute(
                "DELETE FROM web_conversations WHERE updated_at < ? AND project_id = ''",
                (cutoff,),
            )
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
    project_id: str = "",
    retention_days: int = CONVERSATION_RETENTION_DAYS,
    created_at: str | None = None,
    updated_at: str | None = None,
) -> WebConversation:
    """Create or update a persistent Web UI conversation and enforce 90-day retention."""
    cid = (conv_id or "").strip() or uuid.uuid4().hex[:12]
    clean_pid = (project_id or "").strip()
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
    req_created = (created_at or "").strip()
    req_updated = (updated_at or "").strip()
    with _connect(history_db_path(config)) as conn:
        conn.execute(
            "DELETE FROM web_conversations WHERE updated_at < ? AND project_id = ''", (cutoff,)
        )
        row = conn.execute(
            "SELECT created_at, project_id, messages_json FROM web_conversations WHERE id = ?",
            (cid,),
        ).fetchone()
        existing_created = str(row[0]) if row and row[0] else ""
        if req_created and existing_created:
            eff_created = min(existing_created, req_created)
        else:
            eff_created = req_created or existing_created or now_iso
        eff_updated = req_updated or now_iso
        effective_pid = clean_pid if clean_pid else (str(row[1]) if row else "")
        if row is not None:
            try:
                prev_raw = json.loads(str(row[2] or "[]"))
                prev_msgs = prev_raw if isinstance(prev_raw, list) else []
            except json.JSONDecodeError:
                prev_msgs = []
            is_strict_append = len(clean_msgs) >= len(prev_msgs) and all(
                isinstance(prev_msgs[i], dict)
                and clean_msgs[i].get("role") == str(prev_msgs[i].get("role") or "user")
                and clean_msgs[i].get("content") == str(prev_msgs[i].get("content") or "")
                for i in range(len(prev_msgs))
            )
            if not is_strict_append:
                conn.execute("DELETE FROM conversation_summaries WHERE conv_id = ?", (cid,))
        conn.execute(
            "INSERT INTO web_conversations "
            "(id, created_at, updated_at, title, model, messages_json, project_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "created_at = excluded.created_at, "
            "updated_at = excluded.updated_at, "
            "title = excluded.title, "
            "model = excluded.model, "
            "messages_json = excluded.messages_json, "
            "project_id = excluded.project_id",
            (cid, eff_created, eff_updated, clean_title, model.strip(), payload, effective_pid),
        )
        if effective_pid:
            conn.execute(
                "UPDATE projects SET updated_at = ? WHERE id = ?", (now_iso, effective_pid)
            )
    if clean_msgs:
        with contextlib.suppress(Exception):
            from llmctl.rag import index_document

            conv_text = "\n\n".join(
                f"{str(m.get('role') or 'user').upper()}: {str(m.get('content') or '').strip()}"
                for m in clean_msgs
                if str(m.get("content") or "").strip()
            )
            if conv_text:
                index_document(
                    config,
                    project_id=effective_pid,
                    source_type="conversation",
                    source_id=cid,
                    title=clean_title,
                    text=conv_text,
                )
    return WebConversation(
        id=cid,
        created_at=eff_created,
        updated_at=eff_updated,
        title=clean_title,
        model=model.strip(),
        messages=clean_msgs,
        project_id=effective_pid,
    )


def list_web_conversations(
    config: AppConfig,
    *,
    limit: int = 80,
    offset: int = 0,
    search: str | None = None,
    project_id: str | None = None,
    retention_days: int = CONVERSATION_RETENTION_DAYS,
) -> list[WebConversation]:
    """List persistent Web UI conversations (newest first), optionally scoped by project_id."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return []
    prune_old_web_conversations(config, retention_days=retention_days)
    like = f"%{search.strip()}%" if (search and search.strip()) else None
    try:
        with _connect(db_path) as conn:
            rows = conn.execute(
                "SELECT id, created_at, updated_at, title, model, messages_json, project_id "
                "FROM web_conversations "
                "WHERE (? IS NULL OR project_id = ?) "
                "AND (? IS NULL OR title LIKE ? OR messages_json LIKE ?) "
                "ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                (project_id, project_id, like, like, like, max(1, int(limit)), max(0, int(offset))),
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
            project_id=str(r[6] or ""),
        )
        for r in rows
    ]


def count_web_conversations(
    config: AppConfig,
    *,
    search: str | None = None,
    project_id: str | None = None,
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
                "WHERE (? IS NULL OR project_id = ?) "
                "AND (? IS NULL OR title LIKE ? OR messages_json LIKE ?)",
                (project_id, project_id, like, like, like),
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
                "SELECT id, created_at, updated_at, title, model, messages_json, project_id "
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
        project_id=str(row[6] or ""),
    )


def rename_web_conversation(
    config: AppConfig,
    conv_id: str,
    new_title: str,
) -> WebConversation | None:
    """Rename an existing Web UI conversation and refresh its RAG title metadata."""
    cid = conv_id.strip()
    clean_title = new_title.strip()[:120]
    if not cid or not clean_title:
        raise ValueError(
            tr("El nombre del chat no puede estar vacío.", "Chat title cannot be empty.")
        )
    existing = get_web_conversation(config, cid)
    if existing is None:
        return None
    now_iso = _utc_now()
    with _connect(history_db_path(config)) as conn:
        conn.execute(
            "UPDATE web_conversations SET title = ?, updated_at = ? WHERE id = ?",
            (clean_title, now_iso, cid),
        )
    if existing.messages:
        with contextlib.suppress(Exception):
            from llmctl.rag import index_document

            conv_text = "\n\n".join(
                f"{str(m.get('role') or 'user').upper()}: {str(m.get('content') or '').strip()}"
                for m in existing.messages
                if str(m.get("content") or "").strip()
            )
            if conv_text:
                index_document(
                    config,
                    project_id=existing.project_id,
                    source_type="conversation",
                    source_id=cid,
                    title=clean_title,
                    text=conv_text,
                )
    return WebConversation(
        id=existing.id,
        created_at=existing.created_at,
        updated_at=now_iso,
        title=clean_title,
        model=existing.model,
        messages=existing.messages,
        project_id=existing.project_id,
    )


def move_web_conversation(
    config: AppConfig,
    conv_id: str,
    project_id: str,
) -> WebConversation | None:
    """Move a Web UI conversation to another project (or general chat if `project_id` is empty)."""
    cid = conv_id.strip()
    target_pid = project_id.strip()
    if not cid:
        raise ValueError(tr("ID de conversación inválido.", "Invalid conversation ID."))
    existing = get_web_conversation(config, cid)
    if existing is None:
        return None
    if target_pid and get_project(config, target_pid) is None:
        raise ValueError(tr("El proyecto destino no existe.", "Target project does not exist."))
    now_iso = _utc_now()
    with _connect(history_db_path(config)) as conn:
        conn.execute(
            "UPDATE web_conversations SET project_id = ?, updated_at = ? WHERE id = ?",
            (target_pid, now_iso, cid),
        )
    if existing.messages:
        with contextlib.suppress(Exception):
            from llmctl.rag import index_document

            conv_text = "\n\n".join(
                f"{str(m.get('role') or 'user').upper()}: {str(m.get('content') or '').strip()}"
                for m in existing.messages
                if str(m.get("content") or "").strip()
            )
            if conv_text:
                index_document(
                    config,
                    project_id=target_pid,
                    source_type="conversation",
                    source_id=cid,
                    title=existing.title,
                    text=conv_text,
                )
    return WebConversation(
        id=existing.id,
        created_at=existing.created_at,
        updated_at=now_iso,
        title=existing.title,
        model=existing.model,
        messages=existing.messages,
        project_id=target_pid,
    )


def _extract_search_snippet(text: str, query: str, *, max_len: int = 120) -> str:
    """Return a clean single-line excerpt centered around the first matching query term."""
    flat = " ".join(text.split())
    if not flat:
        return ""
    low = flat.lower()
    terms = [t for t in query.lower().split() if len(t) >= 2]
    pos = -1
    for term in [query.lower().strip(), *terms]:
        if not term:
            continue
        idx = low.find(term)
        if idx != -1:
            pos = idx
            break
    if pos == -1:
        return flat[:max_len] + ("…" if len(flat) > max_len else "")
    half = max_len // 2
    start = max(0, pos - half)
    end = min(len(flat), start + max_len)
    if start > 0:
        space = flat.find(" ", start)
        if space != -1 and space < pos:
            start = space + 1
    snippet = flat[start:end].strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(flat):
        snippet = snippet + "…"
    return snippet


def search_web_conversations_rag(
    config: AppConfig,
    query: str,
    *,
    limit: int = 40,
    offset: int = 0,
    project_id: str | None = None,
    retention_days: int = CONVERSATION_RETENTION_DAYS,
) -> tuple[list[dict[str, object]], int]:
    """Search conversations by title AND content via hybrid local RAG (BM25/RRF) + SQL fallback."""
    clean_q = query.strip()
    if not clean_q:
        convs = list_web_conversations(
            config,
            limit=limit,
            offset=offset,
            project_id=project_id,
            retention_days=retention_days,
        )
        total = count_web_conversations(
            config, project_id=project_id, retention_days=retention_days
        )
        return [c.to_dict(include_messages=False) for c in convs], total

    db_path = history_db_path(config)
    if not db_path.is_file():
        return [], 0
    prune_old_web_conversations(config, retention_days=retention_days)

    ordered_ids: list[str] = []
    meta_by_id: dict[str, tuple[str, str]] = {}  # conv_id -> (match_source, snippet)

    def _register(cid: str, source: str, snippet: str) -> None:
        if not cid:
            return
        if cid not in meta_by_id:
            ordered_ids.append(cid)
            meta_by_id[cid] = (source, snippet)
        elif not meta_by_id[cid][1] and snippet:
            meta_by_id[cid] = (meta_by_id[cid][0], snippet)

    like = f"%{clean_q}%"
    try:
        with _connect(db_path) as conn:
            # 1) Direct title matches (highest priority)
            title_rows = conn.execute(
                "SELECT id FROM web_conversations "
                "WHERE (? IS NULL OR project_id = ?) AND title LIKE ? "
                "ORDER BY updated_at DESC LIMIT 60",
                (project_id, project_id, like),
            ).fetchall()
            for r in title_rows:
                _register(str(r[0]), "title", "")
    except (sqlite3.Error, OSError):
        pass

    # 2) Hybrid local RAG content search across conversations
    with contextlib.suppress(Exception):
        from llmctl.rag import search_rag

        rag_hits = search_rag(
            config,
            clean_q,
            project_id=project_id,
            source_types=("conversation",),
            top_k=max(30, int(limit) * 2),
        )
        for hit in rag_hits:
            snippet = _extract_search_snippet(hit.content, clean_q)
            _register(hit.source_id, "rag", snippet)

    # 3) SQL substring fallback for any unindexed or partial-token matches
    try:
        with _connect(db_path) as conn:
            msg_rows = conn.execute(
                "SELECT id, messages_json FROM web_conversations "
                "WHERE (? IS NULL OR project_id = ?) AND messages_json LIKE ? "
                "ORDER BY updated_at DESC LIMIT 60",
                (project_id, project_id, like),
            ).fetchall()
            for r in msg_rows:
                cid = str(r[0])
                if cid in meta_by_id:
                    continue
                msgs = _decode_conv_messages(str(r[1]))
                snippet = ""
                for m in msgs:
                    content = str(m.get("content") or "")
                    if clean_q.lower() in content.lower():
                        snippet = _extract_search_snippet(content, clean_q)
                        break
                _register(cid, "content", snippet)
    except (sqlite3.Error, OSError):
        pass

    if not ordered_ids:
        return [], 0

    # Fetch metadata for all matched conversations in one query
    conv_map: dict[str, WebConversation] = {}
    try:
        with _connect(db_path) as conn:
            placeholders = ",".join("?" for _ in ordered_ids)
            rows = conn.execute(
                f"SELECT id, created_at, updated_at, title, model, messages_json, project_id "  # noqa: S608
                f"FROM web_conversations WHERE id IN ({placeholders})",
                ordered_ids,
            ).fetchall()
            for r in rows:
                conv = WebConversation(
                    id=str(r[0]),
                    created_at=str(r[1]),
                    updated_at=str(r[2]),
                    title=str(r[3]),
                    model=str(r[4]),
                    messages=_decode_conv_messages(str(r[5])),
                    project_id=str(r[6] or ""),
                )
                if project_id is not None and conv.project_id != project_id:
                    continue
                conv_map[conv.id] = conv
    except (sqlite3.Error, OSError):
        return [], 0

    valid_ids = [cid for cid in ordered_ids if cid in conv_map]
    total = len(valid_ids)
    page_ids = valid_ids[max(0, int(offset)) : max(0, int(offset)) + max(1, int(limit))]
    results: list[dict[str, object]] = []
    for cid in page_ids:
        conv = conv_map[cid]
        source, snippet = meta_by_id[cid]
        item = conv.to_dict(include_messages=False)
        item["match_source"] = source
        if snippet:
            item["match_snippet"] = snippet
        results.append(item)
    return results, total


def create_project(
    config: AppConfig,
    *,
    name: str,
    description: str = "",
    instructions: str = "",
    color: str = "#6ea8fe",
) -> Project:
    """Create a new isolated project workspace."""
    clean_name = name.strip()[:80]
    if not clean_name:
        raise ValueError(tr("El nombre del proyecto es obligatorio.", "Project name is required."))
    clean_color = (
        color.strip()
        if color.strip().startswith("#") and len(color.strip()) in {4, 7}
        else "#6ea8fe"
    )
    pid = uuid.uuid4().hex[:10]
    now = _utc_now()
    with _connect(history_db_path(config)) as conn:
        conn.execute(
            "INSERT INTO projects "
            "(id, created_at, updated_at, name, description, instructions, color) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                pid,
                now,
                now,
                clean_name,
                description.strip()[:300],
                instructions.strip()[:4000],
                clean_color,
            ),
        )
    body_parts = [p for p in (description.strip()[:300], instructions.strip()[:4000]) if p]
    if body_parts:
        with contextlib.suppress(Exception):
            from llmctl.rag import index_document

            index_document(
                config,
                project_id=pid,
                source_type="project_instructions",
                source_id=pid,
                title=f"Instrucciones · {clean_name}",
                text="\n\n".join(body_parts),
            )
    return Project(
        id=pid,
        created_at=now,
        updated_at=now,
        name=clean_name,
        description=description.strip()[:300],
        instructions=instructions.strip()[:4000],
        color=clean_color,
        conversation_count=0,
    )


def update_project(
    config: AppConfig,
    project_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    instructions: str | None = None,
    color: str | None = None,
) -> Project | None:
    """Update an existing project's metadata or custom instructions."""
    existing = get_project(config, project_id)
    if existing is None:
        return None
    new_name = (name.strip()[:80] if name is not None else existing.name) or existing.name
    new_desc = description.strip()[:300] if description is not None else existing.description
    new_inst = instructions.strip()[:4000] if instructions is not None else existing.instructions
    new_color = (
        color.strip()
        if (color is not None and color.strip().startswith("#") and len(color.strip()) in {4, 7})
        else existing.color
    )
    now = _utc_now()
    with _connect(history_db_path(config)) as conn:
        conn.execute(
            "UPDATE projects SET updated_at = ?, name = ?, description = ?, "
            "instructions = ?, color = ? WHERE id = ?",
            (now, new_name, new_desc, new_inst, new_color, existing.id),
        )
    with contextlib.suppress(Exception):
        from llmctl.rag import delete_source_chunks, index_document

        body_parts = [p for p in (new_desc, new_inst) if p.strip()]
        if body_parts:
            index_document(
                config,
                project_id=existing.id,
                source_type="project_instructions",
                source_id=existing.id,
                title=f"Instrucciones · {new_name}",
                text="\n\n".join(body_parts),
            )
        else:
            delete_source_chunks(config, source_type="project_instructions", source_id=existing.id)
    return get_project(config, existing.id)


def list_projects(config: AppConfig) -> list[Project]:
    """List all isolated projects ordered by recent activity with conversation counts."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return []
    try:
        with _connect(db_path) as conn:
            rows = conn.execute(
                "SELECT p.id, p.created_at, p.updated_at, p.name, p.description, "
                "p.instructions, p.color, COUNT(c.id) "
                "FROM projects p "
                "LEFT JOIN web_conversations c ON c.project_id = p.id "
                "GROUP BY p.id "
                "ORDER BY p.updated_at DESC"
            ).fetchall()
    except (sqlite3.Error, OSError):
        return []
    return [
        Project(
            id=str(r[0]),
            created_at=str(r[1]),
            updated_at=str(r[2]),
            name=str(r[3]),
            description=str(r[4] or ""),
            instructions=str(r[5] or ""),
            color=str(r[6] or "#6ea8fe"),
            conversation_count=int(r[7] or 0),
        )
        for r in rows
    ]


def get_project(config: AppConfig, project_id: str) -> Project | None:
    """Fetch a single project by id with its conversation count."""
    db_path = history_db_path(config)
    pid = project_id.strip()
    if not pid or not db_path.is_file():
        return None
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                "SELECT p.id, p.created_at, p.updated_at, p.name, p.description, "
                "p.instructions, p.color, COUNT(c.id) "
                "FROM projects p "
                "LEFT JOIN web_conversations c ON c.project_id = p.id "
                "WHERE p.id = ? GROUP BY p.id",
                (pid,),
            ).fetchone()
    except (sqlite3.Error, OSError):
        return None
    if not row:
        return None
    return Project(
        id=str(row[0]),
        created_at=str(row[1]),
        updated_at=str(row[2]),
        name=str(row[3]),
        description=str(row[4] or ""),
        instructions=str(row[5] or ""),
        color=str(row[6] or "#6ea8fe"),
        conversation_count=int(row[7] or 0),
    )


def delete_project(
    config: AppConfig, project_id: str, *, delete_conversations: bool = True
) -> bool:
    """Delete a project, its isolated conversations, and any memory facts derived from them."""
    db_path = history_db_path(config)
    pid = project_id.strip()
    if not pid or not db_path.is_file():
        return False
    conv_ids: list[str] = []
    try:
        with _connect(db_path) as conn:
            if delete_conversations:
                rows = conn.execute(
                    "SELECT id FROM web_conversations WHERE project_id = ?", (pid,)
                ).fetchall()
                conv_ids = [str(r[0]) for r in rows]
                conn.execute("DELETE FROM web_conversations WHERE project_id = ?", (pid,))
                for cid in conv_ids:
                    conn.execute("DELETE FROM conversation_summaries WHERE conv_id = ?", (cid,))
            else:
                conn.execute(
                    "UPDATE web_conversations SET project_id = '' WHERE project_id = ?", (pid,)
                )
            conn.execute("DELETE FROM project_files WHERE project_id = ?", (pid,))
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (pid,))
            deleted = cur.rowcount > 0
    except (sqlite3.Error, OSError):
        return False
    if deleted:
        with contextlib.suppress(Exception):
            from llmctl.tombstones import record_tombstone

            record_tombstone(config, "projects", pid)
            for cid in conv_ids:
                record_tombstone(config, "conversations", cid)
        with contextlib.suppress(Exception):
            from llmctl.rag import delete_project_chunks

            delete_project_chunks(config, pid)
    if deleted and conv_ids:
        from llmctl.user_context import delete_user_facts_by_conv_ids

        delete_user_facts_by_conv_ids(config, conv_ids)
    return deleted


def add_project_file(
    config: AppConfig,
    project_id: str,
    filename: str,
    content: str,
    *,
    size_bytes: int = 0,
) -> ProjectFile:
    """Persist one extracted document into an isolated project and index it in local RAG."""
    pid = project_id.strip()
    clean_name = Path(filename.strip() or "documento.txt").name[:160]
    clean_text = content.strip()
    if not pid or get_project(config, pid) is None:
        raise KeyError("Proyecto no encontrado.")
    if not clean_text:
        raise ValueError("El documento no contiene texto legible.")

    fid = f"pf_{uuid.uuid4().hex[:12]}"
    now = _utc_now()
    eff_bytes = int(size_bytes) if size_bytes > 0 else len(clean_text.encode("utf-8"))
    with _connect(history_db_path(config)) as conn:
        conn.execute(
            """
            INSERT INTO project_files (id, project_id, created_at, filename, size_bytes, char_count, content)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,  # noqa: E501
            (fid, pid, now, clean_name, eff_bytes, len(clean_text), clean_text),
        )
    with contextlib.suppress(Exception):
        from llmctl.rag import index_document

        index_document(
            config,
            project_id=pid,
            source_type="project_file",
            source_id=fid,
            title=clean_name,
            text=clean_text,
        )
    return ProjectFile(
        id=fid,
        project_id=pid,
        created_at=now,
        filename=clean_name,
        size_bytes=eff_bytes,
        char_count=len(clean_text),
        content=clean_text,
    )


def list_project_files(
    config: AppConfig,
    project_id: str,
    *,
    include_content: bool = False,
) -> list[ProjectFile]:
    """Return persistent documents attached to *project_id* (newest first)."""
    pid = project_id.strip()
    db_path = history_db_path(config)
    if not pid or not db_path.is_file():
        return []
    cols = (
        "id, project_id, created_at, filename, size_bytes, char_count, content"
        if include_content
        else "id, project_id, created_at, filename, size_bytes, char_count"
    )
    try:
        with _connect(db_path) as conn:
            rows = conn.execute(
                f"SELECT {cols} FROM project_files WHERE project_id = ? ORDER BY created_at DESC",  # noqa: S608
                (pid,),
            ).fetchall()
    except (sqlite3.Error, OSError):
        return []
    return [
        ProjectFile(
            id=str(r[0]),
            project_id=str(r[1]),
            created_at=str(r[2]),
            filename=str(r[3]),
            size_bytes=int(r[4] or 0),
            char_count=int(r[5] or 0),
            content=str(r[6] or "") if include_content else "",
        )
        for r in rows
    ]


def delete_project_file(config: AppConfig, project_id: str, file_id: str) -> bool:
    """Delete one persistent project document and remove its RAG chunks."""
    pid = project_id.strip()
    fid = file_id.strip()
    db_path = history_db_path(config)
    if not pid or not fid or not db_path.is_file():
        return False
    try:
        with _connect(db_path) as conn:
            cur = conn.execute(
                "DELETE FROM project_files WHERE id = ? AND project_id = ?", (fid, pid)
            )
            deleted = cur.rowcount > 0
    except (sqlite3.Error, OSError):
        return False
    if deleted:
        with contextlib.suppress(Exception):
            from llmctl.rag import delete_source_chunks

            delete_source_chunks(config, source_type="project_file", source_id=fid)
    return deleted


def get_conversation_summary(config: AppConfig, conv_id: str) -> tuple[int, str]:
    """Return `(compacted_msg_count, rolling_summary_text)` stored for *conv_id*."""
    db_path = history_db_path(config)
    cid = conv_id.strip()
    if not cid or not db_path.is_file():
        return 0, ""
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                "SELECT compacted_count, summary_text FROM conversation_summaries WHERE conv_id = ?",  # noqa: E501
                (cid,),
            ).fetchone()
    except (sqlite3.Error, OSError):
        return 0, ""
    if not row:
        return 0, ""
    return max(0, int(row[0] or 0)), str(row[1] or "").strip()


def save_conversation_summary(
    config: AppConfig, conv_id: str, compacted_count: int, summary_text: str
) -> None:
    """Persist or update the rolling compacted summary for *conv_id* in SQLite."""
    cid = conv_id.strip()
    if not cid or not summary_text.strip():
        return
    now_iso = _utc_now()
    with _connect(history_db_path(config)) as conn:
        conn.execute(
            "INSERT INTO conversation_summaries (conv_id, updated_at, compacted_count, summary_text) "  # noqa: E501
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(conv_id) DO UPDATE SET "
            "updated_at = excluded.updated_at, "
            "compacted_count = excluded.compacted_count, "
            "summary_text = excluded.summary_text",
            (cid, now_iso, max(0, int(compacted_count)), summary_text.strip()),
        )


def build_project_context_prompt(
    config: AppConfig,
    project_id: str,
    *,
    exclude_conv_id: str | None = None,
    query: str = "",
    max_chars: int = 3200,
    max_tokens: int | None = None,
) -> str:
    """Build an isolated system prompt with project instructions, files, sibling chats & policy."""
    project = get_project(config, project_id)
    if project is None:
        return ""

    effective_max_chars = int(max_tokens * 3.2) if (max_tokens and max_tokens > 0) else max_chars
    parts: list[str] = [
        f"Estás trabajando dentro del proyecto aislado «{project.name}».",
        (
            "Protocolo obligatorio de contexto del proyecto:\n"
            "1. Consulta SIEMPRE primero los archivos subidos y el resto de conversaciones "
            "de este proyecto (incluidos abajo y accesibles en detalle con "
            "`llmctl__read_project_context`).\n"
            "2. Si el usuario pregunta por información externa, normativa, herramientas o datos "
            "que NO están en los archivos ni conversaciones del proyecto, usa la herramienta "
            "`llmctl__web_search` para buscarlo en la red.\n"
            "3. Si tras revisar los archivos/conversaciones del proyecto y (cuando aplique) "
            "buscar en la red sigue sin estar claro a qué se refiere el usuario, NO inventes ni "
            "supongas: pregunta claramente al usuario a qué documento, chat o tema se refiere."
        ),
    ]
    if project.description:
        parts.append(f"Descripción del proyecto: {project.description}")
    if project.instructions:
        inst_cap = max(500, int(effective_max_chars * 0.35))
        inst_txt = project.instructions[:inst_cap]
        parts.append(f"Instrucciones específicas del proyecto:\n{inst_txt}")

    ex_id = (exclude_conv_id or "").strip()
    proj_files = list_project_files(config, project.id, include_content=True)
    siblings = [
        c
        for c in list_web_conversations(config, limit=12, project_id=project.id)
        if not (ex_id and c.id == ex_id)
    ]

    # Compact inventory so the model ALWAYS knows every uploaded file & sibling conversation
    inv_lines: list[str] = []
    if proj_files:
        file_items = ", ".join(f"«{pf.filename}» ({pf.char_count} chars)" for pf in proj_files[:15])
        inv_lines.append(f"- Archivos subidos al proyecto ({len(proj_files)}): {file_items}")
    if siblings:
        conv_items = ", ".join(
            f"«{c.title}» ({(c.updated_at or c.created_at or '')[:10]})" for c in siblings[:12]
        )
        inv_lines.append(f"- Otras conversaciones del proyecto ({len(siblings)}): {conv_items}")
    if inv_lines:
        parts.append("Inventario del proyecto:\n" + "\n".join(inv_lines))

    used_chars = sum(len(p) for p in parts)
    rem_chars = max(0, effective_max_chars - used_chars)
    rem_tokens = max(0, int(rem_chars / 3.2))

    # 1) Hybrid local RAG (FTS5 BM25 + optional embeddings RRF) strictly isolated by project_id
    rag_source_ids: set[str] = set()
    if query.strip() and rem_tokens > 80:
        with contextlib.suppress(Exception):
            from llmctl.rag import format_rag_hits_within_budget, search_rag

            rag_budget_tokens = max(120, int(rem_tokens * 0.6))
            hits = search_rag(
                config,
                query,
                project_id=project.id,
                source_types=("conversation", "project_file", "project_instructions"),
                exclude_source_id=ex_id,
                top_k=8,
            )
            if hits:
                for h in hits:
                    rag_source_ids.add(str(h.source_id))
                rag_block = format_rag_hits_within_budget(
                    hits,
                    max_tokens=rag_budget_tokens,
                    header="Fragmentos más relevantes recuperados de este proyecto (RAG local):",
                )
                if rag_block:
                    parts.append(rag_block)
                    used_chars += len(rag_block)

    # 2) Uploaded project files excerpts (never skipped even if RAG hit a conversation)
    file_blocks: list[str] = []
    file_budget = max(0, min(int(effective_max_chars * 0.45), effective_max_chars - used_chars))
    file_used = 0
    for pf in proj_files:
        if pf.id in rag_source_ids or not (pf.content or "").strip():
            continue
        per_file_cap = min(900, max(220, file_budget - file_used))
        if per_file_cap < 180:
            break
        excerpt = " ".join(pf.content.split())[:per_file_cap]
        block = f"Archivo «{pf.filename}»:\n{excerpt}"
        if file_used + len(block) > file_budget:
            break
        file_blocks.append(block)
        file_used += len(block)
    if file_blocks:
        files_section = "Extractos de archivos subidos al proyecto:\n" + "\n\n".join(file_blocks)
        parts.append(files_section)
        used_chars += len(files_section)

    # 3) Recent sibling conversation excerpts (with dates) if budget remains
    sibling_lines: list[str] = []
    for conv in siblings[:8]:
        if conv.id in rag_source_ids:
            continue
        snippets: list[str] = []
        for msg in conv.messages[-4:]:
            role_lbl = "Usuario" if msg.get("role") == "user" else "Asistente"
            txt = " ".join(str(msg.get("content") or "").split())[:220]
            if txt:
                snippets.append(f"  - {role_lbl}: {txt}")
        if not snippets:
            continue
        date_tag = (conv.updated_at or conv.created_at or "")[:10]
        date_suffix = f" [{date_tag}]" if date_tag else ""
        block = f"Conversación «{conv.title}»{date_suffix}:\n" + "\n".join(snippets)
        if used_chars + len(block) > effective_max_chars:
            break
        sibling_lines.append(block)
        used_chars += len(block)

    if sibling_lines:
        parts.append(
            "Contexto compartido de otras conversaciones dentro de este mismo proyecto:\n"
            + "\n".join(sibling_lines)
        )
    return "\n\n".join(parts)


def delete_web_conversation(config: AppConfig, conv_id: str) -> bool:
    """Delete one persistent Web UI conversation, its rolling summary, RAG chunks,
    and memory facts.
    """
    db_path = history_db_path(config)
    cid = conv_id.strip()
    if not cid or not db_path.is_file():
        return False
    try:
        with _connect(db_path) as conn:
            conn.execute("DELETE FROM conversation_summaries WHERE conv_id = ?", (cid,))
            cur = conn.execute("DELETE FROM web_conversations WHERE id = ?", (cid,))
            deleted = cur.rowcount > 0
    except (sqlite3.Error, OSError):
        return False
    if deleted:
        with contextlib.suppress(Exception):
            from llmctl.tombstones import record_tombstone

            record_tombstone(config, "conversations", cid)
        with contextlib.suppress(Exception):
            from llmctl.rag import delete_source_chunks

            delete_source_chunks(config, source_type="conversation", source_id=cid)
        from llmctl.user_context import delete_user_facts_by_conv_ids

        delete_user_facts_by_conv_ids(config, [cid])
    return deleted


def vacuum_history_db(config: AppConfig) -> None:
    """Physically compact `history.db` so deleted records leave zero residual bytes on disk."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute("PRAGMA secure_delete = ON")
            conn.execute("VACUUM")
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        pass


def clear_web_conversations(config: AppConfig, *, only_general: bool = False) -> int:
    """Physically delete Web UI conversations and cascade-delete derived user memory facts."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return 0
    conv_ids: list[str] = []
    try:
        with _connect(db_path) as conn:
            if only_general:
                rows = conn.execute(
                    "SELECT id FROM web_conversations WHERE project_id = ''"
                ).fetchall()
                conv_ids = [str(r[0]) for r in rows]
                cur = conn.execute("DELETE FROM web_conversations WHERE project_id = ''")
                for cid in conv_ids:
                    conn.execute("DELETE FROM conversation_summaries WHERE conv_id = ?", (cid,))
            else:
                rows = conn.execute("SELECT id FROM web_conversations").fetchall()
                conv_ids = [str(r[0]) for r in rows]
                cur = conn.execute("DELETE FROM web_conversations")
                conn.execute("DELETE FROM conversation_summaries")
            deleted = max(0, int(cur.rowcount))
    except (sqlite3.Error, OSError):
        return 0
    if conv_ids:
        with contextlib.suppress(Exception):
            from llmctl.rag import delete_source_chunks

            for cid in conv_ids:
                delete_source_chunks(config, source_type="conversation", source_id=cid)
        from llmctl.user_context import delete_user_facts_by_conv_ids

        delete_user_facts_by_conv_ids(config, conv_ids)
    vacuum_history_db(config)
    return deleted


def clear_projects(config: AppConfig) -> tuple[int, int]:
    """Physically delete all projects, their conversations, summaries, RAG chunks,
    and memory facts.
    """
    db_path = history_db_path(config)
    if not db_path.is_file():
        return 0, 0
    conv_ids: list[str] = []
    proj_ids: list[str] = []
    try:
        with _connect(db_path) as conn:
            proj_ids = [str(r[0]) for r in conn.execute("SELECT id FROM projects").fetchall()]
            rows = conn.execute(
                "SELECT id FROM web_conversations WHERE project_id != ''"
            ).fetchall()
            conv_ids = [str(r[0]) for r in rows]
            for cid in conv_ids:
                conn.execute("DELETE FROM conversation_summaries WHERE conv_id = ?", (cid,))
            c_cur = conn.execute("DELETE FROM web_conversations WHERE project_id != ''")
            p_cur = conn.execute("DELETE FROM projects")
            p_del = max(0, int(p_cur.rowcount))
            c_del = max(0, int(c_cur.rowcount))
    except (sqlite3.Error, OSError):
        return 0, 0
    if proj_ids:
        with contextlib.suppress(Exception):
            from llmctl.rag import delete_project_chunks

            for pid in proj_ids:
                delete_project_chunks(config, pid)
    if conv_ids:
        from llmctl.user_context import delete_user_facts_by_conv_ids

        delete_user_facts_by_conv_ids(config, conv_ids)
    vacuum_history_db(config)
    return p_del, c_del


def clear_research_reports(config: AppConfig) -> int:
    """Physically delete all saved Deep Research reports from `history.db`."""
    db_path = history_db_path(config)
    if not db_path.is_file():
        return 0
    try:
        with _connect(db_path) as conn:
            cur = conn.execute("DELETE FROM research_history")
            deleted = max(0, int(cur.rowcount))
    except (sqlite3.Error, OSError):
        return 0
    vacuum_history_db(config)
    return deleted


def clear_history(config: AppConfig) -> bool:
    """Delete the local history database if present."""
    db_path = history_db_path(config)
    if db_path.is_file():
        db_path.unlink(missing_ok=True)
        _unlink_sqlite_sidecars(db_path)
        invalidate_sqlite_cache(_INIT_HISTORY_DBS, _INIT_HISTORY_LOCK, db_path)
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


def list_effective_projects_for_user(
    base_config: AppConfig,
    user_id: str,
    user_config: AppConfig,
) -> list[dict[str, Any]]:
    """Return personal projects merged with shared projects from all teams *user_id* belongs to."""
    from llmctl.users import config_for_team, list_user_teams

    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for proj in list_projects(user_config):
        seen_ids.add(proj.id)
        out.append({**proj.to_dict(), "team_id": "", "team_name": ""})

    for tm in list_user_teams(base_config, user_id):
        tcfg = config_for_team(base_config, tm.id)
        for proj in list_projects(tcfg):
            if proj.id not in seen_ids:
                seen_ids.add(proj.id)
                out.append({**proj.to_dict(), "team_id": tm.id, "team_name": tm.name})

    out.sort(key=lambda p: str(p.get("updated_at") or p.get("created_at") or ""), reverse=True)
    return out


def resolve_project_storage_config(
    base_config: AppConfig,
    user_id: str,
    user_config: AppConfig,
    project_id: str,
    *,
    team_id: str = "",
) -> tuple[AppConfig, str, str]:
    """Resolve `(AppConfig, team_id, team_name)` for a personal or team-shared project."""
    from llmctl.users import (
        can_user_access_team,
        config_for_team,
        get_user,
        list_teams,
        list_user_teams,
    )

    clean_tid = (team_id or "").strip()
    if clean_tid:
        tm = can_user_access_team(base_config, user_id, clean_tid)
        return config_for_team(base_config, tm.id), tm.id, tm.name

    pid = (project_id or "").strip()
    if not pid:
        return user_config, "", ""

    if get_project(user_config, pid) is not None:
        return user_config, "", ""

    user = get_user(base_config, user_id)
    candidate_teams = (
        list_teams(base_config)
        if (user is not None and user.role == "admin")
        else list_user_teams(base_config, user_id)
    )
    for tm in candidate_teams:
        tcfg = config_for_team(base_config, tm.id)
        if get_project(tcfg, pid) is not None:
            return tcfg, tm.id, tm.name

    return user_config, "", ""
