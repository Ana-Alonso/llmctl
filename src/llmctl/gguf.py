"""Pure-Python GGUF v2/v3 header parser and VRAM + KV-cache estimator."""

from __future__ import annotations

import os
import re
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from llmctl.hardware import (
    HardwareInfo,
    recommended_cpu_ctx_size,
    recommended_cpu_threads,
)
from llmctl.http_client import default_headers, safe_urlopen, validate_http_url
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
    "f32": 4.0,
    "f16": 2.0,
    "bf16": 2.0,
    "q8_0": 1.0625,
    "q5_1": 0.75,
    "q5_0": 0.6875,
    "q4_1": 0.625,
    "q4_0": 0.5625,
    "iq4_nl": 0.5625,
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
    supports_tools_template: bool = False
    supports_thinking_template: bool = False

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


def _read_exact(fh: Any, n: int) -> bytes:
    buf = fh.read(n)
    if len(buf) != n:
        raise GgufError("Unexpected EOF while reading GGUF header.")
    return buf


def _read_u32(fh: Any) -> int:
    return int(struct.unpack("<I", _read_exact(fh, 4))[0])


def _read_u64(fh: Any) -> int:
    return int(struct.unpack("<Q", _read_exact(fh, 8))[0])


def _read_string(fh: Any, *, max_len: int = 1_048_576) -> str:
    length = _read_u64(fh)
    if length > max_len:
        fh.seek(length, os.SEEK_CUR)
        return f"<string:{length}B>"
    raw = _read_exact(fh, length)
    return raw.decode("utf-8", errors="replace")


def _skip_value(fh: Any, vtype: int) -> None:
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


def _read_value(fh: Any, vtype: int, *, key: str = "") -> Any:
    if vtype in _SCALAR_FORMATS:
        fmt, size = _SCALAR_FORMATS[vtype]
        return struct.unpack(fmt, _read_exact(fh, size))[0]
    if vtype == _TYPE_STRING:
        if key == "tokenizer.chat_template":
            return _read_string(fh, max_len=262_144)
        return _read_string(fh)
    if vtype == _TYPE_ARRAY:
        # Never materialize large tokenizer/tensor arrays in memory
        _skip_value(fh, _TYPE_ARRAY)
        return None
    raise GgufError(f"Unsupported GGUF metadata value type: {vtype}")


class _RemoteRangeReader:
    """Buffered seekable reader backed by HTTP Range requests (fetches only header chunks)."""

    def __init__(
        self,
        url: str,
        *,
        token: str | None = None,
        chunk_size: int = 262_144,
        timeout: float = 20.0,
    ) -> None:
        self.url = validate_http_url(url)
        self.token = token
        self.chunk_size = chunk_size
        self.timeout = timeout
        self.pos = 0
        self.total_size: int | None = None
        self._buf = b""
        self._buf_start = 0

    def _fetch_window(self, start: int, min_bytes: int) -> None:
        span = max(self.chunk_size, min_bytes)
        end = start + span - 1
        if self.total_size is not None:
            end = min(end, self.total_size - 1)
            if start >= self.total_size:
                self._buf = b""
                self._buf_start = start
                return
        headers = default_headers(token=self.token, extra={"Range": f"bytes={start}-{end}"})
        req = urllib.request.Request(self.url, headers=headers)
        try:
            with safe_urlopen(req, timeout=self.timeout) as resp:
                cr = resp.headers.get("Content-Range", "")
                if "/" in cr:
                    total_s = cr.rsplit("/", 1)[-1].strip()
                    if total_s.isdigit():
                        self.total_size = int(total_s)
                elif self.total_size is None:
                    cl = resp.headers.get("Content-Length", "")
                    if cl.isdigit():
                        self.total_size = int(cl)
                self._buf = resp.read()
                self._buf_start = start
        except urllib.error.HTTPError as exc:
            raise GgufError(f"HTTP {exc.code} fetching remote GGUF header from {self.url}") from exc
        except Exception as exc:
            raise GgufError(f"Failed to fetch remote GGUF header: {exc}") from exc

    def read(self, n: int) -> bytes:
        if n <= 0:
            return b""
        buf_end = self._buf_start + len(self._buf)
        if not (self._buf_start <= self.pos and self.pos + n <= buf_end):
            self._fetch_window(self.pos, n)
        offset = self.pos - self._buf_start
        chunk = self._buf[offset : offset + n]
        self.pos += len(chunk)
        return chunk

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        if whence == os.SEEK_CUR:
            self.pos = max(0, self.pos + offset)
        elif whence == os.SEEK_SET:
            self.pos = max(0, offset)
        else:
            raise GgufError("Unsupported seek origin on remote GGUF stream.")
        return self.pos


