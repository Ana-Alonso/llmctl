"""Local Hybrid RAG engine: SQLite FTS5 BM25 (Level 1) + optional /v1/embeddings RRF (Level 2)."""

from __future__ import annotations

import contextlib
import math
import os
import re
import sqlite3
import threading
from array import array
from collections.abc import Callable, Generator, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.http_client import HttpError, request_json
from llmctl.presets import list_presets

_CHARS_PER_TOKEN = 3.2
_RRF_K = 60
_TOKEN_RE = re.compile(r"[A-Za-z0-9À-ÿ_]{2,}")
_EMBED_NAME_HINTS = (
    "embed",
    "bge-",
    "e5-",
    "nomic-embed",
    "mxbai-embed",
    "snowflake-arctic-embed",
    "gte-",
    "jina-embeddings",
)

_RAG_BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS rag_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    chunk_index INTEGER NOT NULL DEFAULT 0,
    content TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rag_chunks_scope
    ON rag_chunks (project_id, source_type, source_id);

CREATE INDEX IF NOT EXISTS idx_rag_chunks_source
    ON rag_chunks (source_type, source_id);

CREATE TABLE IF NOT EXISTS rag_embeddings (
    chunk_id INTEGER PRIMARY KEY,
    embed_model TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vec BLOB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rag_embeddings_model
    ON rag_embeddings (embed_model);
"""

_RAG_FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS rag_fts USING fts5(
    title,
    content,
    content='rag_chunks',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS rag_chunks_ai AFTER INSERT ON rag_chunks BEGIN
    INSERT INTO rag_fts(rowid, title, content) VALUES (new.id, new.title, new.content);
END;

CREATE TRIGGER IF NOT EXISTS rag_chunks_ad AFTER DELETE ON rag_chunks BEGIN
    INSERT INTO rag_fts(rag_fts, rowid, title, content)
    VALUES('delete', old.id, old.title, old.content);
END;

CREATE TRIGGER IF NOT EXISTS rag_chunks_au AFTER UPDATE ON rag_chunks BEGIN
    INSERT INTO rag_fts(rag_fts, rowid, title, content)
    VALUES('delete', old.id, old.title, old.content);
    INSERT INTO rag_fts(rowid, title, content) VALUES (new.id, new.title, new.content);
END;
"""


@dataclass
class RagHit:
    """One retrieved chunk from the local hybrid RAG index."""

    chunk_id: int
    project_id: str
    source_type: str
    source_id: str
    title: str
    content: str
    score: float
    method: str  # "fts5_bm25" | "hybrid_rrf" | "lexical_fallback"

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["score"] = round(self.score, 6)
        return data


def rag_db_path(config: AppConfig) -> Path:
    """Return the local SQLite path for the hybrid RAG index."""
    return config.state_dir / "rag.db"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _fts5_supported(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='rag_fts'")
        conn.executescript(_RAG_FTS_SCHEMA)
        return True
    except sqlite3.OperationalError:
        return False


_INIT_RAG_LOCK = threading.Lock()
_INIT_RAG_DBS: dict[tuple[str, int, int], bool] = {}


def _rag_cache_key(db_path: Path) -> tuple[str, int, int] | None:
    try:
        st = db_path.stat()
    except OSError:
        return None
    if st.st_size <= 0:
        return None
    return (str(db_path.resolve()), int(st.st_ino), int(st.st_ctime_ns))


@contextlib.contextmanager
def _connect(db_path: Path) -> Generator[tuple[sqlite3.Connection, bool], None, None]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    existed = db_path.exists()
    cache_key = _rag_cache_key(db_path) if existed else None
    cached_fts = _INIT_RAG_DBS.get(cache_key) if cache_key is not None else None
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    try:
        conn.execute("PRAGMA busy_timeout = 10000")
        if cached_fts is None:
            with _INIT_RAG_LOCK:
                cur_key = _rag_cache_key(db_path) if db_path.exists() else None
                cached_fts = _INIT_RAG_DBS.get(cur_key) if cur_key is not None else None
                if cached_fts is None:
                    conn.execute("PRAGMA journal_mode = WAL")
                    conn.execute("PRAGMA secure_delete = ON")
                    conn.executescript(_RAG_BASE_SCHEMA)
                    has_fts = _fts5_supported(conn)
                    conn.commit()
                    if not existed and os.name != "nt":
                        with contextlib.suppress(OSError):
                            os.chmod(db_path, 0o600)
                    new_key = _rag_cache_key(db_path)
                    if new_key is not None:
                        _INIT_RAG_DBS[new_key] = has_fts
                else:
                    conn.execute("PRAGMA secure_delete = ON")
                    has_fts = cached_fts
        else:
            conn.execute("PRAGMA secure_delete = ON")
            has_fts = cached_fts
        yield conn, has_fts
        if conn.in_transaction:
            conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def chunk_text_for_rag(
    text: str,
    *,
    max_chars: int = 900,
    overlap_chars: int = 140,
) -> list[str]:
    """Split text cleanly on paragraph/line/sentence boundaries for RAG indexing."""
    clean = text.strip()
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]

    chunks: list[str] = []
    n = len(clean)
    start = 0
    while start < n:
        end = min(n, start + max_chars)
        if end < n:
            floor = start + (max_chars // 2)
            for sep in ("\n\n", "\n", ". ", " "):
                pos = clean.rfind(sep, floor, end)
                if pos > start:
                    end = pos + len(sep)
                    break
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= n:
            break
        nxt = max(start + 1, end - overlap_chars)
        start = nxt if nxt > start else end
    return chunks


def _pack_vector(vec: Sequence[float]) -> bytes:
    arr = array("f", (float(x) for x in vec))
    return arr.tobytes()


def _unpack_vector(blob: bytes) -> array[float]:
    arr = array("f")
    arr.frombytes(blob)
    return arr


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b, strict=True):
        dot += x * y
        na += x * x
        nb += y * y
    denom = math.sqrt(na) * math.sqrt(nb)
    return (dot / denom) if denom > 0.0 else 0.0


def rag_config_path(config: AppConfig) -> Path:
    """Return the per-user RAG configuration JSON path."""
    return config.state_dir / "rag_config.json"


def load_rag_config(config: AppConfig) -> dict[str, Any]:
    """Load persisted RAG preferences (preferred embedding model / auto embeddings)."""
    path = rag_config_path(config)
    data: dict[str, Any] = {}
    if path.is_file():
        with contextlib.suppress(OSError, ValueError):
            import json

            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
    env_override = os.environ.get("LLMCTL_RAG_EMBED_MODEL", "").strip()
    return {
        "embed_model": str(data.get("embed_model") or env_override or "").strip(),
        "embeddings_enabled": bool(data.get("embeddings_enabled", False)),
    }


def save_rag_config(
    config: AppConfig,
    *,
    embed_model: str = "",
    embeddings_enabled: bool = False,
) -> dict[str, Any]:
    """Persist per-user RAG embedding preferences."""
    import json

    clean_model = embed_model.strip()
    payload = {
        "embed_model": clean_model,
        "embeddings_enabled": bool(
            embeddings_enabled and (clean_model or detect_embedding_model(config))
        ),
    }
    from llmctl.fs_atomic import atomic_write_text

    path = rag_config_path(config)
    atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n", mode=0o600)
    return payload


def detect_embedding_model(config: AppConfig) -> str | None:
    """Detect an embedding preset in `rag_config.json`, local `models.ini`, or hybrid nodes."""
    saved = load_rag_config(config)
    if saved.get("embed_model"):
        return str(saved["embed_model"])
    if config.models_ini.is_file():
        for preset in list_presets(config.models_ini):
            opts = {k.lower(): str(v).strip().lower() for k, v in preset.options.items()}
            if opts.get("embeddings") in {"1", "true", "on", "yes"} or "embedding" in opts:
                return preset.name
            low_name = f"{preset.name} {preset.hf_repo} {preset.model_path}".lower()
            if any(hint in low_name for hint in _EMBED_NAME_HINTS):
                return preset.name
    with contextlib.suppress(Exception):
        from llmctl.nodes import load_nodes

        for node in load_nodes(config):
            if not node.enabled:
                continue
            for m_alias in node.cached_models:
                if any(hint in m_alias.lower() for hint in _EMBED_NAME_HINTS):
                    return f"{m_alias}@{node.slug}"
    return None


def fetch_embeddings(
    config: AppConfig,
    texts: Sequence[str],
    *,
    embed_model: str,
    requester: Callable[..., Any] = request_json,
    timeout: float = 15.0,
) -> list[list[float]] | None:
    """Fetch dense float embeddings from local or hybrid `@node` `/v1/embeddings`."""
    clean_inputs = [t.strip()[:6000] for t in texts if t.strip()]
    if not clean_inputs or not embed_model.strip():
        return None
    infer_cfg = config
    infer_model = embed_model.strip()
    if "@" in infer_model:
        with contextlib.suppress(Exception):
            from llmctl.nodes import resolve_inference_target

            infer_cfg, infer_model, _ = resolve_inference_target(config, infer_model)
    try:
        resp = requester(
            infer_cfg.embeddings_url,
            method="POST",
            payload={"model": infer_model, "input": clean_inputs},
            token=infer_cfg.api_key,
            timeout=timeout,
        )
    except (HttpError, OSError, ValueError):
        return None
    if not isinstance(resp, dict):
        return None
    data = resp.get("data")
    if not isinstance(data, list) or len(data) != len(clean_inputs):
        return None
    # Sort by index in case backend returns out-of-order entries
    ordered = sorted(
        (d for d in data if isinstance(d, dict) and isinstance(d.get("embedding"), list)),
        key=lambda d: int(d.get("index", 0)),
    )
    if len(ordered) != len(clean_inputs):
        return None
    return [[float(v) for v in item["embedding"]] for item in ordered]


def index_document(
    config: AppConfig,
    *,
    project_id: str,
    source_type: str,
    source_id: str,
    title: str,
    text: str,
    embed_model: str | None = None,
    auto_embed: bool = True,
    requester: Callable[..., Any] = request_json,
) -> int:
    """Replace and index all chunks for `(source_type, source_id)` into `rag.db`."""
    pid = project_id.strip()
    stype = source_type.strip()
    sid = source_id.strip()
    if not stype or not sid:
        return 0
    chunks = chunk_text_for_rag(text)
    now_iso = _utc_now()
    chunk_ids: list[int] = []

    with _connect(rag_db_path(config)) as (conn, _):
        old_rows = conn.execute(
            "SELECT id FROM rag_chunks WHERE source_type = ? AND source_id = ?",
            (stype, sid),
        ).fetchall()
        if old_rows:
            old_ids = [(int(r[0]),) for r in old_rows]
            conn.executemany("DELETE FROM rag_embeddings WHERE chunk_id = ?", old_ids)
            conn.execute(
                "DELETE FROM rag_chunks WHERE source_type = ? AND source_id = ?",
                (stype, sid),
            )
        for idx, chunk in enumerate(chunks):
            cur = conn.execute(
                "INSERT INTO rag_chunks "
                "(project_id, source_type, source_id, title, chunk_index, content, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (pid, stype, sid, title.strip()[:160], idx, chunk, now_iso),
            )
            chunk_ids.append(int(cur.lastrowid or 0))

    if embed_model and chunk_ids:
        vecs = fetch_embeddings(config, chunks, embed_model=embed_model, requester=requester)
        if vecs and len(vecs) == len(chunk_ids):
            with _connect(rag_db_path(config)) as (conn, _):
                conn.executemany(
                    "INSERT OR REPLACE INTO rag_embeddings (chunk_id, embed_model, dim, vec) "
                    "VALUES (?, ?, ?, ?)",
                    [
                        (cid, embed_model, len(v), _pack_vector(v))
                        for cid, v in zip(chunk_ids, vecs, strict=True)
                    ],
                )
    elif auto_embed and chunk_ids:
        _maybe_schedule_auto_embeddings(config, chunk_ids, chunks, requester=requester)
    return len(chunk_ids)


def _maybe_schedule_auto_embeddings(
    config: AppConfig,
    chunk_ids: list[int],
    chunks: list[str],
    *,
    requester: Callable[..., Any] = request_json,
) -> None:
    """Best-effort background Level 2 embedding generation when enabled in `rag_config.json`."""
    try:
        rcfg = load_rag_config(config)
    except Exception:
        return
    if not rcfg.get("embeddings_enabled"):
        return
    eff_model = str(rcfg.get("embed_model") or "").strip() or detect_embedding_model(config)
    if not eff_model:
        return

    def _worker() -> None:
        try:
            vecs = fetch_embeddings(
                config, chunks, embed_model=eff_model, timeout=15.0, requester=requester
            )
            if not vecs or len(vecs) != len(chunk_ids):
                return
            with _connect(rag_db_path(config)) as (conn, _):
                conn.executemany(
                    "INSERT OR REPLACE INTO rag_embeddings (chunk_id, embed_model, dim, vec) "
                    "VALUES (?, ?, ?, ?)",
                    [
                        (cid, eff_model, len(v), _pack_vector(v))
                        for cid, v in zip(chunk_ids, vecs, strict=True)
                    ],
                )
        except Exception:
            return

    threading.Thread(target=_worker, name="llmctl-rag-auto-embed", daemon=True).start()


def delete_source_chunks(config: AppConfig, *, source_type: str, source_id: str) -> int:
    """Physically remove all RAG chunks & embeddings for one `(source_type, source_id)`."""
    db = rag_db_path(config)
    if not db.is_file():
        return 0
    with _connect(db) as (conn, _):
        rows = conn.execute(
            "SELECT id FROM rag_chunks WHERE source_type = ? AND source_id = ?",
            (source_type.strip(), source_id.strip()),
        ).fetchall()
        if not rows:
            return 0
        conn.executemany(
            "DELETE FROM rag_embeddings WHERE chunk_id = ?", [(int(r[0]),) for r in rows]
        )
        cur = conn.execute(
            "DELETE FROM rag_chunks WHERE source_type = ? AND source_id = ?",
            (source_type.strip(), source_id.strip()),
        )
        return max(0, int(cur.rowcount))


def delete_project_chunks(config: AppConfig, project_id: str) -> int:
    """Physically remove all RAG chunks & embeddings belonging to *project_id*."""
    db = rag_db_path(config)
    pid = project_id.strip()
    if not pid or not db.is_file():
        return 0
    with _connect(db) as (conn, _):
        rows = conn.execute("SELECT id FROM rag_chunks WHERE project_id = ?", (pid,)).fetchall()
        if not rows:
            return 0
        conn.executemany(
            "DELETE FROM rag_embeddings WHERE chunk_id = ?", [(int(r[0]),) for r in rows]
        )
        cur = conn.execute("DELETE FROM rag_chunks WHERE project_id = ?", (pid,))
        return max(0, int(cur.rowcount))


def clear_rag_index(config: AppConfig) -> int:
    """Physically purge all RAG chunks & embeddings and VACUUM `rag.db`."""
    db = rag_db_path(config)
    if not db.is_file():
        return 0
    with _connect(db) as (conn, _):
        conn.execute("DELETE FROM rag_embeddings")
        cur = conn.execute("DELETE FROM rag_chunks")
        removed = max(0, int(cur.rowcount))
    try:
        conn = sqlite3.connect(str(db))
        try:
            conn.execute("PRAGMA secure_delete = ON")
            conn.execute("VACUUM")
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        pass
    return removed


def _build_fts_match_query(query: str) -> str:
    """Convert raw user query into a safe FTS5 OR-query (never raises syntax errors)."""
    tokens = _TOKEN_RE.findall(query.lower())
    seen: list[str] = []
    for tok in tokens:
        if tok not in seen:
            seen.append(tok)
        if len(seen) >= 16:
            break
    if not seen:
        return ""
    return " OR ".join(f'"{t}"' for t in seen)


def search_rag(
    config: AppConfig,
    query: str,
    *,
    project_id: str | None = None,
    source_types: Sequence[str] | None = None,
    exclude_source_id: str = "",
    top_k: int = 6,
    use_embeddings: bool = True,
    embed_model: str | None = None,
    requester: Callable[..., Any] = request_json,
) -> list[RagHit]:
    """Run Level 1 (FTS5 BM25) + optional Level 2 (embeddings RRF) retrieval scoped by project."""
    db = rag_db_path(config)
    if not db.is_file() or not query.strip():
        return []

    clauses: list[str] = []
    params: list[Any] = []
    if project_id is not None:
        clauses.append("c.project_id = ?")
        params.append(project_id.strip())
    if source_types:
        placeholders = ",".join("?" for _ in source_types)
        clauses.append(f"c.source_type IN ({placeholders})")
        params.extend(str(st) for st in source_types)
    if exclude_source_id.strip():
        clauses.append("c.source_id != ?")
        params.append(exclude_source_id.strip())
    where_sql = (" AND " + " AND ".join(clauses)) if clauses else ""

    fts_query = _build_fts_match_query(query)
    bm25_order: list[int] = []
    rows_by_id: dict[int, tuple[Any, ...]] = {}
    cand_limit = max(24, top_k * 5)

    with _connect(db) as (conn, has_fts):
        if has_fts and fts_query:
            sql = (
                "SELECT c.id, c.project_id, c.source_type, c.source_id, c.title, c.content, "
                "bm25(rag_fts) AS rank "
                "FROM rag_fts f JOIN rag_chunks c ON c.id = f.rowid "
                "WHERE rag_fts MATCH ?" + where_sql + " "
                "ORDER BY rank ASC LIMIT ?"
            )
            try:
                for row in conn.execute(sql, [fts_query, *params, cand_limit]).fetchall():
                    cid = int(row[0])
                    bm25_order.append(cid)
                    rows_by_id[cid] = row[:6]
            except sqlite3.OperationalError:
                pass
        elif fts_query:
            # Pure-Python fallback when SQLite lacks FTS5
            q_toks = set(_TOKEN_RE.findall(query.lower()))
            sql_all = (
                "SELECT c.id, c.project_id, c.source_type, c.source_id, c.title, c.content "
                "FROM rag_chunks c WHERE 1=1" + where_sql + " LIMIT 500"
            )
            scored_fb: list[tuple[int, tuple[Any, ...]]] = []
            for row in conn.execute(sql_all, params).fetchall():
                doc_toks = set(_TOKEN_RE.findall(f"{row[4]} {row[5]}".lower()))
                overlap = len(q_toks & doc_toks)
                if overlap > 0:
                    scored_fb.append((overlap, row))
            scored_fb.sort(key=lambda x: x[0], reverse=True)
            for _, row in scored_fb[:cand_limit]:
                cid = int(row[0])
                bm25_order.append(cid)
                rows_by_id[cid] = row

        # Optional Level 2: dense embeddings + RRF fusion
        vec_order: list[int] = []
        active_embed = (
            embed_model
            if embed_model is not None
            else (detect_embedding_model(config) if use_embeddings else None)
        )
        if use_embeddings and active_embed:
            emb_sql = (
                "SELECT c.id, c.project_id, c.source_type, c.source_id, c.title, c.content, e.vec "
                "FROM rag_embeddings e JOIN rag_chunks c ON c.id = e.chunk_id "
                "WHERE e.embed_model = ?" + where_sql
            )
            emb_rows = conn.execute(emb_sql, [active_embed, *params]).fetchall()
            if emb_rows:
                q_vecs = fetch_embeddings(
                    config, [query], embed_model=active_embed, requester=requester
                )
                if q_vecs and q_vecs[0]:
                    q_vec = q_vecs[0]
                    sim_list: list[tuple[float, int]] = []
                    for er in emb_rows:
                        cid = int(er[0])
                        rows_by_id.setdefault(cid, er[:6])
                        sim = _cosine_similarity(q_vec, _unpack_vector(er[6]))
                        if sim > 0.0:
                            sim_list.append((sim, cid))
                    sim_list.sort(key=lambda x: x[0], reverse=True)
                    vec_order = [cid for _, cid in sim_list[:cand_limit]]

    if not bm25_order and not vec_order:
        return []

    # Reciprocal Rank Fusion (RRF) when embeddings participated, else BM25 rank score
    fused: dict[int, float] = {}
    for rank_idx, cid in enumerate(bm25_order, start=1):
        fused[cid] = fused.get(cid, 0.0) + (1.0 / (_RRF_K + rank_idx))
    for rank_idx, cid in enumerate(vec_order, start=1):
        fused[cid] = fused.get(cid, 0.0) + (1.0 / (_RRF_K + rank_idx))

    method = "hybrid_rrf" if vec_order else "fts5_bm25"
    ranked_ids = sorted(fused, key=lambda cid: fused[cid], reverse=True)[: max(1, top_k)]
    hits: list[RagHit] = []
    for cid in ranked_ids:
        r = rows_by_id[cid]
        hits.append(
            RagHit(
                chunk_id=cid,
                project_id=str(r[1]),
                source_type=str(r[2]),
                source_id=str(r[3]),
                title=str(r[4]),
                content=str(r[5]),
                score=fused[cid],
                method=method,
            )
        )
    return hits


def format_rag_hits_within_budget(
    hits: Sequence[RagHit],
    *,
    max_tokens: int,
    header: str,
) -> str:
    """Format top-K RAG hits cleanly without exceeding *max_tokens*."""
    if not hits or max_tokens <= 40:
        return ""
    max_chars = int(max_tokens * _CHARS_PER_TOKEN)
    lines: list[str] = [header]
    used = len(header)
    for hit in hits:
        label = hit.title or hit.source_type
        block = f"### [{label}]\n{hit.content.strip()}"
        if used + len(block) + 2 > max_chars:
            remaining = max_chars - used - 24
            if remaining > 160:
                lines.append(block[:remaining] + "...")
            break
        lines.append(block)
        used += len(block) + 2
    return "\n\n".join(lines) if len(lines) > 1 else ""


def get_rag_stats(config: AppConfig) -> dict[str, object]:
    """Return RAG index counts, disk size, and detected embedding model status."""
    db = rag_db_path(config)
    embed_model = detect_embedding_model(config)
    if not db.is_file():
        return {
            "db_path": str(db),
            "exists": False,
            "size_bytes": 0,
            "chunks_total": 0,
            "embeddings_total": 0,
            "by_source": {},
            "embed_model": embed_model,
            "mode": "hybrid_rrf" if embed_model else "fts5_bm25",
        }
    with _connect(db) as (conn, has_fts):
        total = int(conn.execute("SELECT COUNT(*) FROM rag_chunks").fetchone()[0])
        emb_total = int(conn.execute("SELECT COUNT(*) FROM rag_embeddings").fetchone()[0])
        by_src = {
            str(r[0]): int(r[1])
            for r in conn.execute(
                "SELECT source_type, COUNT(*) FROM rag_chunks GROUP BY source_type"
            ).fetchall()
        }
    return {
        "db_path": str(db),
        "exists": True,
        "size_bytes": db.stat().st_size,
        "fts5": has_fts,
        "chunks_total": total,
        "embeddings_total": emb_total,
        "by_source": by_src,
        "embed_model": embed_model,
        "mode": "hybrid_rrf" if (embed_model and emb_total > 0) else "fts5_bm25",
    }


_SHARED_SPACE_TEXT_EXTS = {
    ".md",
    ".txt",
    ".rst",
    ".csv",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".html",
    ".css",
    ".sql",
    ".sh",
}
_SHARED_SPACE_MAX_FILE_BYTES = 128 * 1024
_SHARED_SPACE_MAX_FILES = 200


def index_shared_spaces(
    config: AppConfig,
    *,
    embed_model: str | None = None,
    requester: Callable[..., Any] = request_json,
) -> int:
    """Index readable text files from the user's custom `SharedSpace` folders into `rag.db`."""
    from llmctl.users import list_user_shared_spaces_for_config

    roots: list[tuple[str, str, Path]] = []
    seen_roots: set[str] = set()
    for sp in list_user_shared_spaces_for_config(config):
        loc = (sp.location or "").strip()
        if not loc:
            continue
        p = Path(loc).expanduser()
        if p.is_dir():
            key = os.path.normpath(os.path.realpath(str(p)))
            if key not in seen_roots:
                seen_roots.add(key)
                roots.append((sp.id, sp.name or sp.id, p))

    synced_root = config.state_dir / "shared_spaces"
    if synced_root.is_dir():
        for child in sorted(synced_root.iterdir()):
            if not child.is_dir():
                continue
            key = os.path.normpath(os.path.realpath(str(child)))
            if key not in seen_roots:
                seen_roots.add(key)
                roots.append((child.name, child.name, child))

    total_chunks = 0
    indexed_files = 0
    active_source_ids: set[str] = set()
    for sp_id, sp_name, root_dir in roots:
        real_root = os.path.normpath(os.path.realpath(str(root_dir)))
        root_prefix = real_root + os.sep
        for fp in sorted(root_dir.rglob("*")):
            if indexed_files >= _SHARED_SPACE_MAX_FILES:
                break
            if not fp.is_file() or fp.suffix.lower() not in _SHARED_SPACE_TEXT_EXTS:
                continue
            real_fp = os.path.normpath(os.path.realpath(str(fp)))
            if not real_fp.startswith(root_prefix):
                continue
            try:
                if fp.stat().st_size > _SHARED_SPACE_MAX_FILE_BYTES:
                    continue
                content = fp.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                continue
            if not content:
                continue
            rel = fp.relative_to(root_dir).as_posix()
            sid = f"{sp_id}:{rel}"
            active_source_ids.add(sid)
            total_chunks += index_document(
                config,
                project_id="",
                source_type="shared_space",
                source_id=sid,
                title=f"Espacio {sp_name} · {rel}",
                text=content,
                embed_model=embed_model,
                auto_embed=False,
                requester=requester,
            )
            indexed_files += 1

    # Remove stale shared_space chunks whose files or spaces were deleted
    with _connect(rag_db_path(config)) as (conn, _):
        old_rows = conn.execute(
            "SELECT DISTINCT source_id FROM rag_chunks WHERE source_type = 'shared_space'"
        ).fetchall()
    for row in old_rows:
        old_sid = str(row[0] or "")
        if old_sid and old_sid not in active_source_ids:
            delete_source_chunks(config, source_type="shared_space", source_id=old_sid)

    return total_chunks


def reindex_workspace_rag(
    config: AppConfig,
    *,
    compute_embeddings: bool = False,
    embed_model_override: str = "",
    requester: Callable[..., Any] = request_json,
) -> dict[str, int]:
    """Rebuild the local RAG index from all projects, files, project conversations, and memory."""
    from llmctl.history import list_project_files, list_projects, list_web_conversations
    from llmctl.user_context import load_user_memory

    embed_model: str | None = None
    if compute_embeddings:
        embed_model = embed_model_override.strip() or detect_embedding_model(config)
    clear_rag_index(config)

    proj_chunks = 0
    file_chunks = 0
    conv_chunks = 0
    mem_chunks = 0

    for proj in list_projects(config):
        body_parts = [p for p in (proj.description, proj.instructions) if p.strip()]
        if body_parts:
            proj_chunks += index_document(
                config,
                project_id=proj.id,
                source_type="project_instructions",
                source_id=proj.id,
                title=f"Instrucciones · {proj.name}",
                text="\n\n".join(body_parts),
                embed_model=embed_model,
                requester=requester,
            )
        for pfile in list_project_files(config, proj.id, include_content=True):
            if pfile.content.strip():
                file_chunks += index_document(
                    config,
                    project_id=proj.id,
                    source_type="project_file",
                    source_id=pfile.id,
                    title=pfile.filename,
                    text=pfile.content,
                    embed_model=embed_model,
                    requester=requester,
                )
        for conv in list_web_conversations(config, limit=2000, project_id=proj.id):
            conv_text = "\n\n".join(
                f"{str(m.get('role') or 'user').upper()}: {str(m.get('content') or '').strip()}"
                for m in conv.messages
                if str(m.get("content") or "").strip()
            )
            if conv_text:
                conv_chunks += index_document(
                    config,
                    project_id=proj.id,
                    source_type="conversation",
                    source_id=conv.id,
                    title=conv.title,
                    text=conv_text,
                    embed_model=embed_model,
                    requester=requester,
                )

    for conv in list_web_conversations(config, limit=2000, project_id=""):
        conv_text = "\n\n".join(
            f"{str(m.get('role') or 'user').upper()}: {str(m.get('content') or '').strip()}"
            for m in conv.messages
            if str(m.get("content") or "").strip()
        )
        if conv_text:
            conv_chunks += index_document(
                config,
                project_id="",
                source_type="conversation",
                source_id=conv.id,
                title=conv.title,
                text=conv_text,
                embed_model=embed_model,
                requester=requester,
            )

    mem = load_user_memory(config)
    for fact in mem.facts:
        mem_chunks += index_document(
            config,
            project_id="",
            source_type="memory",
            source_id=fact.id,
            title=f"Memoria · {fact.category}",
            text=f"[{fact.category}] {fact.text}",
            embed_model=embed_model,
            auto_embed=False,
            requester=requester,
        )

    shared_chunks = index_shared_spaces(
        config,
        embed_model=embed_model,
        requester=requester,
    )

    return {
        "project_chunks": proj_chunks,
        "file_chunks": file_chunks,
        "conversation_chunks": conv_chunks,
        "memory_chunks": mem_chunks,
        "shared_space_chunks": shared_chunks,
        "total_chunks": proj_chunks + file_chunks + conv_chunks + mem_chunks + shared_chunks,
    }
