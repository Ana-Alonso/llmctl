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


def test_cli_banner_updated_help_and_single_llama_server_installer() -> None:
    import io

    from llmctl.cli import render_grouped_help
    from llmctl.ui import Console

    # 1. Banner + extended grouped help
    buf = io.StringIO()
    con = Console(color_mode="never", stdout=buf, stderr=io.StringIO())
    render_grouped_help(con, extended=True)
    help_out = buf.getvalue()
    for token in ("llmctl", "chat | code", "slash", "transfer-data", "update", "uninstall"):
        assert token in help_out

    # 2. install.sh / install.ps1 use direct `llmctl server install` (no duplicate llama.app binary)
    root = Path(__file__).resolve().parents[1]
    sh_src = (root / "install.sh").read_text(encoding="utf-8")
    ps_src = (root / "install.ps1").read_text(encoding="utf-8")
    assert "llama.app/install.sh" not in sh_src
    assert "llama.app/install.ps1" not in ps_src
    assert "llmctl server install" in sh_src
    assert "XDG_STATE_HOME" in sh_src
    assert "llmctl server install" in ps_src


def test_systemd_restart_auto_installs_missing_unit_and_html_error_diagnosis(
    tmp_path: Path,
) -> None:
    import io
    import subprocess
    import zipfile

    from llmctl.http_client import HttpError, request_json
    from llmctl.server_installer import install_llama_server
    from llmctl.service.base import ServiceActionResult
    from llmctl.service.systemd import SystemdBackend
    from llmctl.ui import Console

    # 1. SystemdBackend.restart() auto-installs missing unit via start()
    cfg = _make_cfg(tmp_path, "sysd")
    fake_bin = tmp_path / "llama-server"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    cfg.server_binary = fake_bin
    unit_dir = tmp_path / "systemd_units"
    backend = SystemdBackend(cfg, unit_dir=unit_dir)
    ok_proc = subprocess.CompletedProcess(args=["systemctl"], returncode=0, stdout="", stderr="")
    with (
        patch.object(backend, "_run_systemctl", return_value=ok_proc) as sc_mock,
        patch("llmctl.service.systemd.probe_api_status", return_value=(True, [])),
    ):
        res = backend.restart()
    assert res.ok is True
    assert backend.unit_path.is_file()
    called_cmds = [c.args for c in sc_mock.call_args_list]
    assert ("daemon-reload",) in called_cmds
    assert ("start", "llama-server") in called_cmds

    # 1b. Sibling `.so` library emits LD_LIBRARY_PATH and crash diagnosis surfaces journalctl hint
    (tmp_path / "libllama.so").write_bytes(b"ELF")
    rendered_with_so = backend.render_unit()
    assert 'Environment="LD_LIBRARY_PATH=' in rendered_with_so

    crashed_proc = subprocess.CompletedProcess(
        args=["systemctl"], returncode=0, stdout="activating\nauto-restart\n", stderr=""
    )

    def _fake_sc_crash(*sc_args: str) -> subprocess.CompletedProcess[str]:
        if sc_args and sc_args[0] == "show":
            return crashed_proc
        return ok_proc

    with (
        patch.object(backend, "_run_systemctl", side_effect=_fake_sc_crash),
        patch("llmctl.service.systemd.probe_api_status", return_value=(False, [])),
        patch.object(
            backend,
            "_read_journal_tail",
            return_value="llama-server: bind: Address already in use",
        ),
    ):
        fail_res = backend.start()
    assert fail_res.ok is False
    assert "llmctl config --port " in fail_res.message
    assert "ocupado" in fail_res.message.lower()

    from llmctl.service.systemd import _diagnose_systemd_failure

    assert "AVX2" in _diagnose_systemd_failure(
        "llama-server",
        "Main process exited, code=killed, status=4/ILL",
        8080,
        "http://127.0.0.1:8080",
    )
    assert "llmctl server install" in _diagnose_systemd_failure(
        "llama-server",
        "error while loading shared libraries: libllama.so",
        8080,
        "http://127.0.0.1:8080",
    )

    # 2. request_json converts <!DOCTYPE html> response into a clean diagnostic HttpError
    class _FakeHtmlResp:
        status = 200

        def __enter__(self) -> _FakeHtmlResp:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

        def read(self) -> bytes:
            return b"<!DOCTYPE html><html><body>Other service</body></html>"

    with (
        patch("llmctl.http_client.urllib.request.urlopen", return_value=_FakeHtmlResp()),
        pytest.raises(HttpError, match="devolvió HTML en lugar de JSON"),
    ):
        request_json("http://127.0.0.1:8080/models/load", method="POST", payload={"model": "x"})

    # 3. install_llama_server auto-installs and starts background service
    cfg2 = _make_cfg(tmp_path, "autostart")
    cfg2.sys_platform = "linux"
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("build/llama-server", b"#!/bin/sh\necho ok\n")
    fake_rel = {
        "tag_name": "b13037",
        "assets": [
            {
                "name": "llama-b13037-bin-ubuntu-x64.zip",
                "browser_download_url": "https://example.test/llama.zip",
                "size": len(zbuf.getvalue()),
            }
        ],
    }
    fake_svc = type(
        "_FakeSvc",
        (),
        {
            "installed": False,
            "started": False,
            "install": lambda self: (
                setattr(self, "installed", True)
                or ServiceActionResult(ok=True, message="installed", backend="systemd")
            ),
            "start": lambda self: (
                setattr(self, "started", True)
                or ServiceActionResult(ok=True, message="running in background", backend="systemd")
            ),
        },
    )()
    out_buf = io.StringIO()
    con = Console(color_mode="never", stdout=out_buf, stderr=io.StringIO())
    with (
        patch("llmctl.server_installer.fetch_release_info", return_value=fake_rel),
        patch("llmctl.server_installer.download_bytes", return_value=zbuf.getvalue()),
        patch("llmctl.server_installer.platform.machine", return_value="x86_64"),
        patch("llmctl.service.select_backend", return_value=fake_svc),
    ):
        rc = install_llama_server(cfg2, con, backend_pref="cpu")
    assert rc == 0
    assert fake_svc.installed is True
    assert fake_svc.started is True
    assert "running in background" in out_buf.getvalue()


