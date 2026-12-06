"""Terminal UI engine: ANSI colors, adaptive tables, spinners, arrow selectors, and editors."""

from __future__ import annotations

import contextlib
import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Generator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

from llmctl.i18n import tr

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    """Remove ANSI escape codes from *text*."""
    return ANSI_RE.sub("", text)


def visible_len(text: str) -> int:
    """Return display length of *text* ignoring ANSI escape sequences."""
    return len(strip_ansi(text))


def truncate_text(text: str, max_width: int, *, ellipsis: str = "...") -> str:
    """Truncate plain *text* cleanly if it exceeds *max_width*."""
    if max_width <= 0:
        return ""
    if visible_len(text) <= max_width:
        return text
    plain = strip_ansi(text)
    if max_width <= len(ellipsis):
        return plain[:max_width]
    return plain[: max_width - len(ellipsis)] + ellipsis


def supports_unicode(stream: TextIO | None = None) -> bool:
    """Return True when the output stream encoding supports UTF-8 box/icon glyphs."""
    if os.environ.get("TERM", "").lower() == "dumb":
        return False
    target = sys.stdout if stream is None else stream
    enc = (getattr(target, "encoding", None) or "").lower()
    return "utf" in enc


def terminal_width(default: int = 92) -> int:
    """Return current terminal column width safely across platforms."""
    try:
        cols = shutil.get_terminal_size((default, 24)).columns
        return max(40, cols)
    except OSError:
        return default


def suggest_closest(value: str, candidates: Sequence[str], *, limit: int = 3) -> list[str]:
    """Return fuzzy close matches for typo suggestions ('Did you mean?')."""
    if not value or not candidates:
        return []
    return difflib.get_close_matches(value, list(candidates), n=limit, cutoff=0.55)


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


@dataclass(frozen=True)
class SelectOption:
    """Single item presented in an interactive arrow-key selector."""

    label: str
    value: Any
    description: str = ""
    badge: str = ""


def read_key_blocking() -> str:
    """Read a single logical keypress ('UP', 'DOWN', 'ENTER', 'ESC', 'BACKSPACE', char)."""
    if sys.platform == "win32":
        import msvcrt

        ch = msvcrt.getwch()  # type: ignore[attr-defined]
        if ch in {"\x00", "\xe0"}:
            ext = msvcrt.getwch()  # type: ignore[attr-defined]
            if ext == "H":
                return "UP"
            if ext == "P":
                return "DOWN"
            return ""
        if ch in {"\r", "\n"}:
            return "ENTER"
        if ch == "\x1b":
            return "ESC"
        if ch == "\x03":
            raise KeyboardInterrupt
        if ch in {"\x08", "\x7f"}:
            return "BACKSPACE"
        return ch

    import select
    import termios
    import tty

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = os.read(fd, 1).decode("utf-8", errors="ignore")
        if ch == "\x03":
            raise KeyboardInterrupt
        if ch in {"\r", "\n"}:
            return "ENTER"
        if ch in {"\x7f", "\x08"}:
            return "BACKSPACE"
        if ch == "\x1b":
            ready, _, _ = select.select([fd], [], [], 0.04)
            if not ready:
                return "ESC"
            seq = os.read(fd, 2).decode("utf-8", errors="ignore")
            if seq == "[A":
                return "UP"
            if seq == "[B":
                return "DOWN"
            return "ESC"
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


def read_key_timeout(timeout: float) -> str | None:
    """Poll for a single keypress up to *timeout* seconds; return None if no key pressed."""
    if sys.platform == "win32":
        import msvcrt

        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            if msvcrt.kbhit():  # type: ignore[attr-defined]
                return read_key_blocking()
            time.sleep(0.05)
        return None

    import select
    import termios
    import tty

    try:
        fd = sys.stdin.fileno()
        old_settings = termios.tcgetattr(fd)
    except Exception:
        time.sleep(max(0.0, timeout))
        return None

    try:
        tty.setraw(fd)
        ready, _, _ = select.select([fd], [], [], max(0.0, timeout))
        if not ready:
            return None
        ch = os.read(fd, 1).decode("utf-8", errors="ignore")
        if ch == "\x03":
            raise KeyboardInterrupt
        if ch == "\x1b":
            return "ESC"
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


