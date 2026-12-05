"""Tests for Hugging Face model profiling, filtering, and addition."""

from __future__ import annotations

import io
from pathlib import Path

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


def test_run_get_model_pipeline_fit_oom_and_local(
    tmp_config: AppConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from llmctl import cli
    from llmctl.gguf import GgufInfo
    from llmctl.hardware import HardwareInfo

    hw = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=24.0,
        ram_usable_gb=24.0,
        vram_total_gb=8.0,
        vram_used_gb=0.5,
        vram_safe_gb=6.5,
    )
    monkeypatch.setattr(hf, "detect_hardware", lambda **_k: hw)

    moe_info = GgufInfo(
        path=Path("Qwen3-30B-A3B-Q4_K_M.gguf"),
        gguf_version=3,
        tensor_count=400,
        file_size_bytes=int(18.0 * hf.GIB),
        total_weights_bytes=int(18.0 * hf.GIB),
        shard_count=1,
        architecture="qwen3moe",
        name="Qwen3-30B-A3B",
        quantization="Q4_K_M",
        size_label="30B-A3B",
        context_length=65536,
        block_count=48,
        embedding_length=2048,
        head_count=32,
        head_count_kv=4,
        head_dim=128,
        expert_count=128,
        expert_used_count=8,
        has_chat_template=True,
    )
    monkeypatch.setattr(
        hf,
        "inspect_hf_repo_gguf",
        lambda spec, **_k: (moe_info, "unsloth/Qwen3-30B-A3B-GGUF/Qwen3-30B-A3B-Q4_K_M.gguf"),
    )
    monkeypatch.setattr(
        hf,
        "get_repo_ggufs",
        lambda *_a, **_k: (
            [
                hf.GgufCandidate("Qwen3-30B-A3B-IQ3_XS.gguf", 12.0, "GPU + RAM"),
                hf.GgufCandidate("Qwen3-30B-A3B-Q4_K_M.gguf", 18.0, "GPU + RAM"),
            ],
            ["mmproj-F16.gguf"],
        ),
    )

    loaded: list[str] = []
    monkeypatch.setattr(
        hf,
        "load_model_via_api",
        lambda _c, alias, **_k: (loaded.append(alias) or True, f"Modelo {alias} cargado."),
    )

    # 1. Happy path: fits in GPU+RAM (18 + KV <= 30.5 GB), adds tuned MoE + mmproj & pulls
    out = io.StringIO()
    con = Console(assume_yes=True, color_mode="never", stdout=out, stderr=io.StringIO())
    rc = hf.run_get_model(
        tmp_config,
        con,
        target="unsloth/Qwen3-30B-A3B-GGUF:Q4_K_M",
        name="qwen3-moe",
        no_restart=True,
    )
    assert rc == 0
    assert loaded == ["qwen3-moe"]
    presets = {p.name: p for p in list_presets(tmp_config.models_ini)}
    assert "qwen3-moe" in presets
    opts = presets["qwen3-moe"].options
    assert opts.get("cpu-moe") == "true"
    assert opts.get("flash-attn") == "on"
    assert "mmproj-url" in opts
    assert "ctx-size" in opts
    assert "n-gpu-layers" in opts

    # 2. Duplicate alias fails cleanly
    out_dup = io.StringIO()
    con_dup = Console(assume_yes=True, color_mode="never", stdout=out_dup, stderr=io.StringIO())
    assert (
        hf.run_get_model(
            tmp_config,
            con_dup,
            target="unsloth/Qwen3-30B-A3B-GGUF:Q4_K_M",
            name="qwen3-moe",
            no_restart=True,
            no_pull=True,
        )
        == 1
    )

    # 3. OOM safety gate blocks oversized model & suggests smaller quants; --force overrides
    huge_info = GgufInfo(
        path=Path("Huge-70B-Q8_0.gguf"),
        gguf_version=3,
        tensor_count=500,
        file_size_bytes=int(70.0 * hf.GIB),
        total_weights_bytes=int(70.0 * hf.GIB),
        shard_count=1,
        architecture="llama",
        name="Huge-70B",
        quantization="Q8_0",
        size_label="70B",
        context_length=32768,
        block_count=80,
        embedding_length=8192,
        head_count=64,
        head_count_kv=8,
        head_dim=128,
    )
    monkeypatch.setattr(
        hf,
        "inspect_hf_repo_gguf",
        lambda spec, **_k: (huge_info, "unsloth/Qwen3-30B-A3B-GGUF/Huge-70B-Q8_0.gguf"),
    )
    out_oom = io.StringIO()
    con_oom = Console(
        json_mode=True, assume_yes=True, color_mode="never", stdout=out_oom, stderr=io.StringIO()
    )
    assert (
        hf.run_get_model(
            tmp_config,
            con_oom,
            target="unsloth/Qwen3-30B-A3B-GGUF:Q8_0",
            name="huge-model",
            no_restart=True,
        )
        == 1
    )
    oom_payload = json.loads(out_oom.getvalue())
    assert oom_payload["fits"] is False
    assert len(oom_payload["alternatives"]) >= 1

    # --force --no-pull --json succeeds without calling load_model_via_api again
    out_f = io.StringIO()
    con_f = Console(
        json_mode=True, assume_yes=True, color_mode="never", stdout=out_f, stderr=io.StringIO()
    )
    assert (
        hf.run_get_model(
            tmp_config,
            con_f,
            target="unsloth/Qwen3-30B-A3B-GGUF:Q8_0",
            name="huge-forced",
            no_restart=True,
            no_pull=True,
            force=True,
        )
        == 0
    )
    assert len(loaded) == 1
    forced_payload = json.loads(out_f.getvalue())
    assert forced_payload["ok"] is True
    assert forced_payload["pulled"] is False

    # 4. Local .gguf path via CLI `llmctl get`
    local_gguf = tmp_path / "mini-q4.gguf"
    local_gguf.write_bytes(b"GGUF")
    small_info = GgufInfo(
        path=local_gguf,
        gguf_version=3,
        tensor_count=100,
        file_size_bytes=int(2.0 * hf.GIB),
        total_weights_bytes=int(2.0 * hf.GIB),
        shard_count=1,
        architecture="llama",
        name="Mini-3B",
        quantization="Q4_K_M",
        size_label="3B",
        context_length=8192,
        block_count=28,
        embedding_length=3072,
        head_count=24,
        head_count_kv=8,
        head_dim=128,
    )
    monkeypatch.setattr(hf, "parse_gguf_header", lambda _p: small_info)
    assert (
        cli.main(
            [
                "get",
                str(local_gguf),
                "-n",
                "mini-local",
                "--no-pull",
                "--no-restart",
                "-y",
                "--ini",
                str(tmp_config.models_ini),
            ]
        )
        == 0
    )
    presets2 = {p.name: p for p in list_presets(tmp_config.models_ini)}
    assert "mini-local" in presets2
    assert presets2["mini-local"].options.get("n-gpu-layers") == "99"

    # 5. Human OOM output with alternatives + missing local file + user cancel + interactive get -i
    monkeypatch.setattr(
        hf,
        "inspect_hf_repo_gguf",
        lambda spec, **_k: (huge_info, "unsloth/Qwen3-30B-A3B-GGUF/Huge-70B-Q8_0.gguf"),
    )
    out_h = io.StringIO()
    con_h = Console(assume_yes=True, color_mode="never", stdout=out_h, stderr=io.StringIO())
    assert hf.run_get_model(tmp_config, con_h, target="unsloth/Qwen3-30B-A3B-GGUF:Q8_0") == 1
    assert "IQ3_XS" in out_h.getvalue()

    assert hf.run_get_model(tmp_config, con_h, target=str(tmp_path / "missing.gguf")) == 1

    # Interactive search (`llmctl get -i`) end-to-end
    monkeypatch.setattr(
        hf,
        "inspect_hf_repo_gguf",
        lambda spec, **_k: (small_info, "unsloth/Mini-3B-GGUF/Mini-3B-Q4_K_M.gguf"),
    )
    monkeypatch.setattr(
        hf,
        "request_json",
        lambda url, **_k: (
            [{"id": "unsloth/Mini-3B-GGUF", "downloads": 9000, "tags": ["gguf"]}]
            if "/api/models?" in url
            else {"siblings": [{"rfilename": "Mini-3B-Q4_K_M.gguf", "size": int(2.0 * hf.GIB)}]}
        ),
    )
    monkeypatch.setattr(
        hf,
        "get_repo_ggufs",
        lambda *_a, **_k: (
            [hf.GgufCandidate("Mini-3B-Q4_K_M.gguf", 2.0, "100% GPU")],
            ["mmproj-F16.gguf"],
        ),
    )
    out_i = io.StringIO()
    con_i = Console(assume_yes=False, color_mode="never", stdout=out_i, stderr=io.StringIO())
    monkeypatch.setattr(con_i, "is_interactive", lambda: True)
    sel_iter = iter(["5", None])
    monkeypatch.setattr(
        con_i,
        "select",
        lambda title, opts, **kw: (
            next(sel_iter) if "Buscar" in title or "Search" in title else opts[0].value
        ),
    )
    monkeypatch.setattr(con_i, "confirm", lambda *_a, **_k: True)
    prompts_iter = iter(["mini", "mini-picked"])
    monkeypatch.setattr(con_i, "prompt", lambda *_a, **_k: next(prompts_iter))
    assert hf.run_get_model(tmp_config, con_i, interactive=True, no_restart=True, no_pull=True) == 0
    assert "mini-picked" in {p.name for p in list_presets(tmp_config.models_ini)}

    # Cancel during confirmation does not write preset
    con_cancel = Console(
        assume_yes=False, color_mode="never", stdout=io.StringIO(), stderr=io.StringIO()
    )
    monkeypatch.setattr(con_cancel, "is_interactive", lambda: False)
    monkeypatch.setattr(con_cancel, "confirm", lambda *_a, **_k: False)
    assert (
        hf.run_get_model(
            tmp_config,
            con_cancel,
            target="unsloth/Mini-3B-GGUF:Q4_K_M",
            name="should-not-exist",
            no_restart=True,
            no_pull=True,
        )
        == 0
    )
    assert "should-not-exist" not in {p.name for p in list_presets(tmp_config.models_ini)}
