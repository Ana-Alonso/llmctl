"""Tests for v0.3.0 features (profiles, Vulkan/CPU, set, auto-mmproj, ps, chat, bench, server)."""

from __future__ import annotations

import io
import json
import tarfile
import zipfile
from pathlib import Path
from typing import Any

import pytest

from llmctl import bench, chat, cli, hardware, hf, http_client, server_installer
from llmctl.config import (
    AppConfig,
    delete_profile,
    list_profiles,
    load_config,
    save_profile,
    set_active_profile,
)
from llmctl.presets import add_preset, get_preset, set_preset_options
from llmctl.ui import Console


def test_profiles_and_api_key_precedence(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    save_profile(
        cfg_file,
        "homelab",
        api_url="http://192.168.1.50:8080",
        backend="remote",
        api_key="prof-secret",
        activate=True,
    )
    active, profs = list_profiles(cfg_file)
    assert active == "homelab"
    assert "homelab" in profs

    loaded = load_config(config_path=cfg_file, env={}, home=tmp_path)
    assert loaded.profile == "homelab"
    assert loaded.api_root == "http://192.168.1.50:8080"
    assert loaded.api_key == "prof-secret"
    assert loaded.backend == "remote"

    # CLI api_key_override beats profile
    loaded_cli = load_config(
        config_path=cfg_file,
        api_key_override="cli-key",
        env={},
        home=tmp_path,
    )
    assert loaded_cli.api_key == "cli-key"

    assert set_active_profile(cfg_file, "default") == "default"
    assert delete_profile(cfg_file, "homelab") is True
    assert delete_profile(cfg_file, "missing") is False


def test_vulkan_igpu_and_cpu_recommendations(monkeypatch: pytest.MonkeyPatch) -> None:
    sample = """
    GPU0:
        deviceType = PHYSICAL_DEVICE_TYPE_CPU
        deviceName = llvmpipe (LLVM 18.1.0)
    GPU1:
        deviceType = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU
        deviceName = AMD Radeon 780M Graphics
    """
    monkeypatch.setattr(
        hardware.shutil,
        "which",
        lambda cmd: "/usr/bin/vulkaninfo" if cmd == "vulkaninfo" else None,
    )
    monkeypatch.setattr(hardware, "_run_text", lambda cmd, **kw: sample)
    monkeypatch.setattr(hardware, "detect_ram", lambda **kw: (32.0, 24.0))
    monkeypatch.setattr(hardware, "detect_cpu_cores", lambda **kw: (8, 16))

    hw = hardware.detect_hardware(sys_platform="linux", arch="x86_64")
    assert len(hw.gpus) == 1
    assert hw.gpus[0].vendor == "vulkan"
    assert "780M" in hw.gpus[0].name
    assert hw.unified_memory is True
    assert hardware.recommended_cpu_threads(hw) == 8
    assert hardware.recommended_cpu_ctx_size(hw) == 8192

    # Windows CIM iGPU fallback
    monkeypatch.setattr(
        hardware.shutil,
        "which",
        lambda cmd: "powershell.exe" if cmd == "powershell" else None,
    )
    monkeypatch.setattr(
        hardware,
        "_run_text",
        lambda cmd, **kw: '{"Name": "Intel(R) Iris(R) Xe Graphics", "AdapterRAM": 1073741824}',
    )
    win_gpus, win_unified = hardware._detect_windows_cim_gpus(16.0)
    assert len(win_gpus) == 1
    assert win_gpus[0].vendor == "igpu"
    assert win_unified is True


def test_preset_set_unset_and_auto_mmproj(
    tmp_config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    ini = tmp_config.models_ini
    ini.parent.mkdir(parents=True, exist_ok=True)
    ini.write_text(
        "[*]\n# global\n\n[m1]\n# note\nhf-repo = org/M1\nctx-size = 4096\n", encoding="utf-8"
    )

    updated = set_preset_options(ini, "m1", {"ctx-size": "16384", "threads": "8", "hf-repo": None})
    assert updated.options["ctx-size"] == "16384"
    assert updated.options["threads"] == "8"
    assert "hf-repo" not in updated.options
    text = ini.read_text(encoding="utf-8")
    assert "# global" in text
    assert "# note" in text

    # Auto-mmproj + cpu-optimize in add_model_preset
    monkeypatch.setattr(
        hf,
        "get_repo_ggufs",
        lambda repo_id, v, r, token=None: ([], ["mmproj-Q8_0.gguf", "mmproj-BF16.gguf"]),
    )
    monkeypatch.setattr(
        hf,
        "detect_hardware",
        lambda **kw: hardware.HardwareInfo(
            os_name="linux",
            arch="x86_64",
            ram_total_gb=16.0,
            ram_available_gb=10.0,
            ram_usable_gb=12.0,
            vram_total_gb=0.0,
            vram_used_gb=None,
            vram_safe_gb=0.0,
            cpu_cores_physical=6,
            cpu_cores_logical=12,
        ),
    )
    out = io.StringIO()
    con = Console(json_mode=True, color_mode="never", stdout=out, stderr=io.StringIO())
    rc = hf.add_model_preset(
        tmp_config,
        con,
        repo="unsloth/Qwen2.5-VL-7B-GGUF:Q4_K_M",
        name="vl-cpu",
        auto_mmproj=True,
        cpu_optimize=True,
        no_restart=True,
    )
    assert rc == 0
    preset = get_preset(tmp_config.models_ini, "vl-cpu")
    assert preset is not None
    assert preset.mmproj_url.endswith("/mmproj-BF16.gguf")
    assert preset.has_vision_config is True
    assert preset.options["threads"] == "6"
    assert preset.options["ctx-size"] == "4096"


def test_sse_streaming_chat_and_pipes(
    tmp_config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    sse_lines = [
        b'data: {"choices": [{"delta": {"reasoning_content": "plan"}}]}\n',
        b'data: {"choices": [{"delta": {"content": "Hola "}}]}\n',
        b'data: {"choices": [{"delta": {"content": "mundo"}}]}\n',
        b"data: [DONE]\n",
    ]

    class FakeSseResp:
        def __iter__(self) -> Any:
            return iter(sse_lines)

        def __enter__(self) -> FakeSseResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr(
        http_client.urllib.request, "urlopen", lambda req, timeout=None: FakeSseResp()
    )

    out = io.StringIO()
    con = Console(color_mode="never", stdout=out, stderr=io.StringIO())
    rc = chat.run_chat("qwen", tmp_config, con, prompt="Saluda", stdin_text="diff --git a/x b/x")
    assert rc == 0
    text = out.getvalue()
    assert "[Thinking]" not in text
    assert "Hola mundo" in text

    # Opt-in show_thinking=True prints [Thinking]
    out_th = io.StringIO()
    con_th = Console(color_mode="never", stdout=out_th, stderr=io.StringIO())
    rc_th = chat.run_chat(
        "qwen", tmp_config, con_th, prompt="Saluda", stdin_text="", show_thinking=True
    )
    assert rc_th == 0
    assert "[Thinking]" in out_th.getvalue()
    assert "Hola mundo" in out_th.getvalue()

    # Non-streaming JSON mode
    monkeypatch.setattr(
        chat,
        "request_json",
        lambda url, **kw: {"choices": [{"message": {"content": "Respuesta JSON"}}]},
    )
    out_j = io.StringIO()
    con_j = Console(json_mode=True, color_mode="never", stdout=out_j, stderr=io.StringIO())
    assert chat.run_chat("qwen", tmp_config, con_j, prompt="Hi", stream=False, stdin_text="") == 0
    assert json.loads(out_j.getvalue())["content"] == "Respuesta JSON"

    # Interactive REPL (/system, /clear, message, /exit)
    inputs = iter(["/system Eres breve", "/clear", "hola", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    out_r = io.StringIO()
    con_r = Console(color_mode="never", stdout=out_r, stderr=io.StringIO())
    monkeypatch.setattr(con_r, "is_interactive", lambda: True)
    assert chat.run_chat("qwen", tmp_config, con_r, stream=True, stdin_text="") == 0
    assert "Historial limpiado" in out_r.getvalue()


def test_benchmark_multi_alias(tmp_config: AppConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_sse(url: str, **kw: object) -> Any:
        yield {"choices": [{"delta": {"content": "def "}}]}
        yield {
            "choices": [{"delta": {"content": "binary_search(): pass"}}],
            "timings": {
                "prompt_per_second": 250.0,
                "predicted_per_second": 60.5,
                "predicted_n": 10,
            },
        }

    monkeypatch.setattr(bench, "stream_sse_json", fake_sse)
    out = io.StringIO()
    con = Console(json_mode=True, color_mode="never", stdout=out, stderr=io.StringIO())
    rc = bench.run_benchmark(["m1", "m2"], tmp_config, con, runs=2, max_tokens=32)
    assert rc == 0
    parsed = json.loads(out.getvalue())
    assert parsed["ok"] is True
    assert len(parsed["results"]) == 2
    assert parsed["results"][0]["gen_tps"] == 60.5

    # Human table mode
    out_t = io.StringIO()
    con_t = Console(color_mode="never", stdout=out_t, stderr=io.StringIO())
    assert bench.run_benchmark(["m1"], tmp_config, con_t, runs=1) == 0
    assert "60.5 tok/s" in out_t.getvalue()


def test_server_installer_selection_and_install(
    tmp_config: AppConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_release = {
        "tag_name": "b5000",
        "assets": [
            {
                "name": "llama-b5000-bin-macos-arm64.tar.gz",
                "browser_download_url": "https://example.com/mac.tar.gz",
                "size": 1000,
            },
            {
                "name": "llama-b5000-bin-ubuntu-vulkan-x64.tar.gz",
                "browser_download_url": "https://example.com/linux-vk.tar.gz",
                "size": 2000,
            },
            {
                "name": "llama-b5000-bin-ubuntu-x64.tar.gz",
                "browser_download_url": "https://example.com/linux-cpu.tar.gz",
                "size": 1500,
            },
            {
                "name": "llama-b5000-bin-win-cuda-12.4-x64.zip",
                "browser_download_url": "https://example.com/win-cuda.zip",
                "size": 3000,
            },
        ],
    }

    mac_choice = server_installer.select_release_asset(
        fake_release, sys_platform="darwin", arch="arm64", backend="metal"
    )
    assert mac_choice is not None and "macos-arm64" in mac_choice.asset_name

    win_choice = server_installer.select_release_asset(
        fake_release, sys_platform="win32", arch="AMD64", backend="cuda"
    )
    assert win_choice is not None and "win-cuda" in win_choice.asset_name

    lin_cpu = server_installer.select_release_asset(
        fake_release, sys_platform="linux", arch="x86_64", backend="cpu"
    )
    assert lin_cpu is not None and lin_cpu.asset_name == "llama-b5000-bin-ubuntu-x64.tar.gz"

    # Valid zip extraction + zip path traversal blocked
    good_zip = io.BytesIO()
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("bin/llama-server.exe", "MZ")
    server_installer._safe_extract_archive(good_zip.getvalue(), "good.zip", tmp_path / "good_zip")
    assert (tmp_path / "good_zip" / "bin" / "llama-server.exe").is_file()

    evil_zip = io.BytesIO()
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../../evil.txt", "boom")
    with pytest.raises(ValueError, match="Ruta insegura"):
        server_installer._safe_extract_archive(evil_zip.getvalue(), "bad.zip", tmp_path / "x")

    # End-to-end mocked install + up-to-date check
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w:gz") as tf:
        payload = b"#!/bin/sh\necho llama-server\n"
        info = tarfile.TarInfo("build/bin/llama-server")
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))

    monkeypatch.setattr(server_installer, "fetch_release_info", lambda tag=None: fake_release)
    monkeypatch.setattr(server_installer, "download_bytes", lambda url, **kw: tar_buf.getvalue())
    monkeypatch.setattr(server_installer.platform, "machine", lambda: "x86_64")
    tmp_config.sys_platform = "linux"

    out = io.StringIO()
    con = Console(json_mode=True, color_mode="never", stdout=out, stderr=io.StringIO())
    assert server_installer.install_llama_server(tmp_config, con, backend_pref="cpu") == 0
    installed = json.loads(out.getvalue())
    assert installed["installed"] is True
    assert Path(installed["binary"]).is_file()

    # Running update now sees it is already up to date
    out_u = io.StringIO()
    con_u = Console(json_mode=True, color_mode="never", stdout=out_u, stderr=io.StringIO())
    assert (
        server_installer.install_llama_server(
            tmp_config, con_u, backend_pref="cpu", update_only_if_newer=True
        )
        == 0
    )
    assert json.loads(out_u.getvalue())["up_to_date"] is True


def test_cli_v030_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cfg = tmp_path / "config.toml"
    ini = tmp_path / "models.ini"
    add_preset(ini, "m1", "org/M1")

    # set
    assert (
        cli.main(
            ["set", "m1", "ctx-size=8192", "threads=4", "--no-restart", "--json", "--ini", str(ini)]
        )
        == 0
    )
    set_out = json.loads(capsys.readouterr().out)
    assert set_out["updated"]["options"]["ctx-size"] == "8192"

    # ps
    monkeypatch.setattr(
        cli,
        "list_router_models",
        lambda c: (True, [{"id": "m1", "status": "loaded", "owned_by": "llama.cpp"}]),
    )
    assert cli.main(["ps", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["models"][0]["status"] == "loaded"
    assert cli.main(["ps"]) == 0
    capsys.readouterr()

    # profile set / list / use / rm
    assert (
        cli.main(
            [
                "profile",
                "set",
                "work",
                "--url",
                "http://10.0.0.10:8080",
                "--key",
                "secret",
                "--prof-backend",
                "remote",
                "--use",
                "--config",
                str(cfg),
            ]
        )
        == 0
    )
    assert cli.main(["profile", "list", "--config", str(cfg)]) == 0
    assert cli.main(["profile", "use", "default", "--config", str(cfg)]) == 0
    assert cli.main(["profile", "rm", "work", "--config", str(cfg)]) == 0

    # server info & dry-run install
    monkeypatch.setattr(
        server_installer,
        "fetch_release_info",
        lambda tag=None: {
            "tag_name": "b5000",
            "assets": [
                {
                    "name": "llama-b5000-bin-ubuntu-x64.tar.gz",
                    "browser_download_url": "https://example.com/lin.tar.gz",
                    "size": 1024,
                },
                {
                    "name": "llama-b5000-bin-macos-arm64.tar.gz",
                    "browser_download_url": "https://example.com/mac.tar.gz",
                    "size": 1024,
                },
                {
                    "name": "llama-b5000-bin-win-cpu-x64.zip",
                    "browser_download_url": "https://example.com/win.zip",
                    "size": 1024,
                },
            ],
        },
    )
    assert cli.main(["server", "info", "--json", "--config", str(cfg)]) == 0
    assert cli.main(["server", "install", "--accel", "cpu", "--dry-run", "--config", str(cfg)]) == 0
    assert cli.main(["server", "update", "--accel", "cpu", "--dry-run", "--config", str(cfg)]) == 0
    capsys.readouterr()

    # cli chat & bench dispatch
    monkeypatch.setattr(
        chat,
        "request_json",
        lambda url, **kw: {"choices": [{"message": {"content": "ok"}}]},
    )
    assert cli.main(["chat", "m1", "hola", "--no-stream", "--json"]) == 0
    capsys.readouterr()

    monkeypatch.setattr(
        bench,
        "stream_sse_json",
        lambda url, **kw: iter(
            [{"choices": [{"delta": {"content": "ok"}}], "timings": {"predicted_per_second": 40.0}}]
        ),
    )
    assert cli.main(["bench", "m1", "--json"]) == 0
    capsys.readouterr()

    # infer_accel_backend coverage
    mac_hw = hardware.HardwareInfo(
        os_name="darwin",
        arch="arm64",
        ram_total_gb=16.0,
        ram_available_gb=8.0,
        ram_usable_gb=12.0,
        vram_total_gb=12.0,
        vram_used_gb=None,
        vram_safe_gb=11.0,
        unified_memory=True,
    )
    assert server_installer.infer_accel_backend(mac_hw) == "metal"
    nv_hw = hardware.HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=20.0,
        ram_usable_gb=27.0,
        vram_total_gb=8.0,
        vram_used_gb=1.0,
        vram_safe_gb=6.5,
        gpus=[hardware.GpuInfo(vendor="nvidia", name="RTX", vram_total_gb=8.0)],
    )
    assert server_installer.infer_accel_backend(nv_hw) == "cuda"

    # completions include new commands
    for sh in ("bash", "zsh", "fish", "powershell"):
        assert cli.main(["completion", sh]) == 0
        comp = capsys.readouterr().out
        for kw in ("chat", "bench", "ps", "set", "profile", "server"):
            assert kw in comp


def test_local_gguf_add_and_auto_mmproj(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ini = tmp_path / "models.ini"
    models_dir = tmp_path / "local_models"
    models_dir.mkdir()
    gguf_file = models_dir / "Qwen2.5-VL-7B-Q4_K_M.gguf"
    gguf_file.write_bytes(b"GGUF")
    mmproj_file = models_dir / "mmproj-BF16.gguf"
    mmproj_file.write_bytes(b"MMPROJ")

    assert (
        cli.main(
            [
                "add",
                str(gguf_file),
                "--auto-mmproj",
                "--cpu-optimize",
                "--no-restart",
                "--json",
                "--ini",
                str(ini),
            ]
        )
        == 0
    )
    added = json.loads(capsys.readouterr().out)
    assert added["added"]["name"] == "qwen2.5-vl-7b"
    assert added["added"]["model_path"] == str(gguf_file.resolve())
    assert added["added"]["mmproj"] == str(mmproj_file.resolve())
    assert "threads" in added["added"]["options"]
    assert "ctx-size" in added["added"]["options"]

    # ls displays local model cleanly
    assert cli.main(["ls", "--ini", str(ini)]) == 0
    assert "(local)" in capsys.readouterr().out

    # explicit --mmproj + human output
    gguf2 = models_dir / "Mini-3B-Q4.gguf"
    gguf2.write_bytes(b"GGUF")
    assert (
        cli.main(
            [
                "add",
                str(gguf2),
                "--mmproj",
                str(mmproj_file),
                "--no-restart",
                "--ini",
                str(ini),
            ]
        )
        == 0
    )

    # missing local .gguf returns error
    assert (
        cli.main(["add", str(models_dir / "missing.gguf"), "--no-restart", "--ini", str(ini)]) == 1
    )
