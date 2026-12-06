"""Tests for v0.22.0: Descargar/models_max, Auto-tuneado disable, hardware validators, dedup."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest

from llmctl.config import AppConfig
from llmctl.gguf import GgufInfo
from llmctl.hardware import GpuInfo, HardwareInfo
from llmctl.hf import add_model_preset, run_get_model
from llmctl.presets import PresetDuplicateError, add_preset, find_duplicate_preset
from llmctl.ui import Console
from llmctl.web_models import (
    add_preset_from_web,
    compute_hardware_edit_limits,
    mark_preset_tuned,
    search_hf_gguf_models,
    validate_preset_options_for_hardware,
)
from llmctl.web_spa import SPA_CSS, SPA_HTML, SPA_JS
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path, *, models_max: int = 1) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf",
        skills_dir=tmp_path / "skills",
        state_dir=state_dir,
        log_dir=tmp_path / "logs",
        api_root="http://127.0.0.1:18081",
        models_max=models_max,
    )


def _cpu_only_hw() -> HardwareInfo:
    return HardwareInfo(
        os_name="Linux",
        arch="x86_64",
        ram_total_gb=16.0,
        ram_available_gb=12.0,
        ram_usable_gb=12.0,
        vram_total_gb=0.0,
        vram_used_gb=None,
        vram_safe_gb=0.0,
        cpu_cores_physical=4,
        cpu_cores_logical=8,
        gpus=[],
    )


def _gpu_12gb_hw() -> HardwareInfo:
    return HardwareInfo(
        os_name="Linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=24.0,
        ram_usable_gb=24.0,
        vram_total_gb=12.0,
        vram_used_gb=1.5,
        vram_safe_gb=10.5,
        cpu_cores_physical=8,
        cpu_cores_logical=16,
        gpus=[GpuInfo(vendor="nvidia", name="Demo GPU 12G", vram_total_gb=12.0, vram_used_gb=1.5)],
    )


def test_duplicate_model_prevention_presets_cli_and_search(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    gguf_file = tmp_path / "demo-model.gguf"
    gguf_file.write_bytes(b"GGUF")

    add_preset(cfg.models_ini, "qwen-q4", "unsloth/Qwen3-GGUF:Q4_K_M")
    add_preset(cfg.models_ini, "local-demo", model_path=str(gguf_file))

    # Duplicate alias (case-insensitive)
    with pytest.raises(PresetDuplicateError) as exc_alias:
        add_preset(cfg.models_ini, "QWEN-Q4", "org/other-model")
    assert exc_alias.value.reason == "alias"

    # Duplicate HF repo (exact quant or bare repo)
    with pytest.raises(PresetDuplicateError) as exc_hf1:
        add_preset(cfg.models_ini, "another-alias", "Unsloth/Qwen3-GGUF:q4_k_m")
    assert exc_hf1.value.reason == "hf_repo"

    with pytest.raises(PresetDuplicateError) as exc_hf2:
        add_preset(cfg.models_ini, "bare-alias", "unsloth/Qwen3-GGUF")
    assert exc_hf2.value.reason == "hf_repo"

    # Different explicit quantization on the same repo IS allowed
    q8 = add_preset(cfg.models_ini, "qwen-q8", "unsloth/Qwen3-GGUF:Q8_0")
    assert q8.name == "qwen-q8"

    # Duplicate local GGUF path blocked
    with pytest.raises(PresetDuplicateError) as exc_loc:
        add_preset(cfg.models_ini, "local-copy", model_path=str(gguf_file))
    assert exc_loc.value.reason == "model_path"

    assert find_duplicate_preset(cfg.models_ini, hf_repo="unsloth/Qwen3-GGUF") is not None

    # CLI add_model_preset & get_model_smart block duplicate BEFORE touching network
    con = Console(json_mode=False, assume_yes=True)
    with patch("llmctl.hf.get_repo_ggufs", side_effect=AssertionError("must not call HF")):
        rc_add = add_model_preset(cfg, con, repo="unsloth/Qwen3-GGUF:Q4_K_M", no_restart=True)
    assert rc_add == 1

    with patch(
        "llmctl.hf.inspect_hf_repo_gguf", side_effect=AssertionError("must not inspect duplicate")
    ):
        rc_get = run_get_model(cfg, con, target="unsloth/Qwen3-GGUF", no_pull=True)
    assert rc_get == 1

    # Web HF search marks already-added repos
    fake_hf = [
        {"id": "unsloth/Qwen3-GGUF", "downloads": 5000, "likes": 120},
        {"id": "bartowski/Fresh-Model-GGUF", "downloads": 1200, "likes": 30},
    ]
    with patch("llmctl.web_models.request_json", return_value=fake_hf):
        results = search_hf_gguf_models(cfg, "qwen", limit=5)
    by_id = {r["repo_id"]: r for r in results}
    assert by_id["unsloth/Qwen3-GGUF"]["already_added"] is True
    assert by_id["unsloth/Qwen3-GGUF"]["existing_alias"] == "qwen-q4"
    assert by_id["bartowski/Fresh-Model-GGUF"]["already_added"] is False

    # Web add_preset_from_web blocks duplicate before network inspection
    with (
        patch("llmctl.web_models.inspect_hf_repo_gguf", side_effect=AssertionError("no network")),
        pytest.raises(PresetDuplicateError),
    ):
        add_preset_from_web(cfg, hf_repo="unsloth/Qwen3-GGUF", alias="dup-web", auto_tune=True)


def _sample_gguf(
    *, weights_gb: float = 4.5, block_count: int = 32, ctx_len: int = 32768
) -> GgufInfo:
    size_bytes = int(weights_gb * (1024**3))
    return GgufInfo(
        path=Path("demo.gguf"),
        gguf_version=3,
        tensor_count=200,
        file_size_bytes=size_bytes,
        total_weights_bytes=size_bytes,
        shard_count=1,
        architecture="llama",
        name="demo-model",
        quantization="Q4_K_M",
        size_label="7B",
        context_length=ctx_len,
        block_count=block_count,
        embedding_length=4096,
        head_count=32,
        head_count_kv=8,
        head_dim=128,
    )


def test_hardware_edit_validators_cpu_and_gpu() -> None:
    cpu_hw = _cpu_only_hw()
    cpu_lim = compute_hardware_edit_limits(cpu_hw)
    assert cpu_lim["has_gpu"] is False
    assert cpu_lim["max_threads"] == 8
    assert cpu_lim["ram_usable_gb"] == 12.0
    assert "kv_bytes_per_elem" in cpu_lim

    ginfo = _sample_gguf(weights_gb=4.5, block_count=32, ctx_len=32768)

    # CPU-only rejects GPU layers > 0, excessive threads, bad ctx/temp/KV/ubatch
    errs_cpu, _ = validate_preset_options_for_hardware(
        {
            "n-gpu-layers": "20",
            "threads": "16",
            "ctx-size": "128",
            "temp": "3.2",
            "cache-type-k": "bad_kv",
            "batch-size": "512",
            "ubatch-size": "1024",
        },
        hw=cpu_hw,
        ginfo=ginfo,
    )
    assert len(errs_cpu) >= 6
    assert any("GPU dedicada" in e for e in errs_cpu)
    assert any("threads" in e for e in errs_cpu)
    assert any("ctx-size" in e for e in errs_cpu)
    assert any("ubatch-size" in e for e in errs_cpu)

    # Valid CPU-only edit passes with zero errors
    ok_cpu, _ = validate_preset_options_for_hardware(
        {
            "n-gpu-layers": "0",
            "threads": "6",
            "ctx-size": "8192",
            "temp": "0.7",
            "cache-type-k": "q8_0",
        },
        hw=cpu_hw,
        ginfo=ginfo,
    )
    assert ok_cpu == []

    # 12 GB GPU hardware fits 4.5 GB model at 32768 ctx with q8_0 KV, rejects native ctx overflow
    gpu_hw = _gpu_12gb_hw()
    ok_gpu, _ = validate_preset_options_for_hardware(
        {
            "n-gpu-layers": "99",
            "threads": "12",
            "ctx-size": "32768",
            "temp": "0.6",
            "cache-type-k": "q8_0",
        },
        hw=gpu_hw,
        ginfo=ginfo,
    )
    assert ok_gpu == []

    gpu_errs, _ = validate_preset_options_for_hardware(
        {"ctx-size": "131072", "threads": "32"},
        hw=gpu_hw,
        ginfo=ginfo,
    )
    assert any("threads" in e for e in gpu_errs)

    ctx_errs, _ = validate_preset_options_for_hardware(
        {"ctx-size": "131072"},
        hw=gpu_hw,
        ginfo=ginfo,
    )
    assert any("contexto nativo" in e for e in ctx_errs)


def test_web_api_presets_models_max_is_tuned_validation_and_409(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path, models_max=2)
    p1 = add_preset(
        cfg.models_ini,
        "alpha",
        "org/Alpha-GGUF:Q4_K_M",
        extra_options={"ctx-size": "8192", "n-gpu-layers": "99"},
    )
    add_preset(cfg.models_ini, "beta", "org/Beta-GGUF:Q4_K_M")
    mark_preset_tuned(cfg, p1.name, p1.options)

    gpu_hw = _gpu_12gb_hw()
    server = create_web_server(cfg, host="127.0.0.1", port=0, default_model="alpha")
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        with (
            patch("llmctl.web_models.detect_hardware", return_value=gpu_hw),
            patch("llmctl.web_ui.detect_hardware", return_value=gpu_hw),
            patch(
                "llmctl.tester._fetch_router_models_map",
                return_value={
                    "alpha": {"status": {"value": "loaded"}},
                    "beta": {"status": {"value": "unloaded"}},
                },
            ),
        ):
            # 1) GET /api/models/presets returns models_max, loaded_count, hardware_limits, is_tuned
            with urllib.request.urlopen(f"{base}/api/models/presets", timeout=5.0) as r:
                data = json.loads(r.read().decode("utf-8"))
            assert data["models_max"] == 2
            assert data["loaded_count"] == 1
            assert data["hardware_limits"]["max_threads"] == 16
            by_alias = {x["alias"]: x for x in data["presets"]}
            assert by_alias["alpha"]["is_tuned"] is True
            assert by_alias["beta"]["is_tuned"] is False

            # 2) PUT /api/models/alpha rejects hardware-invalid threads (> 16 CPU threads) with 400
            req_bad = urllib.request.Request(
                f"{base}/api/models/alpha",
                data=json.dumps({"options": {"threads": "64"}}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="PUT",
            )
            with pytest.raises(urllib.error.HTTPError) as bad_exc:
                urllib.request.urlopen(req_bad, timeout=5.0)
            assert bad_exc.value.code == 400

            # 3) Valid PUT edit updates preset and flips is_tuned back to False
            req_ok = urllib.request.Request(
                f"{base}/api/models/alpha",
                data=json.dumps({"options": {"ctx-size": "16384"}}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="PUT",
            )
            with urllib.request.urlopen(req_ok, timeout=5.0) as r_ok:
                assert r_ok.status == 200

            with urllib.request.urlopen(f"{base}/api/models/presets", timeout=5.0) as r2:
                data2 = json.loads(r2.read().decode("utf-8"))
            by_alias2 = {x["alias"]: x for x in data2["presets"]}
            assert by_alias2["alpha"]["is_tuned"] is False

            # 4) POST /api/models/add returns 409 Conflict for duplicate repo
            req_dup = urllib.request.Request(
                f"{base}/api/models/add",
                data=json.dumps({"hf_repo": "org/Alpha-GGUF", "alias": "alpha-dup"}).encode(
                    "utf-8"
                ),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as dup_exc:
                urllib.request.urlopen(req_dup, timeout=5.0)
            assert dup_exc.value.code == 409
    finally:
        server.shutdown()
        server.server_close()


def test_frontend_models_controls_and_js_hardware_validator() -> None:
    for token in (
        "Descargar",
        "Auto-tuneado ✓",
        "mod-vram-disabled",
        "Ya añadido",
        "evaluateModelEdit(",
        "resetOrCancelHfSearch",
    ):
        assert token in SPA_JS
    assert 'id="hfResetSearchBtn"' in SPA_HTML
    assert ".mod-vram-disabled" in SPA_CSS
    assert ".mod-tuned-done" in SPA_CSS
    assert ".input-invalid" in SPA_CSS

    node_bin = shutil.which("node")
    if node_bin:
        start = SPA_JS.index("function evaluateModelEdit(vals, lim, ggufMeta)")
        end = SPA_JS.index("function renderManagedModels()")
        fn_src = SPA_JS[start:end]
        script = (
            fn_src
            + """
