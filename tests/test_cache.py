"""Tests for Hugging Face cache orphan detection and shared-repo safety."""

from __future__ import annotations

from pathlib import Path

from llmctl.cache import (
    delete_cached_models,
    find_orphan_models,
    find_repo_cache_matches,
    format_bytes,
    is_repo_shared,
)
from llmctl.presets import add_preset


def _make_cached_repo(cache_dir: Path, dirname: str, size_bytes: int = 1024) -> Path:
    folder = cache_dir / dirname / "blobs"
    folder.mkdir(parents=True, exist_ok=True)
    blob = folder / "weights.bin"
    blob.write_bytes(b"x" * size_bytes)
    return cache_dir / dirname


def test_find_and_delete_orphans(tmp_path: Path) -> None:
    ini = tmp_path / "models.ini"
    cache = tmp_path / "hub"
    add_preset(ini, "active-model", "unsloth/Active-GGUF:Q4_K_M")

    _make_cached_repo(cache, "models--unsloth--Active-GGUF", 2048)
    _make_cached_repo(cache, "models--bartowski--Orphan-GGUF", 4096)

    orphans = find_orphan_models(ini, cache)
    assert [o.name for o in orphans] == ["models--bartowski--Orphan-GGUF"]
    assert orphans[0].size_bytes == 4096

    freed = delete_cached_models(orphans)
    assert freed == 4096
    assert find_orphan_models(ini, cache) == []
    assert (cache / "models--unsloth--Active-GGUF").is_dir()


def test_shared_repo_detection(tmp_path: Path) -> None:
    ini = tmp_path / "models.ini"
    cache = tmp_path / "hub"
    add_preset(ini, "q4", "unsloth/Shared-GGUF", hf_file="model-Q4.gguf")
    add_preset(ini, "q8", "unsloth/Shared-GGUF", hf_file="model-Q8.gguf")
    _make_cached_repo(cache, "models--unsloth--Shared-GGUF", 512)

    assert is_repo_shared(ini, "unsloth/Shared-GGUF", exclude_alias="q4") is True
    assert len(find_repo_cache_matches("unsloth/Shared-GGUF", cache)) == 1


def test_format_bytes() -> None:
    assert format_bytes(500) == "500 B"
    assert format_bytes(2048) == "2.00 KiB"
    assert format_bytes(3 * 1024**3) == "3.00 GiB"
