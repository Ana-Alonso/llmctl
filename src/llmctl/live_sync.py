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
        if path.is_dir():
            count = 0
            latest = 0
            for child in path.rglob("*"):
                try:
                    st = child.stat()
                except OSError:
                    continue
                count += 1
                if st.st_mtime_ns > latest:
                    latest = st.st_mtime_ns
            return (latest, count)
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

    def _watched_files(self) -> list[tuple[str, Path, str, str]]:
        from llmctl.users import config_for_user, list_users

        cfg_dir = self._config.config_file.parent
        entries: list[tuple[str, Path, str, str]] = [
            ("models_ini", self._config.models_ini, "models_updated", ""),
            ("config_toml", self._config.config_file, "models_updated", ""),
            ("node_link", cfg_dir / "node_link.json", "nodes_updated", ""),
            ("users", cfg_dir / "users.json", "users_updated", ""),
            ("global_schedules_db", cfg_dir / "global_schedules.db", "schedule_updated", ""),
            (
                "global_schedules_wal",
                cfg_dir / "global_schedules.db-wal",
                "schedule_updated",
                "",
            ),
        ]
        user_pairs: list[tuple[str, AppConfig]] = []
        with contextlib.suppress(Exception):
            user_pairs = [
                (u.id, config_for_user(self._config, u.id)) for u in list_users(self._config)
            ]
        if not user_pairs:
            user_pairs = [("default", self._config)]
        for uid, ucfg in user_pairs:
            u_cfg_dir = ucfg.config_file.parent
            u_st_dir = ucfg.state_dir
            entries.extend(
                [
                    (f"{uid}:mcps", u_cfg_dir / "mcps.json", "mcp_updated", uid),
                    (f"{uid}:mcp_servers", u_cfg_dir / "mcp_servers.json", "mcp_updated", uid),
                    (f"{uid}:nodes", u_cfg_dir / "nodes.json", "nodes_updated", uid),
                    (f"{uid}:schedules_db", u_cfg_dir / "schedules.db", "schedule_updated", uid),
                    (
                        f"{uid}:schedules_wal",
                        u_cfg_dir / "schedules.db-wal",
                        "schedule_updated",
                        uid,
                    ),
                    (f"{uid}:clock_json", u_st_dir / "clock.json", "schedule_updated", uid),
                    (f"{uid}:user_memory", u_cfg_dir / "user_memory.json", "memory_updated", uid),
                    (
                        f"{uid}:user_memory_legacy",
                        u_st_dir / "user_memory.json",
                        "memory_updated",
                        uid,
                    ),
                    (
                        f"{uid}:slash_commands",
                        u_cfg_dir / "slash_commands.json",
                        "commands_updated",
                        uid,
                    ),
                    (f"{uid}:skills_dir", ucfg.skills_dir, "commands_updated", uid),
                    (f"{uid}:rag_config", u_st_dir / "rag_config.json", "commands_updated", uid),
                ]
            )
        return entries

    def _snapshot_files(self) -> dict[str, tuple[int, int]]:
        return {key: _file_sig(path) for key, path, _ev, _uid in self._watched_files()}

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

        for key, path, ev_name, uid in self._watched_files():
            sig = _file_sig(path)
            prev = self._file_sigs.get(key)
            if prev is not None and sig != prev:
                self._file_sigs[key] = sig
                dedup_key = f"{uid}:{ev_name}"
                if dedup_key not in emitted_set:
                    emitted_set.add(dedup_key)
                    emitted.append(ev_name)
                    payload: dict[str, Any] = {"event": ev_name, "source": "disk", "ts": now_ts}
                    if uid:
                        payload["user_id"] = uid
                    self._bus.publish(payload)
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
                        and "models_updated" not in emitted
                    ):
                        emitted_set.add(":models_updated")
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
            if not self._bus.has_subscribers():
                continue
            self._tick_count += 1
            do_router = (self._tick_count % self._router_check_every) == 0
            with contextlib.suppress(Exception):
                self.poll_once(check_router=do_router)


