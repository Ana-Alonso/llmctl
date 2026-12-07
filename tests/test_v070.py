"""Tests for v0.7.0: i18n (en/es), native GGUF parser + VRAM/KV tuner, chat upgrades, show/clone."""

from __future__ import annotations

import io
import json
import struct
from pathlib import Path
from typing import Any

import pytest

from llmctl import chat, cli, gguf, i18n
from llmctl.config import load_config
from llmctl.hardware import GpuInfo, HardwareInfo
from llmctl.presets import add_preset, get_preset
from llmctl.ui import Console


def _pack_gguf_str(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _write_synthetic_gguf(
    path: Path,
    *,
    version: int = 3,
    arch: str = "qwen2",
    name: str = "Qwen2.5-7B-Instruct",
    file_type: int = 15,  # Q4_K_M
    context_length: int = 32768,
    block_count: int = 28,
    embedding_length: int = 3584,
    head_count: int = 28,
    head_count_kv: int = 4,
    expert_count: int = 0,
    expert_used: int = 0,
    chat_template: str = "{% for m in messages %}{{ m.content }}{% endfor %}",
    extra_padding_bytes: int = 0,
) -> Path:
    """Create a valid binary GGUF v2/v3 file with realistic architectural KV metadata."""
    kvs: list[tuple[str, int, bytes]] = [
        ("general.architecture", 8, _pack_gguf_str(arch)),
        ("general.name", 8, _pack_gguf_str(name)),
        ("general.file_type", 4, struct.pack("<I", file_type)),
        (f"{arch}.context_length", 4, struct.pack("<I", context_length)),
        (f"{arch}.block_count", 4, struct.pack("<I", block_count)),
        (f"{arch}.embedding_length", 4, struct.pack("<I", embedding_length)),
        (f"{arch}.attention.head_count", 4, struct.pack("<I", head_count)),
        (f"{arch}.attention.head_count_kv", 4, struct.pack("<I", head_count_kv)),
        # Include both a scalar array and a string array to exercise array skipping
        (
            "tokenizer.ggml.scores",
            9,
            struct.pack("<IQ", 6, 3) + struct.pack("<3f", 0.1, 0.2, 0.3),
        ),
        (
            "tokenizer.ggml.tokens",
            9,
            struct.pack("<IQ", 8, 2) + _pack_gguf_str("<s>") + _pack_gguf_str("</s>"),
        ),
    ]
    if expert_count > 0:
        kvs.append((f"{arch}.expert_count", 4, struct.pack("<I", expert_count)))
        kvs.append((f"{arch}.expert_used_count", 4, struct.pack("<I", expert_used)))
    if chat_template:
        kvs.append(("tokenizer.chat_template", 8, _pack_gguf_str(chat_template)))

    buf = bytearray()
    buf.extend(b"GGUF")
    buf.extend(struct.pack("<I", version))
    buf.extend(struct.pack("<Q", 120))  # tensor_count
    buf.extend(struct.pack("<Q", len(kvs)))
    for key, vtype, payload in kvs:
        buf.extend(_pack_gguf_str(key))
        buf.extend(struct.pack("<I", vtype))
        buf.extend(payload)
    if extra_padding_bytes > 0:
        buf.extend(b"\x00" * extra_padding_bytes)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(buf))
    return path


