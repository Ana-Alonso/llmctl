"""Persistent Homelab Web UI session store backed by SQLite (SHA-256 hashed tokens, 0600 perms)."""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
import sqlite3
import threading
import time
from collections.abc import Generator
from pathlib import Path

from llmctl.config import AppConfig

_SCHEMA = """
CREATE TABLE IF NOT EXISTS web_sessions (
    token_hash TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    user_id TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_web_sessions_exp ON web_sessions (expires_at);
"""


def sessions_db_path(config: AppConfig) -> Path:
    """Return the local SQLite path for persistent Homelab Web UI sessions."""
    return config.state_dir / "sessions.db"


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


_INIT_SESS_LOCK = threading.Lock()
_INIT_SESS_DBS: set[tuple[str, int, int]] = set()


def _sess_cache_key(db_path: Path) -> tuple[str, int, int] | None:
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
    is_new = not db_path.exists()
    cache_key = _sess_cache_key(db_path) if not is_new else None
    needs_init = cache_key is None or cache_key not in _INIT_SESS_DBS
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    try:
        conn.execute("PRAGMA busy_timeout = 10000")
        if needs_init:
            with _INIT_SESS_LOCK:
                cur_key = _sess_cache_key(db_path) if db_path.exists() else None
                if cur_key is None or cur_key not in _INIT_SESS_DBS:
                    conn.execute("PRAGMA journal_mode = WAL")
                    conn.execute("PRAGMA secure_delete = ON")
                    conn.executescript(_SCHEMA)
                    cols = {
                        str(r[1])
                        for r in conn.execute("PRAGMA table_info(web_sessions)").fetchall()
                    }
                    if "user_id" not in cols:
                        conn.execute(
                            "ALTER TABLE web_sessions ADD COLUMN user_id TEXT NOT NULL DEFAULT ''"
                        )
                    conn.commit()
                    if is_new and os.name != "nt":
                        with contextlib.suppress(OSError):
                            os.chmod(db_path, 0o600)
                    new_key = _sess_cache_key(db_path)
                    if new_key is not None:
                        _INIT_SESS_DBS.add(new_key)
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


def create_persistent_session(
    config: AppConfig, *, ttl_seconds: float = 7 * 86400.0, user_id: str = ""
) -> str:
    """Create a random session token, store only its SHA-256 hash in SQLite, and return it."""
    token = secrets.token_urlsafe(32)
    now = time.time()
    exp = now + max(60.0, float(ttl_seconds))
    thash = _hash_token(token)
    uid = user_id.strip()
    with _connect(sessions_db_path(config)) as conn:
        conn.execute("DELETE FROM web_sessions WHERE expires_at <= ?", (now,))
        conn.execute(
            "INSERT OR REPLACE INTO web_sessions (token_hash, created_at, expires_at, user_id) "
            "VALUES (?, ?, ?, ?)",
            (thash, now, exp, uid),
        )
    return token


def get_persistent_session_info(config: AppConfig, token: str) -> tuple[str, float] | None:
    """Return `(bound_user_id, expires_at)` if *token* is valid and unexpired, else `None`."""
    clean = token.strip()
    if not clean:
        return None
    db_path = sessions_db_path(config)
    if not db_path.is_file():
        return None
    now = time.time()
    thash = _hash_token(clean)
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                "SELECT expires_at, user_id FROM web_sessions WHERE token_hash = ?", (thash,)
            ).fetchone()
            if not row:
                return None
            exp = float(row[0])
            if exp <= now:
                conn.execute("DELETE FROM web_sessions WHERE token_hash = ?", (thash,))
                return None
            return str(row[1] or ""), exp
    except (sqlite3.Error, OSError):
        return None


def get_persistent_session_user_id(config: AppConfig, token: str) -> str | None:
    """Return bound `user_id` (`''` for global session) if valid/unexpired, else `None`."""
    info = get_persistent_session_info(config, token)
    return info[0] if info is not None else None


def validate_persistent_session(config: AppConfig, token: str) -> bool:
    """Return True if *token* matches a non-expired persistent session in SQLite."""
    return get_persistent_session_user_id(config, token) is not None


def revoke_persistent_session(config: AppConfig, token: str) -> bool:
    """Revoke one session token from SQLite."""
    clean = token.strip()
    if not clean:
        return False
    db_path = sessions_db_path(config)
    if not db_path.is_file():
        return False
    try:
        with _connect(db_path) as conn:
            cur = conn.execute(
                "DELETE FROM web_sessions WHERE token_hash = ?", (_hash_token(clean),)
            )
            return cur.rowcount > 0
    except (sqlite3.Error, OSError):
        return False


