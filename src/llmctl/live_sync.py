"""Zero-dependency background watcher for real-time Web UI hot-reload & live state sync."""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.notifications import NotificationBus, get_notification_bus
from llmctl.service.base import list_router_models


def _file_sig(path: Path) -> tuple[int, int]:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


class StateWatcherDaemon:
    """Watches config/state files and live router loaded models, pushing SSE updates on change."""

    def __init__(
        self,
        config: AppConfig,
        *,
        bus: NotificationBus | None = None,
        poll_interval_s: float = 2.0,
        router_check_every: int = 2,
        router_lister: Callable[..., tuple[bool, list[dict[str, Any]]]] = list_router_models,
    ) -> None:
        self._config = config
        self._bus = bus or get_notification_bus()
        self._poll_interval_s = max(0.5, float(poll_interval_s))
        self._router_check_every = max(1, int(router_check_every))
        self._router_lister = router_lister
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._file_sigs: dict[str, tuple[int, int]] = {}
        self._last_loaded: frozenset[str] | None = None
        self._tick_count = 0

    def _watched_files(self) -> list[tuple[str, Path, str]]:
        cfg_dir = self._config.config_file.parent
        st_dir = self._config.state_dir
        return [
            ("models_ini", self._config.models_ini, "models_updated"),
            ("config_toml", self._config.config_file, "models_updated"),
            ("mcp_servers", cfg_dir / "mcp_servers.json", "mcp_updated"),
            ("nodes", cfg_dir / "nodes.json", "nodes_updated"),
            ("schedules_db", cfg_dir / "schedules.db", "schedule_updated"),
            ("clock_json", st_dir / "clock.json", "schedule_updated"),
            ("user_memory", st_dir / "user_memory.json", "memory_updated"),
            ("slash_commands", cfg_dir / "slash_commands.json", "commands_updated"),
        ]

    def _snapshot_files(self) -> dict[str, tuple[int, int]]:
        return {key: _file_sig(path) for key, path, _ev in self._watched_files()}

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._file_sigs = self._snapshot_files()
        self._thread = threading.Thread(
            target=self._run_loop, name="llmctl-state-watcher", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def poll_once(self, *, check_router: bool = True) -> list[str]:
        """Run one watch cycle; returns the list of SSE event names emitted."""
        if not self._file_sigs:
            self._file_sigs = self._snapshot_files()
            return []

        emitted: list[str] = []
        emitted_set: set[str] = set()
        now_ts = int(time.time())

        for key, path, ev_name in self._watched_files():
            sig = _file_sig(path)
            prev = self._file_sigs.get(key)
            if prev is not None and sig != prev:
                self._file_sigs[key] = sig
                if ev_name not in emitted_set:
                    emitted_set.add(ev_name)
                    emitted.append(ev_name)
                    self._bus.publish({"event": ev_name, "source": "disk", "ts": now_ts})
            else:
                self._file_sigs[key] = sig

        if check_router and self._bus.has_subscribers():
            with contextlib.suppress(Exception):
                ok, rows = self._router_lister(self._config, timeout=1.2)
                if ok:
                    loaded_now = frozenset(
                        str(r.get("id") or "")
                        for r in rows
                        if str(r.get("status") or "").lower() == "loaded" and r.get("id")
                    )
                    if (
                        self._last_loaded is not None
                        and loaded_now != self._last_loaded
                        and "models_updated" not in emitted_set
                    ):
                        emitted_set.add("models_updated")
                        emitted.append("models_updated")
                        self._bus.publish(
                            {
                                "event": "models_updated",
                                "source": "router",
                                "loaded_models": sorted(loaded_now),
                                "ts": now_ts,
                            }
                        )
                    self._last_loaded = loaded_now
        return emitted

    def _run_loop(self) -> None:
        while not self._stop.is_set():
            self._stop.wait(self._poll_interval_s)
            if self._stop.is_set():
                break
            self._tick_count += 1
            do_router = (self._tick_count % self._router_check_every) == 0
            with contextlib.suppress(Exception):
                self.poll_once(check_router=do_router)
