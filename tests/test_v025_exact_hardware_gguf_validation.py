"""Tests for v0.25.0: exact per-model GGUF + real hardware memory fit validation & UI."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest

from llmctl.config import AppConfig
from llmctl.gguf import (
    GgufInfo,
    parse_gguf_header,
    resolve_preset_gguf,
    simulate_preset_memory_fit,
)
from llmctl.hardware import GpuInfo, HardwareInfo
from llmctl.presets import Preset, add_preset
from llmctl.web_models import compute_hardware_edit_limits, validate_preset_options_for_hardware
from llmctl.web_spa import SPA_CSS, SPA_JS
from llmctl.web_ui import create_web_server


def _pack_gguf_str(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _write_minimal_gguf(
    path: Path,
    *,
    arch: str = "qwen2",
    name: str = "Demo-Model-35B",
    context_length: int = 32768,
    block_count: int = 40,
    embedding_length: int = 4096,
    head_count: int = 32,
    head_count_kv: int = 4,
) -> Path:
    """Create a minimal valid GGUF v3 binary file for header parsing tests."""
    kvs: list[tuple[str, int, bytes]] = [
        ("general.architecture", 8, _pack_gguf_str(arch)),
        ("general.name", 8, _pack_gguf_str(name)),
        ("general.file_type", 4, struct.pack("<I", 15)),
        (f"{arch}.context_length", 4, struct.pack("<I", context_length)),
        (f"{arch}.block_count", 4, struct.pack("<I", block_count)),
        (f"{arch}.embedding_length", 4, struct.pack("<I", embedding_length)),
        (f"{arch}.attention.head_count", 4, struct.pack("<I", head_count)),
        (f"{arch}.attention.head_count_kv", 4, struct.pack("<I", head_count_kv)),
    ]
    buf = bytearray()
    buf += b"GGUF"
    buf += struct.pack("<I", 3)
    buf += struct.pack("<QQ", 1, len(kvs))
    for k, vtype, payload in kvs:
        buf += _pack_gguf_str(k)
        buf += struct.pack("<I", vtype)
        buf += payload
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(buf))
    return path


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / ".cache" / "huggingface" / "hub",
        skills_dir=tmp_path / "skills",
        state_dir=state_dir,
        log_dir=tmp_path / "logs",
        api_root="http://127.0.0.1:18081",
        models_max=1,
    )


def _gpu_8gb_hw() -> HardwareInfo:
    return HardwareInfo(
        os_name="Linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=24.0,
        ram_usable_gb=24.0,
        vram_total_gb=8.0,
        vram_used_gb=0.6,
        vram_safe_gb=6.8,
        cpu_cores_physical=10,
        cpu_cores_logical=20,
        gpus=[GpuInfo(vendor="nvidia", name="Demo GPU 8G", vram_total_gb=8.0, vram_used_gb=0.6)],
    )


def _unified_24gb_hw() -> HardwareInfo:
    return HardwareInfo(
        os_name="Darwin",
        arch="arm64",
        ram_total_gb=24.0,
        ram_available_gb=20.0,
        ram_usable_gb=18.0,
        vram_total_gb=18.0,
        vram_used_gb=0.0,
        vram_safe_gb=16.5,
        unified_memory=True,
        cpu_cores_physical=10,
        cpu_cores_logical=10,
        gpus=[GpuInfo(vendor="apple", name="Demo Unified 24G", vram_total_gb=18.0)],
    )


def _gguf(
    *,
    weights_gb: float,
    block_count: int = 40,
    context_length: int = 32768,
    head_count_kv: int = 4,
    head_dim: int = 128,
) -> GgufInfo:
    size_bytes = int(weights_gb * (1024**3))
    return GgufInfo(
        path=Path("demo.gguf"),
        gguf_version=3,
        tensor_count=200,
        file_size_bytes=size_bytes,
        total_weights_bytes=size_bytes,
        shard_count=1,
        architecture="qwen2",
        name="demo",
        quantization="Q4_K_M",
        size_label="35B",
        context_length=context_length,
        block_count=block_count,
        embedding_length=4096,
        head_count=32,
        head_count_kv=head_count_kv,
        head_dim=head_dim,
    )


def test_simulate_preset_memory_fit_exact_states() -> None:
    hw8 = _gpu_8gb_hw()

    # 1. Small 4.0 GB model fits 100% GPU with comfortable margin -> status == "ok"
    small = _gguf(weights_gb=4.0, block_count=32, context_length=32768)
    sim_ok = simulate_preset_memory_fit(small, hw8, ctx_size=8192, n_gpu_layers=99, kv_type="q8_0")
    assert sim_ok.status == "ok"
    assert sim_ok.errors == []
    assert sim_ok.warnings == []
    assert sim_ok.effective_gpu_layers == 32
    assert sim_ok.ram_needed_gb == 0.0
    assert sim_ok.vram_needed_gb < hw8.vram_safe_gb

    # 2. Tight VRAM safety margin (between vram_safe_gb=6.8 and vram_total_gb=8.0) -> amber warn
    tight = _gguf(weights_gb=6.6, block_count=32, context_length=32768)
    sim_tight = simulate_preset_memory_fit(
        tight, hw8, ctx_size=8192, n_gpu_layers=-1, kv_type="q8_0"
    )
    assert sim_tight.status == "warn"
    assert sim_tight.errors == []
    assert any("Margen muy justo" in w for w in sim_tight.warnings)

    # 3. Large 20 GB model with 9/40 layers on 8 GB GPU -> valid hybrid offload (amber warn)
    large = _gguf(weights_gb=20.0, block_count=40, context_length=32768)
    sim_hybrid = simulate_preset_memory_fit(
        large, hw8, ctx_size=8192, n_gpu_layers=9, kv_type="q8_0"
    )
    assert sim_hybrid.status == "warn"
    assert sim_hybrid.errors == []
    assert any("Offload híbrido GPU + RAM" in w for w in sim_hybrid.warnings)
    assert sim_hybrid.vram_needed_gb <= hw8.vram_total_gb
    assert sim_hybrid.ram_needed_gb <= hw8.ram_usable_gb

    # 4. Large 20 GB model with 25/40 layers on 8 GB GPU -> hard red VRAM overflow error
    sim_vram_oom = simulate_preset_memory_fit(
        large, hw8, ctx_size=8192, n_gpu_layers=25, kv_type="q8_0"
    )
    assert sim_vram_oom.status == "error"
    assert any("Desborda la VRAM física" in e for e in sim_vram_oom.errors)
    assert f"≤ {sim_vram_oom.max_gpu_layers_for_ctx}" in " ".join(sim_vram_oom.errors)

    # 5. Huge 40 GB model exceeds RAM usable even with 0 GPU layers -> hard red RAM OOM error
    huge = _gguf(weights_gb=40.0, block_count=64, context_length=32768)
    sim_ram_oom = simulate_preset_memory_fit(
        huge, hw8, ctx_size=8192, n_gpu_layers=0, kv_type="q8_0"
    )
    assert sim_ram_oom.status == "error"
    assert any("RAM útil" in e for e in sim_ram_oom.errors)

    # 6. Exceeds model native context_length -> hard red error
    sim_ctx = simulate_preset_memory_fit(
        small, hw8, ctx_size=65536, n_gpu_layers=32, kv_type="q8_0"
    )
    assert sim_ctx.status == "error"
    assert any("contexto nativo" in e for e in sim_ctx.errors)

    # 7. Bogus n-gpu-layers > block_count (not 99 sentinel) -> hard red error
    sim_ngl = simulate_preset_memory_fit(small, hw8, ctx_size=4096, n_gpu_layers=500, kv_type="f16")
    assert sim_ngl.status == "error"
    assert any("capas reales" in e for e in sim_ngl.errors)

    # 8. Unified memory: fits comfortably, then OOMs on huge model
    uni = _unified_24gb_hw()
    sim_uni_ok = simulate_preset_memory_fit(
        small, uni, ctx_size=8192, n_gpu_layers=-1, kv_type="f16"
    )
    assert sim_uni_ok.status == "ok"
    sim_uni_oom = simulate_preset_memory_fit(
        large, uni, ctx_size=8192, n_gpu_layers=-1, kv_type="f16"
    )
    assert sim_uni_oom.status == "error"
    assert any("memoria unificada" in e for e in sim_uni_oom.errors)
    assert isinstance(sim_uni_oom.to_dict()["total_needed_gb"], float)


def test_resolve_preset_gguf_case_insensitive_hf_and_llama_cpp_cache(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)

    # 1) Case-insensitive HF Hub directory (mixed case on Linux)
    snap_dir = cfg.hf_cache / "models--OrgDemo--MixedCase-GGUF" / "snapshots" / "abc123"
    hf_gguf = _write_minimal_gguf(snap_dir / "MixedCase-UD-Q4_K_XL.gguf")
    _write_minimal_gguf(snap_dir / "mmproj-BF16.gguf")
    p_hf = Preset(name="mixed", hf_repo="orgdemo/mixedcase-gguf:UD-Q4_K_XL")
    found_hf = resolve_preset_gguf(p_hf, cfg.hf_cache)
    assert found_hf is not None and found_hf.samefile(hf_gguf)

    # 2) llama.cpp native sibling cache (~/.cache/llama.cpp/<org>_<repo>_<file>.gguf)
    llama_cache = tmp_path / ".cache" / "llama.cpp"
    llama_gguf = _write_minimal_gguf(
        llama_cache / "unsloth_DemoModel-GGUF_DemoModel-UD-Q4_K_XL.gguf"
    )
    _write_minimal_gguf(llama_cache / "unsloth_DemoModel-GGUF_mmproj-BF16.gguf")
    p_llama = Preset(name="llama-cached", hf_repo="unsloth/DemoModel-GGUF:UD-Q4_K_XL")
    found_llama = resolve_preset_gguf(p_llama, cfg.hf_cache)
    assert found_llama is not None and found_llama.samefile(llama_gguf)


def test_web_api_exposes_exact_gguf_meta_and_enforces_real_vram_limits(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    gguf_path = _write_minimal_gguf(
        tmp_path / "models" / "demo-20g.gguf",
        context_length=32768,
        block_count=40,
        head_count_kv=4,
    )
    add_preset(
        cfg.models_ini,
        "demo-large",
        model_path=str(gguf_path),
        extra_options={"ctx-size": "8192", "n-gpu-layers": "9", "cache-type-k": "q8_0"},
    )

    hw8 = _gpu_8gb_hw()
    real_parsed = parse_gguf_header(gguf_path)
    # Give the parsed synthetic header a realistic 20 GiB total weight size
    real_parsed.total_weights_bytes = int(20.0 * (1024**3))
    real_parsed.file_size_bytes = real_parsed.total_weights_bytes

    server = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo-large")
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        with (
            patch("llmctl.web_models.detect_hardware", return_value=hw8),
            patch("llmctl.web_ui.detect_hardware", return_value=hw8),
            patch("llmctl.web_models.parse_gguf_header", return_value=real_parsed),
            patch("llmctl.tester._fetch_router_models_map", return_value={}),
        ):
            # 1) GET /api/models/presets returns real hardware telemetry + exact gguf_meta
            with urllib.request.urlopen(f"{base}/api/models/presets", timeout=5.0) as r:
                data = json.loads(r.read().decode("utf-8"))
            lim = data["hardware_limits"]
            assert lim["vram_total_gb"] == 8.0
            assert lim["vram_safe_gb"] == 6.8
            assert lim["ram_usable_gb"] == 24.0
            assert "max_ctx_size" not in lim
            assert "max_ngl" not in lim
            assert lim["kv_bytes_per_elem"]["q8_0"] == pytest.approx(1.0625)

            preset_row = data["presets"][0]
            assert preset_row["gguf_meta"]["weights_gb"] == 20.0
            assert preset_row["gguf_meta"]["block_count"] == 40
            assert preset_row["gguf_meta"]["context_length"] == 32768

            # 2) PUT with 25/40 GPU layers on 8 GB GPU -> 400 hard error with exact max layer hint
            req_oom = urllib.request.Request(
                f"{base}/api/models/demo-large",
                data=json.dumps({"options": {"n-gpu-layers": "25", "ctx-size": "8192"}}).encode(
                    "utf-8"
                ),
                headers={"Content-Type": "application/json"},
                method="PUT",
            )
            with pytest.raises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(req_oom, timeout=5.0)
            assert exc.value.code == 400
            err_body = json.loads(exc.value.read().decode("utf-8"))
            assert "Desborda la VRAM física" in err_body["error"]

            # 3) PUT with 9/40 GPU layers -> 200 OK with hybrid amber warning returned
            req_hybrid = urllib.request.Request(
                f"{base}/api/models/demo-large",
                data=json.dumps({"options": {"n-gpu-layers": "9", "ctx-size": "8192"}}).encode(
                    "utf-8"
                ),
                headers={"Content-Type": "application/json"},
                method="PUT",
            )
            with urllib.request.urlopen(req_hybrid, timeout=5.0) as r_ok:
                assert r_ok.status == 200
                body_ok = json.loads(r_ok.read().decode("utf-8"))
            assert any("Offload híbrido" in w for w in body_ok["warnings"])
    finally:
        server.shutdown()
        server.server_close()


def test_frontend_dark_form_controls_and_exact_js_simulator() -> None:
    # CSS dark/light native controls & red/amber/green editor feedback styles
    assert "color-scheme: dark;" in SPA_CSS
    assert "color-scheme: light;" in SPA_CSS
    assert ".mod-ed-fit.ok" in SPA_CSS
    assert ".mod-ed-fit.warn" in SPA_CSS
    assert ".mod-ed-fit.err" in SPA_CSS
    assert ".mod-ed-warn" in SPA_CSS
    assert "color: var(--err) !important;" in SPA_CSS

    # No stale fallback tables in compute_hardware_edit_limits
    hw8 = _gpu_8gb_hw()
    lim = compute_hardware_edit_limits(hw8)
    errs, warns = validate_preset_options_for_hardware(
        {"n-gpu-layers": "9", "ctx-size": "8192", "cache-type-k": "q8_0"},
        hw=hw8,
        ginfo=_gguf(weights_gb=20.0, block_count=40, context_length=32768),
    )
    assert errs == []
    assert len(warns) >= 1

    node_bin = shutil.which("node")
    if node_bin:
        start = SPA_JS.index("function evaluateModelEdit(vals, lim, ggufMeta)")
        end = SPA_JS.index("function renderManagedModels()")
        fn_src = SPA_JS[start:end]
        lim_json = json.dumps(lim)
        script = (
            fn_src
            + f"""