class Console:
    """Zero-dependency terminal presenter with adaptive tables, spinners, and selectors."""

    def __init__(
        self,
        *,
        json_mode: bool = False,
        color_mode: str = "auto",
        assume_yes: bool = False,
        quiet: bool = False,
        verbose: bool = False,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
    ) -> None:
        self.json_mode = json_mode
        self.assume_yes = assume_yes
        self.quiet = quiet
        self.verbose = verbose
        self.stdout = sys.stdout if stdout is None else stdout
        self.stderr = sys.stderr if stderr is None else stderr
        self.use_color = (not json_mode) and _should_use_color(color_mode, self.stdout)
        self.unicode = supports_unicode(self.stdout)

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

    def magenta(self, text: str) -> str:
        return self._style(text, "35")

    def badge(self, text: str, tone: str = "cyan") -> str:
        color_fn = {
            "green": self.green,
            "yellow": self.yellow,
            "red": self.red,
            "cyan": self.cyan,
            "dim": self.dim,
            "magenta": self.magenta,
        }.get(tone, self.cyan)
        return color_fn(f"[{text}]")

    def line(self, text: str = "") -> None:
        if self.quiet and not self.json_mode:
            return
        print(text, file=self.stdout)

    def raw_line(self, text: str) -> None:
        """Print unconditionally (even under --quiet) for machine-readable output."""
        print(text, file=self.stdout)

    def banner(
        self,
        version: str,
        subtitle: str = "",
        *,
        badges: Sequence[str] = (),
    ) -> None:
        """Render a crisp, color-aware ASCII/Unicode brand banner for interactive CLI views."""
        if self.quiet or self.json_mode:
            return
        if self.unicode:
            art = [
                "  ██╗     ██╗     ███╗   ███╗ ██████╗████████╗██╗     ",
                "  ██║     ██║     ████╗ ████║██╔════╝╚══██╔══╝██║     ",
                "  ██║     ██║     ██╔████╔██║██║        ██║   ██║     ",
                "  ██║     ██║     ██║╚██╔╝██║██║        ██║   ██║     ",
                "  ███████╗███████╗██║ ╚═╝ ██║╚██████╗   ██║   ███████╗",
                "  ╚══════╝╚══════╝╚═╝     ╚═╝ ╚═════╝   ╚═╝   ╚══════╝",
            ]
            width = max(len(ln) for ln in art) + 2
            top = f"╭{'─' * width}╮"
            bot = f"╰{'─' * width}╯"
            self.line(self.dim(top))
            for idx, ln in enumerate(art):
                styled = self.bold(self.cyan(ln)) if idx < 4 else self.bold(self.green(ln))
                self.line(f"{self.dim('│')} {styled} {self.dim('│')}")
            meta = f"  v{version}" + (f" · {subtitle}" if subtitle else "")
            if badges:
                meta += " · " + " · ".join(badges)
            if len(meta) > width - 2:
                meta = meta[: width - 3] + "…"
            pad = " " * max(0, width - 2 - len(meta))
            self.line(f"{self.dim('│')} {self.dim(meta)}{pad} {self.dim('│')}")
            self.line(self.dim(bot))
        else:
            art_ascii = [
                "  _ _                _   _ ",
                " | | |_ __ ___   ___| |_| |",
                " | | | '_ ` _ \\ / __| __| |",
                " | | | | | | | | (__| |_| |",
                " |_|_|_| |_| |_|\\___|\\__|_|",
            ]
            for ln in art_ascii:
                self.line(self.bold(self.cyan(ln)))
            meta = f"  llmctl v{version}" + (f" - {subtitle}" if subtitle else "")
            self.line(self.dim(meta))
        self.line("")

    def header(self, title: str) -> None:
        if self.quiet:
            return
        rule = "─" if self.unicode else "-"
        prefix = "▸ " if self.unicode else ""
        bar = rule * min(max(len(title) + 4, 24), terminal_width() - 2)
        self.line(self.bold(self.cyan(f"{prefix}{title}")))
        self.line(self.dim(bar))

    def ok(self, message: str) -> None:
        if self.quiet:
            return
        icon = "✓" if self.unicode else "[OK]"
        self.line(f"  {self.green(icon)} {message}")

    def info(self, message: str) -> None:
        if self.quiet:
            return
        icon = "i" if self.unicode else "[INFO]"
        self.line(f"  {self.cyan(icon)} {message}")

    def warn(self, message: str) -> None:
        icon = "!" if self.unicode else "[AVISO]"
        self.raw_line(f"  {self.yellow(icon)} {message}")

    def error(self, message: str) -> None:
        icon = "✗" if self.unicode else "[ERROR]"
        prefix = self.red(icon) if self.use_color else icon
        print(f"{prefix} {message}", file=self.stderr)

    def hint(self, message: str) -> None:
        if self.quiet:
            return
        print(f"  {self.dim(message)}", file=self.stderr)

    def debug(self, message: str) -> None:
        if not self.verbose or self.json_mode:
            return
        print(self.dim(f"[debug] {message}"), file=self.stderr)

    def emit_json(self, data: Any) -> None:
        print(json.dumps(data, ensure_ascii=False, indent=2), file=self.stdout)

    def print_table(self, headers: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
        if not rows or self.quiet:
            return
        ncols = len(headers)
        widths = [visible_len(h) for h in headers]
        for row in rows:
            for idx in range(min(ncols, len(row))):
                widths[idx] = max(widths[idx], visible_len(row[idx]))

        # Fit cleanly within terminal width by shrinking the widest column if needed
        max_total = terminal_width()
        gap = 2
        total_w = sum(widths) + gap * (ncols - 1)
        if total_w > max_total and ncols > 1:
            overflow = total_w - max_total
            widest_idx = max(range(ncols), key=lambda i: widths[i])
            widths[widest_idx] = max(12, widths[widest_idx] - overflow)

        def _pad(cell: str, width: int) -> str:
            vlen = visible_len(cell)
            if vlen > width:
                ell = "…" if self.unicode else "..."
                cell = truncate_text(cell, width, ellipsis=ell)
                vlen = visible_len(cell)
            return cell + (" " * max(0, width - vlen))

        header_line = (" " * gap).join(_pad(h, widths[i]) for i, h in enumerate(headers))
        rule_ch = "─" if self.unicode else "-"
        sep_line = (" " * gap).join(rule_ch * widths[i] for i in range(ncols))
        self.line(self.bold(header_line))
        self.line(self.dim(sep_line))
        for row in rows:
            padded = [_pad(row[i] if i < len(row) else "", widths[i]) for i in range(ncols)]
            self.line((" " * gap).join(padded))

    def is_interactive(self) -> bool:
        return hasattr(sys.stdin, "isatty") and sys.stdin.isatty()

    def _can_use_raw_tty(self) -> bool:
        return (
            self.is_interactive()
            and hasattr(self.stdout, "isatty")
            and self.stdout.isatty()
            and not self.json_mode
            and not self.quiet
        )

    @contextlib.contextmanager
    def spinner(self, label: str) -> Generator[None, None, None]:
        """Animated progress spinner with live elapsed seconds (no-op in JSON/non-TTY)."""
        if not self._can_use_raw_tty():
            if not self.json_mode and not self.quiet:
                self.line(f"  {label}")
            yield
            return

        stop = threading.Event()
        t0 = time.monotonic()
        frames = (
            ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
            if self.unicode
            else ("|", "/", "-", "\\")
        )

        def _run() -> None:
            idx = 0
            while not stop.is_set():
                elapsed = time.monotonic() - t0
                frame = self.cyan(frames[idx % len(frames)])
                idx += 1
                self.stdout.write(f"\r  {frame} {label} {self.dim(f'{elapsed:.1f}s')}")
                self.stdout.flush()
                stop.wait(0.1)

        worker = threading.Thread(target=_run, daemon=True)
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join(timeout=0.5)
            clear_w = min(terminal_width() - 1, len(label) + 24)
            self.stdout.write("\r" + (" " * clear_w) + "\r")
            self.stdout.flush()

    def select(
        self,
        title: str,
        options: Sequence[SelectOption],
        *,
        allow_filter: bool = True,
        default_index: int = 0,
    ) -> Any | None:
        """Interactive arrow-key selector with live filtering; falls back to numbered input."""
        if not options:
            return None

        if not self._can_use_raw_tty():
            return self._select_fallback(title, options)

        return self._select_interactive(
            title, options, allow_filter=allow_filter, default_index=default_index
        )

    def _select_fallback(self, title: str, options: Sequence[SelectOption]) -> Any | None:
        self.header(title)
        for idx, opt in enumerate(options, 1):
            extra = f"  {opt.badge}" if opt.badge else ""
            desc = f" — {opt.description}" if opt.description else ""
            self.line(f"  [{idx:2d}] {opt.label}{extra}{desc}")
        raw = self.prompt(
            tr(
                "\nElige una opción (número, vacío para cancelar)",
                "\nChoose an option (number, blank to cancel)",
            )
        )
        if not raw:
            return None
        try:
            choice = int(raw) - 1
            if 0 <= choice < len(options):
                return options[choice].value
        except ValueError:
            pass
        return None

    def _select_interactive(
        self,
        title: str,
        options: Sequence[SelectOption],
        *,
        allow_filter: bool,
        default_index: int,
    ) -> Any | None:
        query = ""
        cursor = max(0, min(default_index, len(options) - 1))
        page_size = 12
        last_lines = 0
        arrow = "\u276f" if self.unicode else ">"

        def _filtered() -> list[SelectOption]:
            if not query:
                return list(options)
            q = query.lower()
            return [
                opt
                for opt in options
                if q in opt.label.lower()
                or q in opt.description.lower()
                or q in strip_ansi(opt.badge).lower()
            ]

        def _render(items: list[SelectOption]) -> int:
            nonlocal cursor
            cursor = max(0, min(cursor, len(items) - 1)) if items else 0

            lines: list[str] = [self.bold(self.cyan(title))]
            hint_parts = [
                tr("↑/↓ mover", "↑/↓ move"),
                tr("Enter elegir", "Enter select"),
                tr("Esc cancelar", "Esc cancel"),
            ]
            if allow_filter:
                hint_parts.insert(1, tr("escribe para filtrar", "type to filter"))
            lines.append(self.dim("  " + " · ".join(hint_parts)))
            if allow_filter and query:
                lines.append(f"  {self.yellow(tr('Filtro:', 'Filter:'))} {query}")

            if not items:
                lines.append(self.dim(tr("  (Sin coincidencias)", "  (No matches)")))
            else:
                start = max(0, cursor - page_size // 2)
                end = min(len(items), start + page_size)
                start = max(0, end - page_size)
                max_w = terminal_width() - 4
                for idx in range(start, end):
                    opt = items[idx]
                    badge_s = f" {opt.badge}" if opt.badge else ""
                    desc_s = f"  {self.dim(opt.description)}" if opt.description else ""
                    row_text = f"{opt.label}{badge_s}{desc_s}"
                    if visible_len(row_text) > max_w:
                        row_text = truncate_text(
                            f"{opt.label} {opt.badge} {opt.description}".strip(), max_w
                        )
                    if idx == cursor:
                        lines.append(f"  {self.cyan(arrow)} {self.bold(row_text)}")
                    else:
                        lines.append(f"    {row_text}")
                if len(items) > page_size:
                    lines.append(self.dim(f"  ({cursor + 1}/{len(items)})"))

            if last_lines > 0:
                self.stdout.write(f"\033[{last_lines}A\033[J")
            self.stdout.write("\n".join(lines) + "\n")
            self.stdout.flush()
            return len(lines)

        try:
            self.stdout.write("\033[?25l")
            self.stdout.flush()
            while True:
                items = _filtered()
                last_lines = _render(items)
                key = read_key_blocking()
                if key == "UP":
                    if items:
                        cursor = (cursor - 1) % len(items)
                elif key == "DOWN":
                    if items:
                        cursor = (cursor + 1) % len(items)
                elif key == "ENTER":
                    return items[cursor].value if items else None
                elif key == "ESC":
                    return None
                elif key == "BACKSPACE":
                    if allow_filter and query:
                        query = query[:-1]
                        cursor = 0
                elif key == "q" and not query and not allow_filter:
                    return None
                elif allow_filter and len(key) == 1 and key.isprintable():
                    query += key
                    cursor = 0
        except KeyboardInterrupt:
            return None
        finally:
            if last_lines > 0:
                self.stdout.write(f"\033[{last_lines}A\033[J")
            self.stdout.write("\033[?25h")
            self.stdout.flush()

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
