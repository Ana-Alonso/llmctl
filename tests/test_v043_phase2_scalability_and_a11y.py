"""Post-v0.43.0 Phase 2 regression tests: scalability bounds, WCAG 2.2 markers, and packaging."""

from __future__ import annotations

import threading
import tomllib
from pathlib import Path

from llmctl.notifications import NotificationBus
from llmctl.sqlite_store import open_sqlite
from llmctl.web_sessions import LoginRateLimiter
from llmctl.web_spa import SPA_CSS, SPA_HTML
from llmctl.web_ui import MAX_JOB_HISTORY_EVENTS, _ResearchJob


def test_research_job_history_events_is_bounded_and_tracks_dropped() -> None:
    job = _ResearchJob(job_id="job-1")
    total = MAX_JOB_HISTORY_EVENTS + 15
    for i in range(total):
        job.push("token", {"i": i})
    assert len(job.history_events) == MAX_JOB_HISTORY_EVENTS
    assert job.dropped_events == 15
    assert job.history_events[0]["data"]["i"] == 15
    assert job.history_events[-1]["data"]["i"] == total - 1


def test_notification_bus_enforces_max_subscribers_with_shutdown_eviction() -> None:
    bus = NotificationBus(max_subscribers=2)
    q1 = bus.subscribe()
    q2 = bus.subscribe()
    q3 = bus.subscribe()
    assert q1.get_nowait() == {"event": "__shutdown__"}
    assert bus.publish({"event": "ping"}) == 2
    assert q2.get_nowait() == {"event": "ping"}
    assert q3.get_nowait() == {"event": "ping"}


def test_login_rate_limiter_enforces_max_keys_cap() -> None:
    limiter = LoginRateLimiter(max_attempts=5, window_seconds=300.0, max_keys=16)
    for i in range(40):
        limiter.record_failure(f"10.0.0.{i}")
    assert len(limiter._failures) <= 16


def test_sqlite_store_sets_wal_normal_and_autocheckpoint(tmp_path: Path) -> None:
    db_path = tmp_path / "wal_check.db"
    cache: dict[tuple[str, int], None] = {}
    lock = threading.Lock()
    with open_sqlite(
        db_path,
        init_fn=lambda c: (
            c.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY)") and None
        ),
        cache=cache,
        lock=lock,
    ) as (conn, _meta):
        sync_val = conn.execute("PRAGMA synchronous").fetchone()[0]
        auto_val = conn.execute("PRAGMA wal_autocheckpoint").fetchone()[0]
    assert sync_val == 1  # NORMAL
    assert auto_val == 1000


def test_phase2_wcag_and_pyproject_classifiers_clean() -> None:
    assert 'id="slashMenu" role="listbox"' in SPA_HTML
    assert 'id="atMenu" role="listbox"' in SPA_HTML
    assert 'id="notifPushChk" aria-label=' in SPA_HTML
    assert '<h2 id="uiModalTitle">' in SPA_HTML
    assert '[role="button"]:focus-visible' in SPA_CSS
    assert ".mem-add-grid" in SPA_CSS

    pyproj = Path(__file__).resolve().parent.parent / "pyproject.toml"
    data = tomllib.loads(pyproj.read_text(encoding="utf-8"))
    classifiers = data["project"]["classifiers"]
    assert len(classifiers) == len(set(classifiers)), "Duplicate classifier in pyproject.toml"