def list_persistent_sessions(
    config: AppConfig, *, current_token: str = "", user_id: str | None = None
) -> list[dict[str, object]]:
    """Return active non-expired persistent sessions without exposing raw tokens."""
    db_path = sessions_db_path(config)
    if not db_path.is_file():
        return []
    now = time.time()
    cur_hash = _hash_token(current_token.strip()) if current_token.strip() else ""
    filter_uid = user_id.strip() if isinstance(user_id, str) else None
    out: list[dict[str, object]] = []
    try:
        with _connect(db_path) as conn:
            conn.execute("DELETE FROM web_sessions WHERE expires_at <= ?", (now,))
            if filter_uid is not None:
                rows = conn.execute(
                    "SELECT token_hash, created_at, expires_at, user_id FROM web_sessions "
                    "WHERE user_id = ? ORDER BY created_at DESC",
                    (filter_uid,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT token_hash, created_at, expires_at, user_id FROM web_sessions "
                    "ORDER BY created_at DESC"
                ).fetchall()
            for thash, created_at, expires_at, uid in rows:
                s_hash = str(thash)
                out.append(
                    {
                        "id_prefix": s_hash[:8],
                        "created_at": float(created_at),
                        "expires_at": float(expires_at),
                        "user_id": str(uid or ""),
                        "is_current": bool(cur_hash and s_hash == cur_hash),
                    }
                )
    except (sqlite3.Error, OSError):
        return []
    return out


def revoke_user_persistent_sessions(config: AppConfig, user_id: str) -> int:
    """Revoke all persistent sessions bound to *user_id*."""
    clean_uid = user_id.strip()
    if not clean_uid:
        return 0
    db_path = sessions_db_path(config)
    if not db_path.is_file():
        return 0
    try:
        with _connect(db_path) as conn:
            cur = conn.execute("DELETE FROM web_sessions WHERE user_id = ?", (clean_uid,))
            return max(0, int(cur.rowcount or 0))
    except (sqlite3.Error, OSError):
        return 0


def revoke_other_persistent_sessions(
    config: AppConfig, *, keep_token: str = "", user_id: str | None = None
) -> int:
    """Revoke active persistent sessions except *keep_token* (optionally scoped to *user_id*)."""
    db_path = sessions_db_path(config)
    if not db_path.is_file():
        return 0
    keep = keep_token.strip()
    filter_uid = user_id.strip() if isinstance(user_id, str) else None
    try:
        with _connect(db_path) as conn:
            if filter_uid is not None and keep:
                cur = conn.execute(
                    "DELETE FROM web_sessions WHERE user_id = ? AND token_hash != ?",
                    (filter_uid, _hash_token(keep)),
                )
            elif filter_uid is not None:
                cur = conn.execute(
                    "DELETE FROM web_sessions WHERE user_id = ?",
                    (filter_uid,),
                )
            elif keep:
                cur = conn.execute(
                    "DELETE FROM web_sessions WHERE token_hash != ?",
                    (_hash_token(keep),),
                )
            else:
                cur = conn.execute("DELETE FROM web_sessions")
            return max(0, int(cur.rowcount or 0))
    except (sqlite3.Error, OSError):
        return 0


def clear_persistent_sessions(config: AppConfig) -> int:
    """Delete all stored Homelab Web UI sessions and remove `sessions.db`."""
    db_path = sessions_db_path(config)
    if not db_path.is_file():
        return 0
    removed = 0
    with contextlib.suppress(sqlite3.Error, OSError), _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM web_sessions")
        removed = max(0, int(cur.rowcount or 0))
    db_path.unlink(missing_ok=True)
    for suffix in ("-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    resolved = str(db_path.resolve())
    with _INIT_SESS_LOCK:
        _INIT_SESS_DBS.difference_update({k for k in _INIT_SESS_DBS if k[0] == resolved})
    return removed


class LoginRateLimiter:
    """Thread-safe sliding-window rate limiter for Homelab Web UI login attempts."""

    def __init__(self, *, max_attempts: int = 8, window_seconds: float = 300.0) -> None:
        self._max_attempts = max(1, int(max_attempts))
        self._window = max(10.0, float(window_seconds))
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}

    def _prune(self, key: str, now: float) -> list[float]:
        cutoff = now - self._window
        recent = [ts for ts in self._failures.get(key, []) if ts > cutoff]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def check(self, key: str) -> tuple[bool, int]:
        """Return `(allowed, retry_after_seconds)` for client *key*."""
        now = time.time()
        with self._lock:
            recent = self._prune(key, now)
            if len(recent) >= self._max_attempts:
                retry_after = max(1, int(self._window - (now - recent[0])) + 1)
                return False, retry_after
            return True, 0

    def record_failure(self, key: str) -> int:
        """Record one failed login attempt and return current failure count in window."""
        now = time.time()
        with self._lock:
            recent = self._prune(key, now)
            recent.append(now)
            self._failures[key] = recent
            return len(recent)

    def reset(self, key: str) -> None:
        """Clear recorded failures for client *key* after a successful login."""
        with self._lock:
            self._failures.pop(key, None)
