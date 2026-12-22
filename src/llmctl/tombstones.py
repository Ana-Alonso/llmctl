"""Persistent deletion tombstones for bidirectional central <-> node sync.

Extracted into a leaf module (depending only on `config` and `fs_atomic`) so storage
modules (`history`, `scheduler`, `user_context`) can record deletions without creating
circular imports with `privacy`.
"""

from __future__ import annotations

import contextlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.fs_atomic import atomic_write_text

_TOMBSTONES_LOCK = threading.Lock()

TOMBSTONE_CATEGORIES: tuple[str, ...] = (
    "conversations",
    "projects",
    "memory_facts",
    "schedules",
)


def tombstones_path(config: AppConfig) -> Path:
    """Return path to per-user sync deletion tombstones (`tombstones.json`)."""
    return config.state_dir / "tombstones.json"


def synced_central_global_schedules_path(config: AppConfig) -> Path:
    """Return path where secondary nodes cache read-only central global tasks."""
    return config.state_dir / "central_global_schedules.json"


def load_tombstones(config: AppConfig) -> dict[str, dict[str, str]]:
    """Load recorded deletion tombstones (`category -> {key: iso_timestamp}`)."""
    out: dict[str, dict[str, str]] = {cat: {} for cat in TOMBSTONE_CATEGORIES}
    path = tombstones_path(config)
    if not path.is_file():
        return out
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return out
    if not isinstance(raw, dict):
        return out
    for cat in TOMBSTONE_CATEGORIES:
        bucket = raw.get(cat)
        if isinstance(bucket, dict):
            out[cat] = {
                str(k).strip(): str(v).strip()
                for k, v in bucket.items()
                if str(k).strip() and str(v).strip()
            }
    return out


def _save_tombstones(config: AppConfig, data: dict[str, dict[str, str]]) -> None:
    path = tombstones_path(config)
    trimmed: dict[str, dict[str, str]] = {}
    for cat in TOMBSTONE_CATEGORIES:
        items = sorted(data.get(cat, {}).items(), key=lambda kv: kv[1], reverse=True)[:2000]
        trimmed[cat] = dict(items)
    atomic_write_text(path, json.dumps(trimmed, indent=2, ensure_ascii=False) + "\n", mode=0o600)


def record_tombstone(config: AppConfig, category: str, key: str) -> None:
    """Record a deleted item key so bidirectional central <-> node sync never resurrects it."""
    clean_cat = category.strip().lower()
    clean_key = key.strip()
    if clean_cat not in TOMBSTONE_CATEGORIES or not clean_key:
        return
    if clean_cat in {"memory_facts", "schedules"}:
        clean_key = clean_key.lower()
    with _TOMBSTONES_LOCK:
        data = load_tombstones(config)
        data[clean_cat][clean_key] = datetime.now(UTC).isoformat(timespec="seconds")
        with contextlib.suppress(OSError):
            _save_tombstones(config, data)


def merge_tombstones(
    config: AppConfig, incoming: dict[str, Any] | None
) -> dict[str, dict[str, str]]:
    """Merge incoming sync tombstones with local tombstones and persist the union."""
    with _TOMBSTONES_LOCK:
        merged = load_tombstones(config)
        changed = False
        if isinstance(incoming, dict):
            for cat in TOMBSTONE_CATEGORIES:
                inc_bucket = incoming.get(cat)
                if not isinstance(inc_bucket, dict):
                    continue
                for raw_k, raw_ts in inc_bucket.items():
                    k = str(raw_k).strip()
                    ts = str(raw_ts).strip()
                    if not k or not ts:
                        continue
                    if cat in {"memory_facts", "schedules"}:
                        k = k.lower()
                    cur_ts = merged[cat].get(k, "")
                    if ts > cur_ts:
                        merged[cat][k] = ts
                        changed = True
        if changed:
            with contextlib.suppress(OSError):
                _save_tombstones(config, merged)
        return merged
