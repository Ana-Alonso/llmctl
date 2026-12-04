"""Pure-Python GGUF v2/v3 header parser and VRAM + KV-cache estimator."""

from __future__ import annotations

import os
import re
import struct
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, BinaryIO

from llmctl.hardware import (
    HardwareInfo,
    recommended_cpu_ctx_size,
    recommended_cpu_threads,
)
from llmctl.presets import Preset, repo_cache_dirname

GIB = 1024**3
GGUF_MAGIC = b"GGUF"

# GGUF metadata value type codes (https://github.com/ggml-org/ggml/blob/master/docs/gguf.md)
_SCALAR_FORMATS: dict[int, tuple[str, int]] = {
    0: ("<B", 1),  # UINT8
    1: ("<b", 1),  # INT8
    2: ("<H", 2),  # UINT16
    3: ("<h", 2),  # INT16
    4: ("<I", 4),  # UINT32
    5: ("<i", 4),  # INT32
    6: ("<f", 4),  # FLOAT32
    7: ("<?", 1),  # BOOL
    10: ("<Q", 8),  # UINT64
    11: ("<q", 8),  # INT64
    12: ("<d", 8),  # FLOAT64
}
_TYPE_STRING = 8
_TYPE_ARRAY = 9

# llama.cpp llama_ftype enum -> human-readable quantization label
GGUF_FILE_TYPES: dict[int, str] = {
    0: "F32",
    1: "F16",
    2: "Q4_0",
    3: "Q4_1",
    7: "Q8_0",
    8: "Q5_0",
    9: "Q5_1",
    10: "Q2_K",
    11: "Q3_K_S",
    12: "Q3_K_M",
    13: "Q3_K_L",
    14: "Q4_K_S",
    15: "Q4_K_M",
    16: "Q5_K_S",
    17: "Q5_K_M",
    18: "Q6_K",
    19: "IQ2_XXS",
    20: "IQ2_XS",
    21: "Q2_K_S",
    22: "IQ3_XS",
    23: "IQ3_XXS",
    24: "IQ1_S",
    25: "IQ4_NL",
    26: "IQ3_S",
    27: "IQ3_M",
    28: "IQ2_S",
    29: "IQ2_M",
    30: "IQ4_XS",
    31: "IQ1_M",
    32: "BF16",
    36: "TQ1_0",
    37: "TQ2_0",
    38: "MXFP4_MOE",
}

KV_CACHE_BYTES_PER_ELEM: dict[str, float] = {
    "f16": 2.0,
    "bf16": 2.0,
    "q8_0": 1.0625,
    "q4_0": 0.5625,
}

_SPLIT_SHARD_RE = re.compile(r"^(?P<stem>.+)-(?P<idx>\d{5})-of-(?P<total>\d{5})\.gguf$", re.I)
_QUANT_NAME_RE = re.compile(
    r"(?:^|[._-])((?:I?Q[1-8]_[01KMNLXS]+|BF16|F16|F32|TQ[12]_0|MXFP4_MOE))(?:[._-]|$)",
    re.I,
)


class GgufError(ValueError):
    """Raised when a file is not a valid readable GGUF v2/v3 file."""


@dataclass
class GgufInfo:
    """Parsed metadata summary from a GGUF file header."""

    path: Path
    gguf_version: int
    tensor_count: int
    file_size_bytes: int
    total_weights_bytes: int
    shard_count: int
    architecture: str
    name: str
    quantization: str
    size_label: str
    context_length: int
    block_count: int
    embedding_length: int
    head_count: int
    head_count_kv: int
    head_dim: int
    expert_count: int = 0
    expert_used_count: int = 0
    has_chat_template: bool = False

    @property
    def is_moe(self) -> bool:
        return self.expert_count > 1

    @property
    def weights_gb(self) -> float:
        return self.total_weights_bytes / GIB

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["path"] = str(self.path)
        data["weights_gb"] = round(self.weights_gb, 3)
        data["is_moe"] = self.is_moe
        return data