const cpuLim = {
  has_gpu: false, vram_total_gb: 0, vram_safe_gb: 0, ram_usable_gb: 12,
  unified_memory: false, min_ctx_size: 256, max_threads: 8,
  allowed_kv_types: ['f16', 'q8_0'], kv_bytes_per_elem: { f16: 2.0, q8_0: 1.0625 }
};
const gm = {
  weights_gb: 4.5, block_count: 32, context_length: 16384, head_count_kv: 8, head_dim: 128
};
const bad = { ctx: '32768', ngl: '10', temp: '0.7', thr: '12', kv: 'q8_0' };
const e1 = evaluateModelEdit(bad, cpuLim, gm);
if (!e1.fieldErrors.ctx || !e1.fieldErrors.ngl || !e1.fieldErrors.thr || e1.status !== 'error') {
  process.exit(2);
}
const ok = { ctx: '8192', ngl: '0', temp: '0.7', thr: '4', kv: 'q8_0' };
const e2 = evaluateModelEdit(ok, cpuLim, gm);
if (e2.errors.length !== 0 || e2.status !== 'ok') process.exit(3);
"""
        )
        res = subprocess.run([node_bin, "-e", script], check=False, capture_output=True, text=True)
        assert res.returncode == 0, f"evaluateModelEdit failed: {res.stderr}"
