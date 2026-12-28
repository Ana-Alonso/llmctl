"""Unit tests for per-team model and node access permissions (Issue #194)."""

from __future__ import annotations

from pathlib import Path

from llmctl.config import AppConfig
from llmctl.users import (
    DEFAULT_USER_ID,
    create_team,
    create_user,
    filter_models_for_user,
    filter_nodes_for_user,
    is_model_allowed_for_user,
    resolve_effective_team_permissions,
    update_team,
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


def test_team_model_and_node_permissions_filtering(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    alice = create_user(cfg, username="alice", role="user")
    bob = create_user(cfg, username="bob", role="user")

    team_backend = create_team(
        cfg,
        name="Backend",
        member_ids=[DEFAULT_USER_ID, alice.id],
        allowed_models=["qwen3-coder-30b"],
        allowed_nodes=["central", "gpu-node"],
    )
    assert team_backend.allowed_models == ["qwen3-coder-30b"]
    assert team_backend.allowed_nodes == ["central", "gpu-node"]

    # Admin is always unrestricted even when member of a restricted team
    assert resolve_effective_team_permissions(cfg, DEFAULT_USER_ID) == (None, None)
    assert is_model_allowed_for_user(cfg, DEFAULT_USER_ID, "any-model@other-node") is True

    # Bob belongs to no team -> unrestricted
    assert resolve_effective_team_permissions(cfg, bob.id) == (None, None)

    # Alice is restricted by Backend team
    assert is_model_allowed_for_user(cfg, alice.id, "qwen3-coder-30b") is True
    assert is_model_allowed_for_user(cfg, alice.id, "qwen3-coder-30b@gpu-node") is True
    assert is_model_allowed_for_user(cfg, alice.id, "qwen3-coder-30b@other-node") is False
    assert is_model_allowed_for_user(cfg, alice.id, "gemma-4") is False

    models = [
        {"alias": "qwen3-coder-30b", "node_slug": ""},
        {"alias": "qwen3-coder-30b@gpu-node", "node_slug": "gpu-node"},
        {"alias": "qwen3-coder-30b@other-node", "node_slug": "other-node"},
        {"alias": "gemma-4", "node_slug": ""},
    ]
    filtered = filter_models_for_user(cfg, alice.id, models)
    assert [m["alias"] for m in filtered] == ["qwen3-coder-30b", "qwen3-coder-30b@gpu-node"]

    nodes = [
        {"id": "n1", "slug": "gpu-node", "name": "GPU"},
        {"id": "n2", "slug": "other-node", "name": "Other"},
    ]
    filtered_nodes = filter_nodes_for_user(cfg, alice.id, nodes)
    assert [n["slug"] for n in filtered_nodes] == ["gpu-node"]

    # Additive union across multiple teams
    team_analytics = create_team(
        cfg,
        name="Analytics",
        member_ids=[alice.id],
        allowed_models=["gemma-4"],
        allowed_nodes=["other-node"],
    )
    assert is_model_allowed_for_user(cfg, alice.id, "gemma-4@other-node") is True
    assert is_model_allowed_for_user(cfg, alice.id, "qwen3-coder-30b") is True
    assert is_model_allowed_for_user(cfg, alice.id, "llama-8b") is False

    # Removing restriction on one of Alice's teams makes models unrestricted
    update_team(cfg, team_analytics.id, allowed_models=[])
    assert is_model_allowed_for_user(cfg, alice.id, "llama-8b") is True
