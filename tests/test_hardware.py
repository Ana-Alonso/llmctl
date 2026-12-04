"""Tests for cross-platform RAM and GPU/VRAM hardware probing."""

from __future__ import annotations

from pathlib import Path

import pytest

from llmctl import hardware


def test_detect_ram_linux(tmp_path: Path) -> None:
    meminfo = tmp_path / "meminfo"
    meminfo.write_text(
        f"MemTotal:       {32 * 1024 * 1024} kB\n"
        f"MemFree:        {4 * 1024 * 1024} kB\n"
        f"MemAvailable:   {20 * 1024 * 1024} kB\n",
        encoding="utf-8",
    )
    total, avail = hardware._detect_ram_linux(meminfo)
    assert total == pytest.approx(32.0)
    assert avail == pytest.approx(20.0)


def test_detect_nvidia_multi_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        hardware.shutil, "which", lambda cmd: "/usr/bin/nvidia-smi" if cmd == "nvidia-smi" else None
    )
    monkeypatch.setattr(
        hardware,
        "_run_text",
        lambda cmd, **kw: "NVIDIA RTX 4060, 2048, 8192, 12\nNVIDIA RTX 3060, 1024, 12288, 5",
    )
    monkeypatch.setattr(hardware, "detect_ram", lambda **kw: (32.0, 20.0))

    info = hardware.detect_hardware(sys_platform="linux", arch="x86_64")
    assert len(info.gpus) == 2
    assert info.vram_total_gb == pytest.approx(20.0)
    assert info.vram_used_gb == pytest.approx(3.0)
    assert info.vram_safe_gb == pytest.approx(18.5)
    assert info.unified_memory is False


def test_detect_apple_silicon_unified(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(cmd: list[str], **kw: object) -> str | None:
        if cmd == ["sysctl", "-n", "hw.memsize"]:
            return str(32 * 1024**3)
        if cmd == ["vm_stat"]:
            return (
                "Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 100000.\n"
            )
        if cmd == ["sysctl", "-n", "machdep.cpu.brand_string"]:
            return "Apple M3 Max"
        if cmd == ["sysctl", "-n", "iogpu.wired_limit_mb"]:
            return "24576"
        return None

    monkeypatch.setattr(hardware, "_run_text", fake_run)
    info = hardware.detect_hardware(sys_platform="darwin", arch="arm64")
    assert info.unified_memory is True
    assert len(info.gpus) == 1
    assert info.gpus[0].vendor == "apple"
    assert info.vram_total_gb == pytest.approx(24.0)
    assert info.vram_safe_gb == pytest.approx(23.0)


def test_detect_amd_rocm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        hardware.shutil,
        "which",
        lambda cmd: "/usr/bin/rocm-smi" if cmd == "rocm-smi" else None,
    )
    monkeypatch.setattr(
        hardware,
        "_run_text",
        lambda cmd, **kw: (
            '{"card0": {"Card Series": "Radeon RX 7900 XTX", '
            f'"VRAM Total Memory (B)": "{24 * 1024**3}", '
            f'"VRAM Total Used Memory (B)": "{2 * 1024**3}"'
            "}}"
        ),
    )
    monkeypatch.setattr(hardware, "detect_ram", lambda **kw: (64.0, 50.0))

    info = hardware.detect_hardware(sys_platform="linux", arch="x86_64")
    assert len(info.gpus) == 1
    assert info.gpus[0].vendor == "amd"
    assert info.vram_total_gb == pytest.approx(24.0)


def test_cpu_only_fallback_does_not_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hardware.shutil, "which", lambda cmd: None)
    monkeypatch.setattr(hardware, "detect_ram", lambda **kw: (16.0, 10.0))

    info = hardware.detect_hardware(sys_platform="linux", arch="x86_64")
    assert info.gpus == []
    assert info.vram_total_gb == 0.0
    assert info.vram_safe_gb == 0.0
    assert info.ram_usable_gb == pytest.approx(12.0)


def test_detect_amd_smi_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        hardware.shutil,
        "which",
        lambda cmd: "/usr/bin/amd-smi" if cmd == "amd-smi" else None,
    )
    monkeypatch.setattr(
        hardware,
        "_run_text",
        lambda cmd, **kw: (
            '{"gpu_data": [{"asic": {"market_name": "MI300X"}, '
            '"vram": {"size": {"value": 16384}}}]}'
        ),
    )
    monkeypatch.setattr(hardware, "detect_ram", lambda **kw: (64.0, 50.0))
    info = hardware.detect_hardware(sys_platform="linux", arch="x86_64")
    assert len(info.gpus) == 1
    assert info.gpus[0].name == "MI300X"
    assert info.vram_total_gb == pytest.approx(16.0)