def test_port_conflict_auto_reassignment_and_cli_config_port(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import socket

    from llmctl.config import ensure_available_server_ports

    cfg = _make_cfg(tmp_path, "ports")
    # Occupy a real ephemeral local port with a foreign TCP listener
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        busy_port = blocker.getsockname()[1]
        cfg.port = busy_port
        cfg.web_upstream_port = busy_port + 1
        cfg.api_root = f"http://127.0.0.1:{busy_port}"

        with patch("llmctl.config.is_llmctl_listening_on", return_value=False):
            changed, new_port, new_up = ensure_available_server_ports(cfg)
        assert changed is True
        assert new_port != busy_port
        assert new_up != new_port
        assert cfg.api_root == f"http://127.0.0.1:{new_port}"

    # CLI `llmctl config --host 127.0.0.1 --port 8090 --no-restart --json`
    with patch("llmctl.cli.load_config", return_value=cfg):
        rc = cli_main(["--json", "config", "--host", "127.0.0.1", "--port", "8090", "--no-restart"])
    assert rc == 0
    out_obj = json.loads(capsys.readouterr().out)
    assert out_obj["ok"] is True
    assert out_obj["host"] == "127.0.0.1"
    assert out_obj["port"] == 8090
    assert out_obj["web_upstream_port"] == 8091
    assert out_obj["api_root"] == "http://127.0.0.1:8090"


def test_ssh_sessions_parse_classify_protect_and_cli_close(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from llmctl.ssh_sessions import (
        close_ssh_connection,
        match_ssh_connections,
        parse_ps_ssh_lines,
    )

    sample_ps = [
        "  100     1 root     5-01:00:00 sshd: /usr/sbin/sshd -D [listener] 0 of 10-100 startups",
        "  200   100 root       00:40:00 sshd: demo@pts/0 [priv]",
        "  201   200 demo       00:40:00 sshd: demo@pts/0",
        (
            "  301   100 demo       00:12:34 "
            "/usr/bin/ssh -N -R 127.0.0.1:18081:127.0.0.1:8080 -p 2222 demo@homelab"
        ),
        "  302   100 demo       00:05:10 ssh -N -L 127.0.0.1:8080:127.0.0.1:8080 demo@central",
        "  303   100 demo       00:01:05 ssh -l admin box.local",
        "  304   100 demo       01:00:00 /usr/bin/ssh-agent -D",
        "  305   100 demo       00:00:01 ssh -V",
    ]
    conns = parse_ps_ssh_lines(sample_ps, ancestor_pids={201})
    by_pid = {c.pid: c for c in conns}
    assert set(by_pid.keys()) == {201, 301, 302, 303}
    assert by_pid[301].kind == "bridge"
    assert by_pid[301].forwards == ["-R 127.0.0.1:18081:127.0.0.1:8080"]
    assert by_pid[301].target == "demo@homelab (:2222)"
    assert by_pid[302].kind == "tunnel"
    assert by_pid[302].forwards == ["-L 127.0.0.1:8080:127.0.0.1:8080"]
    assert by_pid[303].kind == "client"
    assert by_pid[303].target == "admin@box.local"
    assert by_pid[201].kind == "incoming"
    assert by_pid[201].is_current_session is True

    # Filters: tunnels_only & no_incoming
    tunnels = parse_ps_ssh_lines(sample_ps, ancestor_pids={201}, tunnels_only=True)
    assert [c.pid for c in tunnels] == [301, 302]
    no_inc = parse_ps_ssh_lines(sample_ps, ancestor_pids={201}, include_incoming=False)
    assert [c.pid for c in no_inc] == [301, 302, 303]

    # Matching by PID and substring
    matched, unmatched = match_ssh_connections(["301", "central", "nope"], conns)
    assert [c.pid for c in matched] == [301, 302]
    assert unmatched == ["nope"]

    # Safety guards: refuse non-SSH PID and protect current session unless --force
    non_ssh = close_ssh_connection(999999, connections=conns)
    assert non_ssh["ok"] is False
    protected = close_ssh_connection(201, force=False, connections=conns)
    assert protected["ok"] is False
    assert protected.get("protected") is True

    # Closing a verified SSH tunnel cleanly + error paths (already closed, PermissionError, SIGKILL)
    killed_signals: list[tuple[int, int]] = []

    def _fake_kill(pid: int, sig: int) -> None:
        killed_signals.append((pid, sig))

    with (
        patch("llmctl.ssh_sessions.sys.platform", "linux"),
        patch("llmctl.ssh_sessions.os.kill", side_effect=_fake_kill),
        patch("llmctl.ssh_sessions._is_pid_alive", return_value=False),
    ):
        res_ok = close_ssh_connection(301, connections=conns)
    assert res_ok["ok"] is True
    assert killed_signals and killed_signals[0][0] == 301

    with (
        patch("llmctl.ssh_sessions.sys.platform", "linux"),
        patch("llmctl.ssh_sessions.os.kill", side_effect=ProcessLookupError),
    ):
        res_gone = close_ssh_connection(302, connections=conns)
    assert res_gone["ok"] is True
    assert res_gone.get("already_closed") is True

    with (
        patch("llmctl.ssh_sessions.sys.platform", "linux"),
        patch("llmctl.ssh_sessions.os.kill", side_effect=PermissionError),
    ):
        res_perm = close_ssh_connection(303, connections=conns)
    assert res_perm["ok"] is False
    assert "permisos" in res_perm["error"].lower()

    forced_sigs: list[int] = []
    mono_vals = iter([0.0, 2.0])
    with (
        patch("llmctl.ssh_sessions.sys.platform", "linux"),
        patch("llmctl.ssh_sessions.os.kill", side_effect=lambda _p, s: forced_sigs.append(int(s))),
        patch("llmctl.ssh_sessions._is_pid_alive", return_value=True),
        patch("llmctl.ssh_sessions.time.monotonic", side_effect=lambda: next(mono_vals, 5.0)),
    ):
        res_force = close_ssh_connection(301, force=True, connections=conns)
    assert res_force["ok"] is True
    assert len(forced_sigs) == 2  # SIGTERM then SIGKILL

    # list_ssh_connections delegates cleanly to `ps` on POSIX
    from types import SimpleNamespace

    from llmctl.ssh_sessions import list_ssh_connections

    with (
        patch("llmctl.ssh_sessions.sys.platform", "linux"),
        patch(
            "llmctl.ssh_sessions.subprocess.run",
            return_value=SimpleNamespace(returncode=0, stdout="\n".join(sample_ps)),
        ),
    ):
        listed = list_ssh_connections()
    assert len(listed) == 4

    # Windows discovery & close paths (mocked so they run on all CI OSes)
    win_json = json.dumps(
        [
            {
                "ProcessId": 401,
                "ParentProcessId": 10,
                "CommandLine": "ssh.exe -N -R 127.0.0.1:18081:127.0.0.1:8080 demo@central",
            },
            {
                "ProcessId": 402,
                "ParentProcessId": 10,
                "CommandLine": "ssh.exe -N -L 127.0.0.1:8080:127.0.0.1:8080 demo@central",
            },
        ]
    )
    with (
        patch("llmctl.ssh_sessions.sys.platform", "win32"),
        patch(
            "llmctl.ssh_sessions.subprocess.run",
            return_value=SimpleNamespace(returncode=0, stdout=win_json, stderr=""),
        ),
    ):
        win_conns = list_ssh_connections(tunnels_only=True)
        assert [c.pid for c in win_conns] == [401, 402]
        assert win_conns[0].kind == "bridge"
        assert win_conns[1].kind == "tunnel"
        res_win = close_ssh_connection(401, force=True, connections=win_conns)
        assert res_win["ok"] is True

    # CLI: `llmctl --json ssh ls`, empty list, human list, close PID, unmatched, and `--all`
    cfg = _make_cfg(tmp_path, "sshcli")
    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.ssh_sessions.list_ssh_connections", return_value=[]),
    ):
        assert cli_main(["ssh"]) == 0
        assert "No hay conexiones" in capsys.readouterr().out
        assert cli_main(["--json", "ssh", "close", "--all"]) == 0
        assert json.loads(capsys.readouterr().out)["closed"] == []

    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.ssh_sessions.list_ssh_connections", return_value=conns),
    ):
        rc_ls = cli_main(["--json", "ssh", "ls"])
        assert rc_ls == 0
        out_ls = json.loads(capsys.readouterr().out)
        assert out_ls["ok"] is True
        assert out_ls["count"] == 4

        rc_human = cli_main(["ssh"])
        assert rc_human == 0
        txt_human = capsys.readouterr().out
        assert "demo@homelab" in txt_human
        assert "301" in txt_human

        rc_miss = cli_main(["--json", "ssh", "close", "no-existe"])
        assert rc_miss == 1
        assert json.loads(capsys.readouterr().out)["unmatched"] == ["no-existe"]

        # Non-TTY close with no args prints usage error cleanly
        with patch("llmctl.cli_workspace.sys.stdin.isatty", return_value=False):
            rc_noarg = cli_main(["ssh", "close"])
            assert rc_noarg == 1
            capsys.readouterr()

        # Non-force timeout when process stays alive returns clear error
        mono_vals2 = iter([0.0, 2.0])
        with (
            patch("llmctl.ssh_sessions.sys.platform", "linux"),
            patch("llmctl.ssh_sessions.os.kill", return_value=None),
            patch("llmctl.ssh_sessions._is_pid_alive", return_value=True),
            patch("llmctl.ssh_sessions.time.monotonic", side_effect=lambda: next(mono_vals2, 5.0)),
        ):
            res_stuck = close_ssh_connection(301, force=False, connections=conns)
            assert res_stuck["ok"] is False
            assert "--force" in res_stuck["error"]

        with patch(
            "llmctl.ssh_sessions.close_ssh_connection",
            return_value={"ok": True, "pid": 301, "target": "demo@homelab (:2222)"},
        ):
            rc_cl = cli_main(["--json", "ssh", "close", "301"])
            assert rc_cl == 0
            out_cl = json.loads(capsys.readouterr().out)
            assert out_cl["ok"] is True
            assert len(out_cl["closed"]) == 1

            # `--all` skips current session (201) automatically without --force
            rc_all = cli_main(["--json", "ssh", "close", "--all"])
            assert rc_all == 0
            out_all = json.loads(capsys.readouterr().out)
            assert out_all["ok"] is True
            assert len(out_all["closed"]) == 3