def parse_gguf_stream(
    fh: Any,
    *,
    path: Path,
    file_size_bytes: int,
    total_weights_bytes: int,
    shard_count: int = 1,
) -> GgufInfo:
    """Parse architectural metadata from any seekable binary stream (local file or HTTP Range)."""
    metadata: dict[str, Any] = {}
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
    raw_chat_template = str(metadata.get("tokenizer.chat_template") or "")
    has_chat_template = bool(raw_chat_template)
    tpl_lower = raw_chat_template.lower()
    supports_tools_template = any(
        marker in tpl_lower
        for marker in ("tool_call", "tool_calls", "function_call", "tools", "<|tool")
    )
    supports_thinking_template = any(
        marker in tpl_lower
        for marker in (
            "<think>",
            "enable_thinking",
            "reasoning_content",
            "<|thought|>",
            "<thought>",
        )
    )

    return GgufInfo(
        path=path,
        gguf_version=version,
        tensor_count=tensor_count,
        file_size_bytes=file_size_bytes,
        total_weights_bytes=total_weights_bytes,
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
        supports_tools_template=supports_tools_template,
        supports_thinking_template=supports_thinking_template,
    )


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
    with path.open("rb") as fh:
        return parse_gguf_stream(
            fh,
            path=path,
            file_size_bytes=file_size,
            total_weights_bytes=total_weights,
            shard_count=shard_count,
        )


def parse_remote_gguf_url(
    url: str,
    *,
    token: str | None = None,
    total_weights_bytes: int | None = None,
    shard_count: int = 1,
) -> GgufInfo:
    """Inspect a remote GGUF header over HTTP Range requests without downloading full weights."""
    reader = _RemoteRangeReader(url, token=token)
    filename = Path(urllib.parse.urlparse(url).path).name or "remote.gguf"
    info = parse_gguf_stream(
        reader,
        path=Path(filename),
        file_size_bytes=0,
        total_weights_bytes=total_weights_bytes or 0,
        shard_count=shard_count,
    )
    file_size = reader.total_size or info.file_size_bytes
    info.file_size_bytes = file_size
    if not info.total_weights_bytes:
        info.total_weights_bytes = file_size
    return info


def _list_hf_gguf_entries(repo_id: str, *, token: str | None = None) -> list[tuple[str, float]]:
    """List `(path, size_gb)` for non-mmproj `.gguf` files in a Hugging Face repo."""
    from llmctl.http_client import HttpError, request_json

    try:
        tree = request_json(
            f"https://huggingface.co/api/models/{repo_id}/tree/main?recursive=true",
            token=token,
            timeout=15.0,
        )
    except HttpError:
        return []
    if not isinstance(tree, list):
        return []
    out: list[tuple[str, float]] = []
    for entry in tree:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path", ""))
        if not path.endswith(".gguf") or "mmproj" in path.lower():
            continue
        size_bytes = entry.get("size", 0)
        if isinstance(size_bytes, (int, float)) and size_bytes > 0:
            out.append((path, size_bytes / GIB))
    out.sort(key=lambda item: item[1], reverse=True)
    return out


def inspect_hf_repo_gguf(
    repo_spec: str,
    *,
    token: str | None = None,
) -> tuple[GgufInfo, str]:
    """Resolve a Hugging Face `org/repo[:quant]` spec and parse its GGUF header remotely."""
    clean = repo_spec.strip()
    if clean.lower().startswith("hf:"):
        clean = clean[3:].strip()
    if ":" in clean:
        repo_id, quant_filter = clean.split(":", 1)
    else:
        repo_id, quant_filter = clean, ""
    repo_id = repo_id.strip()
    quant_low = quant_filter.strip().lower()

    files = _list_hf_gguf_entries(repo_id, token=token)
    if not files:
        raise GgufError(f"No .gguf files found in Hugging Face repo '{repo_id}'.")

    chosen_path, chosen_size_gb = files[0]
    if quant_low:
        matched = [f for f in files if quant_low in f[0].lower()]
        if not matched:
            raise GgufError(
                f"No GGUF matching '{quant_filter}' found in '{repo_id}'. "
                f"Available: {', '.join(f[0] for f in files[:5])}"
            )
        chosen_path, chosen_size_gb = matched[0]
    else:
        for pref in ("q4_k_m", "iq4_xs", "q4_k_s", "q5_k_m", "q8_0"):
            hit = next((f for f in files if pref in f[0].lower()), None)
            if hit is not None:
                chosen_path, chosen_size_gb = hit
                break

    # Account for split shards if HF lists -00001-of-0000N
    total_bytes = int(chosen_size_gb * GIB)
    shard_count = 1
    m = _SPLIT_SHARD_RE.match(Path(chosen_path).name)
    if m:
        stem = m.group("stem").lower()
        shards = [f for f in files if Path(f[0]).name.lower().startswith(f"{stem}-")]
        if shards:
            total_bytes = int(sum(s[1] for s in shards) * GIB)
            shard_count = len(shards)

    encoded_path = urllib.parse.quote(chosen_path, safe="/")
    url = f"https://huggingface.co/{repo_id}/resolve/main/{encoded_path}"
    info = parse_remote_gguf_url(
        url,
        token=token,
        total_weights_bytes=total_bytes,
        shard_count=shard_count,
    )
    return info, f"{repo_id}/{chosen_path}"