class NodeSyncDaemon:
    """Automatic background sync + heartbeat daemon between central servers and child nodes.

    - On a linked child node (`node_link.json` enabled): registers & heartbeats itself on the
      central server and automatically synchronizes user state whenever changes occur.
    - On a central server: periodically refreshes registered child nodes' health/models and
      pushes live SSE `nodes_updated` notifications when availability changes.
    """

    def __init__(
        self,
        config: AppConfig,
        *,
        bus: NotificationBus | None = None,
        interval_s: float = 30.0,
    ) -> None:
        self._config = config
        self._bus = bus or get_notification_bus()
        self._interval_s = max(5.0, float(interval_s))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_local_fp = ""
        self._last_central_fp = ""
        self._last_auto_update_ver = ""
        self._last_node_statuses: dict[str, tuple[str, tuple[str, ...]]] = {}

    def _maybe_trigger_queued_update(self, res: dict[str, Any]) -> bool:
        """Apply a central-requested auto-update in background when target_version > local."""
        if not res.get("update_requested"):
            return False
        target_ver = str(res.get("target_version") or "").strip().lstrip("vV")
        if not target_ver or target_ver == self._last_auto_update_ver:
            return False
        from llmctl import __version__
        from llmctl.updater import is_newer_version, update_local_llmctl

        if not is_newer_version(target_ver, __version__):
            return False
        self._last_auto_update_ver = target_ver

        def _bg_update() -> None:
            with contextlib.suppress(Exception):
                update_local_llmctl(restart=True, detached_restart=True)
                self._bus.publish({"event": "nodes_updated", "source": "node_auto_update"})

        threading.Thread(target=_bg_update, name="llmctl-node-auto-update", daemon=True).start()
        return True

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_loop, name="llmctl-node-sync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def sync_once(self, *, force: bool = False) -> dict[str, Any]:
        """Run one sync/heartbeat tick (safe to invoke directly from tests or API endpoints)."""
        from llmctl.node_sync import sync_node_with_central
        from llmctl.nodes import (
            ensure_persistent_ssh_bridge,
            load_node_link,
            load_nodes,
            register_node_with_central,
            test_and_refresh_node,
        )

        link = load_node_link(self._config)
        if link is not None and link.enabled:
            if link.central_ssh.strip() and link.auto_bridge:
                with contextlib.suppress(Exception):
                    ensure_persistent_ssh_bridge(self._config, link)
                    link = load_node_link(self._config) or link
            if link.auto_sync or force:
                res = sync_node_with_central(
                    self._config,
                    link,
                    force=force,
                    last_local_fp=self._last_local_fp,
                    last_central_fp=self._last_central_fp,
                )
                if res.get("local_fingerprint"):
                    self._last_local_fp = str(res["local_fingerprint"])
                if res.get("central_fingerprint"):
                    self._last_central_fp = str(res["central_fingerprint"])
                if res.get("pulled"):
                    self._bus.publish({"event": "conversations_updated", "source": "node_sync"})
                    self._bus.publish({"event": "projects_updated", "source": "node_sync"})
                    self._bus.publish(
                        {"event": "memory_updated", "source": "node_sync", "added": 0}
                    )
                self._maybe_trigger_queued_update(res)
                self._bus.publish({"event": "nodes_updated", "source": "node_sync"})
                return res
            reg = register_node_with_central(self._config, link)
            self._maybe_trigger_queued_update(reg)
            self._bus.publish({"event": "nodes_updated", "source": "node_heartbeat"})
            return reg

        # Central server mode: refresh registered child nodes across ALL users & notify UI
        from llmctl.users import config_for_user, list_users

        user_cfgs: list[tuple[str, AppConfig]] = []
        with contextlib.suppress(Exception):
            user_cfgs = [
                (u.id, config_for_user(self._config, u.id)) for u in list_users(self._config)
            ]
        if not user_cfgs:
            user_cfgs = [("default", self._config)]

        changed = False
        checked = 0
        for uid, ucfg in user_cfgs:
            for node in load_nodes(ucfg):
                if not node.enabled:
                    continue
                checked += 1
                with contextlib.suppress(Exception):
                    refreshed = test_and_refresh_node(ucfg, node.id, timeout=2.0)
                    sig = (refreshed.last_status, tuple(refreshed.cached_models))
                    status_key = f"{uid}:{node.id}"
                    if self._last_node_statuses.get(status_key) != sig:
                        self._last_node_statuses[status_key] = sig
                        changed = True
        if changed:
            self._bus.publish({"event": "nodes_updated", "source": "central_poll"})
        return {"ok": True, "mode": "central", "checked": checked, "changed": changed}

    def _run_loop(self) -> None:
        # Short startup delay so local server is ready before initial heartbeat/sync
        if self._stop.wait(2.5):
            return
        while not self._stop.is_set():
            with contextlib.suppress(Exception):
                self.sync_once(force=False)
            from llmctl.nodes import load_node_link

            link = load_node_link(self._config)
            wait_s = (
                float(link.sync_interval_s)
                if (link is not None and link.enabled and link.sync_interval_s >= 10)
                else self._interval_s
            )
            if self._stop.wait(wait_s):
                break
