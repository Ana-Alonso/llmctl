"""Tests for cross-platform configuration and path resolution."""

from __future__ import annotations

from pathlib import Path

from llmctl.config import (
    default_hf_cache,
    default_models_ini,
    is_remote_api_url,
    load_config,
    normalize_api_root,
    platform_config_dir,
    platform_log_dir,
    platform_state_dir,
    write_default_config,
)


def test_platform_dirs_linux_macos_windows(tmp_path: Path) -> None:
    linux_cfg = platform_config_dir(
        "llmctl",
        sys_platform="linux",
        env={"XDG_CONFIG_HOME": str(tmp_path / "xdg")},
        home=tmp_path,
    )
    assert linux_cfg == tmp_path / "xdg" / "llmctl"

    mac_cfg = platform_config_dir("llmctl", sys_platform="darwin", env={}, home=tmp_path)
    assert mac_cfg == tmp_path / "Library" / "Application Support" / "llmctl"
    mac_log = platform_log_dir("llmctl", sys_platform="darwin", env={}, home=tmp_path)
    assert mac_log == tmp_path / "Library" / "Logs" / "llmctl"

    win_env = {"APPDATA": str(tmp_path / "Roaming"), "LOCALAPPDATA": str(tmp_path / "Local")}
    assert platform_config_dir("llmctl", sys_platform="win32", env=win_env, home=tmp_path) == (
        tmp_path / "Roaming" / "llmctl"
    )
    assert platform_state_dir("llmctl", sys_platform="win32", env=win_env, home=tmp_path) == (
        tmp_path / "Local" / "llmctl"
    )
    assert platform_log_dir("llmctl", sys_platform="win32", env=win_env, home=tmp_path) == (
        tmp_path / "Local" / "llmctl" / "logs"
    )


def test_default_models_ini_preserves_legacy(tmp_path: Path) -> None:
    legacy = tmp_path / ".config" / "llama.cpp" / "models.ini"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("[*]\n", encoding="utf-8")

    # Even on macOS/Windows, an existing legacy ~/.config/llama.cpp/models.ini is respected
    assert default_models_ini(sys_platform="darwin", env={}, home=tmp_path) == legacy


def test_default_hf_cache_precedence(tmp_path: Path) -> None:
    assert default_hf_cache(env={"HF_HUB_CACHE": str(tmp_path / "custom")}, home=tmp_path) == (
        tmp_path / "custom"
    )
    assert default_hf_cache(env={"HF_HOME": str(tmp_path / "hfhome")}, home=tmp_path) == (
        tmp_path / "hfhome" / "hub"
    )
    assert default_hf_cache(env={}, home=tmp_path) == (tmp_path / ".cache" / "huggingface" / "hub")


def test_normalize_and_remote_detection() -> None:
    assert (
        normalize_api_root("http://127.0.0.1:8080/v1/chat/completions") == "http://127.0.0.1:8080"
    )
    assert normalize_api_root("http://192.168.1.20:9000/v1") == "http://192.168.1.20:9000"
    assert normalize_api_root("10.0.0.5:8080") == "http://10.0.0.5:8080"
    assert is_remote_api_url("http://127.0.0.1:8080") is False
    assert is_remote_api_url("http://localhost:8080") is False
    assert is_remote_api_url("http://192.168.1.20:8080") is True


def test_load_config_precedence(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text(
        """
[server]
host = "127.0.0.1"
port = 9090
models_max = 2
extra_args = ["--ctx-size", "8192"]
backend = "process"

[paths]
models_ini = "~/custom/models.ini"
""",
        encoding="utf-8",
    )

    cfg = load_config(
        config_path=cfg_file,
        env={"LLM_API_URL": "http://10.0.0.2:7777/v1/chat/completions"},
        home=tmp_path,
    )
    assert cfg.port == 9090
    assert cfg.models_max == 2
    assert cfg.extra_args == ["--ctx-size", "8192"]
    assert cfg.api_root == "http://10.0.0.2:7777"
    assert cfg.is_remote is True

    # CLI override wins over env
    cfg2 = load_config(
        config_path=cfg_file,
        api_url_override="http://127.0.0.1:8081",
        backend_override="remote",
        env={"LLM_API_URL": "http://10.0.0.2:7777"},
        home=tmp_path,
    )
    assert cfg2.api_root == "http://127.0.0.1:8081"
    assert cfg2.backend == "remote"
    assert cfg2.is_remote is True


def test_write_default_config(tmp_path: Path) -> None:
    import os
    import stat

    from llmctl.config import save_profile

    path = write_default_config(tmp_path / "llmctl" / "config.toml")
    assert path.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    save_profile(path, "remote", api_url="http://10.0.0.5:8080", api_key="secret-token")
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    cfg = load_config(config_path=path, env={}, home=tmp_path)
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 8080


def test_find_llama_server_and_hf_token(tmp_path: Path) -> None:
    from llmctl.config import find_llama_server, resolve_hf_token

    fake_bin = tmp_path / "llama.cpp" / "build" / "bin" / "llama-server"
    fake_bin.parent.mkdir(parents=True)
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    assert find_llama_server(str(fake_bin), home=tmp_path) == fake_bin
    assert find_llama_server(env={"LLMCTL_SERVER_BIN": str(fake_bin)}, home=tmp_path) == fake_bin

    token_file = tmp_path / ".cache" / "huggingface" / "token"
    token_file.parent.mkdir(parents=True)
    token_file.write_text("hf_disk_token\n", encoding="utf-8")

    assert resolve_hf_token(env={}, home=tmp_path) == "hf_disk_token"
    assert resolve_hf_token(env={"HF_TOKEN": "hf_env_token"}, home=tmp_path) == "hf_env_token"
