"""Shared pytest fixtures for llmctl tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from llmctl.config import AppConfig
from llmctl.i18n import set_lang


@pytest.fixture(autouse=True)
def _default_test_language(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep existing Spanish-asserting tests deterministic regardless of OS runner locale."""
    monkeypatch.setenv("LLMCTL_LANG", "es")
    set_lang("es")


@pytest.fixture
def tmp_config(tmp_path: Path) -> AppConfig:
    """Return an isolated AppConfig pointing strictly inside tmp_path."""
    return AppConfig(
        config_file=tmp_path / "config" / "config.toml",
        models_ini=tmp_path / "llama.cpp" / "models.ini",
        hf_cache=tmp_path / "hf" / "hub",
        skills_dir=tmp_path / "config" / "skills",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
        host="127.0.0.1",
        port=8080,
        models_max=1,
        extra_args=[],
        backend="process",
        api_root="http://127.0.0.1:8080",
        server_binary=None,
        editor="",
        color="never",
        hf_token=None,
    )


@pytest.fixture
def make_app_config(tmp_path: Path) -> Callable[..., AppConfig]:
    """Factory fixture returning isolated `AppConfig` instances rooted inside `tmp_path`."""

    def _factory(name: str = "app", **overrides: Any) -> AppConfig:
        root = tmp_path / name
        cfg_dir = root / "cfg"
        st_dir = root / "state"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        st_dir.mkdir(parents=True, exist_ok=True)
        defaults: dict[str, Any] = {
            "config_file": cfg_dir / "config.toml",
            "models_ini": cfg_dir / "models.ini",
            "hf_cache": root / "hf",
            "skills_dir": root / "skills",
            "log_dir": root / "logs",
            "state_dir": st_dir,
        }
        defaults.update(overrides)
        return AppConfig(**defaults)

    return _factory


@pytest.fixture
def app_config(make_app_config: Callable[..., AppConfig]) -> AppConfig:
    """Default isolated `AppConfig` fixture."""
    return make_app_config("default")
