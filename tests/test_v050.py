"""Tests for v0.5.0 features: llmctl top, import ollama, and scan local GGUF folders."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from llmctl import cli, importer, top
from llmctl.config import AppConfig
from llmctl.hardware import GpuInfo, HardwareInfo
from llmctl.presets import get_preset, list_presets
from llmctl.service.base import ServiceStatus


def test_top_render_bar_and_snapshot(tmp_config: AppConfig) -> None:
    assert "50.0%" in top.render_bar(4.0, 8.0, width=10)
    assert "N/A" in top.render_bar(0.0, 0.0, width=10)

    hw = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=16.0,
        ram_usable_gb=27.0,
        vram_total_gb=8.0,
        vram_used_gb=2.0,
        vram_safe_gb=6.5,
        cpu_cores_physical=8,
        cpu_cores_logical=16,
        gpus=[
            GpuInfo(
                vendor="nvidia",
                name="RTX 4060",
                vram_total_gb=8.0,
                vram_used_gb=2.0,
                utilization_pct=30.0,
            )
        ],
    )
    svc = ServiceStatus(
        backend="systemd",
        running=True,
        api_reachable=True,
        api_root="http://127.0.0.1:8080",
        pid=999,
        detail="activo",
    )
    lines = top.format_snapshot_lines(
        tmp_config,
        hw,
        svc,
        [{"id": "qwen-coder", "status": "loaded"}],
        now_str="12:00:00",
    )
    rendered = "\n".join(lines)
    assert "ONLINE" in rendered
    assert "RTX 4060" in rendered
    assert "qwen-coder" in rendered
    assert "8 núcleos físicos" in rendered


def test_cli_top_once_and_json(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        top,
        "list_router_models",
        lambda cfg, timeout=1.5: (True, [{"id": "demo", "status": "loaded", "owned_by": "llama"}]),
    )
    assert cli.main(["top", "--once", "--backend", "process"]) == 0
    assert "llmctl top" in capsys.readouterr().out

    assert cli.main(["top", "--json", "--backend", "process"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["models"][0]["id"] == "demo"
    assert "hardware" in payload


def _create_fake_ollama_store(root: Path) -> Path:
    manifests = root / "manifests" / "registry.ollama.ai" / "library"
    blobs = root / "blobs"
    blobs.mkdir(parents=True)

    # Model 1: qwen2.5:latest (text)
    m1_digest = "sha256:1111aaaa"
    (blobs / "sha256-1111aaaa").write_bytes(b"GGUF" + b"\x00" * 1024)
    m1_dir = manifests / "qwen2.5"
    m1_dir.mkdir(parents=True)
    (m1_dir / "latest").write_text(
        json.dumps(
            {
                "layers": [
                    {"mediaType": importer.OLLAMA_MODEL_MEDIA_TYPE, "digest": m1_digest},
                ]
            }
        ),
        encoding="utf-8",
    )

    # Model 2: llava:7b (vision with projector)
    m2_digest = "sha256:2222bbbb"
    p2_digest = "sha256:3333cccc"
    (blobs / "sha256-2222bbbb").write_bytes(b"GGUF" + b"\x00" * 2048)
    (blobs / "sha256-3333cccc").write_bytes(b"GGUF" + b"\x00" * 512)
    m2_dir = manifests / "llava"
    m2_dir.mkdir(parents=True)
    (m2_dir / "7b").write_text(
        json.dumps(
            {
                "layers": [
                    {"mediaType": importer.OLLAMA_MODEL_MEDIA_TYPE, "digest": m2_digest},
                    {"mediaType": importer.OLLAMA_PROJECTOR_MEDIA_TYPE, "digest": p2_digest},
                ]
            }
        ),
        encoding="utf-8",
    )
    return root


def test_import_ollama_zero_copy(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ollama_dir = _create_fake_ollama_store(tmp_path / "ollama_models")
    ini = tmp_path / "models.ini"

    assert (
        cli.main(
            [
                "import",
                "ollama",
                "--dir",
                str(ollama_dir),
                "--all",
                "--cpu-optimize",
                "--no-restart",
                "--json",
                "--ini",
                str(ini),
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert sorted(out["added"]) == ["llava-7b", "qwen2.5"]

    p_llava = get_preset(ini, "llava-7b")
    assert p_llava is not None
    assert p_llava.model_path.endswith("sha256-2222bbbb")
    assert p_llava.mmproj.endswith("sha256-3333cccc")
    assert "threads" in p_llava.options

    # Second run skips already imported aliases
    assert (
        cli.main(
            [
                "import",
                "ollama",
                "--dir",
                str(ollama_dir),
                "--all",
                "--no-restart",
                "--json",
                "--ini",
                str(ini),
            ]
        )
        == 0
    )
    out2 = json.loads(capsys.readouterr().out)
    assert out2["added"] == []
    assert sorted(out2["skipped"]) == ["llava-7b", "qwen2.5"]


def test_scan_directory_and_register(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    models_root = tmp_path / "lmstudio"
    sub = models_root / "unsloth" / "qwen3-vl"
    sub.mkdir(parents=True)
    (sub / "Qwen3-VL-8B-Q4_K_M.gguf").write_bytes(b"GGUF" + b"\x00" * 512)
    (sub / "mmproj-F16.gguf").write_bytes(b"GGUF" + b"\x00" * 128)
    ini = tmp_path / "models.ini"

    # Dry scan (without --add)
    assert cli.main(["scan", str(models_root), "--ini", str(ini)]) == 0
    assert "Qwen3-VL-8B-Q4_K_M.gguf" in capsys.readouterr().out
    assert list_presets(ini) == []

    # Scan with --add
    assert (
        cli.main(["scan", str(models_root), "--add", "--no-restart", "--json", "--ini", str(ini)])
        == 0
    )
    data = json.loads(capsys.readouterr().out)
    assert data["added"] == ["qwen3-vl-8b"]
    preset = get_preset(ini, "qwen3-vl-8b")
    assert preset is not None
    assert preset.mmproj.endswith("mmproj-F16.gguf")

    # Nonexistent folder returns 1
    assert cli.main(["scan", str(tmp_path / "does-not-exist"), "--ini", str(ini)]) == 1

    # Human output & error branches for import ollama + resolve_ollama_models_dir
    ollama_dir = _create_fake_ollama_store(tmp_path / "ollama_human")
    assert importer.resolve_ollama_models_dir(env={"OLLAMA_MODELS": str(ollama_dir)}) == ollama_dir
    assert (
        cli.main(
            [
                "import",
                "ollama",
                "--dir",
                str(ollama_dir),
                "--all",
                "--no-restart",
                "--ini",
                str(ini),
            ]
        )
        == 0
    )
    assert (
        cli.main(["import", "ollama", "--dir", str(tmp_path / "no-ollama"), "--ini", str(ini)]) == 1
    )
    empty_dir = tmp_path / "empty_scan"
    empty_dir.mkdir()
    assert cli.main(["scan", str(empty_dir), "--ini", str(ini)]) == 0
    assert cli.main(["import"]) == 0
