"""Tests for Hugging Face model profiling, filtering, and addition."""

from __future__ import annotations

import io

import pytest

from llmctl import hf
from llmctl.config import AppConfig
from llmctl.presets import list_presets
from llmctl.ui import Console


def test_default_alias_for_repo() -> None:
    assert hf.default_alias_for_repo("unsloth/Qwen2.5-Coder-7B-Instruct-GGUF:Q4_K_M") == (
        "qwen2.5-coder-7b-instruct"
    )
    assert hf.default_alias_for_repo("org/My-Model-GGUF") == "my-model"


def test_get_repo_ggufs_fit_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    gib = 1024**3
    fake_tree = [
        {"path": "mmproj-F16.gguf", "size": int(0.8 * gib)},
        {"path": "model-Q4_K_M.gguf", "size": int(5.0 * gib)},
        {"path": "model-Q8_0.gguf", "size": int(10.0 * gib)},
        {"path": "model-F16.gguf", "size": int(40.0 * gib)},
        {"path": "README.md", "size": 1024},
    ]
    monkeypatch.setattr(hf, "request_json", lambda url, **kw: fake_tree)

    ggufs, mmproj_files = hf.get_repo_ggufs("unsloth/test", vram_safe_gb=6.5, ram_max_gb=20.0)
    assert mmproj_files == ["mmproj-F16.gguf"]
    assert [(g.path, g.fit_tag) for g in ggufs] == [
        ("model-Q4_K_M.gguf", "100% GPU"),
        ("model-Q8_0.gguf", "GPU + RAM"),
    ]

    # CPU-only host
    ggufs_cpu, _ = hf.get_repo_ggufs("unsloth/test", vram_safe_gb=0.0, ram_max_gb=20.0)
    assert all(g.fit_tag == "CPU / RAM" for g in ggufs_cpu)


def test_extract_profile() -> None:
    meta = {
        "id": "unsloth/Qwen3-Coder-30B-A3B-Thinking-GGUF",
        "pipeline_tag": "text-generation",
        "tags": ["gguf", "tool-calling", "moe", "qwen3"],
    }
    caps, tags = hf.extract_profile(meta, has_mmproj=True)
    assert "[Visión]" in caps
    assert "[Thinking]" in caps
    assert "[Tools]" in caps
    assert "[Código]" in caps
    assert "[MoE]" in caps
    assert "qwen3" in tags


def test_add_model_preset_no_restart(tmp_config: AppConfig) -> None:
    out = io.StringIO()
    console = Console(json_mode=True, color_mode="never", stdout=out, stderr=io.StringIO())
    rc = hf.add_model_preset(
        tmp_config,
        console,
        repo="unsloth/Qwen2.5-7B-GGUF:Q4_K_M",
        name="qwen-7b",
        cpu_moe=True,
        no_restart=True,
    )
    assert rc == 0
    presets = list_presets(tmp_config.models_ini)
    assert [p.name for p in presets] == ["qwen-7b"]
    assert presets[0].options["cpu-moe"] == "true"


def test_query_hf_live_interactive(tmp_config: AppConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    gib = 1024**3
    models = [
        {
            "id": "unsloth/Qwen2.5-Coder-7B-Instruct-GGUF",
            "downloads": 5000,
            "pipeline_tag": "text-generation",
            "tags": ["gguf", "coder"],
        }
    ]
    tree = [{"path": "qwen2.5-coder-7b-Q4_K_M.gguf", "size": int(4.5 * gib)}]

    def fake_request(url: str, **kw: object) -> object:
        if "/tree/main" in url:
            return tree
        return models

    monkeypatch.setattr(hf, "request_json", fake_request)
    answers = iter(["1", "1", "my-coder"])
    out = io.StringIO()
    con = Console(color_mode="never", stdout=out, stderr=io.StringIO())
    monkeypatch.setattr(con, "prompt", lambda q, default="": next(answers))

    from llmctl.hardware import HardwareInfo

    hw = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=24.0,
        ram_usable_gb=27.0,
        vram_total_gb=8.0,
        vram_used_gb=1.0,
        vram_safe_gb=6.5,
    )
    rc = hf.query_hf_live(tmp_config, con, hw, no_restart=True)
    assert rc == 0
    assert [p.name for p in list_presets(tmp_config.models_ini)] == ["my-coder"]


def test_run_interactive_add_wizard_dispatch(
    tmp_config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        hf,
        "query_hf_live",
        lambda cfg, con, hw, **kw: calls.append(kw) or 0,
    )
    out = io.StringIO()
    con = Console(assume_yes=True, color_mode="never", stdout=out, stderr=io.StringIO())
    for opt, expected_sort in [
        ("1", "trendingScore"),
        ("2", "downloads"),
        ("3", "lastModified"),
        ("4", "trendingScore"),
    ]:
        monkeypatch.setattr(con, "prompt", lambda q, default="", _opt=opt: _opt)
        assert hf.run_interactive_add(tmp_config, con) == 0
        assert calls[-1]["sort"] == expected_sort

    # Option 5 (free search)
    seq = iter(["5", "qwen"])
    monkeypatch.setattr(con, "prompt", lambda q, default="": next(seq))
    assert hf.run_interactive_add(tmp_config, con) == 0
    assert calls[-1]["search"] == "qwen"
