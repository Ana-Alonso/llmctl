"""Regression tests for network-exposed llmctl Web UI proxy vs raw llama-server."""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from llmctl.cli import main as cli_main
from llmctl.config import AppConfig, load_config, set_config_server_endpoint
from llmctl.nodes import (
    NodeLinkConfig,
    build_central_connect_info,
    central_virtual_node,
    collect_hybrid_models,
    probe_central_server,
    resolve_inference_target,
    save_node_link,
)
from llmctl.service.base import build_server_argv, build_web_proxy_argv
from llmctl.service.systemd import SystemdBackend


def _make_cfg(tmp_path: Path, name: str = "central") -> AppConfig:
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


def test_network_host_auto_enables_web_proxy_and_persists_upstream_port(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path, "auto-proxy")
    all_if = "0.0.0.0"  # noqa: S104

    # 1. Setting a network host auto-enables web_proxy and persists [web].upstream_port
    saved = set_config_server_endpoint(cfg.config_file, host=all_if, port=8090, upstream_port=8095)
    assert saved["web_proxy"] is True
    assert saved["web_upstream_port"] == 8095

    reloaded = load_config(
        config_path=cfg.config_file, ini_override=cfg.models_ini, home=tmp_path, env={}
    )
    assert reloaded.host == all_if
    assert reloaded.port == 8090
    assert reloaded.web_proxy is True
    assert reloaded.web_upstream_port == 8095

    # 2. Explicit opt-out (--no-web-proxy) is respected on reload
    saved_off = set_config_server_endpoint(cfg.config_file, host=all_if, port=8090, web_proxy=False)
    assert saved_off["web_proxy"] is False
    reloaded_off = load_config(
        config_path=cfg.config_file, ini_override=cfg.models_ini, home=tmp_path, env={}
    )
    assert reloaded_off.web_proxy is False

    # 3. Legacy config.toml with network host and NO [web] section defaults to web_proxy=True
    legacy_toml = tmp_path / "legacy.toml"
    legacy_toml.write_text(
        f'[server]\nhost = "{all_if}"\nport = 8090\nweb_upstream_port = 8092\n',
        encoding="utf-8",
    )
    reloaded_legacy = load_config(
        config_path=legacy_toml, ini_override=cfg.models_ini, home=tmp_path, env={}
    )
    assert reloaded_legacy.web_proxy is True
    assert reloaded_legacy.web_upstream_port == 8092

    # 4. Loopback config with NO [web] section preserves web_proxy=False
    local_toml = tmp_path / "local.toml"
    local_toml.write_text('[server]\nhost = "127.0.0.1"\nport = 8090\n', encoding="utf-8")
    reloaded_local = load_config(
        config_path=local_toml, ini_override=cfg.models_ini, home=tmp_path, env={}
    )
    assert reloaded_local.web_proxy is False


