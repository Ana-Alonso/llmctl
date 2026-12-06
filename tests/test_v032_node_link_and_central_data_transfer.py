"""Tests for v0.32.0: explicit node link status UI and 1-click node-to-central data transfer."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from llmctl.cli import main as cli_main
from llmctl.config import AppConfig
from llmctl.history import (
    create_project,
    list_projects,
    list_web_conversations,
    save_web_conversation,
)
from llmctl.mcp_client import McpServerConfig, load_mcp_servers, save_mcp_server
from llmctl.nodes import (
    NodeLinkConfig,
    clear_node_link,
    load_node_link,
    save_node_link,
)
from llmctl.scheduler import create_scheduled_task, list_scheduled_tasks
from llmctl.slash_commands import load_custom_slash_commands, save_custom_slash_command
from llmctl.user_context import add_user_fact, load_user_memory
from llmctl.web_spa import SPA_HTML, SPA_JS
from llmctl.web_ui import create_web_server
from llmctl.workspace_agent import detect_host_node_context


def _make_cfg(tmp_path: Path, name: str) -> AppConfig:
    base = tmp_path / name
    cfg_dir = base / "cfg"
    state_dir = base / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    models_ini = cfg_dir / "models.ini"
    models_ini.write_text("[demo-model]\nmodel = /tmp/demo.gguf\n", encoding="utf-8")
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=models_ini,
        hf_cache=base / "hf",
        skills_dir=base / "skills",
        state_dir=state_dir,
        log_dir=base / "logs",
        api_root="http://127.0.0.1:18081",
    )


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def test_node_link_persistence_and_host_role_detection(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path, "laptop_node")
    assert load_node_link(cfg) is None

    saved = save_node_link(
        cfg,
        NodeLinkConfig(
            node_name="Portatil Demo",
            central_url="http://192.168.1.50:8080/",
            central_ssh="demo_user@192.168.1.50",
        ),
    )
    assert saved.slug == "portatil-demo"
    assert saved.central_url == "http://192.168.1.50:8080"

    loaded = load_node_link(cfg)
    assert loaded is not None and loaded.slug == "portatil-demo"

    ctx, _, _ = detect_host_node_context(cfg, "demo-model", workspace_root=tmp_path)
    assert ctx.host_role == "node_client"
    assert ctx.is_node is True
    assert "Portatil Demo" in ctx.node_label
    assert "http://192.168.1.50:8080" in ctx.node_label

    assert clear_node_link(cfg) is True
    assert load_node_link(cfg) is None


def test_end_to_end_node_link_and_transfer_all_data_to_central(tmp_path: Path) -> None:
    central_cfg = _make_cfg(tmp_path, "central")
    node_cfg = _make_cfg(tmp_path, "node")

    # Populate all data categories on the Node before transferring to Central
    proj = create_project(node_cfg, name="Proyecto Demo", description="Notas del proyecto")
    assert proj is not None
    save_web_conversation(
        node_cfg,
        conv_id="conv_node_1",
        title="Chat en el nodo",
        model="demo-model",
        messages=[
            {"role": "user", "content": "Hola desde el nodo"},
            {"role": "assistant", "content": "Hola, respuesta guardada."},
        ],
        project_id=proj.id,
    )
    add_user_fact(node_cfg, "Prefiero respuestas directas en español", category="preferencia")
    create_scheduled_task(
        node_cfg,
        title="Resumen semanal nodo",
        prompt="Resume tareas",
        schedule_expr="0 9 * * 1",
        schedule_label="Lunes 09:00",
        model="demo-model@portatil",
        offline_policy="defer",
        fallback_model="demo-model",
    )
    save_custom_slash_command(
        node_cfg,
        name="/resumen",
        description="Resume texto en 3 puntos",
        prompt_template="Resume en 3 puntos:\n{{input}}",
    )
    save_mcp_server(
        node_cfg,
        McpServerConfig(
            id="mcp_demo_1",
            name="Demo Notes",
            transport="http",
            url="http://127.0.0.1:19999/mcp",
        ),
    )

    central_srv = create_web_server(
        central_cfg, host="127.0.0.1", port=0, default_model="demo-model"
    )
    node_srv = create_web_server(node_cfg, host="127.0.0.1", port=0, default_model="demo-model")
    central_port = central_srv.server_address[1]
    node_port = node_srv.server_address[1]
    central_url = f"http://127.0.0.1:{central_port}"
    node_url = f"http://127.0.0.1:{node_port}"

    t_c = threading.Thread(target=central_srv.serve_forever, daemon=True)
    t_n = threading.Thread(target=node_srv.serve_forever, daemon=True)
    t_c.start()
    t_n.start()
    try:
        # 1. Link node -> central via POST /api/node-link
        st_l, d_l = _http_json(
            f"{node_url}/api/node-link",
            method="POST",
            payload={"node_name": "portatil", "central_url": central_url},
        )
        assert st_l == 200 and d_l["ok"] is True
        assert d_l["node_link"]["slug"] == "portatil"
        assert d_l["central_status"]["online"] is True

        # 2. GET /api/nodes on the node reports node_link, central_status, and local_data_counts
        st_n, d_n = _http_json(f"{node_url}/api/nodes")
        assert st_n == 200
        assert d_n["node_link"]["slug"] == "portatil"
        assert d_n["central_status"]["online"] is True
        assert d_n["local_data_counts"]["conversations_total"] == 1
        assert d_n["local_data_counts"]["slash_commands"] == 1
        assert d_n["local_data_counts"]["mcp_servers"] == 1

        # 3. 1-click Transfer all DBs & JSONs from Node -> Central (with purge_local=True)
        st_tx, d_tx = _http_json(
            f"{node_url}/api/node-link/transfer-data",
            method="POST",
            payload={"purge_local": True, "include_secrets": True},
        )
        assert st_tx == 200 and d_tx["ok"] is True and d_tx["purged_local"] is True
        imp = d_tx["imported"]
        assert imp["projects"] == 1
        assert imp["conversations"] == 1
        assert imp["memory_facts"] == 1
        assert imp["schedules"] == 1
        assert imp["slash_commands"] == 1
        assert imp["mcp_servers"] == 1

        # 4. Verify all 6 categories now live on the Central Server!
        assert len(list_projects(central_cfg)) == 1
        assert len(list_web_conversations(central_cfg, project_id=None)) == 1
        assert len(load_user_memory(central_cfg).facts) == 1
        central_tasks = list_scheduled_tasks(central_cfg)
        assert len(central_tasks) == 1 and central_tasks[0].offline_policy == "defer"
        assert [c.name for c in load_custom_slash_commands(central_cfg)] == ["resumen"]
        assert [m.name for m in load_mcp_servers(central_cfg)] == ["Demo Notes"]

        # 5. Verify local copies on the Node were purged cleanly
        assert list_web_conversations(node_cfg, project_id=None) == []
        assert load_user_memory(node_cfg).facts == []
        assert load_custom_slash_commands(node_cfg) == []

        # 6. Unlink node cleanly via DELETE /api/node-link
        st_del, d_del = _http_json(f"{node_url}/api/node-link", method="DELETE")
        assert st_del == 200 and d_del["deleted"] is True
        assert load_node_link(node_cfg) is None
    finally:
        node_srv.shutdown()
        node_srv.server_close()
        central_srv.shutdown()
        central_srv.server_close()


def test_cli_node_link_bridge_transfer_and_unlink(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path, "cli_node")
    with patch("llmctl.cli.load_config", return_value=cfg):
        with patch(
            "llmctl.cli_workspace.probe_central_server",
            return_value={"online": True, "auth_required": False, "error": ""},
        ):
            rc_lnk = cli_main(
                ["--json", "node", "link", "http://192.168.1.50:8080", "--name", "portatil"]
            )
        assert rc_lnk == 0
        assert load_node_link(cfg) is not None

        with patch(
            "llmctl.cli_workspace.transfer_node_data_to_central",
            return_value={
                "ok": True,
                "central_url": "http://192.168.1.50:8080",
                "zip_bytes": 1024,
                "imported": {"conversations": 2, "projects": 1, "memory_facts": 3},
                "purged_local": False,
            },
        ):
            rc_tx = cli_main(["--json", "node", "transfer-data"])
        assert rc_tx == 0
        assert '"conversations": 2' in capsys.readouterr().out

        rc_un = cli_main(["--json", "node", "unlink"])
        assert rc_un == 0
        assert load_node_link(cfg) is None

        # `llmctl node bridge` auto-persists node_link.json
        with patch("llmctl.cli_workspace.shutil.which", return_value="/usr/bin/ssh"):
            rc_br = cli_main(
                [
                    "--json",
                    "node",
                    "bridge",
                    "demo_user@192.168.1.50",
                    "--name",
                    "portatil",
                ]
            )
        assert rc_br == 0
        auto_link = load_node_link(cfg)
        assert auto_link is not None
        assert auto_link.slug == "portatil"
        assert auto_link.central_url == "http://192.168.1.50:8080"


def test_spa_assets_expose_node_role_badge_and_transfer_controls() -> None:
    for token in (
        'id="sidebarNodeBadge"',
        'id="thisDeviceRoleCard"',
        'id="transferNodeDataBtn"',
        'id="confirmTransferNodeDataBtn"',
        'id="saveNodeLinkBtn"',
        'id="unlinkNodeBtn"',
    ):
        assert token in SPA_HTML

    for token in (
        "renderNodeLinkStatus",
        "/api/node-link/transfer-data",
        "Transferir datos al servidor central",
        "NODO · @",
    ):
        assert token in SPA_JS


def test_cli_banner_updated_help_and_llama_app_installer(tmp_path: Path) -> None:
    import io
    import subprocess

    from llmctl.cli import render_grouped_help
    from llmctl.server_installer import install_llama_server
    from llmctl.ui import Console

    # 1. Banner + complete grouped help
    buf = io.StringIO()
    con = Console(color_mode="never", stdout=buf, stderr=io.StringIO())
    render_grouped_help(con)
    help_out = buf.getvalue()
    for token in ("llmctl", "chat | code", "slash", "transfer-data", "update", "uninstall"):
        assert token in help_out

    # 2. install.sh / install.ps1 reference official llama.app installers
    root = Path(__file__).resolve().parents[1]
    assert "https://llama.app/install.sh" in (root / "install.sh").read_text(encoding="utf-8")
    assert "https://llama.app/install.ps1" in (root / "install.ps1").read_text(encoding="utf-8")

    # 3. install_llama_server prefers llama.app installer on default install
    cfg = _make_cfg(tmp_path, "srv_app")
    fake_bin = tmp_path / "llama-server"
    fake_bin.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    ok_proc = subprocess.CompletedProcess(args=["sh"], returncode=0, stdout="ok", stderr="")
    with (
        patch("llmctl.server_installer.subprocess.run", return_value=ok_proc),
        patch(
            "llmctl.server_installer._locate_llama_server_after_installer",
            return_value=fake_bin,
        ),
    ):
        rc = install_llama_server(cfg, con)
    assert rc == 0
    assert cfg.server_binary == fake_bin
