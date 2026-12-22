"""Phase C.1 regression tests: 0-SCC import graph, sqlite_store, turn_engine, and scalability."""

from __future__ import annotations

import ast
import http.client
import os
import sqlite3
import threading
import time
from pathlib import Path
from unittest.mock import patch

from llmctl.config import AppConfig
from llmctl.live_sync import StateWatcherDaemon
from llmctl.notifications import NotificationBus
from llmctl.sqlite_store import invalidate_sqlite_cache, open_sqlite
from llmctl.turn_engine import ContextOverflowController, clip_tool_result
from llmctl.web_ui import WebUIState, _LlmctlWebServer, _make_handler


def test_import_graph_has_zero_strongly_connected_components() -> None:
    """Ensure the entire src/llmctl package forms a strict DAG (0 SCCs)."""
    root = Path(__file__).resolve().parent.parent / "src" / "llmctl"
    mods: dict[str, Path] = {}
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root.parent).with_suffix("")
        name = ".".join(rel.parts)
        if name.endswith(".__init__"):
            name = name[:-9]
        mods[name] = p

    edges: dict[str, set[str]] = {m: set() for m in mods}
    for m, p in mods.items():
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                target = node.module
                if node.level > 0:
                    base = m.split(".")[: -node.level]
                    target = ".".join(base + ([node.module] if node.module else []))
                if target in mods and target != m:
                    edges[m].add(target)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in mods and alias.name != m:
                        edges[m].add(alias.name)

    index = [0]
    stack: list[str] = []
    on_stack: set[str] = set()
    idx: dict[str, int] = {}
    low: dict[str, int] = {}
    sccs: list[list[str]] = []

    def strongconnect(v: str) -> None:
        idx[v] = low[v] = index[0]
        index[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in sorted(edges[v]):
            if w not in idx:
                strongconnect(w)
                low[v] = min(low[v], low[w])
            elif w in on_stack:
                low[v] = min(low[v], idx[w])
        if low[v] == idx[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                sccs.append(sorted(comp))

    for v in sorted(mods):
        if v not in idx:
            strongconnect(v)

    assert sccs == [], f"Unexpected circular import SCCs detected: {sccs}"


def test_sqlite_store_open_caches_init_and_invalidates(tmp_path: Path) -> None:
    db_path = tmp_path / "sample.db"
    cache: dict[tuple[str, int], str] = {}
    lock = threading.Lock()
    init_calls = 0

    def _init(conn: sqlite3.Connection) -> str:
        nonlocal init_calls
        init_calls += 1
        conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, v TEXT)")
        return "ready"

    with open_sqlite(db_path, init_fn=_init, cache=cache, lock=lock) as (conn, meta):
        assert meta == "ready"
        conn.execute("INSERT INTO items (v) VALUES ('a')")

    with open_sqlite(db_path, init_fn=_init, cache=cache, lock=lock) as (conn, meta):
        assert meta == "ready"
        rows = conn.execute("SELECT v FROM items").fetchall()
        assert rows == [("a",)]

    assert init_calls == 1
    if os.name != "nt":
        assert (db_path.stat().st_mode & 0o777) == 0o600

    invalidate_sqlite_cache(cache, lock, db_path)
    assert cache == {}


def test_turn_engine_clip_and_recover_supports_conv_id(app_config: AppConfig) -> None:
    clipped = clip_tool_result("x" * 20000, ctx_size=512)
    assert len(clipped) < 20000
    assert "truncado" in clipped

    ctrl = ContextOverflowController(ctx_size=2048, tools=[], tools_enabled=False, max_retries=2)
    recovered, msgs = ctrl.recover(
        "request (3000 tokens) exceeds the available context size (1024 tokens)",
        config=app_config,
        model="demo",
        messages=[{"role": "user", "content": "hola"}],
        conv_id="conv-123",
        cancel_check=lambda: False,
        requester=lambda *a, **kw: {},
    )
    assert recovered is True
    assert ctrl.ctx_size == 1024
    assert ctrl.retries_used == 1
    assert isinstance(msgs, list)


def test_state_watcher_skips_disk_poll_when_no_sse_subscribers(app_config: AppConfig) -> None:
    bus = NotificationBus()
    watcher = StateWatcherDaemon(app_config, bus=bus, poll_interval_s=0.5)
    watcher._poll_interval_s = 0.05
    calls = 0

    def _fake_poll(*, check_router: bool = True) -> list[str]:
        nonlocal calls
        calls += 1
        return []

    with patch.object(watcher, "poll_once", side_effect=_fake_poll):
        watcher.start()
        time.sleep(0.18)
        assert calls == 0
        sub_q = bus.subscribe()
        try:
            time.sleep(0.18)
            assert calls >= 1
        finally:
            bus.unsubscribe(sub_q)
            watcher.stop()


def test_bounded_web_server_returns_503_when_worker_semaphore_exhausted(
    app_config: AppConfig,
) -> None:
    state = WebUIState(app_config, proxy_enabled=False)
    handler_cls = _make_handler(state)
    srv = _LlmctlWebServer(("127.0.0.1", 0), handler_cls, ui_state=state, max_workers=1)
    # Artificially hold the single worker slot so the next request hits 503 fast
    assert srv._worker_sem.acquire(blocking=False) is True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        host, port = srv.server_address
        conn = http.client.HTTPConnection(str(host), int(port), timeout=5.0)
        try:
            conn.request("GET", "/api/health")
            resp = conn.getresponse()
            body = resp.read().decode("utf-8", errors="replace")
            assert resp.status == 503
            assert "busy" in body.lower()
        finally:
            conn.close()
    finally:
        srv._worker_sem.release()
        srv.shutdown()
        srv.server_close()
        t.join(timeout=3.0)