def test_i18n_resolution_and_english_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert i18n.normalize_lang("en_US.UTF-8") == "en"
    assert i18n.normalize_lang("es_ES.UTF-8") == "es"
    assert i18n.normalize_lang("auto") is None
    assert i18n.normalize_lang("fr_FR") is None

    assert i18n.detect_system_lang(env={"LANG": "en_US.UTF-8"}) == "en"
    assert i18n.detect_system_lang(env={"LANG": "es_ES.UTF-8"}) == "es"
    assert i18n.detect_system_lang(env={}) == "en"

    assert i18n.resolve_lang(cli_lang="en", config_lang="es", env={"LLMCTL_LANG": "es"}) == "en"
    assert i18n.resolve_lang(config_lang="es", env={"LANG": "en_US.UTF-8"}) == "es"

    # Config file [ui].lang = "en" respected when LLMCTL_LANG is unset
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text('[ui]\nlang = "en"\n', encoding="utf-8")
    cfg = load_config(config_path=cfg_file, env={}, home=tmp_path)
    assert cfg.lang == "en"

    # --lang en renders English compact & extended grouped help and English Did-you-mean error
    assert cli.main(["--lang", "en", "--help"]) == 0
    out_compact = capsys.readouterr().out
    assert "Daily workflow" in out_compact
    assert "--help --extension" in out_compact

    assert cli.main(["--lang", "en", "--help", "--extension"]) == 0
    out = capsys.readouterr().out
    assert "Models & presets" in out
    assert "Global options" in out
    assert "Examples" in out

    with pytest.raises(SystemExit) as exc:
        cli.main(["--lang", "en", "staus"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "Unknown command: 'staus'" in err
    assert "Did you mean" in err

    # --lang en init renders English onboarding
    monkeypatch.setattr("llmctl.init_wizard.resolve_ollama_models_dir", lambda: None)
    assert (
        cli.main(
            [
                "--lang",
                "en",
                "init",
                "--config",
                str(tmp_path / "c2.toml"),
                "--ini",
                str(tmp_path / "m2.ini"),
                "--yes",
            ]
        )
        == 0
    )
    init_out = capsys.readouterr().out
    assert "Quick-start onboarding wizard" in init_out
    assert "Next steps" in init_out


def test_gguf_parser_shards_and_errors(tmp_path: Path) -> None:
    model_file = _write_synthetic_gguf(
        tmp_path / "qwen-00001-of-00002.gguf",
        arch="qwen3moe",
        name="Qwen3-30B-A3B",
        file_type=15,
        context_length=40960,
        block_count=48,
        embedding_length=2048,
        head_count=32,
        head_count_kv=4,
        expert_count=128,
        expert_used=8,
        extra_padding_bytes=4096,
    )
    shard2 = tmp_path / "qwen-00002-of-00002.gguf"
    shard2.write_bytes(b"\x00" * 8192)

    info = gguf.parse_gguf_header(model_file)
    assert info.architecture == "qwen3moe"
    assert info.name == "Qwen3-30B-A3B"
    assert info.quantization == "Q4_K_M"
    assert info.context_length == 40960
    assert info.block_count == 48
    assert info.head_count == 32
    assert info.head_count_kv == 4
    assert info.head_dim == 64
    assert info.is_moe is True
    assert info.expert_count == 128
    assert info.expert_used_count == 8
    assert info.has_chat_template is True
    assert info.shard_count == 2
    assert info.total_weights_bytes == model_file.stat().st_size + 8192

    # Error handling for non-GGUF / bad version / missing
    bad = tmp_path / "not.gguf"
    bad.write_bytes(b"NOPE12345678")
    with pytest.raises(gguf.GgufError):
        gguf.parse_gguf_header(bad)
    with pytest.raises(gguf.GgufError):
        gguf.parse_gguf_header(tmp_path / "missing.gguf")


def test_gguf_vram_fit_and_inspect_tune_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    model_file = _write_synthetic_gguf(tmp_path / "demo.gguf")
    info = gguf.parse_gguf_header(model_file)
    # Simulate a 6.5 GiB model weight file for realistic VRAM math
    info.total_weights_bytes = int(6.5 * gguf.GIB)

    kv_f16 = gguf.compute_kv_cache_bytes(info, 8192, "f16")
    kv_q8 = gguf.compute_kv_cache_bytes(info, 8192, "q8_0")
    kv_q4 = gguf.compute_kv_cache_bytes(info, 8192, "q4_0")
    assert kv_f16 > kv_q8 > kv_q4 > 0

    # 1) Generous 24 GiB GPU -> 100% GPU, ngl=99
    hw_big = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=64.0,
        ram_available_gb=48.0,
        ram_usable_gb=50.0,
        vram_total_gb=24.0,
        vram_used_gb=1.0,
        vram_safe_gb=21.0,
        cpu_cores_physical=8,
        cpu_cores_logical=16,
        gpus=[GpuInfo("nvidia", "RTX 4090", 24.0, 1.0, 40.0)],
    )
    est_big = gguf.estimate_vram_fit(info, hw_big, ctx_size=8192)
    assert est_big.fit_status == "100% GPU"
    assert est_big.recommended_gpu_layers == 99

    # 2) Tight 8 GiB GPU on a 6.5 GiB model + 16k ctx -> triggers KV quant / partial offload
    hw_small = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=20.0,
        ram_usable_gb=22.0,
        vram_total_gb=8.0,
        vram_used_gb=0.5,
        vram_safe_gb=7.1,
        cpu_cores_physical=8,
        cpu_cores_logical=16,
        gpus=[GpuInfo("nvidia", "RTX 4060", 8.0, 0.5, 42.0)],
    )
    est_small = gguf.estimate_vram_fit(info, hw_small, ctx_size=16384)
    assert est_small.recommended_kv_type in {"q8_0", "q4_0"}
    assert est_small.recommended_flash_attn is True

    # 3) CPU-only host -> ngl=0 + threads
    hw_cpu = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=16.0,
        ram_available_gb=12.0,
        ram_usable_gb=12.0,
        vram_total_gb=0.0,
        vram_used_gb=None,
        vram_safe_gb=0.0,
        cpu_cores_physical=6,
        cpu_cores_logical=12,
        gpus=[],
    )
    est_cpu = gguf.estimate_vram_fit(info, hw_cpu)
    assert est_cpu.fit_status == "CPU / RAM"
    assert est_cpu.recommended_gpu_layers == 0
    recs_cpu = gguf.recommend_preset_updates(est_cpu)
    assert recs_cpu["n-gpu-layers"] == "0"
    assert recs_cpu["threads"] == "6"

    # CLI inspect (path & preset alias) + tune --apply
    ini = tmp_path / "models.ini"
    add_preset(ini, "local-qwen", model_path=str(model_file))
    monkeypatch.setattr(cli, "detect_hardware", lambda sys_platform=None: hw_big)

    assert cli.main(["inspect", str(model_file), "--ctx", "8192", "--json"]) == 0
    insp_json = json.loads(capsys.readouterr().out)
    assert insp_json["gguf"]["architecture"] == "qwen2"
    assert insp_json["estimate"]["ctx_size"] == 8192

    assert cli.main(["inspect", "local-qwen", "--ini", str(ini)]) == 0
    insp_txt = capsys.readouterr().out
    assert "Qwen2.5-7B-Instruct" in insp_txt
    assert "100% GPU" in insp_txt

    assert (
        cli.main(
            [
                "tune",
                "local-qwen",
                "--ini",
                str(ini),
                "--ctx",
                "8192",
                "--kv-type",
                "q8_0",
                "--apply",
                "--no-restart",
                "--json",
            ]
        )
        == 0
    )
    tune_json = json.loads(capsys.readouterr().out)
    assert tune_json["applied"] is True
    updated = get_preset(ini, "local-qwen")
    assert updated is not None
    assert updated.options["ctx-size"] == "8192"
    assert updated.options["cache-type-k"] == "q8_0"
    assert updated.options["flash-attn"] == "on"


