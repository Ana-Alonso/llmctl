"""Tests for atomic models.ini preset parsing and editing."""

from __future__ import annotations

from pathlib import Path

import pytest

from llmctl.presets import (
    active_repo_dirnames,
    add_preset,
    ensure_ini,
    get_preset,
    list_presets,
    remove_preset,
    repo_cache_dirname,
)


def test_add_list_remove_preserves_comments(tmp_path: Path) -> None:
    ini = tmp_path / "models.ini"
    ini.write_text(
        "[*]\n# keep this global comment\nctx-size = 8192\n\n"
        "[existing]\n# model note\nhf-repo = org/Model-A:Q4_K_M\n",
        encoding="utf-8",
    )

    added = add_preset(
        ini,
        "qwen-coder",
        "unsloth/Qwen2.5-Coder-7B-GGUF",
        hf_file="Qwen2.5-Coder-7B-Q4_K_M.gguf",
        cpu_moe=True,
    )
    assert added.name == "qwen-coder"
    assert added.hf_file == "Qwen2.5-Coder-7B-Q4_K_M.gguf"

    presets = list_presets(ini)
    assert [p.name for p in presets] == ["existing", "qwen-coder"]
    assert get_preset(ini, "qwen-coder") is not None

    with pytest.raises(ValueError, match="ya existe"):
        add_preset(ini, "qwen-coder", "org/other")

    removed = remove_preset(ini, "qwen-coder")
    assert removed.name == "qwen-coder"

    text = ini.read_text(encoding="utf-8")
    assert "# keep this global comment" in text
    assert "# model note" in text
    assert "[qwen-coder]" not in text
    assert [p.name for p in list_presets(ini)] == ["existing"]


def test_remove_missing_raises(tmp_path: Path) -> None:
    ini = ensure_ini(tmp_path / "models.ini")
    with pytest.raises(KeyError):
        remove_preset(ini, "nonexistent")


def test_repo_cache_dirname_and_active_set(tmp_path: Path) -> None:
    ini = tmp_path / "models.ini"
    add_preset(ini, "m1", "Unsloth/Qwen3-GGUF:Q4_K_M")
    add_preset(ini, "m2", "unsloth/qwen3-gguf:Q8_0")
    add_preset(ini, "m3", "ggml-org/other")

    assert repo_cache_dirname("Unsloth/Qwen3-GGUF:Q4_K_M") == "models--unsloth--qwen3-gguf"
    assert active_repo_dirnames(ini) == {
        "models--unsloth--qwen3-gguf",
        "models--ggml-org--other",
    }
    # Excluding m1 still leaves the repo active because of m2
    assert "models--unsloth--qwen3-gguf" in active_repo_dirnames(ini, exclude_alias="m1")
