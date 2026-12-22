"""Regression tests for the P1 hardening phase (storage, atomic writes, security, a11y)."""

from __future__ import annotations

import contextlib
import re
import sqlite3
import stat
import sys
import threading
from pathlib import Path

import pytest

from llmctl import history
from llmctl.fs_atomic import atomic_write_text
from llmctl.presets import add_preset, set_preset_options
from llmctl.research import _TRAILING_REF_HEADING_RE
from llmctl.scheduler import _parse_cron_field
from llmctl.skills import remove_skill
from llmctl.web_spa import SPA_CSS, SPA_HTML, SPA_JS


def test_history_db_uses_wal_and_busy_timeout(tmp_path: Path) -> None:
    db = tmp_path / "history.db"
    with history._connect(db) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] >= 10000
    assert db.is_file()
    with contextlib.closing(sqlite3.connect(db)) as raw:
        names = {r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "idx_web_conv_proj_updated" in names


def test_atomic_write_concurrent_threads_no_collision(tmp_path: Path) -> None:
    target = tmp_path / "data.txt"
    errors: list[BaseException] = []

    def worker(i: int) -> None:
        try:
            for _ in range(20):
                atomic_write_text(target, f"value-{i}\n")
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert re.fullmatch(r"value-\d\n", target.read_text(encoding="utf-8"))
    assert [p.name for p in tmp_path.iterdir()] == ["data.txt"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_atomic_write_applies_mode(tmp_path: Path) -> None:
    target = tmp_path / "secret.json"
    atomic_write_text(target, "{}", mode=0o600)
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_ini_newline_injection_rejected(tmp_path: Path) -> None:
    ini = tmp_path / "models.ini"
    ini.write_text("[a]\nmodel = x.gguf", encoding="utf-8")  # no trailing newline
    set_preset_options(ini, "a", {"ctx-size": "4096"})
    assert "model = x.gguf\nctx-size = 4096" in ini.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        set_preset_options(ini, "a", {"ctx-size": "1\n[evil]\nx = y"})
    with pytest.raises(ValueError):
        set_preset_options(ini, "a", {"bad key\n": "1"})
    assert "[evil]" not in ini.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        add_preset(ini, "b", model_path="m.gguf\n[evil]")


def test_toml_value_escapes_control_chars() -> None:
    from llmctl.config import _toml_value

    out = _toml_value("a\nb\rc\td")
    assert "\n" not in out and "\r" not in out and "\t" not in out


def test_remove_skill_rejects_traversal(tmp_path: Path) -> None:
    skills = tmp_path / "skills"
    skills.mkdir()
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("x", encoding="utf-8")
    with contextlib.suppress(ValueError, KeyError, FileNotFoundError):
        remove_skill(skills, "../victim")
    assert (victim / "keep.txt").exists()


def test_research_trailing_heading_keeps_legit_sections() -> None:
    assert not _TRAILING_REF_HEADING_RE.search("\n## Fuentes de energía\ntexto")
    assert not _TRAILING_REF_HEADING_RE.search("\n## Sources of Bias\ntexto")


@pytest.mark.parametrize("expr", ["99", "*/0", "50-40", ""])
def test_cron_field_rejects_invalid(expr: str) -> None:
    with pytest.raises(ValueError):
        _parse_cron_field(expr, 0, 59)


def test_cron_field_accepts_valid() -> None:
    assert _parse_cron_field("*/15", 0, 59) == {0, 15, 30, 45}


def test_spa_security_and_a11y_markers() -> None:
    assert "skip-link" in SPA_HTML and "skip-link" in SPA_CSS
    assert 'aria-live="polite"' in SPA_HTML
    assert 'role="alert"' in SPA_HTML
    assert "safeUrl" in SPA_JS
    assert "makeKeyboardActivatable" in SPA_JS
    assert "streamMessagesRef" in SPA_JS
    assert "focus-visible" in SPA_CSS
    for swatch in re.findall(r"<button[^>]*color-swatch[^>]*>", SPA_HTML):
        assert "aria-label=" in swatch


def test_completions_subcommands_exist_in_parser() -> None:
    import argparse

    from llmctl import completions
    from llmctl.cli import _build_parser

    top = next(a for a in _build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    for name, listed in (
        ("node", completions.NODE_SUBCOMMANDS),
        ("schedule", completions.SCHEDULE_SUBCOMMANDS),
        ("user", completions.USER_SUBCOMMANDS),
    ):
        sub = next(
            a for a in top.choices[name]._actions if isinstance(a, argparse._SubParsersAction)
        )
        assert set(listed) <= set(sub.choices), (name, set(listed) - set(sub.choices))


def test_systemd_managed_flags_are_reapplied() -> None:
    from llmctl.service.systemd import SystemdBackend

    argv = ["/bin/llama-server", "--models-max", "1", "--api-key", "old", "--jinja"]
    out = SystemdBackend._set_managed_flag(argv, "--models-max", "3")
    out = SystemdBackend._set_managed_flag(out, "--api-key", None)
    assert out == ["/bin/llama-server", "--jinja", "--models-max", "3"]


def test_mcp_tool_names_do_not_collide_after_truncation() -> None:
    from llmctl.mcp_client import _mcp_tool_openai_name

    a = _mcp_tool_openai_name("srv", "x" * 50 + "_alpha")
    b = _mcp_tool_openai_name("srv", "x" * 50 + "_beta")
    assert a != b
    assert _mcp_tool_openai_name("srv", "list") == "mcp_srv_list"
    assert len(a) <= 64


def test_push_remote_commands_prepend_local_bin() -> None:
    from llmctl import push

    assert ".local/bin" in push._REMOTE_PATH_PREFIX
