"""Shared SQLite connection lifecycle, PRAGMA setup, and one-time init cache."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import threading
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")


SqliteCacheKey = tuple[str, int]


def sqlite_cache_key(db_path: Path) -> SqliteCacheKey | None:
    """Return a stable (resolved_path, inode) key for a non-empty SQLite file."""
    try:
        st = db_path.stat()
    except OSError:
        return None
    if st.st_size <= 0:
        return None
    return (str(db_path.resolve()), int(st.st_ino))


def unlink_sqlite_sidecars(db_path: Path) -> None:
    """Remove SQLite WAL/SHM sidecar files if present."""
    for suffix in ("-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)


_REGISTRY_LOCK = threading.Lock()
_REGISTERED_CACHES: dict[int, tuple[dict[SqliteCacheKey, Any], threading.Lock]] = {}


def invalidate_sqlite_cache(
    cache: dict[SqliteCacheKey, T],
    lock: threading.Lock,
    db_path: Path,
) -> None:
    """Remove all cached init entries for `db_path` after unlink/reset."""
    resolved = str(db_path.resolve())
    with lock:
        for k in [k for k in cache if k[0] == resolved]:
            cache.pop(k, None)


def invalidate_all_sqlite_caches(db_path: Path | None = None) -> None:
    """Invalidate cached init entries across all registered SQLite caches."""
    with _REGISTRY_LOCK:
        entries = list(_REGISTERED_CACHES.values())
    resolved = str(db_path.resolve()) if db_path is not None else None
    for cache, lock in entries:
        with lock:
            if resolved is None:
                cache.clear()
            else:
                for k in [k for k in cache if k[0] == resolved]:
                    cache.pop(k, None)


_CACHE_MISS: Any = object()


@contextlib.contextmanager
def open_sqlite(
    db_path: Path,
    *,
    init_fn: Callable[[sqlite3.Connection], T],
    cache: dict[SqliteCacheKey, T],
    lock: threading.Lock,
    timeout: float = 10.0,
) -> Generator[tuple[sqlite3.Connection, T], None, None]:
    """Open a SQLite DB with WAL, busy_timeout, secure_delete, 0600 perms, and cached init."""
    cache_id = id(cache)
    if cache_id not in _REGISTERED_CACHES:
        with _REGISTRY_LOCK:
            _REGISTERED_CACHES[cache_id] = (cache, lock)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    existed = db_path.exists()
    cache_key = sqlite_cache_key(db_path) if existed else None
    cached_meta: Any = cache.get(cache_key, _CACHE_MISS) if cache_key is not None else _CACHE_MISS
    conn = sqlite3.connect(str(db_path), timeout=timeout)
    try:
        conn.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
        if cached_meta is _CACHE_MISS:
            with lock:
                cur_key = sqlite_cache_key(db_path) if db_path.exists() else None
                cur_meta: Any = (
                    cache.get(cur_key, _CACHE_MISS) if cur_key is not None else _CACHE_MISS
                )
                if cur_meta is not _CACHE_MISS:
                    conn.execute("PRAGMA secure_delete = ON")
                    meta: T = cur_meta
                else:
                    conn.execute("PRAGMA journal_mode = WAL")
                    conn.execute("PRAGMA synchronous = NORMAL")
                    conn.execute("PRAGMA wal_autocheckpoint = 1000")
                    conn.execute("PRAGMA secure_delete = ON")
                    meta = init_fn(conn)
                    conn.commit()
                    if not existed and os.name != "nt":
                        with contextlib.suppress(OSError):
                            os.chmod(db_path, 0o600)
                    new_key = sqlite_cache_key(db_path)
                    if new_key is not None:
                        cache[new_key] = meta
        else:
            conn.execute("PRAGMA secure_delete = ON")
            meta = cached_meta
        yield conn, meta
        if conn.in_transaction:
            conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