def compute_kv_cache_bytes(info: GgufInfo, ctx_size: int, kv_type: str = "f16") -> int:
    """Compute exact KV-cache memory footprint in bytes for *ctx_size* tokens."""
    bpe = KV_CACHE_BYTES_PER_ELEM.get(kv_type.lower(), 2.0)
    layers = max(1, info.block_count)
    kv_heads = max(1, info.head_count_kv)
    head_dim = max(1, info.head_dim)
    # 2 tensors (K and V) per layer
    return int(2 * layers * kv_heads * head_dim * max(1, ctx_size) * bpe)


@dataclass
class MemoryFitSimulation:
    """Exact real-hardware + GGUF memory fit simulation for user-edited preset parameters."""

    ctx_size: int
    kv_type: str
    requested_gpu_layers: int
    effective_gpu_layers: int
    total_layers: int
    native_context_length: int
    weights_gb: float
    kv_cache_gb: float
    overhead_gb: float
    vram_needed_gb: float
    ram_needed_gb: float
    total_needed_gb: float
    vram_total_gb: float
    vram_safe_gb: float
    ram_usable_gb: float
    max_gpu_layers_for_ctx: int
    status: str  # "ok" | "warn" | "error"
    errors: list[str]
    warnings: list[str]

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        for key in (
            "weights_gb",
            "kv_cache_gb",
            "overhead_gb",
            "vram_needed_gb",
            "ram_needed_gb",
            "total_needed_gb",
            "vram_total_gb",
            "vram_safe_gb",
            "ram_usable_gb",
        ):
            data[key] = round(float(data[key]), 2)
        return data