def test_v033_background_bridge_node_invite_and_https_mismatch_hint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import urllib.error
    from types import SimpleNamespace

    from llmctl.nodes import (
        NodeLinkConfig,
        build_central_connect_info,
        build_node_bridge_command,
        probe_central_server,
    )
    from llmctl.web_spa import render_spa_html

    # 1. Background SSH bridge command includes -f and ServerAliveCountMax=3
    bg_cmd = build_node_bridge_command(
        "demo@100.64.0.10",
        local_port=8081,
        remote_port=18081,
        ssh_bin="/usr/bin/ssh",
        background=True,
    )
    assert "-f" in bg_cmd
    assert "-N" in bg_cmd
    assert "ServerAliveCountMax=3" in bg_cmd

    fg_cmd = build_node_bridge_command(
        "demo@100.64.0.10",
        local_port=8081,
        remote_port=18081,
        ssh_bin="/usr/bin/ssh",
        background=False,
    )
    assert "-f" not in fg_cmd

    # 2. Server-side `build_central_connect_info` detects Tailscale + LAN + custom port
    cfg = _make_cfg(tmp_path, "invite")
    cfg.host = "127.0.0.1"
    cfg.port = 8090
    ts_status = json.dumps(
        {
            "BackendState": "Running",
            "Self": {
                "TailscaleIPs": ["100.64.0.10", "fd7a:115c:a1e0::1"],
                "DNSName": "central.example.ts.net.",
            },
        }
    )
    ts_serve = json.dumps(
        {
            "Web": {
                "central.example.ts.net:443": {
                    "Handlers": {"/": {"Proxy": "http://127.0.0.1:8090"}}
                }
            }
        }
    )

    def _fake_ts_run(argv: list[str], **_kw: object) -> SimpleNamespace:
        if "serve" in argv:
            return SimpleNamespace(returncode=0, stdout=ts_serve, stderr="")
        return SimpleNamespace(returncode=0, stdout=ts_status, stderr="")

    with (
        patch("llmctl.nodes.shutil.which", return_value="/usr/bin/tailscale"),
        patch("llmctl.nodes.subprocess.run", side_effect=_fake_ts_run),
        patch("llmctl.nodes._detect_lan_ip", return_value="192.0.2.10"),
        patch("llmctl.nodes.getpass.getuser", return_value="demo"),
    ):
        info = build_central_connect_info(cfg, node_name="portatil")
    assert info["recommended_url"] == "https://central.example.ts.net"
    assert info["loopback_only"] is False
    assert "llmctl node bridge demo@100.64.0.10" in info["bridge_command"]
    assert "--central-url https://central.example.ts.net" in info["bridge_command"]
    assert info["register_command"] == "llmctl node add portatil http://127.0.0.1:18081"

    # CLI `llmctl --json node invite` & human output (without Tailscale serve -> loopback_only True)
    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.nodes.shutil.which", return_value=None),
        patch("llmctl.nodes._detect_lan_ip", return_value="192.0.2.10"),
        patch("llmctl.nodes.getpass.getuser", return_value="demo"),
    ):
        rc_inv = cli_main(["--json", "node", "invite", "laptop"])
        assert rc_inv == 0
        out_inv = json.loads(capsys.readouterr().out)
        assert out_inv["loopback_only"] is True
        assert out_inv["recommended_url"] == "http://192.0.2.10:8090"

        rc_human = cli_main(["node", "invite", "laptop"])
        assert rc_human == 0
        txt_human = capsys.readouterr().out
        assert "http://192.0.2.10:8090" in txt_human
        assert "llmctl config --host 0.0.0.0 --port 8090" in txt_human

    # 3. CLI `llmctl node bridge` runs in background by default on POSIX
    ran_cmds: list[list[str]] = []

    def _fake_bridge_run(argv: list[str], **_kw: object) -> SimpleNamespace:
        ran_cmds.append(list(argv))
        return SimpleNamespace(returncode=0)

    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.cli_workspace.shutil.which", return_value="/usr/bin/ssh"),
        patch("llmctl.cli_workspace.sys.platform", "linux"),
        patch("llmctl.cli_workspace.find_active_local_bridge", return_value=None),
        patch("llmctl.cli_workspace.subprocess.run", side_effect=_fake_bridge_run),
    ):
        rc_bg = cli_main(["node", "bridge", "demo@100.64.0.10", "--name", "laptop"])
        assert rc_bg == 0
        out_bg = capsys.readouterr().out
        assert "segundo plano" in out_bg
        assert "llmctl ssh" in out_bg
        assert "llmctl node add laptop" in out_bg
        assert ran_cmds and "-f" in ran_cmds[0]

    # 4. probe_central_server detects https://host:8080 TLS mismatch and suggests http://
    bad_link = NodeLinkConfig(node_name="laptop", central_url="https://central.example.ts.net:8080")
    with patch(
        "llmctl.nodes.urllib.request.urlopen",
        side_effect=urllib.error.URLError("[SSL: WRONG_VERSION_NUMBER] wrong version number"),
    ):
        st_ssl = probe_central_server(bad_link)
    assert st_ssl["online"] is False
    assert st_ssl["suggested_url"] == "http://central.example.ts.net:8080"
    assert "TLS/HTTPS" in st_ssl["error"]

    # 5. Live HTTP endpoint GET /api/nodes/connect-info + on-demand privacy + UI edit controls
    srv = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo-model")
    t_srv = threading.Thread(target=srv.serve_forever, daemon=True)
    t_srv.start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        # Passive GET /api/nodes must NOT expose live OS username/IPs in connect_info
        st_n, body_n = _http_json(f"{url}/api/nodes")
        assert st_n == 200
        assert "connect_info" not in body_n

        # Explicit on-demand GET /api/nodes/connect-info detects real network IP dynamically
        with (
            patch("llmctl.nodes.shutil.which", return_value=None),
            patch("llmctl.nodes._detect_lan_ip", return_value="192.0.2.10"),
        ):
            st_c, body_c = _http_json(f"{url}/api/nodes/connect-info?name=laptop")
        assert st_c == 200
        assert body_c["ok"] is True
        assert body_c["recommended_url"] == "http://192.0.2.10:8090"

        # When no network IP is found, fallback is generic placeholder (never 127.0.0.1)
        with (
            patch("llmctl.nodes.shutil.which", return_value=None),
            patch("llmctl.nodes._detect_lan_ip", return_value=""),
        ):
            st_fb, body_fb = _http_json(f"{url}/api/nodes/connect-info")
        assert st_fb == 200
        assert body_fb["recommended_url"] == "http://<ip-servidor>:8090"
        assert body_fb["node_name"] == "mi-nodo"
    finally:
        srv.shutdown()
        srv.server_close()

    html = render_spa_html()
    for marker in (
        'id="editNodeLinkBtn"',
        'id="nodeEditLinkPanel"',
        'id="nodeLinkErrorBox"',
        'id="centralConnectCard"',
        'id="detectConnectInfoBtn"',
        'id="copyCentralUrlBtn"',
        'id="topActivityBar"',
        'id="heroQuickPrompts"',
        'id="scrollBottomBtn"',
        "stream-phase-pill",
        "composerBreathe",
        "activityGlide",
        "skeleton-card",
        ":focus-visible",
        "prefers-reduced-motion",
        'id="notifBellBtn"',
        'id="notifInboxPop"',
        "pushAppNotification",
    ):
        assert marker in html
    assert "Notification.requestPermission" not in html
    assert "new Notification(" not in html


