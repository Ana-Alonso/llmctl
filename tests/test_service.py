"""Tests for cross-platform service backends (systemd, launchd, process, remote)."""

from __future__ import annotations

import io
import plistlib
import sys
import time
from pathlib import Path

import pytest

from llmctl.config import AppConfig
from llmctl.service import (
    LaunchdBackend,
    ProcessBackend,
    RemoteBackend,
    SystemdBackend,
    select_backend,
)
from llmctl.service import base as svc_base


def test_select_backend_modes(tmp_config: AppConfig) -> None:
    tmp_config.backend = "remote"
    assert isinstance(select_backend(tmp_config), RemoteBackend)

    tmp_config.backend = "auto"
    tmp_config.api_root = "http://192.168.1.99:8080"
    assert isinstance(select_backend(tmp_config), RemoteBackend)

    tmp_config.api_root = "http://127.0.0.1:8080"
    tmp_config.backend = "systemd"
    assert isinstance(select_backend(tmp_config), SystemdBackend)

    tmp_config.backend = "launchd"
    assert isinstance(select_backend(tmp_config), LaunchdBackend)

    tmp_config.backend = "process"
    assert isinstance(select_backend(tmp_config), ProcessBackend)


def test_systemd_render_unit(tmp_config: AppConfig, tmp_path: Path) -> None:
    fake_bin = tmp_path / "llama-server"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    tmp_config.server_binary = fake_bin
    tmp_config.extra_args = ["--ctx-size", "4096"]

    backend = SystemdBackend(tmp_config, unit_dir=tmp_path / "systemd")
    unit = backend.render_unit()
    assert "ExecStart=" in unit
    assert str(fake_bin).replace("\\", "\\\\") in unit
    assert "--models-preset" in unit
    assert "--ctx-size 4096" in unit


def test_launchd_install_and_plist(tmp_config: AppConfig, tmp_path: Path) -> None:
    fake_bin = tmp_path / "llama-server"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    tmp_config.server_binary = fake_bin

    backend = LaunchdBackend(tmp_config, agents_dir=tmp_path / "LaunchAgents")
    res = backend.install()
    assert res.ok is True
    assert backend.plist_path.is_file()

    parsed = plistlib.loads(backend.plist_path.read_bytes())
    assert parsed["Label"] == "io.github.ana-alonso.llmctl.llama-server"
    assert parsed["ProgramArguments"][0] == str(fake_bin)
    assert "--models-preset" in parsed["ProgramArguments"]


