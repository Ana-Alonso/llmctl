"""Regression tests for SSH reverse-bridge port conflicts and remote forwarding diagnosis."""

from __future__ import annotations

import socket
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from llmctl.cli import main as cli_main
from llmctl.config import AppConfig
from llmctl.nodes import (
    DEFAULT_BRIDGE_REMOTE_PORT,
    InferenceNode,
    build_central_connect_info,
    diagnose_remote_forward_failure,
    is_remote_forward_failure,
    load_node_link,
    pick_available_bridge_remote_port,
    save_node,
)
from llmctl.ssh_sessions import SshConnection


def _make_cfg(tmp_path: Path, name: str = "node") -> AppConfig:
    base = tmp_path / name
    cfg_dir = base / "cfg"
    state_dir = base / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    models_ini = cfg_dir / "models.ini"
    models_ini.write_text("[demo]\nmodel = /tmp/demo.gguf\n", encoding="utf-8")
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=models_ini,
        hf_cache=base / "hf",
        skills_dir=base / "skills",
        state_dir=state_dir,
        log_dir=base / "logs",
        host="127.0.0.1",
        port=8090,
        api_root="http://127.0.0.1:8090",
    )


def test_node_invite_skips_reserved_and_occupied_bridge_ports(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path, "central")
    # Register an existing node already using :18081
    save_node(
        cfg,
        InferenceNode(
            id="node_other",
            name="other-node",
            api_url=f"http://127.0.0.1:{DEFAULT_BRIDGE_REMOTE_PORT}",
        ),
    )

    # Occupy 18082 on localhost with a real temporary socket so pick must jump to 18083
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", DEFAULT_BRIDGE_REMOTE_PORT + 1))
        sock.listen(1)

        picked = pick_available_bridge_remote_port(cfg, node_name="new-node")
        assert picked == DEFAULT_BRIDGE_REMOTE_PORT + 2

        with (
            patch("llmctl.nodes.shutil.which", return_value=None),
            patch("llmctl.nodes._detect_lan_ip", return_value="198.51.100.10"),
            patch("llmctl.nodes.getpass.getuser", return_value="demo"),
        ):
            info = build_central_connect_info(cfg, node_name="new-node")

        assert info["remote_port"] == DEFAULT_BRIDGE_REMOTE_PORT + 2
        assert f"--remote-port {DEFAULT_BRIDGE_REMOTE_PORT + 2}" in info["bridge_command"]
        assert (
            info["register_command"]
            == f"llmctl node add new-node http://127.0.0.1:{DEFAULT_BRIDGE_REMOTE_PORT + 2}"
        )


def test_remote_forward_failure_detection_and_diagnosis() -> None:
    assert is_remote_forward_failure("Error: remote port forwarding failed for listen port 18081")
    assert not is_remote_forward_failure("Permission denied (publickey).")

    # Simulated remote probe reporting AllowTcpForwarding disabled
    with patch(
        "llmctl.nodes.subprocess.run",
        return_value=SimpleNamespace(
            returncode=0,
            stdout="FORWARDING_DISABLED\n",
            stderr="",
        ),
    ):
        diag = diagnose_remote_forward_failure("demo@198.51.100.10", remote_port=18081)
    assert diag["reason"] == "forwarding_disabled"
    assert diag["suggested_port"] is None

    # Simulated remote probe reporting port occupied + next free port 18082
    with patch(
        "llmctl.nodes.subprocess.run",
        return_value=SimpleNamespace(
            returncode=0,
            stdout="PORT_IN_USE 18082\n",
            stderr="",
        ),
    ):
        diag2 = diagnose_remote_forward_failure("demo@198.51.100.10", remote_port=18081)
    assert diag2["reason"] == "port_in_use"
    assert diag2["suggested_port"] == 18082


def test_cli_node_bridge_auto_fallback_and_clear_diagnostics(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path, "client")
    calls: list[list[str]] = []

    def _fake_ssh(argv: list[str], **_kw: object) -> SimpleNamespace:
        calls.append(list(argv))
        # First attempt on 18081 fails with exact OpenSSH remote port forwarding error
        if any("127.0.0.1:18081:" in tok for tok in argv):
            return SimpleNamespace(
                returncode=255,
                stdout="",
                stderr="Error: remote port forwarding failed for listen port 18081\n",
            )
        # Retry on 18082 succeeds
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.cli_workspace.shutil.which", return_value="/usr/bin/ssh"),
        patch("llmctl.cli_workspace.sys.platform", "linux"),
        patch("llmctl.cli_workspace.find_active_local_bridge", return_value=None),
        patch("llmctl.cli_workspace.subprocess.run", side_effect=_fake_ssh),
        patch(
            "llmctl.cli_workspace.diagnose_remote_forward_failure",
            return_value={
                "reason": "port_in_use",
                "batch_ok": True,
                "detail": "Port 18081 is already bound on remote server.",
                "suggested_port": 18082,
            },
        ),
    ):
        rc = cli_main(
            [
                "node",
                "bridge",
                "demo@198.51.100.10",
                "--central-url",
                "http://198.51.100.10:8090",
                "--name",
                "my-node",
            ]
        )

    assert rc == 0
    assert len(calls) == 2
    assert any("127.0.0.1:18082:" in tok for tok in calls[1])
    out = capsys.readouterr().out
    assert "18082" in out
    assert "llmctl node add my-node http://127.0.0.1:18082" in out
    link = load_node_link(cfg)
    assert link is not None
    assert link.remote_port == 18082


