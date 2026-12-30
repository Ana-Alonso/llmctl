"""Tests for native Caveman response compression mode (caveman.py, config.toml, MCP catalog)."""

from __future__ import annotations

from pathlib import Path

from llmctl.caveman import (
    apply_caveman_to_messages,
    caveman_system_prompt,
    normalize_caveman_level,
    parse_caveman_slash_command,
)
from llmctl.config import load_config, set_config_caveman
from llmctl.mcp_client import list_popular_mcp_catalog


def test_normalize_caveman_level() -> None:
    assert normalize_caveman_level("off") == "off"
    assert normalize_caveman_level("lite") == "lite"
    assert normalize_caveman_level("FULL") == "full"
    assert normalize_caveman_level("ultracave") == "ultra"
    assert normalize_caveman_level(True) == "full"
    assert normalize_caveman_level(False) == "off"
    assert normalize_caveman_level("unknown") == "off"


def test_apply_caveman_to_messages() -> None:
    msgs = [{"role": "user", "content": "hola"}]
    assert apply_caveman_to_messages(msgs, "off") == msgs

    with_full = apply_caveman_to_messages(msgs, "full")
    assert with_full[0]["role"] == "system"
    assert "[Modo Caveman: FULL]" in with_full[0]["content"]
    assert with_full[1]["content"] == "hola"

    # Existing system message should be appended without duplicating
    with_sys = [{"role": "system", "content": "Base"}, {"role": "user", "content": "x"}]
    merged = apply_caveman_to_messages(with_sys, "ultra")
    assert merged[0]["content"].startswith("Base\n\n[Modo Caveman: ULTRA]")
    # Idempotent if applied twice
    assert apply_caveman_to_messages(merged, "ultra")[0]["content"] == merged[0]["content"]
    assert caveman_system_prompt("off") == ""


def test_parse_caveman_slash_command() -> None:
    assert parse_caveman_slash_command("hola") == (False, None, "")
    assert parse_caveman_slash_command("/caveman") == (True, "__toggle__", "")
    assert parse_caveman_slash_command("/caveman lite") == (True, "lite", "")
    assert parse_caveman_slash_command("/ultracave") == (True, "ultra", "")
    matched, lvl, err = parse_caveman_slash_command("/caveman bogus")
    assert matched is True and lvl is None and "Uso:" in err


def test_config_toml_caveman_persistence(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    saved = set_config_caveman(cfg_file, "ultra")
    assert saved == "ultra"
    loaded = load_config(config_path=cfg_file, env={})
    assert loaded.caveman == "ultra"

    # Env override takes precedence
    loaded_env = load_config(config_path=cfg_file, env={"LLMCTL_CAVEMAN": "lite"})
    assert loaded_env.caveman == "lite"


def test_popular_mcp_catalog_includes_new_presets() -> None:
    ids = {str(item["id"]) for item in list_popular_mcp_catalog()}
    assert {"browser-use", "tokensave", "rea"}.issubset(ids)
