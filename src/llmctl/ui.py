"""Terminal UI helpers: portable ANSI colors, JSON output, prompts, and editors."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO


def _enable_windows_ansi() -> bool:
    """Best-effort enable ANSI virtual terminal processing on Windows consoles."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return False
        kernel32 = windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        enable_vt = 0x0004
        return bool(kernel32.SetConsoleMode(handle, mode.value | enable_vt))
    except Exception:
        return False


def _should_use_color(color_mode: str, stream: TextIO) -> bool:
    if color_mode == "never" or os.environ.get("NO_COLOR") is not None:
        return False
    if color_mode == "always" or os.environ.get("FORCE_COLOR"):
        return _enable_windows_ansi()
    if not hasattr(stream, "isatty") or not stream.isatty():
        return False
    return _enable_windows_ansi()


class Console:
    """Zero-dependency terminal presenter with JSON, color, and TTY-safe prompts."""

    def __init__(
        self,
        *,
        json_mode: bool = False,
        color_mode: str = "auto",
        assume_yes: bool = False,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
    ) -> None:
        self.json_mode = json_mode
        self.assume_yes = assume_yes
        self.stdout = sys.stdout if stdout is None else stdout
        self.stderr = sys.stderr if stderr is None else stderr
        self.use_color = (not json_mode) and _should_use_color(color_mode, self.stdout)

    def _style(self, text: str, code: str) -> str:
        if not self.use_color:
            return text
        return f"\033[{code}m{text}\033[0m"

    def bold(self, text: str) -> str:
        return self._style(text, "1")

    def dim(self, text: str) -> str:
        return self._style(text, "2")

    def green(self, text: str) -> str:
        return self._style(text, "32")

    def yellow(self, text: str) -> str:
        return self._style(text, "33")

    def red(self, text: str) -> str:
        return self._style(text, "31")

    def cyan(self, text: str) -> str:
        return self._style(text, "36")

    def line(self, text: str = "") -> None:
        print(text, file=self.stdout)

    def header(self, title: str) -> None:
        self.line(self.bold(f"=== {title} ==="))

    def ok(self, message: str) -> None:
        self.line(f"  {self.green('[OK]')} {message}")

    def info(self, message: str) -> None:
        self.line(f"  {self.cyan('[INFO]')} {message}")

    def warn(self, message: str) -> None:
        self.line(f"  {self.yellow('[AVISO]')} {message}")

    def error(self, message: str) -> None:
        prefix = self.red("[ERROR]") if self.use_color else "[ERROR]"
        print(f"{prefix} {message}", file=self.stderr)

    def emit_json(self, data: Any) -> None:
        print(json.dumps(data, ensure_ascii=False, indent=2), file=self.stdout)

    def print_table(self, headers: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
        if not rows:
            return
        widths = [len(h) for h in headers]
        for row in rows:
            for idx, cell in enumerate(row):
                if idx < len(widths):
                    widths[idx] = max(widths[idx], len(cell))
        fmt = "  ".join(f"{{:<{w}}}" for w in widths)
        self.line(self.bold(fmt.format(*headers)))
        self.line(self.dim("  ".join("-" * w for w in widths)))
        for row in rows:
            padded = [row[i] if i < len(row) else "" for i in range(len(headers))]
            self.line(fmt.format(*padded))

    def is_interactive(self) -> bool:
        return hasattr(sys.stdin, "isatty") and sys.stdin.isatty()

    def confirm(self, question: str, *, default: bool = False) -> bool:
        if self.assume_yes:
            return True
        if not self.is_interactive():
            self.error("No hay terminal interactiva para confirmar la operación. Usa '--yes'.")
            return False
        suffix = "[S/n]" if default else "[s/N]"
        try:
            answer = input(f"{question} {suffix}: ").strip().lower()
        except EOFError:
            return default
        if not answer:
            return default
        return answer in {"s", "si", "sí", "y", "yes"}

    def prompt(self, question: str, *, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        try:
            value = input(f"{question}{suffix}: ").strip()
        except EOFError:
            return default
        return value or default


def resolve_editor(configured: str = "", *, sys_platform: str | None = None) -> list[str] | None:
    """Resolve an interactive text editor command across Linux, macOS, and Windows."""
    plat = sys.platform if sys_platform is None else sys_platform
    candidates = [
        configured.strip(),
        os.environ.get("VISUAL", "").strip(),
        os.environ.get("EDITOR", "").strip(),
    ]
    for raw in candidates:
        if not raw:
            continue
        parts = shlex.split(raw, posix=(plat != "win32"))
        if parts and shutil.which(parts[0]):
            return parts

    fallbacks = (
        [["notepad"], ["code", "--wait"]]
        if plat == "win32"
        else ([["nano"], ["vi"], ["open", "-t"]] if plat == "darwin" else [["nano"], ["vi"]])
    )
    for cmd in fallbacks:
        if shutil.which(cmd[0]):
            return cmd
    return None


def open_in_editor(
    path: Path,
    *,
    configured_editor: str = "",
    console: Console | None = None,
    sys_platform: str | None = None,
) -> int:
    """Open *path* in the resolved editor, or print its contents if none is available."""
    cmd = resolve_editor(configured_editor, sys_platform=sys_platform)
    if not cmd:
        if console:
            console.warn(f"No hay editor interactivo disponible. Archivo: {path}")
            if path.is_file():
                console.line(path.read_text(encoding="utf-8", errors="replace"))
        return 0
    result = subprocess.run([*cmd, str(path)], check=False)
    return result.returncode
