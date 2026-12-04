"""Hugging Face Hub cache inspection, orphan detection, and safe cleanup."""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from llmctl.presets import active_repo_dirnames, repo_cache_dirname

GIB = 1024**3


@dataclass
class CachedModel:
    """A cached Hugging Face repository folder."""

    name: str
    path: Path
    size_bytes: int

    @property
    def size_gb(self) -> float:
        return self.size_bytes / GIB

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "path": str(self.path),
            "size_bytes": self.size_bytes,
            "size_gb": round(self.size_gb, 3),
        }


def dir_size_bytes(path: Path) -> int:
    """Compute total disk size under *path*, ignoring symlinks to avoid double-counting."""
    if not path.exists():
        return 0
    if path.is_file() and not path.is_symlink():
        try:
            return path.stat().st_size
        except OSError:
            return 0

    total = 0
    for root, _, files in os.walk(path, followlinks=False):
        for filename in files:
            fp = Path(root) / filename
            try:
                if not fp.is_symlink():
                    total += fp.stat().st_size
            except OSError:
                continue
    return total


def list_cached_models(cache_dir: Path) -> list[CachedModel]:
    """List all `models--*` directories in *cache_dir*."""
    if not cache_dir.is_dir():
        return []
    return [
        CachedModel(name=child.name, path=child, size_bytes=dir_size_bytes(child))
        for child in sorted(cache_dir.iterdir(), key=lambda p: p.name.lower())
        if child.is_dir() and child.name.startswith("models--")
    ]


def find_orphan_models(ini_path: Path, cache_dir: Path) -> list[CachedModel]:
    """Return cached HF model directories not referenced by any preset in *ini_path*."""
    active = active_repo_dirnames(ini_path)
    return [m for m in list_cached_models(cache_dir) if m.name.lower() not in active]


def find_repo_cache_matches(hf_repo: str, cache_dir: Path) -> list[CachedModel]:
    """Return cached HF model directories matching *hf_repo*."""
    target = repo_cache_dirname(hf_repo)
    if not target:
        return []
    return [m for m in list_cached_models(cache_dir) if m.name.lower() == target]


def is_repo_shared(ini_path: Path, hf_repo: str, *, exclude_alias: str) -> bool:
    """Return True if another preset besides *exclude_alias* still references *hf_repo*."""
    target = repo_cache_dirname(hf_repo)
    if not target:
        return False
    return target in active_repo_dirnames(ini_path, exclude_alias=exclude_alias)


def delete_cached_models(models: Iterable[CachedModel]) -> int:
    """Delete each cached model directory and return total freed bytes."""
    freed = 0
    for item in models:
        if item.path.exists():
            shutil.rmtree(item.path)
            freed += item.size_bytes
    return freed


def format_bytes(num_bytes: int) -> str:
    """Human-readable byte formatter (B, KiB, MiB, GiB, TiB)."""
    value = float(max(0, num_bytes))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024.0 or unit == "TiB":
            return f"{value:.2f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"
