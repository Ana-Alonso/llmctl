"""Tests for v0.30.0: updater+SSH propagation, parallel advice, RAM safety, CLI, chat scheduler."""

from __future__ import annotations

import json
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from llmctl.assistant_tools import (
    CREATE_TASK_FN,
    build_schedule_builder_system_prompt,
    execute_builtin_assistant_tool,
)
from llmctl.cli import main as cli_main
from llmctl.config import AppConfig
from llmctl.hardware import GpuInfo, HardwareInfo
from llmctl.nodes import InferenceNode, find_node, save_node
from llmctl.scheduler import list_scheduled_tasks
from llmctl.slash_commands import load_custom_slash_commands
from llmctl.updater import (
    UpdateActionResult,
    UpdateCheckResult,
    build_local_upgrade_command,
    build_remote_upgrade_shell,
    check_latest_release,
    is_newer_version,
    parse_semver,
    propagate_update_to_node,
    propagate_update_to_nodes,
    update_local_llmctl,
    validate_ssh_target,
)
from llmctl.web_models import (
    compute_hardware_edit_limits,
    enforce_memory_safety_before_run,
    ensure_model_loaded_for_chat,
    recommend_parallel_models,
)
from llmctl.web_spa import SPA_HTML, SPA_JS
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path, *, models_max: int = 2) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    models_ini = cfg_dir / "models.ini"
    models_ini.write_text(
        "[demo-small]\nmodel = /tmp/demo-small.gguf\n\n"
        "[demo-medium]\nmodel = /tmp/demo-medium.gguf\n",
        encoding="utf-8",
    )
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=models_ini,
        hf_cache=tmp_path / "hf",
        skills_dir=tmp_path / "skills",
        state_dir=state_dir,
        log_dir=tmp_path / "logs",
        api_root="http://127.0.0.1:18081",
        models_max=models_max,
    )


def _hw_gpu(vram_gb: float, vram_used: float, ram_gb: float = 32.0, ram_avail: float = 16.0):
    return HardwareInfo(
        os_name="Linux",
        arch="x86_64",
        cpu_cores_physical=8,
        cpu_cores_logical=16,
        ram_total_gb=ram_gb,
        ram_available_gb=ram_avail,
        ram_usable_gb=max(2.0, ram_gb - 6.0),
        gpus=[
            GpuInfo(
                name="Demo GPU",
                vendor="Demo",
                vram_total_gb=vram_gb,
                vram_used_gb=vram_used,
                unified_memory=False,
            )
        ],
        vram_total_gb=vram_gb,
        vram_used_gb=vram_used,
        vram_safe_gb=max(0.0, vram_gb - 1.5),
        unified_memory=False,
    )


