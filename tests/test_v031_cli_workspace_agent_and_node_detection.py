"""Tests for v0.31.0: CLI workspace coding-agent mode and host/node role detection."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from llmctl.cli import main as cli_main
from llmctl.config import AppConfig
from llmctl.nodes import InferenceNode, save_node
from llmctl.workspace_agent import (
    WS_DELETE_FILE_FN,
    WS_EDIT_FILE_FN,
    WS_LIST_DIR_FN,
    WS_READ_FILE_FN,
    WS_SEARCH_FILES_FN,
    WS_WRITE_FILE_FN,
    WorkspaceAgentSession,
    build_workspace_agent_system_prompt,
    detect_host_node_context,
    resolve_workspace_path,
)


def _make_cfg(
    tmp_path: Path,
    *,
    api_root: str = "http://127.0.0.1:8080",
    backend: str = "process",
    homelab_enabled: bool = False,
) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    models_ini = cfg_dir / "models.ini"
    models_ini.write_text("[demo-coder]\nmodel = /tmp/demo-coder.gguf\n", encoding="utf-8")
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=models_ini,
        hf_cache=tmp_path / "hf",
        skills_dir=tmp_path / "skills",
        state_dir=state_dir,
        log_dir=tmp_path / "logs",
        api_root=api_root,
        backend=backend,
        homelab_enabled=homelab_enabled,
    )


def test_host_node_role_detection_central_hybrid_and_node_client(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()

    # 1. Local standalone
    cfg_local = _make_cfg(tmp_path / "local")
    ctx_loc, inf_cfg, real_alias = detect_host_node_context(
        cfg_local, "demo-coder", workspace_root=ws
    )
    assert ctx_loc.host_role == "local_standalone"
    assert ctx_loc.is_node is False
    assert ctx_loc.inference_target == "local"
    assert real_alias == "demo-coder"
    assert inf_cfg.api_root == cfg_local.api_root

    # 2. Central server routing inference to a registered hybrid node (`alias@node`)
    cfg_central = _make_cfg(tmp_path / "central", homelab_enabled=True)
    save_node(
        cfg_central,
        InferenceNode(
            id="n_gpu",
            name="Laptop GPU",
            api_url="http://192.168.1.90:8081",
        ),
    )
    ctx_hyb, hyb_cfg, hyb_alias = detect_host_node_context(
        cfg_central, "demo-coder@laptop-gpu", workspace_root=ws
    )
    assert ctx_hyb.host_role == "central_server"
    assert ctx_hyb.is_node is False
    assert ctx_hyb.inference_target == "hybrid_node"
    assert ctx_hyb.inference_node_slug == "laptop-gpu"
    assert hyb_alias == "demo-coder"
    assert hyb_cfg.api_root == "http://192.168.1.90:8081"
    assert "Servidor central" in ctx_hyb.banner_summary()
    assert "@laptop-gpu" in ctx_hyb.banner_summary()
    prompt_hyb = build_workspace_agent_system_prompt(ctx_hyb)
    assert "SERVIDOR CENTRAL" in prompt_hyb
    assert "@laptop-gpu" in prompt_hyb

    # 3. Remote node / client connected to central server
    cfg_node = _make_cfg(
        tmp_path / "node_cli",
        api_root="http://192.168.1.50:8080",
        backend="remote",
    )
    ctx_node, _, _ = detect_host_node_context(cfg_node, "demo-coder", workspace_root=ws)
    assert ctx_node.host_role == "node_client"
    assert ctx_node.is_node is True
    assert ctx_node.inference_target == "remote_server"
    assert "Nodo / Cliente remoto" in ctx_node.banner_summary()
    assert "NODO / cliente remoto" in build_workspace_agent_system_prompt(ctx_node)


def test_workspace_agent_jail_read_search_edit_write_delete(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    ws = tmp_path / "repo"
    (ws / ".git").mkdir(parents=True)
    (ws / ".git" / "config").write_text("git-internal", encoding="utf-8")
    (ws / "src").mkdir()
    app_py = ws / "src" / "app.py"
    app_py.write_text("def greet():\n    return 'hola'\n", encoding="utf-8")
    bin_file = ws / "blob.bin"
    bin_file.write_bytes(b"\x00\x01\x02binary")

    # Path traversal is strictly blocked
    with pytest.raises(PermissionError):
        resolve_workspace_path(ws, "../outside.txt")

    decisions: list[str] = ["n", "s", "a"]

    def fake_confirm(_action: str, _rel: str, _diff: str) -> str:
        return decisions.pop(0) if decisions else "n"

    agent = WorkspaceAgentSession(
        workspace_root=ws,
        auto_approve=False,
        interactive=True,
        confirm_callback=fake_confirm,
    )

    # list_dir ignores .git
    ls_res = json.loads(agent.execute_tool(WS_LIST_DIR_FN, {"path": ".", "depth": 2}))
    assert ls_res["ok"] is True
    paths = [e["path"] for e in ls_res["entries"]]
    assert "src/app.py" in paths
    assert not any(".git" in p for p in paths)

    # read_file returns numbered lines and rejects binary
    rd_res = json.loads(agent.execute_tool(WS_READ_FILE_FN, {"path": "src/app.py"}))
    assert rd_res["ok"] is True
    assert "1: def greet():" in rd_res["content"]

    rd_bin = json.loads(agent.execute_tool(WS_READ_FILE_FN, {"path": "blob.bin"}))
    assert rd_bin["ok"] is False

    # search_files finds matches
    sr_res = json.loads(agent.execute_tool(WS_SEARCH_FILES_FN, {"query": "greet", "glob": "*.py"}))
    assert sr_res["ok"] is True and sr_res["count"] == 1
    assert sr_res["matches"][0]["path"] == "src/app.py"

    # edit_file: first decision is "n" -> rejected, file untouched
    ed_rej = json.loads(
        agent.execute_tool(
            WS_EDIT_FILE_FN,
            {"path": "src/app.py", "old_text": "'hola'", "new_text": "'adios'"},
        )
    )
    assert ed_rej["ok"] is False and ed_rej["rejected_by_user"] is True
    assert "'hola'" in app_py.read_text(encoding="utf-8")

    # edit_file: second decision is "s" -> applied!
    ed_ok = json.loads(
        agent.execute_tool(
            WS_EDIT_FILE_FN,
            {"path": "src/app.py", "old_text": "'hola'", "new_text": "'hola mundo'"},
        )
    )
    assert ed_ok["ok"] is True
    assert "'hola mundo'" in app_py.read_text(encoding="utf-8")

    # write_file: third decision is "a" -> applied AND enables auto_approve for rest of session
    wr_ok = json.loads(
        agent.execute_tool(
            WS_WRITE_FILE_FN,
            {"path": "notes.md", "content": "# Notas\n"},
        )
    )
    assert wr_ok["ok"] is True and agent.auto_approve is True
    assert (ws / "notes.md").read_text(encoding="utf-8") == "# Notas\n"

    # delete_file now runs seamlessly with auto_approve=True, and blocks directories
    del_dir = json.loads(agent.execute_tool(WS_DELETE_FILE_FN, {"path": "src"}))
    assert del_dir["ok"] is False
    del_ok = json.loads(agent.execute_tool(WS_DELETE_FILE_FN, {"path": "notes.md"}))
    assert del_ok["ok"] is True and not (ws / "notes.md").exists()


def test_cli_code_oneshot_reads_edits_file_and_routes_to_hybrid_node(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = tmp_path / "myproj"
    ws.mkdir()
    target_file = ws / "hello.py"
    target_file.write_text("VALUE = 1\n", encoding="utf-8")

    cfg = _make_cfg(tmp_path / "cfg_root", homelab_enabled=True)
    save_node(
        cfg,
        InferenceNode(
            id="n_demo",
            name="Demo Node",
            api_url="http://192.168.1.77:8081",
        ),
    )

    seen_urls: list[str] = []
    step = {"n": 0}

    def fake_request_json(url: str, **_kwargs: Any) -> dict[str, Any]:
        seen_urls.append(url)
        step["n"] += 1
        if step["n"] == 1:
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "tc_read",
                                    "type": "function",
                                    "function": {
                                        "name": WS_READ_FILE_FN,
                                        "arguments": json.dumps({"path": "hello.py"}),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        if step["n"] == 2:
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "tc_edit",
                                    "type": "function",
                                    "function": {
                                        "name": WS_EDIT_FILE_FN,
                                        "arguments": json.dumps(
                                            {
                                                "path": "hello.py",
                                                "old_text": "VALUE = 1",
                                                "new_text": "VALUE = 42",
                                            }
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "Actualizado VALUE a 42 en hello.py.",
                    }
                }
            ]
        }

    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.chat.request_json", side_effect=fake_request_json),
        patch("llmctl.context_budget.resolve_model_ctx_size", return_value=32768),
    ):
        rc = cli_main(
            [
                "--json",
                "--yes",
                "code",
                "demo-coder@demo-node",
                "Cambia VALUE a 42 en hello.py",
                "--cwd",
                str(ws),
                "--no-log",
            ]
        )
    assert rc == 0
    assert target_file.read_text(encoding="utf-8") == "VALUE = 42\n"
    assert all(u.startswith("http://192.168.1.77:8081") for u in seen_urls)
    out_obj = json.loads(capsys.readouterr().out)
    assert "Actualizado VALUE a 42" in out_obj["content"]
    assert out_obj["host_context"]["host_role"] == "central_server"
    assert out_obj["host_context"]["inference_target"] == "hybrid_node"
    assert out_obj["host_context"]["inference_node_slug"] == "demo-node"


def test_server_installer_skips_metadata_only_latest_and_excludes_openvino() -> None:
    from llmctl.server_installer import fetch_release_info, select_release_asset

    metadata_only_latest = {
        "tag_name": "v1.1.1",
        "assets": [{"name": "nightly-tag.txt", "browser_download_url": "https://x/nightly.txt"}],
    }
    real_build_release = {
        "tag_name": "b13035",
        "draft": False,
        "assets": [
            {
                "name": "llama-b13035-bin-ubuntu-openvino-2026.5-x64.tar.gz",
                "browser_download_url": "https://x/openvino.tar.gz",
                "size": 100,
            },
            {
                "name": "llama-b13035-bin-ubuntu-x64.tar.gz",
                "browser_download_url": "https://x/ubuntu-x64.tar.gz",
                "size": 200,
            },
        ],
    }

    def fake_req(url: str, **_kw: Any) -> Any:
        if url.endswith("/latest"):
            return metadata_only_latest
        return [metadata_only_latest, real_build_release]

    with patch("llmctl.server_installer.request_json", side_effect=fake_req):
        rel = fetch_release_info()
    assert rel["tag_name"] == "b13035"
    choice = select_release_asset(rel, sys_platform="linux", arch="x86_64", backend="cpu")
    assert choice is not None
    assert choice.asset_name == "llama-b13035-bin-ubuntu-x64.tar.gz"