def test_systemd_migration_from_raw_llama_to_web_proxy_restarts_both_and_binds_internal_loopback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path, "migrate")
    all_if = "0.0.0.0"  # noqa: S104
    fake_bin = tmp_path / "llama-server"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    cfg.server_binary = fake_bin
    cfg.host = all_if
    cfg.port = 8090
    cfg.web_proxy = True
    cfg.web_upstream_port = 8091

    unit_dir = tmp_path / "systemd"
    unit_dir.mkdir(parents=True)
    # Pre-existing raw llama-server unit bound directly to 0.0.0.0:8090 (no llmctl-web.service yet)
    (unit_dir / "llama-server.service").write_text(
        f"[Service]\nExecStart={fake_bin.as_posix()} --models-preset {cfg.models_ini.as_posix()} "
        f"--host {all_if} --port 8090\n",
        encoding="utf-8",
    )

    calls: list[tuple[str, ...]] = []

    def _fake_systemctl(*args: str) -> SimpleNamespace:
        calls.append(args)
        if args[:2] == ("show", "-p"):
            return SimpleNamespace(returncode=0, stdout="active\nrunning\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="active\n", stderr="")

    sysd = SystemdBackend(cfg, unit_dir=unit_dir)
    monkeypatch.setattr(sysd, "_run_systemctl", _fake_systemctl)
    monkeypatch.setattr("llmctl.service.systemd.probe_api_status", lambda _c: (True, ["demo"]))

    # restart() must install llmctl-web.service AND restart llama-server (not just `start`)
    res = sysd.restart()
    assert res.ok is True
    assert sysd.web_unit_path.is_file()

    llama_txt = sysd.unit_path.read_text(encoding="utf-8")
    web_txt = sysd.web_unit_path.read_text(encoding="utf-8")
    assert "--host 127.0.0.1" in llama_txt
    assert "--port 8091" in llama_txt
    assert f"--host {all_if}" not in llama_txt
    assert f"--host {all_if}" in web_txt
    assert "--port 8090" in web_txt
    assert "--upstream http://127.0.0.1:8091" in web_txt

    assert ("restart", "llama-server") in calls
    assert ("restart", "llmctl-web") in calls

    # Specific non-wildcard host still routes web proxy upstream via 127.0.0.1
    cfg.host = "198.51.100.10"
    web_argv = build_web_proxy_argv(cfg)
    srv_argv = build_server_argv(cfg, host_override="127.0.0.1", port_override=8091)
    assert web_argv[web_argv.index("--host") + 1] == "198.51.100.10"
    assert web_argv[web_argv.index("--upstream") + 1] == "http://127.0.0.1:8091"
    assert srv_argv[srv_argv.index("--host") + 1] == "127.0.0.1"

    # If llmctl-web crashes while an old llama-server answers /v1/models, _wait_until_ready fails
    def _crashed_web(*args: str) -> SimpleNamespace:
        if args == ("show", "-p", "ActiveState,SubState", "--value", "llmctl-web"):
            return SimpleNamespace(returncode=0, stdout="failed\nfailed\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="active\nrunning\n", stderr="")

    monkeypatch.setattr(sysd, "_run_systemctl", _crashed_web)
    monkeypatch.setattr(sysd, "_read_journal_tail", lambda _u, **_kw: "Address already in use")
    ready, err = sysd._wait_until_ready(timeout_s=0.5)
    assert ready is False
    assert "llmctl-web" in err


def test_probe_central_detects_raw_llama_server_and_invite_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. probe_central_server diagnoses raw llama-server (404 on /api/auth/status, 200 on /props)
    class _FakePropsResp:
        status = 200

        def __enter__(self) -> _FakePropsResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps({"build_info": "b1234", "total_slots": 1}).encode("utf-8")

    def _fake_urlopen(req: object, timeout: float = 2.0) -> object:
        url = getattr(req, "full_url", str(req))
        if url.endswith("/api/auth/status"):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b"Not Found"))
        if url.endswith("/props"):
            return _FakePropsResp()
        raise urllib.error.URLError("unexpected")

    link = NodeLinkConfig(node_name="my-node", central_url="http://198.51.100.10:8090")
    with patch("llmctl.nodes.urllib.request.urlopen", side_effect=_fake_urlopen):
        st = probe_central_server(link)
    assert st["online"] is False
    assert st["raw_llama_server"] is True
    assert "llama-server" in st["error"]
    assert "--web-proxy" in st["error"]

    # 2. `llmctl node invite` warns when web_proxy is explicitly disabled on a network host
    cfg = _make_cfg(tmp_path, "invite-warn")
    cfg.host = "0.0.0.0"  # noqa: S104
    cfg.web_proxy = False
    with (
        patch("llmctl.cli.load_config", return_value=cfg),
        patch("llmctl.nodes.shutil.which", return_value=None),
        patch("llmctl.nodes._detect_lan_ip", return_value="198.51.100.10"),
        patch("llmctl.nodes.getpass.getuser", return_value="demo"),
    ):
        info = build_central_connect_info(cfg, node_name="my-node")
        assert info["web_proxy_enabled"] is False
        assert "--web-proxy" in info["web_proxy_command"]

        rc = cli_main(["node", "invite", "my-node"])
    assert rc == 0
    captured = capsys.readouterr()
    assert "--web-proxy" in (captured.out + captured.err)

    # 3. CLI `llmctl config --host 0.0.0.0 --port 8090 --no-restart --json` reports web_proxy=True
    all_if = "0.0.0.0"  # noqa: S104
    with patch("llmctl.cli.load_config", return_value=cfg):
        rc_cfg = cli_main(["--json", "config", "--host", all_if, "--port", "8090", "--no-restart"])
    assert rc_cfg == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["web_proxy"] is True
    assert payload["web_upstream_port"] == 8091


def test_linked_node_discovers_and_routes_central_server_models(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    node_cfg = _make_cfg(tmp_path, "linked-node")
    save_node_link(
        node_cfg,
        NodeLinkConfig(
            node_name="my-node",
            central_url="http://198.51.100.10:8090",
            enabled=True,
        ),
    )

    vcentral = central_virtual_node(node_cfg)
    assert vcentral is not None
    assert vcentral.slug == "central"
    assert vcentral.api_url == "http://198.51.100.10:8090"

    # Central returns two local models plus an echoed @my-node entry (filtered to prevent loops)
    with patch(
        "llmctl.nodes.probe_node_models",
        return_value=(True, ["qwen-72b", "gemma-27b", "local-8b@my-node"], ""),
    ):
        hybrid_models, node_summaries = collect_hybrid_models(node_cfg, timeout=1.0)

    # node_summaries stays clean (only real nodes.json entries), while model list exposes @central
    assert node_summaries == []
    aliases = [str(m["alias"]) for m in hybrid_models]
    assert aliases == ["qwen-72b@central", "gemma-27b@central"]
    assert all(m.get("is_central_server") is True for m in hybrid_models)
    assert all(m.get("is_hybrid_node") is True for m in hybrid_models)

    # resolve_inference_target routes <model>@central to central_url with real model alias
    infer_cfg, real_alias, matched = resolve_inference_target(node_cfg, "qwen-72b@central")
    assert real_alias == "qwen-72b"
    assert matched is not None
    assert matched.slug == "central"
    assert infer_cfg.api_root == "http://198.51.100.10:8090"
    assert infer_cfg.backend == "remote"

    # CLI `llmctl ls --json` & `llmctl ls` on a linked node show central server models
    with (
        patch("llmctl.cli.load_config", return_value=node_cfg),
        patch("llmctl.nodes.probe_node_models", return_value=(True, ["qwen-72b"], "")),
    ):
        rc_json = cli_main(["--json", "ls"])
        assert rc_json == 0
        ls_data = json.loads(capsys.readouterr().out)
        assert any(m["alias"] == "qwen-72b@central" for m in ls_data.get("hybrid_models", []))

        rc_human = cli_main(["ls"])
        assert rc_human == 0
        ls_txt = capsys.readouterr().out
        assert "qwen-72b@central" in ls_txt
        assert "Servidor central" in ls_txt
