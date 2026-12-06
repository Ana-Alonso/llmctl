"""Tests for v0.23.0: real-time SSE live sync, StateWatcherDaemon, boot_id hot reload."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path
from typing import Any

from llmctl import __version__
from llmctl.config import AppConfig
from llmctl.history import save_web_conversation
from llmctl.live_sync import StateWatcherDaemon
from llmctl.notifications import NotificationBus, get_notification_bus
from llmctl.presets import add_preset
from llmctl.web_spa import SPA_JS
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf",
        skills_dir=tmp_path / "skills",
        state_dir=state_dir,
        log_dir=tmp_path / "logs",
        api_root="http://127.0.0.1:18081",
    )


def test_state_watcher_detects_disk_and_router_changes(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    bus = NotificationBus()
    router_calls = {"n": 0}
    router_state: list[dict[str, Any]] = [{"id": "qwen-a", "status": "unloaded"}]

    def _fake_router(_c: AppConfig, **_kw: Any) -> tuple[bool, list[dict[str, Any]]]:
        router_calls["n"] += 1
        return True, list(router_state)

    watcher = StateWatcherDaemon(cfg, bus=bus, router_lister=_fake_router)
    # Initial baseline snapshot emits nothing
    assert watcher.poll_once(check_router=True) == []
    # Without subscribers, router must NOT be polled
    assert router_calls["n"] == 0

    sub = bus.subscribe()
    try:
        # 1) Disk edit to models.ini (e.g. CLI `llmctl add`) emits models_updated
        add_preset(cfg.models_ini, "qwen-a", "org/QwenA-GGUF:Q4_K_M")
        ev1 = watcher.poll_once(check_router=True)
        assert "models_updated" in ev1
        msg1 = sub.get_nowait()
        assert msg1["event"] == "models_updated"
        assert msg1["source"] == "disk"
        assert router_calls["n"] == 1

        # 2) Disk edit to mcp_servers.json emits mcp_updated
        (cfg.config_file.parent / "mcp_servers.json").write_text(
            '{"servers":[]}\n', encoding="utf-8"
        )
        ev2 = watcher.poll_once(check_router=False)
        assert ev2 == ["mcp_updated"]
        assert sub.get_nowait()["event"] == "mcp_updated"

        # 3) Router loaded-models change (e.g. Telegram `/load` or CLI) emits models_updated
        router_state[0] = {"id": "qwen-a", "status": "loaded"}
        ev3 = watcher.poll_once(check_router=True)
        assert ev3 == ["models_updated"]
        msg3 = sub.get_nowait()
        assert msg3["event"] == "models_updated"
        assert msg3["source"] == "router"
        assert msg3["loaded_models"] == ["qwen-a"]

        # 4) No changes -> emits nothing
        assert watcher.poll_once(check_router=True) == []
    finally:
        bus.unsubscribe(sub)


def test_sse_ready_boot_id_and_mutation_broadcasts(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    add_preset(cfg.models_ini, "demo-del", "org/Demo-GGUF:Q4_K_M")
    conv = save_web_conversation(
        cfg,
        title="Inicial",
        model="demo-del",
        messages=[{"role": "user", "content": "hola"}],
    )

    server = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo-del")
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    bus = get_notification_bus()
    sub = bus.subscribe()
    try:
        # 1) SSE endpoint immediately sends `event: ready` with boot_id & version
        with urllib.request.urlopen(f"{base}/api/notifications/events", timeout=5.0) as resp:
            line1 = resp.readline().decode("utf-8").strip()
            line2 = resp.readline().decode("utf-8").strip()
        assert line1 == "event: ready"
        ready_data = json.loads(line2.removeprefix("data:").strip())
        assert ready_data["boot_id"]
        assert ready_data["version"] == __version__

        # Drain any unrelated queued messages
        while not sub.empty():
            sub.get_nowait()

        # 2) PUT /api/conversations/<id> broadcasts conversations_updated
        req_put = urllib.request.Request(
            f"{base}/api/conversations/{conv.id}",
            data=json.dumps({"title": "Renombrado en vivo"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="PUT",
        )
        with urllib.request.urlopen(req_put, timeout=5.0) as r:
            assert r.status == 200
        ev_conv = sub.get(timeout=2.0)
        assert ev_conv["event"] == "conversations_updated"

        # 3) DELETE /api/models/<alias> broadcasts models_updated
        req_del = urllib.request.Request(f"{base}/api/models/demo-del", method="DELETE")
        with urllib.request.urlopen(req_del, timeout=5.0) as r:
            assert r.status == 200
        ev_mod = sub.get(timeout=2.0)
        assert ev_mod["event"] == "models_updated"
    finally:
        bus.unsubscribe(sub)
        server.shutdown()
        server.server_close()


def test_frontend_hot_reload_and_live_sync_wiring() -> None:
    for token in (
        "scheduleLiveRefresh(",
        "syncActiveViewLive(",
        "state.serverBootId",
        "models_updated",
        "conversations_updated",
        "projects_updated",
        "nodes_updated",
        "visibilitychange",
        "window.addEventListener('focus'",
        "window.location.reload()",
    ):
        assert token in SPA_JS