def test_process_backend_real_lifecycle(
    tmp_config: AppConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Spawn Python itself with a tiny script via extra_args by overriding build_server_argv
    dummy_script = tmp_path / "dummy_server.py"
    dummy_script.write_text(
        "import sys, time\nprint('dummy llama-server ready', flush=True)\ntime.sleep(30)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "llmctl.service.process.build_server_argv",
        lambda cfg: [sys.executable, str(dummy_script)],
    )
    monkeypatch.setattr(
        "llmctl.service.process.probe_api_status",
        lambda cfg: (False, []),
    )

    backend = ProcessBackend(tmp_config)
    start_res = backend.start()
    assert start_res.ok is True
    try:
        # Wait briefly for log flush
        for _ in range(20):
            if backend.log_path.is_file() and "ready" in backend.log_path.read_text(
                encoding="utf-8"
            ):
                break
            time.sleep(0.05)

        st = backend.status()
        assert st.running is True
        assert st.pid is not None

        buf = io.StringIO()
        assert svc_base.tail_file(backend.log_path, lines=10, follow=False, stream=buf) == 0
        assert "dummy llama-server ready" in buf.getvalue()
    finally:
        stop_res = backend.stop()
        assert stop_res.ok is True

    st_after = backend.status()
    assert st_after.running is False


def test_remote_backend_and_api_unload(
    tmp_config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    tmp_config.backend = "remote"
    tmp_config.api_root = "http://10.0.0.5:8080"
    backend = RemoteBackend(tmp_config)

    assert backend.start().ok is False
    assert backend.stop().ok is False
    assert backend.restart().ok is False

    monkeypatch.setattr(
        svc_base,
        "check_json_endpoint",
        lambda url, **kw: (
            True,
            {"data": [{"id": "qwen-coder", "status": {"value": "loaded"}}]},
        ),
    )
    unloaded_calls: list[dict[str, object] | None] = []
    monkeypatch.setattr(
        svc_base,
        "request_json",
        lambda url, method="GET", payload=None, **kw: unloaded_calls.append(payload) or {},
    )

    free_res = backend.free_vram()
    assert free_res.ok is True
    assert unloaded_calls == [{"model": "qwen-coder"}]


def test_systemd_and_launchd_lifecycle_mocked(
    tmp_config: AppConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_bin = tmp_path / "llama-server"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    tmp_config.server_binary = fake_bin

    class FakeProc:
        def __init__(self, rc: int = 0, stdout: str = "", stderr: str = "") -> None:
            self.returncode = rc
            self.stdout = stdout
            self.stderr = stderr

    # Systemd mocked lifecycle
    sysd = SystemdBackend(tmp_config, unit_dir=tmp_path / "systemd")
    monkeypatch.setattr(
        sysd,
        "_run_systemctl",
        lambda *args: FakeProc(0, "1234\n" if "show" in args else "active\n"),
    )
    monkeypatch.setattr("llmctl.service.systemd.probe_api_status", lambda cfg: (True, ["qwen"]))
    assert sysd.install().ok is True
    assert sysd.start().ok is True
    assert sysd.restart().ok is True
    st = sysd.status()
    assert st.running is True
    assert st.pid == 1234
    assert sysd.info()["unit_installed"] is True
    assert sysd.stop().ok is True
    assert sysd.uninstall().ok is True

    # Launchd mocked lifecycle
    ld = LaunchdBackend(tmp_config, agents_dir=tmp_path / "LaunchAgents")
    monkeypatch.setattr(
        ld,
        "_run_launchctl",
        lambda *args: FakeProc(0, "pid = 4321\nstate = running\n" if "print" in args else ""),
    )
    monkeypatch.setattr("llmctl.service.launchd.probe_api_status", lambda cfg: (True, ["qwen"]))
    assert ld.install().ok is True
    assert ld.start().ok is True
    assert ld.restart().ok is True
    ld_st = ld.status()
    assert ld_st.running is True
    assert ld_st.pid == 4321
    assert ld.stop().ok is True
    assert ld.uninstall().ok is True


def test_process_install_uninstall_and_probe_api(
    tmp_config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = ProcessBackend(tmp_config)
    assert backend.install().ok is True
    assert "pid_file" in backend.info()
    assert backend.uninstall().ok is True

    monkeypatch.setattr(
        svc_base,
        "check_json_endpoint",
        lambda url, **kw: (True, {"data": [{"id": "m1"}, {"id": "m2"}]}),
    )
    ok, models = svc_base.probe_api_status(tmp_config)
    assert ok is True
    assert models == ["m1", "m2"]

    ok_r, router_rows = svc_base.list_router_models(tmp_config)
    assert ok_r is True
    assert [r["id"] for r in router_rows] == ["m1", "m2"]


def test_systemd_and_launchd_auto_web_proxy(
    tmp_config: AppConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llmctl.config import load_config, set_config_web_proxy

    custom_bin = tmp_path / "custom-cuda-llama-server"
    custom_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    # Persist [web] proxy = true in config.toml and verify reload
    set_config_web_proxy(tmp_config.config_file, enabled=True, upstream_port=8081)
    reloaded = load_config(
        config_path=tmp_config.config_file,
        ini_override=tmp_config.models_ini,
        home=tmp_path,
        env={},
    )
    assert reloaded.web_proxy is True
    assert reloaded.web_upstream_port == 8081

    reloaded.server_binary = custom_bin
    unit_dir = tmp_path / "systemd"
    unit_dir.mkdir(parents=True)
    # Pre-existing unit pointing to custom binary on 8080 must be preserved and shifted to 8081
    (unit_dir / "llama-server.service").write_text(
        f"[Service]\nExecStart={custom_bin.as_posix()} --models-preset "
        f"{reloaded.models_ini.as_posix()} --port 8080 --jinja\n",
        encoding="utf-8",
    )

    class _FakeProc:
        def __init__(self, rc: int = 0, out: str = "") -> None:
            self.returncode = rc
            self.stdout = out
            self.stderr = ""

    calls: list[tuple[str, ...]] = []
    sysd = SystemdBackend(reloaded, unit_dir=unit_dir)
    monkeypatch.setattr(
        sysd,
        "_run_systemctl",
        lambda *args: calls.append(args) or _FakeProc(0, "999" if "show" in args else "active"),
    )
    monkeypatch.setattr("llmctl.service.systemd.probe_api_status", lambda cfg: (True, ["gemma-4"]))

    inst = sysd.install()
    assert inst.ok is True
    assert sysd.unit_path.is_file()
    assert sysd.web_unit_path.is_file()
    llama_unit = sysd.unit_path.read_text(encoding="utf-8")
    web_unit = sysd.web_unit_path.read_text(encoding="utf-8")
    assert custom_bin.name in llama_unit
    assert "--port 8081" in llama_unit
    assert "--jinja" in llama_unit
    assert "Requires=llama-server.service" in web_unit
    assert "--port 8080" in web_unit
    assert "--upstream http://127.0.0.1:8081" in web_unit

    assert sysd.start().ok is True
    assert sysd.restart().ok is True
    st = sysd.status()
    assert st.running is True
    assert "Web UI+proxy ON" in st.detail
    assert sysd.stop().ok is True
    assert sysd.uninstall().ok is True
    assert not sysd.web_unit_path.exists()

    # Launchd companion plist
    ld = LaunchdBackend(reloaded, agents_dir=tmp_path / "LaunchAgents")
    monkeypatch.setattr(ld, "_run_launchctl", lambda *args: _FakeProc(0, ""))
    assert ld.install().ok is True
    assert ld.web_plist_path.is_file()
    web_plist = plistlib.loads(ld.web_plist_path.read_bytes())
    assert "--proxy" in web_plist["ProgramArguments"]
    assert "8080" in web_plist["ProgramArguments"]
    assert ld.uninstall().ok is True