@dataclass
class VramEstimate:
    """Hardware-aware VRAM, KV-cache, and offload estimate for a GGUF model."""

    ctx_size: int
    kv_type: str
    weights_gb: float
    kv_cache_gb: float
    overhead_gb: float
    total_vram_gb: float
    available_vram_gb: float
    available_ram_gb: float
    fit_status: str
    recommended_gpu_layers: int
    total_layers: int
    recommended_kv_type: str
    recommended_flash_attn: bool
    recommended_cpu_moe: bool
    recommended_threads: int

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        for key in (
            "weights_gb",
            "kv_cache_gb",
            "overhead_gb",
            "total_vram_gb",
            "available_vram_gb",
            "available_ram_gb",
        ):
            data[key] = round(float(data[key]), 3)
        return data


def _read_exact(fh: BinaryIO, n: int) -> bytes:
    buf = fh.read(n)
    if len(buf) != n:
        raise GgufError("Unexpected EOF while reading GGUF header.")
    return buf


def _read_u32(fh: BinaryIO) -> int:
    return int(struct.unpack("<I", _read_exact(fh, 4))[0])


def _read_u64(fh: BinaryIO) -> int:
    return int(struct.unpack("<Q", _read_exact(fh, 8))[0])


def _read_string(fh: BinaryIO, *, max_len: int = 1_048_576) -> str:
    length = _read_u64(fh)
    if length > max_len:
        fh.seek(length, os.SEEK_CUR)
        return f"<string:{length}B>"
    raw = _read_exact(fh, length)
    return raw.decode("utf-8", errors="replace")


def _skip_value(fh: BinaryIO, vtype: int) -> None:
    if vtype in _SCALAR_FORMATS:
        _, size = _SCALAR_FORMATS[vtype]
        fh.seek(size, os.SEEK_CUR)
        return
    if vtype == _TYPE_STRING:
        length = _read_u64(fh)
        fh.seek(length, os.SEEK_CUR)
        return
    if vtype == _TYPE_ARRAY:
        elem_type = _read_u32(fh)
        count = _read_u64(fh)
        if elem_type in _SCALAR_FORMATS:
            _, size = _SCALAR_FORMATS[elem_type]
            fh.seek(count * size, os.SEEK_CUR)
            return
        for _ in range(count):
            _skip_value(fh, elem_type)
        return
    raise GgufError(f"Unsupported GGUF metadata value type: {vtype}")


def _read_value(fh: BinaryIO, vtype: int, *, key: str = "") -> Any:
    if vtype in _SCALAR_FORMATS:
        fmt, size = _SCALAR_FORMATS[vtype]
        return struct.unpack(fmt, _read_exact(fh, size))[0]
    if vtype == _TYPE_STRING:
        if key == "tokenizer.chat_template":
            length = _read_u64(fh)
            fh.seek(length, os.SEEK_CUR)
            return length > 0
        return _read_string(fh)
    if vtype == _TYPE_ARRAY:
        # Never materialize large tokenizer/tensor arrays in memory
        _skip_value(fh, _TYPE_ARRAY)
        return None
    raise GgufError(f"Unsupported GGUF metadata value type: {vtype}")


def _total_weights_bytes(path: Path) -> tuple[int, int]:
    """Return (total_bytes_across_shards, shard_count) for single or split GGUF files."""
    size = path.stat().st_size
    m = _SPLIT_SHARD_RE.match(path.name)
    if not m or not path.parent.is_dir():
        return size, 1
    stem = m.group("stem")
    total_shards = int(m.group("total"))
    total_bytes = 0
    found = 0
    for idx in range(1, total_shards + 1):
        cand = path.parent / f"{stem}-{idx:05d}-of-{total_shards:05d}.gguf"
        if cand.is_file():
            total_bytes += cand.stat().st_size
            found += 1
    return (total_bytes, found) if found > 0 else (size, 1)