def _hw_cpu_only(ram_gb: float = 16.0, ram_avail: float = 10.0) -> HardwareInfo:
    return HardwareInfo(
        os_name="Linux",
        arch="x86_64",
        cpu_cores_physical=4,
        cpu_cores_logical=8,
        ram_total_gb=ram_gb,
        ram_available_gb=ram_avail,
        ram_usable_gb=max(2.0, ram_gb - 4.0),
        gpus=[],
        vram_total_gb=0.0,
        vram_used_gb=None,
        vram_safe_gb=0.0,
        unified_memory=False,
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


def _http_sse(url: str, payload: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = resp.read().decode("utf-8")
    events: list[tuple[str, dict[str, Any]]] = []
    cur_ev = ""
    for line in raw.splitlines():
        if line.startswith("event: "):
            cur_ev = line[7:].strip()
        elif line.startswith("data: "):
            events.append((cur_ev, json.loads(line[6:])))
    return events


def test_updater_semver_check_local_and_ssh_propagation(tmp_path: Path) -> None:
    assert parse_semver("v0.30.0") == (0, 30, 0)
    assert is_newer_version("0.31.0", "0.30.0") is True
    assert is_newer_version("0.30.0", "0.30.0") is False
    assert build_local_upgrade_command("uv")[:4] == ["uv", "tool", "install", "--upgrade"]
    assert "llmctl --version" in build_remote_upgrade_shell(restart=True)

    with pytest.raises(ValueError):
        validate_ssh_target("-oProxyCommand=evil")
    with pytest.raises(ValueError):
        validate_ssh_target("demo@host; rm -rf /")
    assert validate_ssh_target("demo_user@192.168.1.50") == "demo_user@192.168.1.50"

    with patch(
        "llmctl.updater.request_json",
        return_value={"tag_name": "v9.9.9", "html_url": "https://example.test/rel"},
    ):
        chk = check_latest_release()
    assert chk.update_available is True
    assert chk.latest_version == "9.9.9"
    assert chk.source == "github"

    ok_proc = subprocess.CompletedProcess(
        args=["uv"], returncode=0, stdout="llmctl 0.30.0\n", stderr=""
    )
    with (
        patch("llmctl.updater.detect_install_method", return_value="uv"),
        patch("llmctl.updater.subprocess.run", return_value=ok_proc),
    ):
        loc = update_local_llmctl(restart=False)
    assert loc.ok is True
    assert loc.method == "uv"

    cfg = _make_cfg(tmp_path)
    n_ssh = save_node(
        cfg,
        InferenceNode(
            id="n1",
            name="Node SSH",
            api_url="http://192.168.1.50:8081",
            ssh_target="demo_user@192.168.1.50",
            ssh_port=2222,
        ),
    )
    n_no_ssh = save_node(
        cfg,
        InferenceNode(
            id="n2",
            name="Node NoSSH",
            api_url="http://192.168.1.51:8081",
            ssh_target="",
        ),
    )
    res_no_ssh = propagate_update_to_node(n_no_ssh)
    assert res_no_ssh.status == "no_ssh" and res_no_ssh.ok is False

    offline_proc = subprocess.CompletedProcess(
        args=["ssh"], returncode=255, stdout="", stderr="ssh: Connection refused\n"
    )
    with patch("llmctl.updater.subprocess.run", return_value=offline_proc):
        res_off = propagate_update_to_node(n_ssh)
    assert res_off.status == "offline" and res_off.ok is False

    with patch("llmctl.updater.subprocess.run", return_value=ok_proc):
        all_res = propagate_update_to_nodes(cfg)
    assert len(all_res) == 2
    assert all_res[0].status == "updated" and all_res[0].ok is True
    assert all_res[1].status == "no_ssh"


def test_parallel_recommendation_gpu_and_cpu_only(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path, models_max=4)
    presets = [
        {"alias": "demo-small", "memory_fit": {"total_gb": 5.5}},
        {"alias": "demo-medium", "memory_fit": {"total_gb": 9.5}},
    ]
    rec_gpu = recommend_parallel_models(cfg, hw=_hw_gpu(12.0, 2.0), managed_presets=presets)
    assert rec_gpu["memory_mode"] == "vram"
    assert rec_gpu["memory_label"] == "VRAM"
    assert rec_gpu["recommended_models_max"] == 1
    assert rec_gpu["exceeds_recommended"] is True
    assert "se recomienda como máximo 1" in rec_gpu["advice"]

    # CPU-only host (no VRAM) uses RAM (CPU) cleanly
    hw_cpu = _hw_cpu_only(ram_gb=16.0, ram_avail=10.0)
    limits = compute_hardware_edit_limits(hw_cpu)
    assert limits["has_gpu"] is False
    assert limits["memory_mode"] == "ram"
    assert limits["memory_label"] == "RAM (CPU)"
    rec_cpu = recommend_parallel_models(cfg, hw=hw_cpu, managed_presets=presets)
    assert rec_cpu["memory_mode"] == "ram"
    assert rec_cpu["memory_label"] == "RAM (CPU)"
    assert rec_cpu["recommended_models_max"] <= 2


def test_safety_first_ram_pressure_unloads_idle_and_keeps_active(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path, models_max=3)
    # 2 models loaded, RAM critically low (1.2 GB free out of 16 GB), idle-model is NOT active
    hw_low_ram = _hw_cpu_only(ram_gb=16.0, ram_avail=1.2)
    with (
        patch(
            "llmctl.web_models._list_loaded_router_models",
            return_value={"demo-small", "demo-medium", "busy-model"},
        ),
        patch(
            "llmctl.web_models.fetch_server_slots",
            return_value=[{"is_processing": True, "model": "busy-model"}],
        ),
        patch("llmctl.web_models.unload_model_via_api", return_value=(True, "ok")) as unload_mock,
    ):
        res = enforce_memory_safety_before_run(cfg, "demo-small", hw=hw_low_ram)
    assert res["pressure"] == "ram"
    assert res["unloaded"] == ["demo-medium"]
    assert "busy-model" not in res["unloaded"]
    unload_mock.assert_called_once_with(cfg, "demo-medium")

    # Auto-load when 0 models loaded on a responsive router
    with (
        patch(
            "llmctl.web_models._inspect_router_models",
            return_value=(True, {"demo-small", "demo-medium"}, set()),
        ),
        patch("llmctl.web_models.load_model_via_api", return_value=(True, "loaded")) as load_mock,
    ):
        ensured = ensure_model_loaded_for_chat(cfg, "demo-small", hw=_hw_cpu_only(16.0, 11.0))
    assert ensured["ok"] is True
    assert ensured["loaded_now"] is True
    load_mock.assert_called_once_with(cfg, "demo-small")


def test_cli_alignment_slash_node_edit_schedule_config_and_update(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path, models_max=1)
    base_args = ["--json"]
    with patch("llmctl.cli.load_config", return_value=cfg):
        # 1) slash add / ls / rm
        rc = cli_main(
            [
                *base_args,
                "slash",
                "add",
                "/resumen",
                "--description",
                "Resume texto",
                "--prompt",
                "Resume: {{input}}",
            ]
        )
        assert rc == 0
        assert len(load_custom_slash_commands(cfg)) == 1
        assert cli_main([*base_args, "slash", "ls"]) == 0
        assert cli_main([*base_args, "slash", "rm", "resumen"]) == 0
        assert load_custom_slash_commands(cfg) == []

        # 2) node add + schedule add with offline-policy + node edit migrates schedule
        save_node(
            cfg,
            InferenceNode(id="n_rig", name="My Rig", api_url="http://192.168.1.40:8081"),
        )
        rc_s = cli_main(
            [
                *base_args,
                "schedule",
                "add",
                "--title",
                "Backup brief",
                "--prompt",
                "Dame resumen",
                "--model",
                "demo-small@my-rig",
                "--offline-policy",
                "defer",
                "--fallback-model",
                "demo-small",
            ]
        )
        assert rc_s == 0
        tasks = list_scheduled_tasks(cfg)
        assert len(tasks) == 1 and tasks[0].offline_policy == "defer"

        rc_ed = cli_main(
            [
                *base_args,
                "node",
                "edit",
                "n_rig",
                "--name",
                "Studio Node",
                "--ssh",
                "demo_user@192.168.1.40",
                "--no-test",
            ]
        )
        assert rc_ed == 0
        edited = find_node(cfg, "n_rig")
        assert edited is not None and edited.slug == "studio-node"
        assert list_scheduled_tasks(cfg)[0].model == "demo-small@studio-node"

        # 3) config --models-max
        with patch("llmctl.web_models.detect_hardware", return_value=_hw_cpu_only(16.0, 10.0)):
            rc_cfg = cli_main([*base_args, "config", "--models-max", "3"])
        assert rc_cfg == 0
        assert cfg.models_max == 3

        # 4) update --check
        with patch(
            "llmctl.cli_workspace.check_latest_release",
            return_value=UpdateCheckResult(
                current_version="0.30.0",
                latest_version="0.31.0",
                update_available=True,
                source="github",
            ),
        ):
            rc_u = cli_main([*base_args, "update", "--check"])
        assert rc_u == 0
        out = capsys.readouterr().out
        assert '"update_available": true' in out


def test_chat_schedule_builder_stores_task_on_central_and_autoloads_chat(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path, models_max=2)
    save_node(
        cfg,
        InferenceNode(
            id="remote_gpu",
            name="Remote GPU",
            api_url="http://192.168.1.88:8081",
            cached_models=["big-chat"],
        ),
    )

    # Prompt explicitly informs the LLM about central storage & node offline policies
    sys_p = build_schedule_builder_system_prompt(
        active_model="big-chat@remote-gpu",
        local_models=["demo-small"],
        node_models=["big-chat@remote-gpu"],
        now_label="2026-12-06 20:00",
    )
    assert "dispositivo central" in sys_p
    assert "big-chat@remote-gpu" in sys_p
    assert "offline_policy" in sys_p

    # Tool execution creates task on central schedules.db with offline_policy & fallback_model
    raw_res = execute_builtin_assistant_tool(
        cfg,
        CREATE_TASK_FN,
        {
            "title": "Resumen semanal",
            "prompt": "Revisa mi calendario",
            "preset": "weekly",
            "weekday": 1,
            "time": "08:30",
            "model": "big-chat@remote-gpu",
            "offline_policy": "fallback",
            "fallback_model": "demo-small",
        },
    )
    parsed = json.loads(raw_res)
    assert parsed["ok"] is True
    assert parsed["stored_on"] == "central"
    assert parsed["task"]["offline_policy"] == "fallback"

    # HTTP endpoints: /api/update/check, /api/update/apply, /api/models/presets, /api/chat builder
    srv = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo-small")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    seen_payloads: list[dict[str, Any]] = []

    def fake_stream(_url: str, *, payload: dict[str, Any], **_kw: Any):
        seen_payloads.append(payload)
        yield {"choices": [{"delta": {"content": "Tarea lista en el servidor central."}}]}

    try:
        with patch(
            "llmctl.web_ui.check_latest_release",
            return_value=UpdateCheckResult(
                current_version="0.30.0", latest_version="0.30.0", update_available=False
            ),
        ):
            st_chk, chk_data = _http_json(f"http://127.0.0.1:{port}/api/update/check")
        assert st_chk == 200 and chk_data["update_available"] is False

        with patch(
            "llmctl.web_ui.update_local_llmctl",
            return_value=UpdateActionResult(
                ok=True, method="uv", previous_version="0.29.0", new_version="0.30.0"
            ),
        ):
            st_app, app_data = _http_json(
                f"http://127.0.0.1:{port}/api/update/apply",
                method="POST",
                payload={"scope": "local", "restart": False},
            )
        assert st_app == 200 and app_data["ok"] is True

        with (
            patch("llmctl.web_ui.stream_sse_json", side_effect=fake_stream),
            patch(
                "llmctl.web_ui.ensure_model_loaded_for_chat",
                return_value={
                    "ok": True,
                    "loaded_now": True,
                    "unloaded": [],
                    "notice": "",
                },
            ),
        ):
            events = _http_sse(
                f"http://127.0.0.1:{port}/api/chat",
                {
                    "model": "demo-small",
                    "messages": [{"role": "user", "content": "Crea un aviso diario a las 9"}],
                    "ephemeral": True,
                    "assistant_mode": "schedule_builder",
                },
            )
        assert seen_payloads
        assert any(
            m["role"] == "system" and "dispositivo central" in str(m["content"])
            for m in seen_payloads[0]["messages"]
        )
        assert any(ev == "status" and "cargado en memoria" in d["text"] for ev, d in events)
        assert any(ev == "token" and "servidor central" in d["text"] for ev, d in events)
    finally:
        srv.shutdown()
        srv.server_close()


def test_spa_assets_include_v030_controls() -> None:
    for token in (
        'id="schedChatCard"',
        'id="schedChatInput"',
        'id="parallelAdvice"',
        'id="updaterCard"',
        'id="propagateUpdateBtn"',
        "Se guarda en el servidor central",
    ):
        assert token in SPA_HTML

    for token in (
        "renderParallelAdvice",
        "sendSchedChatMessage",
        "schedule_builder",
        "checkLlmctlUpdates",
        "runLlmctlUpdate",
        "RAM (CPU)",
    ):
        assert token in SPA_JS


def test_client_uninstall_command_and_installer_ollama_and_llama_server_guards(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from llmctl.updater import uninstall_local_llmctl

    cfg = _make_cfg(tmp_path)
    cfg.config_file.write_text("port = 8080\n", encoding="utf-8")
    (cfg.state_dir / "marker.txt").write_text("ok", encoding="utf-8")

    # Preserve data by default
    res_keep = uninstall_local_llmctl(cfg, purge_data=False, dry_run=True)
    assert res_keep["ok"] is True
    assert str(cfg.config_file.parent) in res_keep["preserved_paths"]
    assert cfg.config_file.exists()

    # Purge data removes config & state dirs when requested
    with (
        patch("llmctl.updater.subprocess.run"),
        patch("llmctl.service.select_backend") as sel_mock,
    ):
        res_purge = uninstall_local_llmctl(cfg, purge_data=True, dry_run=False)
    assert res_purge["ok"] is True
    assert sel_mock.called
    assert not cfg.config_file.parent.exists()
    assert not cfg.state_dir.exists()

    # CLI `llmctl uninstall --yes --json`
    cfg2 = _make_cfg(tmp_path / "cli_uninst")
    with (
        patch("llmctl.cli.load_config", return_value=cfg2),
        patch(
            "llmctl.cli_workspace.uninstall_local_llmctl",
            return_value={
                "ok": True,
                "method": "uv",
                "purge_data": False,
                "dry_run": False,
                "actions": ["uv tool uninstall llmctl-cli"],
                "removed_paths": [],
                "preserved_paths": [str(cfg2.config_file.parent)],
                "errors": [],
            },
        ),
    ):
        rc = cli_main(["--json", "uninstall", "--yes"])
    assert rc == 0
    assert '"ok": true' in capsys.readouterr().out

    # Verify install.sh & install.ps1 disable Ollama by default and bootstrap llama-server
    root = Path(__file__).resolve().parents[1]
    sh_src = (root / "install.sh").read_text(encoding="utf-8")
    ps_src = (root / "install.ps1").read_text(encoding="utf-8")
    assert "disable_ollama_if_active" in sh_src
    assert "llmctl server install" in sh_src
    assert "llmctl uninstall" in sh_src
    assert "--keep-ollama" in sh_src
    assert "$KeepOllama" in ps_src
    assert "llmctl server install" in ps_src
    assert "llmctl uninstall" in ps_src
