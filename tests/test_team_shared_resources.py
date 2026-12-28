"""Unit tests for team-shared skills and MCP connectors (Issue #196)."""

from __future__ import annotations

from pathlib import Path

import pytest

from llmctl.config import AppConfig
from llmctl.mcp_client import McpServerConfig, save_mcp_server
from llmctl.users import (
    config_for_team,
    config_for_user,
    create_team,
    create_user,
    expand_effective_skill_slash_command,
    list_effective_skills_for_user,
    load_effective_mcps_for_user,
)


def _make_cfg(tmp_path: Path) -> AppConfig:
    return AppConfig(
        config_file=tmp_path / "config.toml",
        models_ini=tmp_path / "models.ini",
        hf_cache=tmp_path / "hf",
        state_dir=tmp_path,
        skills_dir=tmp_path / "skills",
        log_dir=tmp_path / "logs",
    )


def _write_skill(skills_dir: Path, name: str, desc: str, body: str) -> None:
    d = skills_dir / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {desc}\n---\n{body}\n",
        encoding="utf-8",
    )


def test_team_shared_skills_inheritance_override_and_isolation(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    alice = create_user(cfg, username="alice", role="user")
    bob = create_user(cfg, username="bob", role="user")
    team_a = create_team(cfg, name="Team Alpha", member_ids=[alice.id])

    tcfg = config_for_team(cfg, team_a.id)
    _write_skill(tcfg.skills_dir, "shared-audit", "Team Alpha audit", "Follow team rules.")
    _write_skill(tcfg.skills_dir, "override-me", "Team version", "Team body.")

    alice_cfg = config_for_user(cfg, alice.id)
    bob_cfg = config_for_user(cfg, bob.id)
    _write_skill(alice_cfg.skills_dir, "override-me", "Alice personal", "Personal body.")

    # Alice gets both personal (winning on collision) and Team Alpha's shared skill
    alice_skills = list_effective_skills_for_user(cfg, alice.id, alice_cfg)
    by_name = {s["name"]: s for s in alice_skills}
    assert set(by_name) == {"shared-audit", "override-me"}
    assert by_name["shared-audit"]["team_id"] == team_a.id
    assert by_name["shared-audit"]["team_name"] == "Team Alpha"
    assert by_name["override-me"]["team_id"] == ""
    assert by_name["override-me"]["description"] == "Alice personal"

    # Slash command expansion finds Team Alpha's shared skill for Alice
    matched, sys_block, prompt = expand_effective_skill_slash_command(
        cfg, alice.id, alice_cfg, "/shared-audit check repo"
    )
    assert matched is not None
    assert "Follow team rules." in sys_block
    assert prompt == "check repo"

    # Bob is NOT a member of Team Alpha -> sees 0 skills and cannot expand it
    assert list_effective_skills_for_user(cfg, bob.id, bob_cfg) == []
    m_bob, _, _ = expand_effective_skill_slash_command(
        cfg, bob.id, bob_cfg, "/shared-audit check repo"
    )
    assert m_bob is None

    with pytest.raises(ValueError):
        config_for_team(cfg, "nonexistent-team")


def test_team_shared_mcps_inheritance_and_isolation(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    alice = create_user(cfg, username="alice", role="user")
    bob = create_user(cfg, username="bob", role="user")
    team_a = create_team(cfg, name="Team Beta", member_ids=[alice.id])

    tcfg = config_for_team(cfg, team_a.id)
    save_mcp_server(
        tcfg,
        McpServerConfig(
            id="mcp_team_1",
            name="Shared Docs",
            transport="http",
            url="https://docs.example.com/mcp",
            enabled=True,
        ),
    )

    alice_cfg = config_for_user(cfg, alice.id)
    bob_cfg = config_for_user(cfg, bob.id)

    alice_mcps = load_effective_mcps_for_user(cfg, alice.id, alice_cfg)
    assert len(alice_mcps) == 1
    srv, tid, tname = alice_mcps[0]
    assert srv.name == "Shared Docs"
    assert tid == team_a.id
    assert tname == "Team Beta"

    # Bob is NOT in Team Beta -> isolated
    assert load_effective_mcps_for_user(cfg, bob.id, bob_cfg) == []