def test_v035_wildcard_api_root_compact_help_and_cli_chat_formatting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import io
    import time

    from llmctl.chat import (
        _ThinkingStreamFilter,
        render_terminal_markdown,
        strip_inline_think_blocks,
    )
    from llmctl.config import load_config, normalize_api_root
    from llmctl.ui import Console

    # 1. Wildcard bind hosts (0.0.0.0 / ::) normalize to 127.0.0.1 for client requests
    assert normalize_api_root("http://0.0.0.0:8080") == "http://127.0.0.1:8080"
    assert normalize_api_root("http://[::]:8090/v1/models") == "http://127.0.0.1:8090"

    cfg_file = tmp_path / "cfg_bind" / "config.toml"
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.write_text('[server]\nhost = "0.0.0.0"\nport = 8080\n', encoding="utf-8")
    loaded = load_config(config_path=cfg_file)
    assert loaded.host == "0.0.0.0"  # noqa: S104
    assert loaded.api_root == "http://127.0.0.1:8080"

    # 2. Compact `--help` vs full `--help --extension`
    rc_compact = cli_main(["--help"])
    assert rc_compact == 0
    out_compact = capsys.readouterr().out
    assert "--help --extension" in out_compact
    assert "chat [alias]" in out_compact
    assert "integrate <tool>" not in out_compact

    rc_ext = cli_main(["--help", "--extension"])
    assert rc_ext == 0
    out_ext = capsys.readouterr().out
    assert "integrate <tool>" in out_ext
    assert "schedule [acción]" in out_ext or "schedule [action]" in out_ext

    # 3. Inline `<think>...</think>` stripping across split SSE chunks + terminal Markdown
    vis, th = strip_inline_think_blocks("<think>razonamiento interno</think>\nRespuesta final")
    assert vis == "Respuesta final"
    assert th == "razonamiento interno"

    filt = _ThinkingStreamFilter()
    vis_acc, th_acc = [], []
    for piece in ("<thi", "nk>paso 1", " paso 2</th", "ink>\n\n**Hola** ", "`mundo`"):
        v, t = filt.feed(piece)
        vis_acc.append(v)
        th_acc.append(t)
    fv, ft = filt.flush()
    vis_acc.append(fv)
    th_acc.append(ft)
    assert "".join(th_acc) == "paso 1 paso 2"
    assert "".join(vis_acc) == "**Hola** `mundo`"

    con = Console(color_mode="never", stdout=io.StringIO(), stderr=io.StringIO())
    md_out = render_terminal_markdown(
        "## Título\n\n- Elemento **importante** con `codigo`\n\n```python\nprint(1)\n```\n---",
        con,
        width=80,
    )
    assert "Título" in md_out
    assert "## " not in md_out
    assert "```" not in md_out
    assert "print(1)" in md_out
    assert "codigo" in md_out

    # 4. TTY _TerminalMarkdownStreamer & _ThinkingSpinner lifecycle
    from llmctl.chat import _TerminalMarkdownStreamer, _ThinkingSpinner

    class _FakeTty(io.StringIO):
        def isatty(self) -> bool:
            return True

    tty_buf = _FakeTty()
    tty_con = Console(color_mode="never", stdout=tty_buf, stderr=io.StringIO())
    sp = _ThinkingSpinner(tty_con, enabled=True)
    sp.set_label("Pensando...")
    sp.start()
    deadline = time.monotonic() + 1.0
    while "Pensando..." not in tty_buf.getvalue() and time.monotonic() < deadline:
        time.sleep(0.02)
    sp.stop()
    assert "Pensando..." in tty_buf.getvalue()

    md_buf = _FakeTty()
    md_con = Console(color_mode="never", stdout=md_buf, stderr=io.StringIO())
    streamer = _TerminalMarkdownStreamer(md_con)
    streamer.feed("### Hola\n```py\nx = 1\n```\nFinal")
    streamer.flush()
    streamed_txt = md_buf.getvalue()
    assert "Hola" in streamed_txt
    assert "x = 1" in streamed_txt
    assert "Final" in streamed_txt
    assert "```" not in streamed_txt