def simulate_preset_memory_fit(
    info: GgufInfo,
    hw: HardwareInfo,
    *,
    ctx_size: int,
    n_gpu_layers: int,
    kv_type: str = "f16",
) -> MemoryFitSimulation:
    """Compute exact VRAM/RAM usage, hard errors (OOM), and amber warnings from real GGUF+HW."""
    has_gpu = bool(hw.gpus) and hw.vram_total_gb > 0
    total_layers = max(1, info.block_count)
    native_ctx = max(0, info.context_length)
    clean_kv = kv_type.strip().lower() if kv_type.strip() else "f16"
    if clean_kv not in KV_CACHE_BYTES_PER_ELEM:
        clean_kv = "f16"

    weights_gb = info.weights_gb
    overhead_gb = max(0.35, weights_gb * 0.05)
    kv_gb = compute_kv_cache_bytes(info, max(1, ctx_size), clean_kv) / GIB

    errors: list[str] = []
    warnings: list[str] = []

    if native_ctx > 0 and ctx_size > native_ctx:
        errors.append(
            f"ctx-size ({ctx_size}) supera el contexto nativo entrenado de este modelo "
            f"({native_ctx})."
        )

    if not has_gpu:
        eff_ngl = 0
        if n_gpu_layers != 0:
            errors.append("Este dispositivo no tiene GPU dedicada: n-gpu-layers debe ser 0.")
    else:
        if n_gpu_layers > total_layers and n_gpu_layers != 99:
            errors.append(
                f"n-gpu-layers ({n_gpu_layers}) supera las capas reales de este modelo "
                f"({total_layers}). Usa -1 para todas o un valor entre 0 y {total_layers}."
            )
        eff_ngl = total_layers if n_gpu_layers < 0 else min(total_layers, max(0, n_gpu_layers))

    if eff_ngl > 0:
        gpu_weights_gb = weights_gb * (eff_ngl / total_layers)
        ram_weights_gb = max(0.0, weights_gb - gpu_weights_gb)
        vram_needed_gb = gpu_weights_gb + kv_gb + overhead_gb
        ram_needed_gb = ram_weights_gb
    else:
        vram_needed_gb = 0.0
        ram_needed_gb = weights_gb + kv_gb + overhead_gb

    total_needed_gb = vram_needed_gb + ram_needed_gb

    # Exact max GPU layers that physically fit in VRAM for this ctx_size + kv_type
    if has_gpu and weights_gb > 0:
        free_for_weights = max(0.0, hw.vram_total_gb - kv_gb - overhead_gb)
        max_ngl_for_ctx = min(
            total_layers, max(0, int((free_for_weights / weights_gb) * total_layers))
        )
    else:
        max_ngl_for_ctx = 0

    if hw.unified_memory:
        pool_gb = max(hw.vram_total_gb, hw.ram_usable_gb)
        safe_pool_gb = max(hw.vram_safe_gb, hw.ram_usable_gb)
        if pool_gb > 0 and total_needed_gb > pool_gb:
            errors.append(
                "No cabe en la memoria unificada del dispositivo: necesita "
                f"{total_needed_gb:.2f} GB y dispone de {pool_gb:.2f} GB. Fallará por OOM."
            )
        elif safe_pool_gb > 0 and total_needed_gb > safe_pool_gb:
            warnings.append(
                f"Muy ajustado en memoria unificada ({total_needed_gb:.2f} / {pool_gb:.2f} GB)."
            )
    else:
        if has_gpu and eff_ngl > 0 and vram_needed_gb > hw.vram_total_gb:
            errors.append(
                f"Desborda la VRAM física de tu GPU: {eff_ngl}/{total_layers} capas + KV "
                f"({kv_gb:.2f} GB) requieren {vram_needed_gb:.2f} GB y tu GPU tiene "
                f"{hw.vram_total_gb:.2f} GB. No va a funcionar: baja n-gpu-layers a "
                f"≤ {max_ngl_for_ctx}, reduce ctx-size o usa KV q8_0/q4_0."
            )
        if hw.ram_usable_gb > 0 and ram_needed_gb > hw.ram_usable_gb:
            errors.append(
                f"Desborda la RAM útil del dispositivo: las capas en RAM requieren "
                f"{ram_needed_gb:.2f} GB y hay {hw.ram_usable_gb:.2f} GB disponibles (OOM)."
            )
        total_avail = hw.vram_total_gb + hw.ram_usable_gb
        if total_avail > 0 and total_needed_gb > total_avail and not errors:
            errors.append(
                f"No cabe en el dispositivo: requiere {total_needed_gb:.2f} GB y dispone de "
                f"{total_avail:.2f} GB (VRAM + RAM)."
            )

        if not errors:
            if has_gpu and eff_ngl > 0 and vram_needed_gb > hw.vram_safe_gb:
                warnings.append(
                    f"Margen muy justo en VRAM ({vram_needed_gb:.2f} / {hw.vram_total_gb:.2f} GB): "
                    "puede fallar si otras aplicaciones usan GPU."
                )
            if has_gpu and ram_needed_gb > 0:
                warnings.append(
                    f"Offload híbrido GPU + RAM ({eff_ngl}/{total_layers} capas en GPU: "
                    f"{vram_needed_gb:.2f} GB VRAM + {ram_needed_gb:.2f} GB RAM): "
                    "funcionará, pero más lento que 100% GPU."
                )

    status = "error" if errors else ("warn" if warnings else "ok")
    return MemoryFitSimulation(
        ctx_size=ctx_size,
        kv_type=clean_kv,
        requested_gpu_layers=n_gpu_layers,
        effective_gpu_layers=eff_ngl,
        total_layers=total_layers,
        native_context_length=native_ctx,
        weights_gb=weights_gb,
        kv_cache_gb=kv_gb,
        overhead_gb=overhead_gb,
        vram_needed_gb=vram_needed_gb,
        ram_needed_gb=ram_needed_gb,
        total_needed_gb=total_needed_gb,
        vram_total_gb=hw.vram_total_gb,
        vram_safe_gb=hw.vram_safe_gb,
        ram_usable_gb=hw.ram_usable_gb,
        max_gpu_layers_for_ctx=max_ngl_for_ctx,
        status=status,
        errors=errors,
        warnings=warnings,
    )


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