def test_cli_node_bridge_detects_existing_local_bridge_and_forwarding_disabled(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path, "client2")

    # 1. Existing local bridge already running -> friendly success without duplicate ssh -R
    existing = SshConnection(
        pid=42424,
        ppid=1,
        user="demo",
        kind="bridge",
        target="demo@198.51.100.10",
        forwards=["-R 127.0.0.1:18081:127.0.0.1:8081"],
        command="ssh -f -N -R 127.0.0.1:18081:127.0.0.1:8081 demo@198.51.100.10",
    )
    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.cli_workspace.shutil.which", return_value="/usr/bin/ssh"),
        patch("llmctl.cli_workspace.find_active_local_bridge", return_value=existing),
    ):
        rc_dup = cli_main(["node", "bridge", "demo@198.51.100.10", "--name", "my-node"])
    assert rc_dup == 0
    out_dup = capsys.readouterr().out
    assert "42424" in out_dup
    assert "--replace" in out_dup

    # 2. Remote AllowTcpForwarding disabled -> prints actionable sshd_config hint (no blind retry)
    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.cli_workspace.shutil.which", return_value="/usr/bin/ssh"),
        patch("llmctl.cli_workspace.sys.platform", "linux"),
        patch("llmctl.cli_workspace.find_active_local_bridge", return_value=None),
        patch(
            "llmctl.cli_workspace.subprocess.run",
            return_value=SimpleNamespace(
                returncode=255,
                stdout="",
                stderr="Error: remote port forwarding failed for listen port 18081\n",
            ),
        ),
        patch(
            "llmctl.cli_workspace.diagnose_remote_forward_failure",
            return_value={
                "reason": "forwarding_disabled",
                "batch_ok": True,
                "detail": "sshd_config has AllowTcpForwarding disabled.",
                "suggested_port": None,
            },
        ),
    ):
        rc_dis = cli_main(
            ["node", "bridge", "demo@198.51.100.10", "--name", "my-node", "--foreground"]
        )
    assert rc_dis == 255
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "AllowTcpForwarding" in combined


def test_cli_node_bridge_pinned_port_and_replace_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path, "client3")

    # 1. Explicit --remote-port 18085 is NOT silently reassigned when occupied; prints hint
    calls: list[list[str]] = []

    def _fake_pinned(argv: list[str], **_kw: object) -> SimpleNamespace:
        calls.append(list(argv))
        return SimpleNamespace(
            returncode=255,
            stdout="",
            stderr="Error: remote port forwarding failed for listen port 18085\n",
        )

    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.cli_workspace.shutil.which", return_value="/usr/bin/ssh"),
        patch("llmctl.cli_workspace.sys.platform", "linux"),
        patch("llmctl.cli_workspace.find_active_local_bridge", return_value=None),
        patch("llmctl.cli_workspace.subprocess.run", side_effect=_fake_pinned),
        patch(
            "llmctl.cli_workspace.diagnose_remote_forward_failure",
            return_value={
                "reason": "port_in_use",
                "batch_ok": True,
                "detail": "Port 18085 is already bound on remote server.",
                "suggested_port": 18086,
            },
        ),
    ):
        rc_pin = cli_main(
            [
                "node",
                "bridge",
                "demo@198.51.100.10",
                "--remote-port",
                "18085",
                "--name",
                "my-node",
            ]
        )
    assert rc_pin == 255
    assert len(calls) == 1
    out_pin = capsys.readouterr()
    assert "--remote-port 18086" in (out_pin.out + out_pin.err)

    # 2. --replace closes existing local bridge PID and opens a fresh one
    existing = SshConnection(
        pid=51515,
        ppid=1,
        user="demo",
        kind="bridge",
        target="demo@198.51.100.10",
        forwards=["-R 127.0.0.1:18081:127.0.0.1:8081"],
        command="ssh -f -N -R 127.0.0.1:18081:127.0.0.1:8081 demo@198.51.100.10",
    )
    closed_pids: list[int] = []

    def _fake_close(pid: int, **_kw: object) -> dict[str, object]:
        closed_pids.append(pid)
        return {"ok": True, "pid": pid}

    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.cli_workspace.shutil.which", return_value="/usr/bin/ssh"),
        patch("llmctl.cli_workspace.sys.platform", "linux"),
        patch("llmctl.cli_workspace.find_active_local_bridge", return_value=existing),
        patch("llmctl.cli_workspace.close_ssh_connection", side_effect=_fake_close),
        patch(
            "llmctl.cli_workspace.subprocess.run",
            return_value=SimpleNamespace(returncode=0, stdout="", stderr=""),
        ),
    ):
        rc_rep = cli_main(
            ["node", "bridge", "demo@198.51.100.10", "--name", "my-node", "--replace"]
        )
    assert rc_rep == 0
    assert closed_pids == [51515]
