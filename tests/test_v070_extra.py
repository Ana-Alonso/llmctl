"""Tests for competitive differentiators: validate, SQLite history, cmd assistant, llama-swap."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from llmctl import bench, cli, history, shell_cmd, validator
from llmctl.config import load_config
from llmctl.hardware import GpuInfo, HardwareInfo
from llmctl.presets import add_preset


def test_validate_models_ini_catches_traps_and_passes_clean(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad_ini = tmp_path / "bad.ini"
    bad_ini.write_text(
        """[qwen]
hf-repo = unsloth/Qwen3-GGUF
models-max = 1
ctx_size = 8192

[qwen]
hf-repo = unsloth/Qwen3-GGUF

[broken-local]
model = /nonexistent/model.gguf
mmproj = /nonexistent/mmproj.gguf

[empty-sec]
temp = 0.7
""",
        encoding="utf-8",
    )

    assert cli.main(["validate", "--ini", str(bad_ini), "--no-vram", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    codes = {item["code"] for item in data["issues"]}
    assert "router_cli_only_flag" in codes
    assert "invalid_key_typo" in codes
    assert "duplicate_section" in codes
    assert "missing_local_model" in codes
    assert "missing_local_mmproj" in codes
    assert "missing_model_source" in codes

    # Human table rendering also works
    assert cli.main(["validate", "--ini", str(bad_ini), "--no-vram"]) == 1
    assert "models-max" in capsys.readouterr().out

    # Clean ini passes with 0 errors and 0 warnings
    good_ini = tmp_path / "good.ini"
    add_preset(good_ini, "qwen", "unsloth/Qwen3-GGUF", extra_options={"ctx-size": "8192"})
    assert cli.main(["validate", "--ini", str(good_ini), "--no-vram"]) == 0
    assert "0" in capsys.readouterr().out

    # VRAM OOM warning detection using a synthetic GGUF header + tight GPU
    import struct

    gguf_file = tmp_path / "big.gguf"
    buf = bytearray(b"GGUF")
    buf.extend(struct.pack("<IQQ", 3, 10, 2))
    for k, vtype, val in (
        ("general.architecture", 8, struct.pack("<Q", 5) + b"llama"),
        ("llama.block_count", 4, struct.pack("<I", 32)),
    ):
        kb = k.encode()
        buf.extend(struct.pack("<Q", len(kb)) + kb + struct.pack("<I", vtype) + val)
    gguf_file.write_bytes(bytes(buf))
    oom_ini = tmp_path / "oom.ini"
    add_preset(oom_ini, "big", model_path=str(gguf_file), extra_options={"ctx-size": "32768"})
    tight_hw = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=20.0,
        ram_usable_gb=22.0,
        vram_total_gb=4.0,
        vram_used_gb=0.5,
        vram_safe_gb=1.0,
        cpu_cores_physical=8,
        cpu_cores_logical=16,
        gpus=[GpuInfo("nvidia", "GTX 1650", 4.0, 0.5, 40.0)],
    )
    cfg = load_config(config_path=tmp_path / "c.toml", ini_override=oom_ini)
    # Bump total_weights_bytes on parsed info so total VRAM > 1.0 GiB
    orig_parse = validator.parse_gguf_header

    def _big_parse(p: Path) -> Any:
        info = orig_parse(p)
        info.total_weights_bytes = 5 * 1024**3
        return info

    monkeypatch.setattr(validator, "parse_gguf_header", _big_parse)
    issues = validator.validate_models_ini(cfg, hw=tight_hw, check_vram=True)
    assert any(i.code == "vram_oom_risk" for i in issues)


def test_sqlite_history_and_bench_regression_delta(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "state"))
    ini = tmp_path / "models.ini"
    add_preset(ini, "qwen", "unsloth/Qwen3-GGUF")
    cfg = load_config(config_path=tmp_path / "c.toml", ini_override=ini)

    history.record_chat_turn(
        cfg,
        alias="qwen",
        prompt="Explain binary search",
        response="Binary search runs in O(log n).",
        tokens=25,
        tps=55.0,
        elapsed_s=0.45,
    )
    db_file = history.history_db_path(cfg)
    assert db_file.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(db_file.stat().st_mode) == 0o600

    assert cli.main(["history", "--search", "binary", "--json"]) == 0
    hist_json = json.loads(capsys.readouterr().out)
    assert len(hist_json["chats"]) == 1
    assert hist_json["chats"][0]["alias"] == "qwen"

    assert cli.main(["history"]) == 0
    assert "Explain binary search" in capsys.readouterr().out

    # Benchmark regression delta across 2 consecutive runs
    speeds = iter([50.0, 60.0])

    def _fake_stream(url: str, payload: dict[str, Any], **kw: Any) -> Any:
        spd = next(speeds)
        yield {
            "choices": [{"delta": {"content": "ok"}}],
            "timings": {"prompt_per_second": 300.0, "predicted_per_second": spd, "predicted_n": 20},
        }

    monkeypatch.setattr(bench, "stream_sse_json", _fake_stream)
    assert cli.main(["bench", "qwen", "--ini", str(ini), "--json"]) == 0
    first = json.loads(capsys.readouterr().out)["results"][0]
    assert first["delta_gen_pct"] is None

    assert cli.main(["bench", "qwen", "--ini", str(ini), "--json"]) == 0
    second = json.loads(capsys.readouterr().out)["results"][0]
    assert second["delta_gen_pct"] == 20.0

    assert cli.main(["history", "--bench"]) == 0
    assert "60.0" in capsys.readouterr().out

    assert cli.main(["history", "--clear", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["cleared"] is True


def test_shell_cmd_assistant_and_llama_swap_integration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert shell_cmd.extract_shell_command("```bash\n$ ls -la\n```") == "ls -la"
    assert shell_cmd.extract_shell_command("find . -size +100M") == "find . -size +100M"
    assert shell_cmd.detect_shell_context("win32") == ("Windows", "PowerShell")

    ini = tmp_path / "models.ini"
    add_preset(
        ini,
        "qwen",
        "unsloth/Qwen3-GGUF",
        extra_options={"ctx-size": "16384", "cpu-moe": "true"},
    )

    responses = iter(
        [
            {"choices": [{"message": {"content": "```bash\ndf -h\n```"}}]},
            {"choices": [{"message": {"content": "Shows disk space in human-readable format."}}]},
        ]
    )
    monkeypatch.setattr(shell_cmd, "request_json", lambda *a, **kw: next(responses))

    assert (
        cli.main(["cmd", "-m", "qwen", "--explain", "--json", "--ini", str(ini), "disk usage"]) == 0
    )
    data = json.loads(capsys.readouterr().out)
    assert data["command"] == "df -h"
    assert "disk space" in data["explanation"]

    # Human mode with --run --yes executes mocked subprocess safely
    ran: list[list[str]] = []

    class _FakeProc:
        returncode = 0

    monkeypatch.setattr(
        shell_cmd,
        "request_json",
        lambda *a, **kw: {"choices": [{"message": {"content": "echo hi"}}]},
    )
    monkeypatch.setattr(
        shell_cmd.subprocess,
        "run",
        lambda cmd, check=False: (ran.append(cmd), _FakeProc())[1],
    )
    assert cli.main(["cmd", "-m", "qwen", "--run", "--yes", "--ini", str(ini), "say hi"]) == 0
    assert ran and "echo hi" in ran[0][-1]
    capsys.readouterr()

    # Export models.ini -> llama-swap YAML
    assert cli.main(["integrate", "llama-swap", "--ini", str(ini), "--json"]) == 0
    swap = json.loads(capsys.readouterr().out)
    assert swap["tool"] == "llama-swap"
    assert "healthCheckTimeout" in swap["content"]
    assert "-hf unsloth/Qwen3-GGUF" in swap["content"]
    assert "--ctx-size 16384" in swap["content"]
    assert "--cpu-moe" in swap["content"]