def _pick_best_gguf_candidate(
    ggufs: list[Path], *, hf_file: str = "", quant_tag: str = ""
) -> Path | None:
    """Pick the best matching GGUF file (preferring hf_file, quant tag, and shard 00001)."""
    if not ggufs:
        return None
    if hf_file:
        target_name = Path(hf_file).name.lower()
        for g in ggufs:
            if g.name.lower() == target_name:
                return g
    candidates = ggufs
    if quant_tag:
        q_low = quant_tag.lower()
        q_hits = [g for g in ggufs if q_low in g.name.lower()]
        if q_hits:
            candidates = q_hits
    # Prefer shard 00001 when a split GGUF exists so parse_gguf_header sums all shards cleanly
    for g in candidates:
        m = _SPLIT_SHARD_RE.match(g.name)
        if m and int(m.group("idx")) == 1:
            return g
    return candidates[0]


def _llama_cpp_cache_dirs(hf_cache: Path) -> list[Path]:
    """Return llama.cpp native cache directories associated with *hf_cache*."""
    dirs: list[Path] = []
    env_cache = os.environ.get("LLAMA_CACHE", "").strip()
    if env_cache:
        dirs.append(Path(env_cache).expanduser())
    # Derive sibling ~/.cache/llama.cpp when hf_cache is ~/.cache/huggingface/hub
    if hf_cache.name == "hub" and hf_cache.parent.name == "huggingface":
        dirs.append(hf_cache.parent.parent / "llama.cpp")
        home = hf_cache.parent.parent.parent
        if sys.platform == "darwin":
            dirs.append(home / "Library" / "Caches" / "llama.cpp")
        elif sys.platform == "win32":
            local = os.environ.get("LOCALAPPDATA", "").strip()
            if local:
                dirs.append(Path(local) / "llama.cpp")
    seen: set[Path] = set()
    unique: list[Path] = []
    for d in dirs:
        if d not in seen and d.is_dir():
            seen.add(d)
            unique.append(d)
    return unique


def resolve_preset_gguf(preset: Preset, hf_cache: Path) -> Path | None:
    """Locate the on-disk `.gguf` file for a local, HF Hub cached, or llama.cpp cached preset."""
    if preset.model_path:
        cand = Path(preset.model_path).expanduser()
        if cand.is_file():
            return cand
    if not preset.hf_repo:
        return None

    repo_part, quant_tag = (
        preset.hf_repo.split(":", 1) if ":" in preset.hf_repo else (preset.hf_repo, "")
    )
    repo_part = repo_part.strip()
    quant_tag = quant_tag.strip()

    # 1. Hugging Face Hub cache (case-insensitive directory match for Linux compatibility)
    if hf_cache.is_dir():
        target_dir = repo_cache_dirname(preset.hf_repo)
        repo_dir: Path | None = None
        direct = hf_cache / target_dir
        if direct.is_dir():
            repo_dir = direct
        else:
            try:
                for child in hf_cache.iterdir():
                    if child.is_dir() and child.name.lower() == target_dir:
                        repo_dir = child
                        break
            except OSError:
                repo_dir = None
        if repo_dir is not None:
            snapshots_dir = repo_dir / "snapshots"
            search_root = snapshots_dir if snapshots_dir.is_dir() else repo_dir
            if search_root.is_dir():
                ggufs = sorted(
                    (p for p in search_root.rglob("*.gguf") if "mmproj" not in p.name.lower()),
                    key=lambda p: p.stat().st_size if p.exists() else 0,
                    reverse=True,
                )
                picked = _pick_best_gguf_candidate(
                    ggufs, hf_file=preset.hf_file, quant_tag=quant_tag
                )
                if picked is not None:
                    return picked

    # 2. llama.cpp native cache (e.g. ~/.cache/llama.cpp/<org>_<repo>_<file>.gguf)
    if repo_part:
        flat_prefix = repo_part.replace("/", "_").lower()
        for cache_dir in _llama_cpp_cache_dirs(hf_cache):
            try:
                matches = sorted(
                    (
                        p
                        for p in cache_dir.iterdir()
                        if p.is_file()
                        and p.suffix.lower() == ".gguf"
                        and "mmproj" not in p.name.lower()
                        and p.name.lower().startswith(flat_prefix)
                    ),
                    key=lambda p: p.stat().st_size if p.exists() else 0,
                    reverse=True,
                )
            except OSError:
                matches = []
            picked = _pick_best_gguf_candidate(matches, hf_file=preset.hf_file, quant_tag=quant_tag)
            if picked is not None:
                return picked

    return None
