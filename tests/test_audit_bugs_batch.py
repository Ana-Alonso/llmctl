"""Regression tests for remaining verified audit bugs (issue #133)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from llmctl.assistant_tools import fallback_create_scheduled_task_from_text
from llmctl.config import AppConfig
from llmctl.hf import get_repo_ggufs
from llmctl.importer import scan_gguf_directory
from llmctl.integrate import render_tool_integration
from llmctl.presets import add_preset
from llmctl.scheduler import global_schedules_db_path
from llmctl.service.process import ProcessBackend
from llmctl.slash_commands import (
    delete_custom_slash_command,
    load_custom_slash_commands,
    save_custom_slash_command,
)
from llmctl.telegram_bot import handle_telegram_command


def _make_cfg(tmp_path: Path, *, user_id: str | None = None) -> AppConfig:
    base_cfg = tmp_path / "cfg"
    cfg_dir = base_cfg / "users" / user_id if user_id else base_cfg
    st_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    st_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf",
        skills_dir=tmp_path / "skills",
        log_dir=tmp_path / "logs",
        state_dir=st_dir,
    )


def test_global_schedules_db_path_unwraps_user_scoped_config(tmp_path: Path) -> None:
    root_cfg = _make_cfg(tmp_path)
    user_cfg = _make_cfg(tmp_path, user_id="alice")
    assert global_schedules_db_path(user_cfg) == global_schedules_db_path(root_cfg)
    assert global_schedules_db_path(user_cfg) == tmp_path / "cfg" / "global_schedules.db"


def test_natural_schedule_am_pm_respects_word_boundaries(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    # "ejemplo" and "npm" contain "pm" as substring — must NOT shift 09:00 -> 21:00
    t1 = fallback_create_scheduled_task_from_text(
        cfg, "todos los días a las 9 revisa el ejemplo de npm", default_model="m1"
    )
    assert t1 is not None
    assert t1.schedule_expr == "0 9 * * *"

    t2 = fallback_create_scheduled_task_from_text(
        cfg, "todos los días a las 8 pm revisa el servidor", default_model="m1"
    )
    assert t2 is not None
    assert t2.schedule_expr == "0 20 * * *"


def test_delete_custom_slash_command_normalizes_accents(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    save_custom_slash_command(
        cfg, name="código", description="desc", prompt_template="Revisa código: {input}"
    )
    assert [c.name for c in load_custom_slash_commands(cfg)] == ["codigo"]
    assert delete_custom_slash_command(cfg, "/código") is True
    assert load_custom_slash_commands(cfg) == []


def test_telegram_project_switch_clears_in_memory_history(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    hist = [{"role": "user", "content": "old msg"}, {"role": "assistant", "content": "old reply"}]
    reply = handle_telegram_command(
        cfg,
        "/project off",
        history=hist,
        persist_history=False,
        health_checker=lambda _c: (True, {"api_root": "http://127.0.0.1:8080"}),
    )
    assert "Proyecto desactivado" in reply
    assert hist == []


def test_importer_groups_split_gguf_shards(tmp_path: Path) -> None:
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    for idx in (1, 2, 3):
        (model_dir / f"Qwen3-32B-Q4_K_M-{idx:05d}-of-00003.gguf").write_bytes(b"x" * 1000)

    discovered = scan_gguf_directory(model_dir, vram_safe_gb=16.0)
    assert len(discovered) == 1
    assert discovered[0].model_path.name == "Qwen3-32B-Q4_K_M-00001-of-00003.gguf"
    assert discovered[0].size_bytes == 3000


def test_hf_get_repo_ggufs_uses_recursive_tree_query() -> None:
    seen_urls: list[str] = []

    def _fake_request(url: str, **_kwargs: object) -> list[dict[str, object]]:
        seen_urls.append(url)
        return [{"path": "Q4_K_M/model.gguf", "size": 2 * 1024**3}]

    with patch("llmctl.hf.request_json", side_effect=_fake_request):
        cands, _mm = get_repo_ggufs("org/repo", vram_safe_gb=8.0, ram_max_gb=16.0)
    assert seen_urls and seen_urls[0].endswith("/tree/main?recursive=true")
    assert len(cands) == 1 and cands[0].path == "Q4_K_M/model.gguf"


def test_add_preset_model_url_does_not_write_hf_repo(tmp_path: Path) -> None:
    ini = tmp_path / "models.ini"
    add_preset(ini, "direct-gguf", model_url="https://example.com/model.gguf")
    raw = ini.read_text(encoding="utf-8")
    assert "model-url = https://example.com/model.gguf" in raw
    assert "hf-repo =" not in raw


def test_process_backend_cleans_orphan_web_pid_when_server_dead(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    backend = ProcessBackend(cfg)
    backend._write_pid_state(11111, ["llama-server"], web_pid=22222)
    terminated: list[int] = []

    with (
        patch("llmctl.service.process.is_pid_alive", side_effect=lambda pid, **_k: pid == 22222),
        patch(
            "llmctl.service.process.terminate_pid",
            side_effect=lambda pid, **_k: terminated.append(pid) or True,
        ),
    ):
        assert backend._active_pid() is None

    assert terminated == [22222]
    assert not backend.pid_file.exists()


def test_llama_swap_integration_omits_capabilities_flag(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    cfg.models_ini.write_text(
        "[demo]\nhf-repo = org/demo:Q4_K_M\ncapabilities = vision,tools\nctx-size = 8192\n",
        encoding="utf-8",
    )
    _, _, snippet = render_tool_integration("llama-swap", cfg)
    assert "--capabilities" not in snippet
    assert "--ctx-size 8192" in snippet
