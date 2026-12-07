"""Tests for v0.6.0 terminal UX improvements: UI engine, grouped help, top hotkeys, init."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path
from typing import Any

import pytest

from llmctl import cli, init_wizard, top, ui
from llmctl.config import load_config
from llmctl.hardware import GpuInfo, HardwareInfo
from llmctl.presets import add_preset
from llmctl.service.base import ServiceActionResult, ServiceStatus
from llmctl.ui import (
    Console,
    SelectOption,
    strip_ansi,
    suggest_closest,
    supports_unicode,
    truncate_text,
    visible_len,
)


class _TtyStringIO(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_ansi_width_truncate_and_suggestions(monkeypatch: pytest.MonkeyPatch) -> None:
    colored = "\033[1;36mhello\033[0m world"
    assert strip_ansi(colored) == "hello world"
    assert visible_len(colored) == 11
    assert truncate_text("short", 10) == "short"
    assert truncate_text("abcdefghij", 6, ellipsis="…") == "abcde…"
    assert truncate_text("abcdef", 2, ellipsis="...") == "ab"

    truncated_ansi = truncate_text("\033[32mvery-long-model-name\033[0m", 10, ellipsis="…")
    assert visible_len(truncated_ansi) <= 10
    assert truncated_ansi == "very-long…"
    assert truncate_text("abc", 0) == ""

    assert suggest_closest("staus", ["status", "start", "stop"])[0] == "status"
    assert suggest_closest("zzzzzz", ["status", "start"]) == []
    assert suggest_closest("x", []) == []

    monkeypatch.setenv("TERM", "dumb")
    assert supports_unicode() is False
    monkeypatch.setenv("TERM", "xterm-256color")

    class _Utf8Buf(io.StringIO):
        encoding = "utf-8"

    assert supports_unicode(_Utf8Buf()) is True


def test_console_quiet_verbose_badges_and_adaptive_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = _TtyStringIO()
    err = io.StringIO()
    con = Console(color_mode="always", stdout=out, stderr=err, quiet=True, verbose=True)

    con.header("Hidden")
    con.line("Hidden line")
    con.ok("Hidden ok")
    con.info("Hidden info")
    con.hint("Hidden hint")
    con.print_table(["A", "B"], [["1", "2"]])
    assert out.getvalue() == ""

    con.raw_line("visible-raw")
    con.warn("visible-warn")
    con.error("visible-err")
    con.debug("trace-info")

    assert "visible-raw" in out.getvalue()
    assert "visible-warn" in out.getvalue()
    assert "visible-err" in err.getvalue()
    assert "[debug] trace-info" in err.getvalue()

    # Non-quiet adaptive table with ANSI cells and narrow terminal width
    out2 = _TtyStringIO()
    con2 = Console(color_mode="always", stdout=out2, stderr=io.StringIO())
    monkeypatch.setattr(ui, "terminal_width", lambda default=80: 42)
    rows = [
        [con2.badge("loaded", "green"), "unsloth/Super-Long-Model-Name-GGUF-Q4_K_M-2026"],
        [con2.badge("idle", "dim"), "short-name"],
    ]
    con2.print_table(["STATE", "MODEL"], rows)
    rendered = out2.getvalue()
    assert "STATE" in rendered
    assert "short-name" in rendered
    assert "…" in rendered or "..." in rendered


def test_console_spinner_tty_and_non_tty() -> None:
    # Non-TTY fallback
    out_plain = io.StringIO()
    con_plain = Console(color_mode="never", stdout=out_plain, stderr=io.StringIO())
    with con_plain.spinner("Consultando..."):
        pass
    assert "Consultando..." in out_plain.getvalue()

    # Simulated raw TTY spinner
    out_tty = _TtyStringIO()
    con_tty = Console(color_mode="always", stdout=out_tty, stderr=io.StringIO())
    con_tty.is_interactive = lambda: True  # type: ignore[method-assign]
    with con_tty.spinner("Cargando modelo..."):
        time.sleep(0.15)
    assert "Cargando modelo..." in out_tty.getvalue()


def test_console_select_fallback_and_interactive_tty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opts = [
        SelectOption(label="qwen3-coder", value="qwen", description="unsloth/Qwen3", badge="[OK]"),
        SelectOption(
            label="llama3-8b", value="llama", description="bartowski/Llama", badge="[CPU]"
        ),
        SelectOption(label="gemma3-4b", value="gemma", description="google/Gemma3", badge="[OK]"),
    ]

    # Empty options
    con = Console(color_mode="never", stdout=io.StringIO(), stderr=io.StringIO())
    assert con.select("Vacío", []) is None

    # Fallback numbered mode
    monkeypatch.setattr("builtins.input", lambda _: "2")
    assert con.select("Elige", opts) == "llama"

    monkeypatch.setattr("builtins.input", lambda _: "")
    assert con.select("Elige", opts) is None

    monkeypatch.setattr("builtins.input", lambda _: "bad")
    assert con.select("Elige", opts) is None

    # Interactive raw TTY mode: move down/up, filter non-matching, backspace, filter "gem", enter
    out_tty = _TtyStringIO()
    con_tty = Console(color_mode="always", stdout=out_tty, stderr=io.StringIO())
    con_tty.is_interactive = lambda: True  # type: ignore[method-assign]

    keys = iter(["DOWN", "UP", "z", "BACKSPACE", "g", "e", "x", "BACKSPACE", "m", "ENTER"])
    monkeypatch.setattr(ui, "read_key_blocking", lambda: next(keys))
    picked = con_tty.select("Modelos", opts, allow_filter=True)
    assert picked == "gemma"

    # Large list (>12 items) to exercise pagination windowing
    many = [SelectOption(label=f"model-{i}", value=i) for i in range(16)]
    nav_keys = iter(["DOWN"] * 13 + ["ENTER"])
    monkeypatch.setattr(ui, "read_key_blocking", lambda: next(nav_keys))
    assert con_tty.select("Muchos", many, allow_filter=False) == 13

    # Interactive cancel via ESC and CTRL_C
    monkeypatch.setattr(ui, "read_key_blocking", lambda: "ESC")
    assert con_tty.select("Modelos", opts) is None

    def _raise_kb() -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(ui, "read_key_blocking", _raise_kb)
    assert con_tty.select("Modelos", opts) is None


def test_grouped_help_and_did_you_mean_errors(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Empty invocation, --help, and `help` render compact grouped help; --extension renders full
    for argv in ([], ["--help"], ["help"]):
        assert cli.main(argv) == 0
        out = capsys.readouterr().out
        assert "Uso diario" in out
        assert "--help --extension" in out

    for argv in (["--help", "--extension"], ["help", "--extension"]):
        assert cli.main(argv) == 0
        out = capsys.readouterr().out
        assert "Modelos y presets" in out
        assert "Interacción y pruebas" in out
        assert "Opciones globales" in out
        assert "Ejemplos" in out

    # Unknown command suggests closest command
    with pytest.raises(SystemExit) as exc:
        cli.main(["staus"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "Comando desconocido: 'staus'" in err
    assert "'status'" in err

    # Unknown alias in rm and set suggests closest preset alias
    ini = tmp_path / "models.ini"
    add_preset(ini, "qwen3-coder", "unsloth/Qwen3-Coder-GGUF")

    assert cli.main(["rm", "qwen3-codr", "--ini", str(ini), "--no-restart"]) == 1
    err = capsys.readouterr().err
    assert "'qwen3-coder'" in err

    assert cli.main(["set", "qwen3-codr", "ctx-size=8192", "--ini", str(ini), "--no-restart"]) == 1
    err = capsys.readouterr().err
    assert "'qwen3-coder'" in err


def test_quiet_verbose_and_optional_alias_pickers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ini = tmp_path / "models.ini"
    add_preset(ini, "qwen-demo", "unsloth/Qwen-Demo-GGUF")

    # --quiet preserves --names-only and completion script output
    assert cli.main(["ls", "--names-only", "-q", "--ini", str(ini)]) == 0
    assert capsys.readouterr().out.strip() == "qwen-demo"

    assert cli.main(["completion", "bash", "-q"]) == 0
    assert "_llmctl_complete" in capsys.readouterr().out

    # --verbose emits debug line to stderr
    assert cli.main(["ls", "-v", "--ini", str(ini)]) == 0
    captured = capsys.readouterr()
    assert "[debug]" in captured.err

    # Optional alias omitted with --json -> error
    assert cli.main(["pull", "--json", "--ini", str(ini)]) == 1
    assert "explícitamente" in capsys.readouterr().err

    # Optional alias omitted with no presets -> error + hint
    empty_ini = tmp_path / "empty.ini"
    assert cli.main(["test", "--ini", str(empty_ini)]) == 1
    assert "No hay presets" in capsys.readouterr().err

    # Optional alias omitted -> picks #1 via fallback selector and calls pull/test/chat
    monkeypatch.setattr("builtins.input", lambda _: "1")
    monkeypatch.setattr(cli, "request_json", lambda *a, **kw: {"choices": []})
    assert cli.main(["pull", "--ini", str(ini)]) == 0
    assert "qwen-demo" in capsys.readouterr().out

    called: list[str] = []
    monkeypatch.setattr(cli, "run_test_suite", lambda alias, *a, **kw: (called.append(alias), 0)[1])
    assert cli.main(["test", "--ini", str(ini)]) == 0
    assert called == ["qwen-demo"]

    monkeypatch.setattr(cli, "run_chat", lambda alias, *a, **kw: (called.append(alias), 0)[1])
    assert cli.main(["chat", "--ini", str(ini)]) == 0
    assert called == ["qwen-demo", "qwen-demo"]


def test_top_render_bar_and_live_hotkeys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    con_color = Console(color_mode="always", stdout=_TtyStringIO(), stderr=io.StringIO())
    assert "N/A" in top.render_bar(0.0, 0.0, console=con_color)
    assert "50.0%" in top.render_bar(4.0, 8.0, console=con_color)
    assert "75.0%" in top.render_bar(6.0, 8.0, console=con_color)
    assert "95.0%" in top.render_bar(7.6, 8.0, console=con_color)

    # CPU-only and unified-memory snapshot formatting
    cfg_cpu = load_config(config_path=tmp_path / "c.toml", ini_override=tmp_path / "m.ini")
    hw_cpu = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=16.0,
        ram_available_gb=10.0,
        ram_usable_gb=11.0,
        vram_total_gb=0.0,
        vram_used_gb=None,
        vram_safe_gb=0.0,
        cpu_cores_physical=4,
        cpu_cores_logical=8,
        gpus=[],
        unified_memory=False,
    )
    svc_down = ServiceStatus("process", False, False, cfg_cpu.api_root, detail="stopped")
    cpu_lines = "\n".join(
        top.format_snapshot_lines(cfg_cpu, hw_cpu, svc_down, [], console=con_color)
    )
    assert "Sin GPU dedicada" in cpu_lines

    hw_mac = HardwareInfo(
        os_name="darwin",
        arch="arm64",
        ram_total_gb=24.0,
        ram_available_gb=16.0,
        ram_usable_gb=18.0,
        vram_total_gb=18.0,
        vram_used_gb=None,
        vram_safe_gb=16.0,
        cpu_cores_physical=10,
        cpu_cores_logical=10,
        gpus=[GpuInfo("apple", "Apple M4", 18.0, None, None, unified_memory=True)],
        unified_memory=True,
    )
    mac_lines = "\n".join(
        top.format_snapshot_lines(cfg_cpu, hw_mac, svc_down, [], console=con_color)
    )
    assert "Apple M4" in mac_lines
    assert "unificada" in mac_lines

    cfg = load_config(config_path=tmp_path / "config.toml", ini_override=tmp_path / "models.ini")
    hw = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=20.0,
        ram_usable_gb=22.0,
        vram_total_gb=8.0,
        vram_used_gb=2.5,
        vram_safe_gb=6.8,
        cpu_cores_physical=8,
        cpu_cores_logical=16,
        gpus=[GpuInfo("nvidia", "RTX 4060", 8.0, 2.5, 42.0)],
        unified_memory=False,
    )
    svc = ServiceStatus(
        backend="systemd",
        running=True,
        api_reachable=True,
        api_root=cfg.api_root,
        pid=999,
        detail="active",
    )
    models = [
        {"id": "qwen3-coder", "status": "loaded", "owned_by": "llamacpp"},
        {"id": "gemma3", "status": "unloaded", "owned_by": "llamacpp"},
    ]
    monkeypatch.setattr(top, "collect_snapshot", lambda _c: (hw, svc, models))

    class _FakeBackend:
        def free_vram(self) -> ServiceActionResult:
            return ServiceActionResult(True, "VRAM liberada OK", "systemd")

    monkeypatch.setattr(top, "select_backend", lambda _c: _FakeBackend())

    out_tty = _TtyStringIO()
    con_tty = Console(color_mode="always", stdout=out_tty, stderr=io.StringIO())
    con_tty.is_interactive = lambda: True  # type: ignore[method-assign]

    keys = iter(["r", "f", "q"])
    monkeypatch.setattr(top, "read_key_timeout", lambda _t: next(keys))

    rc = top.run_top(cfg, con_tty, interval=0.3, once=False)
    assert rc == 0
    screen = out_tty.getvalue()
    assert "\033[?1049h" in screen
    assert "\033[?1049l" in screen
    assert "VRAM liberada OK" in screen
    assert "qwen3-coder" in screen


def test_init_wizard_json_and_interactive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Shell completion hint detection
    assert init_wizard.detect_shell_completion_hint("win32")[0] == "powershell"
    monkeypatch.setenv("SHELL", "/bin/zsh")
    assert init_wizard.detect_shell_completion_hint("linux")[0] == "zsh"
    monkeypatch.setenv("SHELL", "/usr/bin/fish")
    assert init_wizard.detect_shell_completion_hint("linux")[0] == "fish"
    monkeypatch.setenv("SHELL", "/bin/bash")
    assert init_wizard.detect_shell_completion_hint("linux")[0] == "bash"

    cfg_file = tmp_path / "config.toml"
    ini_file = tmp_path / "models.ini"
    monkeypatch.setattr(init_wizard, "resolve_ollama_models_dir", lambda: None)

    assert (
        cli.main(
            [
                "init",
                "--json",
                "--config",
                str(cfg_file),
                "--ini",
                str(ini_file),
            ]
        )
        == 0
    )
    data: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert data["config_created"] is True
    assert data["models_ini_created"] is True
    assert cfg_file.is_file()
    assert ini_file.is_file()

    # Human mode with interactive prompts: missing binary -> install, Ollama detected -> import
    cfg = load_config(config_path=tmp_path / "cfg2.toml", ini_override=tmp_path / "m2.ini")
    cfg.server_binary = None
    fake_ollama = tmp_path / "ollama"
    fake_ollama.mkdir()
    monkeypatch.setattr(init_wizard, "resolve_ollama_models_dir", lambda: fake_ollama)

    events: list[str] = []
    monkeypatch.setattr(
        init_wizard, "install_llama_server", lambda *a, **kw: (events.append("server"), 0)[1]
    )
    monkeypatch.setattr(
        init_wizard, "run_import_ollama", lambda *a, **kw: (events.append("ollama"), 0)[1]
    )

    out = io.StringIO()
    con = Console(color_mode="never", stdout=out, stderr=io.StringIO())
    con.is_interactive = lambda: True  # type: ignore[method-assign]
    monkeypatch.setattr("builtins.input", lambda _: "s")

    assert init_wizard.run_init_wizard(cfg, con) == 0
    assert events == ["server", "ollama"]
    assert "Siguientes pasos" in out.getvalue()


def test_interactive_menu_dispatches_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ini = tmp_path / "models.ini"
    cfg_file = tmp_path / "config.toml"
    monkeypatch.setattr(init_wizard, "resolve_ollama_models_dir", lambda: None)

    # Option 4 -> gpu
    monkeypatch.setattr("builtins.input", lambda _: "4")
    assert cli.main(["-i", "--config", str(cfg_file), "--ini", str(ini)]) == 0
    assert "RAM y CPU" in capsys.readouterr().out

    # Option 14 -> init
    monkeypatch.setattr("builtins.input", lambda _: "14")
    assert cli.main(["-i", "--config", str(cfg_file), "--ini", str(ini)]) == 0
    assert "Asistente de inicio rápido" in capsys.readouterr().out

    # Invalid -> cancel cleanly
    monkeypatch.setattr("builtins.input", lambda _: "cancel")
    assert cli.main(["-i", "--config", str(cfg_file), "--ini", str(ini)]) == 0
    assert "Cancelado." in capsys.readouterr().out