def test_show_and_clone_commands(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    model_file = _write_synthetic_gguf(tmp_path / "base.gguf")
    ini = tmp_path / "models.ini"
    add_preset(
        ini,
        "qwen-base",
        model_path=str(model_file),
        extra_options={"ctx-size": "8192", "temp": "0.7"},
    )

    assert cli.main(["show", "qwen-base", "--ini", str(ini), "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["alias"] == "qwen-base"
    assert shown["options"]["ctx-size"] == "8192"
    assert shown["gguf"]["architecture"] == "qwen2"

    assert cli.main(["show", "qwen-base", "--ini", str(ini)]) == 0
    assert "qwen2" in capsys.readouterr().out

    # Clone with override and unset
    assert (
        cli.main(
            [
                "clone",
                "qwen-base",
                "qwen-long",
                "ctx-size=32768",
                "cache-type-k=q8_0",
                "--unset",
                "temp",
                "--ini",
                str(ini),
                "--no-restart",
                "--json",
            ]
        )
        == 0
    )
    cloned = json.loads(capsys.readouterr().out)
    assert cloned["alias"] == "qwen-long"
    assert cloned["options"]["ctx-size"] == "32768"
    assert cloned["options"]["cache-type-k"] == "q8_0"
    assert "temp" not in cloned["options"]

    # Duplicate target rejected
    assert cli.main(["clone", "qwen-base", "qwen-long", "--ini", str(ini), "--no-restart"]) == 1
    assert "ya existe" in capsys.readouterr().err


def test_chat_multimodal_files_no_think_and_repl_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = load_config(config_path=tmp_path / "c.toml", ini_override=tmp_path / "m.ini")
    add_preset(cfg.models_ini, "qwen-vl", "unsloth/Qwen-VL-GGUF")
    add_preset(cfg.models_ini, "llama3", "bartowski/Llama3-GGUF")

    code_file = tmp_path / "sample.py"
    code_file.write_text("print('hi')\n", encoding="utf-8")
    img_file = tmp_path / "pixel.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\nfake-png-bytes")

    captured_payloads: list[dict[str, Any]] = []

    def _fake_stream(url: str, payload: dict[str, Any], **kw: Any) -> Any:
        captured_payloads.append(payload)
        yield {"choices": [{"delta": {"reasoning_content": "secret thought"}}]}
        yield {
            "choices": [{"delta": {"content": "Final answer!"}}],
            "timings": {"predicted_n": 12, "predicted_per_second": 48.0},
        }

    monkeypatch.setattr(chat, "stream_sse_json", _fake_stream)

    # One-shot with --image, -f, and --no-think
    out = io.StringIO()
    con = Console(color_mode="never", stdout=out, stderr=io.StringIO())
    rc = chat.run_chat(
        "qwen-vl",
        cfg,
        con,
        prompt="Explain both",
        files=[code_file],
        images=[img_file],
        show_thinking=False,
    )
    assert rc == 0
    assert "Final answer!" in out.getvalue()
    assert "secret thought" not in out.getvalue()
    user_content = captured_payloads[0]["messages"][0]["content"]
    assert isinstance(user_content, list)
    assert any(
        p.get("type") == "image_url" and "data:image/png;base64," in p["image_url"]["url"]
        for p in user_content
    )
    assert any("sample.py" in str(p.get("text", "")) for p in user_content)

    # Interactive REPL slash commands: /help, /think, /model, turn, /stats, /save, /clear, /exit
    save_md = tmp_path / "saved.md"
    inputs = iter(
        [
            "/help",
            "/think",
            "/model",
            "/model llama3",
            "hello world",
            "/stats",
            f"/save {save_md}",
            "/clear",
            "/exit",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    out_repl = io.StringIO()
    con_repl = Console(color_mode="never", stdout=out_repl, stderr=io.StringIO())
    con_repl.is_interactive = lambda: True  # type: ignore[method-assign]

    assert chat.run_chat("qwen-vl", cfg, con_repl, show_thinking=True) == 0
    repl_text = out_repl.getvalue()
    assert "llama3" in repl_text
    assert "48.0 tok/s" in repl_text
    assert save_md.is_file()
    md_text = save_md.read_text(encoding="utf-8")
    assert "# Chat with `llama3`" in md_text
    assert "hello world" in md_text
    assert "Final answer!" in md_text


def test_remote_gguf_range_inspection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    raw_file = _write_synthetic_gguf(
        tmp_path / "remote.gguf",
        arch="llama",
        name="Llama-3.1-8B-Instruct",
        file_type=15,
        context_length=131072,
        block_count=32,
        embedding_length=4096,
        head_count=32,
        head_count_kv=8,
    )
    raw_bytes = raw_file.read_bytes()

    class _FakeRangeResp:
        def __init__(self, start: int, end: int) -> None:
            slice_bytes = raw_bytes[start : end + 1]
            self._data = slice_bytes
            self.headers = {
                "Content-Range": f"bytes {start}-{start + len(slice_bytes) - 1}/{len(raw_bytes)}"
            }

        def read(self) -> bytes:
            return self._data

        def __enter__(self) -> _FakeRangeResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    def _fake_urlopen(req: Any, timeout: Any = None) -> _FakeRangeResp:
        rng = req.get_header("Range") or "bytes=0-262143"
        parts = rng.replace("bytes=", "").split("-")
        return _FakeRangeResp(int(parts[0]), int(parts[1]))

    monkeypatch.setattr(gguf.urllib.request, "urlopen", _fake_urlopen)

    info = gguf.parse_remote_gguf_url(
        "https://huggingface.co/bartowski/Llama-3.1-8B-GGUF/resolve/main/Llama-Q4_K_M.gguf"
    )
    assert info.architecture == "llama"
    assert info.name == "Llama-3.1-8B-Instruct"
    assert info.context_length == 131072
    assert info.file_size_bytes == len(raw_bytes)

    # Also test `llmctl inspect org/repo:Q4_K_M --json` via mocked HF repo listing
    from llmctl import hf as hf_mod

    monkeypatch.setattr(
        hf_mod,
        "get_repo_ggufs",
        lambda repo_id, vram, ram, token=None: (
            [hf_mod.GgufCandidate("Llama-3.1-8B-Q4_K_M.gguf", 4.6, "100% GPU")],
            [],
        ),
    )
    assert cli.main(["inspect", "bartowski/Llama-3.1-8B-GGUF:Q4_K_M", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["remote"] is True
    assert payload["gguf"]["architecture"] == "llama"
    assert abs(payload["gguf"]["weights_gb"] - 4.6) < 0.05


def test_env_and_integrate_commands(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ini = tmp_path / "models.ini"
    add_preset(ini, "qwen3", "unsloth/Qwen3-GGUF")
    add_preset(ini, "gemma3", "google/Gemma3-GGUF")

    # env for bash, fish, powershell (must NEVER leak raw secret in clear text)
    assert cli.main(["env", "--shell", "bash", "--ini", str(ini), "--api-key", "sk-demo"]) == 0
    bash_out = capsys.readouterr().out
    assert "export OPENAI_BASE_URL=" in bash_out
    assert "${LLMCTL_API_KEY}" in bash_out
    assert "sk-demo" not in bash_out
    assert "LLMCTL_MODEL=qwen3" in bash_out

    assert cli.main(["env", "--shell", "fish", "--ini", str(ini)]) == 0
    assert "set -gx OPENAI_BASE_URL" in capsys.readouterr().out

    assert cli.main(["env", "--shell", "powershell", "--ini", str(ini)]) == 0
    assert "$env:OPENAI_BASE_URL =" in capsys.readouterr().out

    # integrate for every supported tool + --write
    for tool in ("opencode", "continue", "cline", "aider", "zed", "claude-code"):
        assert cli.main(["integrate", tool, "--ini", str(ini), "--json"]) == 0
        data = json.loads(capsys.readouterr().out)
        assert data["tool"] == tool
        assert "qwen3" in data["content"]

    out_file = tmp_path / "opencode.json"
    assert cli.main(["integrate", "opencode", "--ini", str(ini), "--write", str(out_file)]) == 0
    assert out_file.is_file()
    written = json.loads(out_file.read_text(encoding="utf-8"))
    assert "qwen3" in written["provider"]["llmctl"]["models"]


def test_import_lmstudio_jan_bench_markdown_and_top_slots(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Zero-copy LM Studio & Jan importers
    lms_dir = tmp_path / ".lmstudio" / "models" / "unsloth"
    jan_dir = tmp_path / "jan" / "models" / "gemma"
    _write_synthetic_gguf(lms_dir / "qwen-lmstudio-Q4_K_M.gguf")
    _write_synthetic_gguf(jan_dir / "gemma-jan-Q4_K_M.gguf")

    from llmctl import bench, importer, top

    assert (
        importer.resolve_lmstudio_models_dir(env={}, home=tmp_path)
        == tmp_path / ".lmstudio" / "models"
    )
    assert importer.resolve_jan_models_dir(env={}, home=tmp_path) == tmp_path / "jan" / "models"

    ini = tmp_path / "models.ini"
    assert (
        cli.main(
            [
                "import",
                "lmstudio",
                "--dir",
                str(tmp_path / ".lmstudio" / "models"),
                "--all",
                "--no-restart",
                "--ini",
                str(ini),
                "--json",
            ]
        )
        == 0
    )
    lms_res = json.loads(capsys.readouterr().out)
    assert len(lms_res["added"]) == 1

    assert (
        cli.main(
            [
                "import",
                "jan",
                "--dir",
                str(tmp_path / "jan" / "models"),
                "--all",
                "--no-restart",
                "--ini",
                str(ini),
                "--json",
            ]
        )
        == 0
    )
    jan_res = json.loads(capsys.readouterr().out)
    assert len(jan_res["added"]) == 1

    # Bench --prompt-tokens + --markdown
    long_prompt = bench.build_synthetic_prompt(512)
    assert len(long_prompt) > 1000
    monkeypatch.setattr(
        bench,
        "stream_sse_json",
        lambda url, payload, **kw: iter(
            [
                {
                    "choices": [{"delta": {"content": "ok"}}],
                    "timings": {
                        "prompt_per_second": 420.0,
                        "predicted_per_second": 65.5,
                        "predicted_n": 32,
                    },
                }
            ]
        ),
    )
    assert (
        cli.main(
            [
                "bench",
                "qwen-demo",
                "--prompt-tokens",
                "512",
                "--markdown",
                "--ini",
                str(ini),
            ]
        )
        == 0
    )
    md = capsys.readouterr().out
    assert "| `qwen-demo` |" in md
    assert "420.0" in md
    assert "65.5" in md

    # Top /slots telemetry
    monkeypatch.setattr(
        top,
        "check_json_endpoint",
        lambda url, **kw: (
            True,
            [{"id": 0, "is_processing": True}, {"id": 1, "is_processing": False}],
        ),
    )
    cfg = load_config(config_path=tmp_path / "c.toml", ini_override=ini)
    slots = top.fetch_server_slots(cfg)
    assert len(slots) == 2

    hw = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=16.0,
        ram_available_gb=10.0,
        ram_usable_gb=11.0,
        vram_total_gb=0.0,
        vram_used_gb=None,
        vram_safe_gb=0.0,
        cpu_cores_physical=4,
        cpu_cores_logical=8,
        gpus=[],
    )
    from llmctl.service.base import ServiceStatus

    svc = ServiceStatus("process", True, True, cfg.api_root, detail="running")
    rendered = "\n".join(top.format_snapshot_lines(cfg, hw, svc, [], slots=slots))
    assert "1/2 active" in rendered