const lim = {lim_json};
const gmLarge = {{
  weights_gb: 20.0, block_count: 40, context_length: 32768, head_count_kv: 4, head_dim: 128
}};
const gmSmall = {{
  weights_gb: 4.0, block_count: 32, context_length: 32768, head_count_kv: 4, head_dim: 128
}};

// 1) 100% GPU optimal -> ok
const rOk = evaluateModelEdit(
  {{ ctx: '8192', ngl: '99', temp: '0.7', thr: '8', kv: 'q8_0' }}, lim, gmSmall
);
if (rOk.status !== 'ok' || rOk.errors.length !== 0 || rOk.warnings.length !== 0) process.exit(11);

// 2) Hybrid GPU+RAM -> warn (allowed to save)
const rWarn = evaluateModelEdit(
  {{ ctx: '8192', ngl: '9', temp: '0.7', thr: '14', kv: 'q8_0' }}, lim, gmLarge
);
if (rWarn.status !== 'warn' || rWarn.errors.length !== 0 || rWarn.warnings.length === 0) {{
  process.exit(12);
}}

// 3) Physical VRAM overflow -> error + ngl input turns red
const rErr = evaluateModelEdit(
  {{ ctx: '8192', ngl: '25', temp: '0.7', thr: '14', kv: 'q8_0' }}, lim, gmLarge
);
if (
  rErr.status !== 'error' ||
  !rErr.fieldErrors.ngl ||
  !rErr.errors[0].includes('Desborda la VRAM física')
) {{
  process.exit(13);
}}

// 4) Exceeds native model context -> error + ctx input turns red
const rCtx = evaluateModelEdit(
  {{ ctx: '65536', ngl: '32', temp: '0.7', thr: '8', kv: 'q8_0' }}, lim, gmSmall
);
if (rCtx.status !== 'error' || !rCtx.fieldErrors.ctx) process.exit(14);

// 5) No local GGUF yet -> neutral honest message, no fake ctx/ngl cap errors
const rNoGguf = evaluateModelEdit(
  {{ ctx: '65536', ngl: '40', temp: '0.7', thr: '10', kv: 'q8_0' }}, lim, null
);
if (
  rNoGguf.status !== 'neutral' ||
  rNoGguf.errors.length !== 0 ||
  !rNoGguf.summary.includes('aún no descargada')
) {{
  process.exit(15);
}}
"""
        )
        res = subprocess.run([node_bin, "-e", script], check=False, capture_output=True, text=True)
        assert res.returncode == 0, (
            f"evaluateModelEdit JS assertions failed ({res.returncode}): {res.stderr}"
        )
