"""Tests for Nextcloud MCP diagnostics, MCP over SSH, hybrid inference nodes, and llmctl push."""

from __future__ import annotations

import json
import struct
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl import cli, history, mcp_client, nodes, push, troubleshoot, web_ui
from llmctl.config import load_config
from llmctl.gguf import GgufInfo
from llmctl.hardware import GpuInfo, HardwareInfo


def _isolate_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate all OS config/state/cache directories for deterministic cross-platform tests."""
    home = tmp_path / "home"
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cache_dir = tmp_path / "cache"
    home.mkdir(parents=True, exist_ok=True)
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg_dir))
    monkeypatch.setenv("XDG_STATE_HOME", str(state_dir))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_dir))
    monkeypatch.setenv("APPDATA", str(cfg_dir))
    monkeypatch.setenv("LOCALAPPDATA", str(state_dir))
    return tmp_path


def _write_minimal_gguf(path: Path, *, name: str = "demo-model", layers: int = 32) -> Path:
    """Write a minimal valid GGUF v3 file readable by `parse_gguf_header`."""
    kvs: list[tuple[str, int, bytes]] = []

    def add_str(key: str, val: str) -> None:
        raw = val.encode("utf-8")
        kvs.append((key, 8, struct.pack("<Q", len(raw)) + raw))

    def add_u32(key: str, val: int) -> None:
        kvs.append((key, 4, struct.pack("<I", val)))

    add_str("general.architecture", "llama")
    add_str("general.name", name)
    add_u32("general.file_type", 15)  # Q4_K_M
    add_u32("llama.context_length", 16384)
    add_u32("llama.block_count", layers)
    add_u32("llama.embedding_length", 4096)
    add_u32("llama.attention.head_count", 32)
    add_u32("llama.attention.head_count_kv", 8)

    buf = bytearray(b"GGUF")
    buf += struct.pack("<IQQ", 3, 0, len(kvs))
    for key, vtype, payload in kvs:
        kbytes = key.encode("utf-8")
        buf += struct.pack("<Q", len(kbytes)) + kbytes
        buf += struct.pack("<I", vtype) + payload
    path.write_bytes(bytes(buf))
    return path


def _http_json(
    url: str, *, method: str = "GET", payload: dict[str, Any] | None = None
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        return int(resp.status), json.loads(resp.read().decode("utf-8"))


# ── 1. Nextcloud HTML / JSON-RPC diagnostics & MCP over SSH ──────────────────


def test_http_mcp_html_body_raises_actionable_error_and_hint() -> None:
    with pytest.raises(mcp_client.McpError) as exc_info:
        mcp_client._parse_jsonrpc_http_body(
            "<!DOCTYPE html><html><body>Nextcloud Login</body></html>"
        )
    msg = str(exc_info.value)
    assert "HTML" in msg
    formatted = troubleshoot.format_error_with_hint(msg, context="mcp")
    assert "Nextcloud" in formatted
    assert "App Password" in formatted

    # Also diagnose the generic invalid JSON-RPC message
    hint = troubleshoot.diagnose_error(
        "Respuesta JSON-RPC inválida desde servidor HTTP MCP.", context="mcp"
    )
    assert "nextcloud-mcp-server" in hint


def test_cli_mcp_add_over_ssh_wraps_stdio_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    rc = cli.main(
        [
            "--json",
            "mcp",
            "add",
            "Nextcloud",
            "--no-connect",
            "--command",
            "uvx",
            "--args",
            "nextcloud-mcp-server",
            "--ssh",
            "usuario@servidor",
            "--ssh-port",
            "2222",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    srv = out["server"]
    assert srv["transport"] == "stdio"
    assert srv["command"] == "ssh"
    assert srv["args"] == ["-p", "2222", "usuario@servidor", "uvx nextcloud-mcp-server"]

    # --ssh is rejected when combined with HTTP --url
    rc_bad = cli.main(
        [
            "mcp",
            "add",
            "BadHttp",
            "--no-connect",
            "--url",
            "http://192.168.1.50:8000/mcp",
            "--ssh",
            "usuario@servidor",
        ]
    )
    assert rc_bad == 1


# ── 2. Hybrid Inference Nodes (CRUD, CLI, Web UI routing) ────────────────────


def test_nodes_crud_routing_and_bridge_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    cfg = load_config()

    saved = nodes.save_node(
        cfg,
        nodes.InferenceNode(
            id="node_1",
            name="Mi Portatil",
            api_url="http://127.0.0.1:18081/",
            api_key="secreto-local",
        ),
    )
    assert saved.api_url == "http://127.0.0.1:18081"
    assert saved.slug == "mi-portatil"
    pub = saved.to_public_dict()
    assert pub["has_api_key"] is True
    assert "api_key" not in pub

    # Duplicate slug rejected
    with pytest.raises(nodes.NodeDuplicateError):
        nodes.save_node(
            cfg,
            nodes.InferenceNode(id="node_2", name="mi-portatil", api_url="http://127.0.0.1:18082"),
        )

    # Routing `alias@slug` switches ONLY api_root/api_key, keeping server paths intact
    eff_cfg, real_alias, matched = nodes.resolve_inference_target(cfg, "qwen-72b@mi-portatil")
    assert matched is not None
    assert matched.id == "node_1"
    assert real_alias == "qwen-72b"
    assert eff_cfg.api_root == "http://127.0.0.1:18081"
    assert eff_cfg.api_key == "secreto-local"
    assert eff_cfg.state_dir == cfg.state_dir
    assert eff_cfg.config_file == cfg.config_file

    # Disabled node is skipped in routing
    nodes.toggle_node(cfg, "mi-portatil", False)
    eff2, alias2, matched2 = nodes.resolve_inference_target(cfg, "qwen-72b@mi-portatil")
    assert matched2 is None
    assert alias2 == "qwen-72b@mi-portatil"
    assert eff2.api_root == cfg.api_root

    # Bridge command builds secure loopback reverse tunnel
    cmd = nodes.build_node_bridge_command(
        "usuario@servidor",
        local_port=8081,
        remote_port=18081,
        ssh_port=2222,
        ssh_bin="/usr/bin/ssh",
    )
    assert cmd[:2] == ["/usr/bin/ssh", "-N"]
    assert "-R" in cmd
    assert "127.0.0.1:18081:127.0.0.1:8081" in cmd
    assert "-p" in cmd and "2222" in cmd
    assert cmd[-1] == "usuario@servidor"

    assert nodes.delete_node(cfg, "mi-portatil") is True
    assert nodes.load_nodes(cfg) == []


def test_web_ui_hybrid_node_runs_inference_remotely_and_saves_data_on_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    cfg = load_config()
    cfg.api_root = "http://127.0.0.1:19999"  # local server llama-server intentionally offline

    laptop_requests: list[dict[str, Any]] = []

    class FakeLaptopLlama(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/v1/models":
                body = json.dumps({"data": [{"id": "qwen-32b"}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            payload = json.loads(raw)
            laptop_requests.append(payload)
            sse = (
                'data: {"choices":[{"delta":{"content":"Hola desde el portátil"}}]}\n\n'
                "data: [DONE]\n\n"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(sse)))
            self.end_headers()
            self.wfile.write(sse)

    laptop_srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeLaptopLlama)
    laptop_port = laptop_srv.server_address[1]
    threading.Thread(target=laptop_srv.serve_forever, daemon=True).start()

    web_srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0, proxy_enabled=False)
    web_port = web_srv.server_address[1]
    threading.Thread(target=web_srv.serve_forever, daemon=True).start()

    try:
        base = f"http://127.0.0.1:{web_port}"
        # 1. Register laptop node via Web UI API
        st, created = _http_json(
            f"{base}/api/nodes",
            method="POST",
            payload={
                "name": "portatil",
                "api_url": f"http://127.0.0.1:{laptop_port}",
                "auto_test": True,
            },
        )
        assert st == 201
        assert created["node"]["last_status"] == "online"
        assert created["node"]["models"] == ["qwen-32b"]

        # 2. GET /api/config exposes `qwen-32b@portatil`
        st_cfg, cfg_data = _http_json(f"{base}/api/config")
        assert st_cfg == 200
        hybrid_models = [m for m in cfg_data["models"] if m.get("is_hybrid_node")]
        assert len(hybrid_models) == 1
        assert hybrid_models[0]["alias"] == "qwen-32b@portatil"

        # 3. Chat using `qwen-32b@portatil` streams from laptop node!
        req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "qwen-32b@portatil",
                    "messages": [{"role": "user", "content": "hola"}],
                    "use_mcps": False,
                    "ephemeral": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            stream_txt = resp.read().decode("utf-8")
        assert "Hola desde el portátil" in stream_txt
        assert len(laptop_requests) == 1
        assert laptop_requests[0]["model"] == "qwen-32b"

        # 4. Conversations still persist in the homelab server's SQLite DB
        st_sv, _ = _http_json(
            f"{base}/api/conversations",
            method="POST",
            payload={
                "title": "Chat híbrido",
                "model": "qwen-32b@portatil",
                "messages": [
                    {"role": "user", "content": "hola"},
                    {"role": "assistant", "content": "Hola desde el portátil"},
                ],
            },
        )
        assert st_sv == 200
        convs = history.list_web_conversations(cfg)
        assert len(convs) == 1
        assert convs[0].model == "qwen-32b@portatil"
    finally:
        web_srv.shutdown()
        web_srv.server_close()
        laptop_srv.shutdown()
        laptop_srv.server_close()


def test_cli_node_subcommands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ssh" if name == "ssh" else None)

    assert (
        cli.main(["--json", "node", "add", "portatil", "http://127.0.0.1:18081", "--no-test"]) == 0
    )
    capsys.readouterr()

    assert cli.main(["--json", "node", "ls"]) == 0
    ls_out = json.loads(capsys.readouterr().out)
    assert len(ls_out["nodes"]) == 1
    assert ls_out["nodes"][0]["slug"] == "portatil"

    assert cli.main(["--json", "node", "off", "portatil"]) == 0
    assert json.loads(capsys.readouterr().out)["node"]["enabled"] is False

    assert cli.main(["--json", "node", "on", "portatil"]) == 0
    assert json.loads(capsys.readouterr().out)["node"]["enabled"] is True

    assert cli.main(["--json", "node", "bridge", "usuario@servidor"]) == 0
    br_out = json.loads(capsys.readouterr().out)
    assert br_out["ok"] is True
    assert "127.0.0.1:18081:127.0.0.1:8081" in br_out["command"]

    assert cli.main(["--json", "node", "rm", "portatil"]) == 0
    assert json.loads(capsys.readouterr().out)["deleted"] is True


# ── 3. llmctl push with remote hardware pre-check ────────────────────────────


def _fake_gguf_info(path: Path, weights_gb: float) -> GgufInfo:
    total_bytes = int(weights_gb * (1024**3))
    return GgufInfo(
        path=path,
        gguf_version=3,
        tensor_count=100,
        file_size_bytes=total_bytes,
        total_weights_bytes=total_bytes,
        shard_count=1,
        architecture="llama",
        name="demo-model",
        quantization="Q4_K_M",
        size_label="7B",
        context_length=16384,
        block_count=32,
        embedding_length=4096,
        head_count=32,
        head_count_kv=8,
        head_dim=128,
    )


def test_push_aborts_before_transfer_when_model_exceeds_remote_hardware(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    gguf_file = _write_minimal_gguf(tmp_path / "big-model-Q4_K_M.gguf")

    small_server = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=12.0,
        ram_available_gb=8.0,
        ram_usable_gb=8.0,
        vram_total_gb=0.0,
        vram_used_gb=None,
        vram_safe_gb=0.0,
        unified_memory=False,
        cpu_cores_physical=4,
        cpu_cores_logical=8,
        gpus=[],
    )
    transfer_called = False

    def _never_transfer(*args: Any, **kwargs: Any) -> str:
        nonlocal transfer_called
        transfer_called = True
        return "rsync"

    monkeypatch.setattr(push, "parse_gguf_header", lambda p: _fake_gguf_info(p, weights_gb=18.0))
    monkeypatch.setattr(push, "probe_remote_hardware", lambda *a, **k: small_server)
    monkeypatch.setattr(push, "_transfer_files_to_remote", _never_transfer)

    rc = cli.main(["--json", "push", str(gguf_file), "usuario@servidor"])
    assert rc == 2
    assert transfer_called is False
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False
    assert out["transferred"] is False
    assert out["recommend_hybrid"] is True
    assert out["evaluation"]["verdict"] == "too_large"
    assert "llmctl node bridge usuario@servidor" in out["hybrid_commands"]["local_bridge"]


def test_push_transfers_and_registers_when_model_fits_remote_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    gguf_file = _write_minimal_gguf(tmp_path / "qwen-7b-Q4_K_M.gguf")
    mmproj_file = tmp_path / "mmproj-qwen-f16.gguf"
    mmproj_file.write_bytes(b"GGUF")

    gpu_server = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=24.0,
        ram_usable_gb=27.0,
        vram_total_gb=24.0,
        vram_used_gb=1.0,
        vram_safe_gb=22.5,
        unified_memory=False,
        cpu_cores_physical=8,
        cpu_cores_logical=16,
        gpus=[GpuInfo(vendor="nvidia", name="Server GPU", vram_total_gb=24.0)],
    )
    transferred_files: list[Path] = []
    registered_calls: list[tuple[str, str, str | None]] = []

    def _fake_transfer(files: list[Path], ssh_target: str, remote_dir: str, **kwargs: Any) -> str:
        transferred_files.extend(files)
        return "rsync"

    def _fake_register(
        ssh_target: str,
        remote_gguf: str,
        alias: str,
        *,
        remote_mmproj: str | None = None,
        **kw: Any,
    ) -> tuple[bool, str]:
        registered_calls.append((remote_gguf, alias, remote_mmproj))
        return True, "ok"

    monkeypatch.setattr(push, "parse_gguf_header", lambda p: _fake_gguf_info(p, weights_gb=4.5))
    monkeypatch.setattr(push, "probe_remote_hardware", lambda *a, **k: gpu_server)
    monkeypatch.setattr(push, "_transfer_files_to_remote", _fake_transfer)
    monkeypatch.setattr(push, "_register_and_tune_remote", _fake_register)

    # First check --check-only does not transfer
    rc_chk = cli.main(["--json", "push", "--check-only", str(gguf_file), "usuario@servidor"])
    assert rc_chk == 0
    chk_out = json.loads(capsys.readouterr().out)
    assert chk_out["check_only"] is True
    assert chk_out["transferred"] is False
    assert transferred_files == []

    # Real push transfers both gguf + sibling mmproj and registers remotely
    rc_go = cli.main(["--json", "push", "--name", "qwen-7b", str(gguf_file), "usuario@servidor"])
    assert rc_go == 0
    go_out = json.loads(capsys.readouterr().out)
    assert go_out["ok"] is True
    assert go_out["transferred"] is True
    assert go_out["registered"] is True
    assert len(transferred_files) == 2
    assert registered_calls == [
        (
            "~/.local/share/llmctl/models/qwen-7b-Q4_K_M.gguf",
            "qwen-7b",
            "~/.local/share/llmctl/models/mmproj-qwen-f16.gguf",
        )
    ]


def test_push_gpu_only_rejects_cpu_only_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    gguf_file = _write_minimal_gguf(tmp_path / "mini-Q4_K_M.gguf")
    cpu_server = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=24.0,
        ram_usable_gb=27.0,
        vram_total_gb=0.0,
        vram_used_gb=None,
        vram_safe_gb=0.0,
        unified_memory=False,
        cpu_cores_physical=8,
        cpu_cores_logical=16,
        gpus=[],
    )
    monkeypatch.setattr(push, "parse_gguf_header", lambda p: _fake_gguf_info(p, weights_gb=4.0))
    monkeypatch.setattr(push, "probe_remote_hardware", lambda *a, **k: cpu_server)

    rc = cli.main(["--json", "push", "--gpu-only", str(gguf_file), "usuario@servidor"])
    assert rc == 2
    out = json.loads(capsys.readouterr().out)
    assert out["evaluation"]["verdict"] == "needs_gpu"
    assert out["recommend_hybrid"] is True


def test_push_internal_helpers_ssh_transfer_and_human_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    cfg = load_config()

    # Split shards resolution + preset alias resolution
    shard1 = _write_minimal_gguf(tmp_path / "split-00001-of-00002.gguf")
    shard2 = tmp_path / "split-00002-of-00002.gguf"
    shard2.write_bytes(b"GGUF")
    src = push.resolve_local_model_for_push(cfg, str(shard1))
    assert len(src.files) == 2

    from llmctl.presets import add_preset

    add_preset(cfg.models_ini, "local-alias", model_path=str(shard1))
    src_preset = push.resolve_local_model_for_push(cfg, "local-alias")
    assert src_preset.alias == "local-alias"
    assert src_preset.source_kind == "preset"

    with pytest.raises(push.PushError):
        push.resolve_local_model_for_push(cfg, "no-existe-modelo")

    # probe_remote_hardware parsing + error handling
    fake_hw_json = json.dumps(
        {
            "os_name": "linux",
            "arch": "x86_64",
            "ram_total_gb": 16.0,
            "ram_available_gb": 12.0,
            "ram_usable_gb": 12.0,
            "vram_total_gb": 8.0,
            "vram_used_gb": 0.5,
            "vram_safe_gb": 6.5,
            "unified_memory": False,
            "cpu_cores_physical": 4,
            "cpu_cores_logical": 8,
            "gpus": [{"vendor": "nvidia", "name": "Server GPU", "vram_total_gb": 8.0}],
        }
    )

    class _FakeProc:
        def __init__(self, rc: int = 0, stdout: str = "", stderr: str = "") -> None:
            self.returncode = rc
            self.stdout = stdout
            self.stderr = stderr

    recorded_cmds: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: Any) -> _FakeProc:
        recorded_cmds.append(list(cmd))
        if any("llmctl --json gpu" in str(x) for x in cmd):
            return _FakeProc(0, stdout=fake_hw_json)
        return _FakeProc(0, stdout="ok")

    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr("subprocess.run", _fake_run)

    hw = push.probe_remote_hardware("usuario@servidor", ssh_port=2222)
    assert hw.vram_safe_gb == 6.5
    assert len(hw.gpus) == 1

    # _transfer_files_to_remote with rsync, then scp fallback
    used_rsync = push._transfer_files_to_remote([shard1], "usuario@servidor", "~/models")
    assert used_rsync == "rsync"
    monkeypatch.setattr(
        "shutil.which", lambda name: None if name == "rsync" else f"/usr/bin/{name}"
    )
    used_scp = push._transfer_files_to_remote(
        [shard1], "usuario@servidor", "/srv/models", ssh_port=2222
    )
    assert used_scp == "scp"

    # _register_and_tune_remote
    ok_reg, _ = push._register_and_tune_remote(
        "usuario@servidor", "~/models/demo.gguf", "demo", remote_mmproj="~/models/mmproj.gguf"
    )
    assert ok_reg is True

    # Human-readable CLI output for too_large (Hybrid hint) & fits_offload (--copy-only)
    monkeypatch.setattr(push, "parse_gguf_header", lambda p: _fake_gguf_info(p, weights_gb=25.0))
    rc_big = cli.main(["push", str(shard1), "usuario@servidor"])
    assert rc_big == 2
    txt_big = capsys.readouterr().out
    assert "llmctl node bridge usuario@servidor" in txt_big

    monkeypatch.setattr(push, "parse_gguf_header", lambda p: _fake_gguf_info(p, weights_gb=8.0))
    rc_copy = cli.main(["push", "--copy-only", str(shard1), "usuario@servidor"])
    assert rc_copy == 0
    capsys.readouterr()

    # Human-readable CLI output for `llmctl node`
    assert cli.main(["node", "add", "portatil", "http://127.0.0.1:18081", "--no-test"]) == 0
    assert cli.main(["node", "ls"]) == 0
    assert cli.main(["node", "off", "portatil"]) == 0
    assert cli.main(["node", "on", "portatil"]) == 0
    assert cli.main(["node", "rm", "portatil"]) == 0
    capsys.readouterr()
