"""End-to-end tests for v0.39.3 auto-sync node update propagation (no central->node SSH needed)."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path
from typing import Any
from unittest import mock

from llmctl.config import AppConfig
from llmctl.live_sync import NodeSyncDaemon
from llmctl.nodes import InferenceNode, load_nodes, save_node, upsert_child_node_heartbeat
from llmctl.updater import propagate_update_to_nodes
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    ini = cfg_dir / "models.ini"
    ini.write_text("[demo]\nmodel = demo.gguf\n", encoding="utf-8")
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=ini,
        hf_cache=tmp_path / "hf",
        log_dir=tmp_path / "logs",
        state_dir=state_dir,
        skills_dir=state_dir / "skills",
    )


def _post_json(url: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15.0) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_autosync_node_update_queue_heartbeat_and_clear(tmp_path: Path) -> None:
    central_cfg = _make_cfg(tmp_path / "central")
    node_cfg = _make_cfg(tmp_path / "node")

    # 1) Child node `@fedora` auto-registers via reverse bridge (no central->node ssh_target)
    upsert_child_node_heartbeat(
        central_cfg,
        node_name="fedora",
        api_url="http://127.0.0.1:18081",
        models=["qwen3"],
        node_version="0.39.2",
    )
    # Also add a manual static node with no SSH & no heartbeat to verify no_ssh stays intact
    save_node(
        central_cfg,
        InferenceNode(
            id="n_static",
            name="static-box",
            api_url="http://127.0.0.1:19999",
            enabled=True,
        ),
    )

    # 2) Central runs `propagate_update_to_nodes` -> `@fedora` is queued, `static-box` is no_ssh
    results = propagate_update_to_nodes(central_cfg, all_users=True, target_version="0.99.0")
    by_slug = {r.slug: r for r in results}
    assert by_slug["fedora"].status == "queued"
    assert by_slug["fedora"].ok is True
    assert "auto-sync" in by_slug["fedora"].detail.lower()
    assert by_slug["static-box"].status == "no_ssh"

    saved_fedora = next(n for n in load_nodes(central_cfg) if n.slug == "fedora")
    assert saved_fedora.pending_update_version == "0.99.0"

    # 3) Start central Web UI and verify heartbeat returns update_requested=True until updated
    srv = create_web_server(central_cfg, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        st1, d1 = _post_json(
            f"{base}/api/nodes/register",
            {
                "node_name": "fedora",
                "api_url": "http://127.0.0.1:18081",
                "models": ["qwen3"],
                "node_version": "0.39.2",
            },
        )
        assert st1 == 200
        assert d1["update_requested"] is True
        assert d1["target_version"] == "0.99.0"

        # 4) NodeSyncDaemon on child node reacts once and invokes update_local_llmctl(restart=True)
        done_ev = threading.Event()
        daemon = NodeSyncDaemon(node_cfg)
        with mock.patch(
            "llmctl.updater.update_local_llmctl",
            side_effect=lambda **_kw: done_ev.set(),
        ) as m_upd:
            assert daemon._maybe_trigger_queued_update(d1) is True
            assert done_ev.wait(timeout=3.0)
            # Duplicate heartbeat for same target version does not re-trigger
            assert daemon._maybe_trigger_queued_update(d1) is False
            assert m_upd.call_count == 1

        # 5) Once Fedora heartbeats with v0.99.0, central clears pending_update_version
        st2, d2 = _post_json(
            f"{base}/api/nodes/register",
            {
                "node_name": "fedora",
                "api_url": "http://127.0.0.1:18081",
                "models": ["qwen3"],
                "node_version": "0.99.0",
            },
        )
        assert st2 == 200
        assert d2["update_requested"] is False
        assert d2["target_version"] == ""
        refreshed = next(n for n in load_nodes(central_cfg) if n.slug == "fedora")
        assert refreshed.pending_update_version == ""
    finally:
        srv.shutdown()
        srv.server_close()