def _as_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def parse_gguf_header(path: Path) -> GgufInfo:
    """Parse key architectural metadata from a local GGUF v2/v3 file header."""
    if not path.is_file():
        raise GgufError(f"GGUF file not found: {path}")

    file_size = path.stat().st_size
    total_weights, shard_count = _total_weights_bytes(path)

    metadata: dict[str, Any] = {}
    with path.open("rb") as fh:
        magic = _read_exact(fh, 4)
        if magic != GGUF_MAGIC:
            raise GgufError(f"Not a GGUF file (bad magic {magic!r}): {path}")
        version = _read_u32(fh)
        if version not in {2, 3}:
            raise GgufError(f"Unsupported GGUF version {version} in {path} (expected v2 or v3).")

        tensor_count = _read_u64(fh)
        kv_count = _read_u64(fh)
        for _ in range(kv_count):
            key = _read_string(fh, max_len=4096)
            vtype = _read_u32(fh)
            if vtype == _TYPE_ARRAY:
                _skip_value(fh, _TYPE_ARRAY)
                continue
            val = _read_value(fh, vtype, key=key)
            metadata[key] = val

    arch = str(metadata.get("general.architecture") or "unknown").strip()
    name = str(metadata.get("general.name") or path.stem).strip()
    size_label = str(metadata.get("general.size_label") or "").strip()

    ftype = metadata.get("general.file_type")
    quant = GGUF_FILE_TYPES.get(_as_int(ftype, -1), "")
    if not quant:
        qm = _QUANT_NAME_RE.search(path.name)
        quant = qm.group(1).upper() if qm else "unknown"

    context_length = _as_int(metadata.get(f"{arch}.context_length"), 4096)
    block_count = _as_int(metadata.get(f"{arch}.block_count"), 0)
    embedding_length = _as_int(metadata.get(f"{arch}.embedding_length"), 0)
    head_count = _as_int(metadata.get(f"{arch}.attention.head_count"), 0)
    head_count_kv = _as_int(metadata.get(f"{arch}.attention.head_count_kv"), head_count)
    key_len = _as_int(metadata.get(f"{arch}.attention.key_length"), 0)
    if key_len > 0:
        head_dim = key_len
    elif head_count > 0 and embedding_length > 0:
        head_dim = embedding_length // head_count
    else:
        head_dim = 128

    expert_count = _as_int(metadata.get(f"{arch}.expert_count"), 0)
    expert_used = _as_int(metadata.get(f"{arch}.expert_used_count"), 0)
    has_chat_template = bool(metadata.get("tokenizer.chat_template"))

    return GgufInfo(
        path=path,
        gguf_version=version,
        tensor_count=tensor_count,
        file_size_bytes=file_size,
        total_weights_bytes=total_weights,
        shard_count=shard_count,
        architecture=arch,
        name=name,
        quantization=quant,
        size_label=size_label,
        context_length=context_length,
        block_count=block_count,
        embedding_length=embedding_length,
        head_count=head_count,
        head_count_kv=head_count_kv,
        head_dim=head_dim,
        expert_count=expert_count,
        expert_used_count=expert_used,
        has_chat_template=has_chat_template,
    )


def compute_kv_cache_bytes(info: GgufInfo, ctx_size: int, kv_type: str = "f16") -> int:
    """Compute exact KV-cache memory footprint in bytes for *ctx_size* tokens."""
    bpe = KV_CACHE_BYTES_PER_ELEM.get(kv_type.lower(), 2.0)
    layers = max(1, info.block_count)
    kv_heads = max(1, info.head_count_kv)
    head_dim = max(1, info.head_dim)
    # 2 tensors (K and V) per layer
    return int(2 * layers * kv_heads * head_dim * max(1, ctx_size) * bpe)


