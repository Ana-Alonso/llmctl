"""Unit tests for team-shared projects, files, and RAG context (Issue #198)."""

from __future__ import annotations

from pathlib import Path

import pytest

from llmctl.config import AppConfig
from llmctl.history import (
    add_project_file,
    build_project_context_prompt,
    create_project,
    list_project_files,
)
from llmctl.users import (
    DEFAULT_USER_ID,
    config_for_user,
    create_team,
    create_user,
    list_effective_projects_for_user,
    resolve_project_storage_config,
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


def test_team_shared_projects_visibility_rag_and_isolation(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    alice = create_user(cfg, username="alice", role="user")
    carol = create_user(cfg, username="carol", role="user")
    bob = create_user(cfg, username="bob", role="user")

    team_eng = create_team(cfg, name="Platform", member_ids=[alice.id, carol.id])

    alice_cfg = config_for_user(cfg, alice.id)
    carol_cfg = config_for_user(cfg, carol.id)
    bob_cfg = config_for_user(cfg, bob.id)

    # Alice creates a personal project and a Platform team project
    p_personal = create_project(alice_cfg, name="Alice Notes")
    tcfg, tid, tname = resolve_project_storage_config(
        cfg, alice.id, alice_cfg, "", team_id=team_eng.id
    )
    assert tid == team_eng.id
    assert tname == "Platform"
    p_shared = create_project(tcfg, name="Architecture Specs", instructions="Follow RFC-42.")
    add_project_file(tcfg, p_shared.id, "rfc42.md", "RFC-42 mandates zero runtime dependencies.")

    # Carol (same team) sees Platform's shared project but NOT Alice's personal project
    carol_projs = list_effective_projects_for_user(cfg, carol.id, carol_cfg)
    assert [p["name"] for p in carol_projs] == ["Architecture Specs"]
    assert carol_projs[0]["team_id"] == team_eng.id
    assert carol_projs[0]["team_name"] == "Platform"

    # Carol resolves the shared project storage and gets its files + RAG context
    c_proj_cfg, c_tid, _ = resolve_project_storage_config(cfg, carol.id, carol_cfg, p_shared.id)
    assert c_tid == team_eng.id
    files = list_project_files(c_proj_cfg, p_shared.id)
    assert len(files) == 1 and files[0].filename == "rfc42.md"
    ctx = build_project_context_prompt(c_proj_cfg, p_shared.id, query="RFC-42")
    assert "RFC-42" in ctx

    # Alice sees both her personal project and the Platform shared project
    alice_projs = list_effective_projects_for_user(cfg, alice.id, alice_cfg)
    assert {p["id"] for p in alice_projs} == {p_personal.id, p_shared.id}

    # Bob (non-member) sees 0 projects and is forbidden from accessing Platform team
    assert list_effective_projects_for_user(cfg, bob.id, bob_cfg) == []
    with pytest.raises(PermissionError):
        resolve_project_storage_config(cfg, bob.id, bob_cfg, "", team_id=team_eng.id)

    # Admin can access any team project even if not listed in member_ids
    adm_cfg, adm_tid, _ = resolve_project_storage_config(cfg, DEFAULT_USER_ID, cfg, p_shared.id)
    assert adm_tid == team_eng.id
    assert len(list_project_files(adm_cfg, p_shared.id)) == 1