def estimate_vram_fit(
    info: GgufInfo,
    hw: HardwareInfo,
    *,
    ctx_size: int | None = None,
    kv_type: str | None = None,
) -> VramEstimate:
    """Estimate real VRAM + KV-cache usage and recommend optimal llama-server offload settings."""
    weights_gb = info.weights_gb
    overhead_gb = max(0.35, weights_gb * 0.05)

    # Pick sensible target context size capped to model's native context_length
    if ctx_size is not None:
        target_ctx = max(512, min(ctx_size, info.context_length or ctx_size))
    elif hw.vram_safe_gb >= 12.0:
        target_ctx = min(16384, info.context_length or 16384)
    elif hw.vram_safe_gb > 0:
        target_ctx = min(8192, info.context_length or 8192)
    else:
        cpu_ctx = recommended_cpu_ctx_size(hw)
        target_ctx = min(cpu_ctx, info.context_length or cpu_ctx)

    chosen_kv = (kv_type or "f16").lower()
    if chosen_kv not in KV_CACHE_BYTES_PER_ELEM:
        chosen_kv = "f16"

    kv_gb = compute_kv_cache_bytes(info, target_ctx, chosen_kv) / GIB
    total_vram_gb = weights_gb + kv_gb + overhead_gb

    # Recommend KV quantization when f16 pushes over VRAM budget
    rec_kv = chosen_kv
    if kv_type is None and hw.vram_safe_gb > 0 and total_vram_gb > hw.vram_safe_gb:
        q8_kv = compute_kv_cache_bytes(info, target_ctx, "q8_0") / GIB
        q4_kv = compute_kv_cache_bytes(info, target_ctx, "q4_0") / GIB
        if weights_gb + q8_kv + overhead_gb <= hw.vram_safe_gb:
            rec_kv = "q8_0"
            kv_gb = q8_kv
            total_vram_gb = weights_gb + kv_gb + overhead_gb
        elif weights_gb + q4_kv + overhead_gb <= hw.vram_safe_gb:
            rec_kv = "q4_0"
            kv_gb = q4_kv
            total_vram_gb = weights_gb + kv_gb + overhead_gb
        else:
            rec_kv = "q8_0"
            kv_gb = q8_kv
            total_vram_gb = weights_gb + kv_gb + overhead_gb

    total_layers = max(1, info.block_count)
    rec_cpu_moe = False
    if hw.vram_safe_gb <= 0:
        fit_status = "CPU / RAM"
        rec_ngl = 0
    elif total_vram_gb <= hw.vram_safe_gb:
        fit_status = "100% GPU"
        rec_ngl = 99
    else:
        fit_status = "GPU + RAM"
        avail_for_weights = max(0.0, hw.vram_safe_gb - kv_gb - overhead_gb)
        if weights_gb > 0:
            rec_ngl = min(
                total_layers, max(0, int((avail_for_weights / weights_gb) * total_layers))
            )
        else:
            rec_ngl = 0
        if info.is_moe:
            rec_cpu_moe = True

    rec_flash = hw.vram_safe_gb > 0 or rec_kv != "f16"
    rec_threads = recommended_cpu_threads(hw)

    return VramEstimate(
        ctx_size=target_ctx,
        kv_type=rec_kv,
        weights_gb=weights_gb,
        kv_cache_gb=kv_gb,
        overhead_gb=overhead_gb,
        total_vram_gb=total_vram_gb,
        available_vram_gb=hw.vram_safe_gb,
        available_ram_gb=hw.ram_usable_gb,
        fit_status=fit_status,
        recommended_gpu_layers=rec_ngl,
        total_layers=total_layers,
        recommended_kv_type=rec_kv,
        recommended_flash_attn=rec_flash,
        recommended_cpu_moe=rec_cpu_moe,
        recommended_threads=rec_threads,
    )


def recommend_preset_updates(estimate: VramEstimate) -> dict[str, str]:
    """Translate a *VramEstimate* into concrete `models.ini` key/value recommendations."""
    updates: dict[str, str] = {
        "ctx-size": str(estimate.ctx_size),
        "n-gpu-layers": str(estimate.recommended_gpu_layers),
    }
    if estimate.recommended_flash_attn:
        updates["flash-attn"] = "on"
    if estimate.recommended_kv_type != "f16":
        updates["cache-type-k"] = estimate.recommended_kv_type
        updates["cache-type-v"] = estimate.recommended_kv_type
    if estimate.recommended_cpu_moe:
        updates["cpu-moe"] = "true"
    if estimate.recommended_gpu_layers < estimate.total_layers:
        updates["threads"] = str(estimate.recommended_threads)
    return updates


def resolve_preset_gguf(preset: Preset, hf_cache: Path) -> Path | None:
    """Locate the on-disk `.gguf` file for a local or cached Hugging Face preset."""
    if preset.model_path:
        cand = Path(preset.model_path).expanduser()
        if cand.is_file():
            return cand
    if preset.hf_repo and hf_cache.is_dir():
        repo_dir = hf_cache / repo_cache_dirname(preset.hf_repo)
        snapshots_dir = repo_dir / "snapshots"
        search_root = snapshots_dir if snapshots_dir.is_dir() else repo_dir
        if search_root.is_dir():
            ggufs = sorted(
                (p for p in search_root.rglob("*.gguf") if "mmproj" not in p.name.lower()),
                key=lambda p: p.stat().st_size if p.exists() else 0,
                reverse=True,
            )
            if preset.hf_file:
                target_name = Path(preset.hf_file).name.lower()
                for g in ggufs:
                    if g.name.lower() == target_name:
                        return g
            if ggufs:
                return ggufs[0]
    return None
