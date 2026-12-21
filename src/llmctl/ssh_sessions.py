"""Inspect and close open SSH connections and tunnels (`llmctl ssh`).

Zero external dependencies: relies on POSIX `ps` on Linux/macOS and PowerShell
`Get-CimInstance Win32_Process` on Windows, with strict safety checks so only
verified SSH processes can be terminated and the caller's own active SSH
session is protected unless ``force=True``.
"""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# OpenSSH client options that consume a following argument token.
_SSH_OPTS_WITH_ARG: frozenset[str] = frozenset(
    {
        "-B",
        "-b",
        "-c",
        "-D",
        "-E",
        "-e",
        "-F",
        "-I",
        "-i",
        "-J",
        "-L",
        "-l",
        "-m",
        "-O",
        "-o",
        "-p",
        "-Q",
        "-R",
        "-S",
        "-W",
        "-w",
        "-M",  # autossh monitor port (harmless to check separately)
    }
)

_SSH_CLIENT_BINS: frozenset[str] = frozenset({"ssh", "ssh.exe", "autossh"})


@dataclass
class SshConnection:
    """Represents an active SSH tunnel, outgoing client, or incoming user session."""

    pid: int
    ppid: int
    user: str
    kind: str  # "bridge" (-R) | "tunnel" (-L/-D) | "client" | "incoming"
    target: str
    forwards: list[str] = field(default_factory=list)
    elapsed: str = "-"
    command: str = ""
    is_current_session: bool = False

    @property
    def is_tunnel(self) -> bool:
        return self.kind in {"bridge", "tunnel"}

    def to_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "ppid": self.ppid,
            "user": self.user,
            "kind": self.kind,
            "target": self.target,
            "forwards": list(self.forwards),
            "elapsed": self.elapsed,
            "command": self.command,
            "is_tunnel": self.is_tunnel,
            "is_current_session": self.is_current_session,
        }


def _safe_split_cmd(command: str) -> list[str]:
    posix = os.name != "nt"
    try:
        parts = shlex.split(command, posix=posix)
    except ValueError:
        return command.split()
    if not posix:
        # Non-POSIX mode keeps surrounding quotes but preserves Windows backslashes.
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return parts


def _parse_ssh_client_args(tokens: Sequence[str]) -> tuple[str, list[str], str]:
    """Parse an outgoing `ssh` / `autossh` command line into (kind, forwards, target)."""
    forwards: list[str] = []
    user_override = ""
    port_override = ""
    target = ""
    idx = 1
    n = len(tokens)
    while idx < n:
        tok = tokens[idx]
        if tok == "--":
            if idx + 1 < n:
                target = tokens[idx + 1]
            break
        if tok in {"-L", "-R", "-D"} and idx + 1 < n:
            forwards.append(f"{tok} {tokens[idx + 1]}")
            idx += 2
            continue
        if len(tok) > 2 and tok[:2] in {"-L", "-R", "-D"}:
            forwards.append(f"{tok[:2]} {tok[2:]}")
            idx += 1
            continue
        if tok == "-l" and idx + 1 < n:
            user_override = tokens[idx + 1]
            idx += 2
            continue
        if tok == "-p" and idx + 1 < n:
            port_override = tokens[idx + 1]
            idx += 2
            continue
        if tok in _SSH_OPTS_WITH_ARG and idx + 1 < n:
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        target = tok
        break

    if target and user_override and "@" not in target:
        target = f"{user_override}@{target}"
    if target and port_override and port_override != "22":
        target = f"{target} (:{port_override})"

    has_reverse = any(f.startswith("-R ") for f in forwards)
    has_forward = any(f.startswith(("-L ", "-D ")) for f in forwards)
    if has_reverse:
        kind = "bridge"
    elif has_forward:
        kind = "tunnel"
    else:
        kind = "client"
    return kind, forwards, target or "-"


def classify_ssh_command(args_str: str) -> tuple[str, list[str], str] | None:
    """Return ``(kind, forwards, target)`` if *args_str* is an active SSH connection, else None."""
    clean = args_str.strip()
    if not clean:
        return None

    # Incoming OpenSSH user sessions: "sshd: user@pts/0", "sshd-session: user@notty"
    if clean.startswith(("sshd:", "sshd-session:")):
        detail = clean.split(":", 1)[1].strip()
        # Ignore master listener ("sshd: /usr/sbin/sshd ...") and privilege-separation helpers
        if (
            not detail
            or detail.startswith("/")
            or detail.endswith(("[priv]", "[net]", "[accepted]", "[rexec]"))
        ):
            return None
        if "@" in detail:
            return ("incoming", [], detail)
        return None

    tokens = _safe_split_cmd(clean)
    if not tokens:
        return None
    exe = Path(tokens[0]).name.lower()
    if exe not in _SSH_CLIENT_BINS:
        return None
    # Ignore quick version/help probes
    if any(t in {"-V", "--version", "-?"} for t in tokens[1:]):
        return None
    return _parse_ssh_client_args(tokens)


def _current_ancestor_pids(parent_map: dict[int, int] | None = None) -> set[int]:
    """Collect the chain of ancestor PIDs of the current process to guard against self-kill."""
    ancestors: set[int] = set()
    cur = os.getpid()
    seen: set[int] = set()
    while cur > 1 and cur not in seen:
        seen.add(cur)
        ancestors.add(cur)
        nxt: int | None = None
        if parent_map is not None:
            nxt = parent_map.get(cur)
        elif sys.platform.startswith("linux"):
            with contextlib.suppress(Exception):
                stat_txt = Path(f"/proc/{cur}/stat").read_text(encoding="utf-8", errors="replace")
                # Format: "<pid> (<comm>) <state> <ppid> ..."
                rparen = stat_txt.rfind(")")
                if rparen != -1:
                    fields = stat_txt[rparen + 2 :].split()
                    if len(fields) >= 2:
                        nxt = int(fields[1])
        if nxt is None or nxt <= 0 or nxt == cur:
            break
        cur = nxt
    return ancestors


def parse_ps_ssh_lines(
    lines: Sequence[str],
    *,
    ancestor_pids: set[int] | None = None,
    include_incoming: bool = True,
    tunnels_only: bool = False,
) -> list[SshConnection]:
    """Parse `ps -eo pid=,ppid=,user=,etime=,args=` output into `SshConnection` objects."""
    rows_raw: list[tuple[int, int, str, str, str]] = []
    parent_map: dict[int, int] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 4)
        if len(parts) < 5:
            continue
        try:
            pid = int(parts[0])
            ppid = int(parts[1])
        except ValueError:
            continue
        user, elapsed, cmd = parts[2], parts[3], parts[4]
        parent_map[pid] = ppid
        rows_raw.append((pid, ppid, user, elapsed, cmd))

    anc = ancestor_pids if ancestor_pids is not None else _current_ancestor_pids(parent_map)
    results: list[SshConnection] = []
    for pid, ppid, user, elapsed, cmd in rows_raw:
        classified = classify_ssh_command(cmd)
        if classified is None:
            continue
        kind, forwards, target = classified
        if kind == "incoming" and not include_incoming:
            continue
        if tunnels_only and kind not in {"bridge", "tunnel"}:
            continue
        results.append(
            SshConnection(
                pid=pid,
                ppid=ppid,
                user=user,
                kind=kind,
                target=target,
                forwards=forwards,
                elapsed=elapsed,
                command=cmd,
                is_current_session=(pid in anc),
            )
        )
    # Sort: tunnels/bridges first, then clients, then incoming, ordered by PID
    order = {"bridge": 0, "tunnel": 1, "client": 2, "incoming": 3}
    results.sort(key=lambda c: (order.get(c.kind, 9), c.pid))
    return results


def _list_ssh_windows(
    *,
    include_incoming: bool = True,
    tunnels_only: bool = False,
) -> list[SshConnection]:
    ps_script = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -match '^ssh' } | "
        "Select-Object ProcessId,ParentProcessId,CommandLine | "
        "ConvertTo-Json -Compress"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    raw = (res.stdout or "").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except ValueError:
        return []
    items = [parsed] if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
    conns: list[SshConnection] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        cmd = str(item.get("CommandLine") or "").strip()
        classified = classify_ssh_command(cmd)
        if classified is None:
            continue
        kind, forwards, target = classified
        if kind == "incoming" and not include_incoming:
            continue
        if tunnels_only and kind not in {"bridge", "tunnel"}:
            continue
        with contextlib.suppress(ValueError, TypeError):
            conns.append(
                SshConnection(
                    pid=int(item["ProcessId"]),
                    ppid=int(item.get("ParentProcessId") or 0),
                    user=os.environ.get("USERNAME", "-"),
                    kind=kind,
                    target=target,
                    forwards=forwards,
                    elapsed="-",
                    command=cmd,
                    is_current_session=False,
                )
            )
    return conns


def list_ssh_connections(
    *,
    include_incoming: bool = True,
    tunnels_only: bool = False,
) -> list[SshConnection]:
    """List currently active SSH tunnels, clients, and incoming SSH sessions."""
    if sys.platform == "win32":
        return _list_ssh_windows(include_incoming=include_incoming, tunnels_only=tunnels_only)
    try:
        res = subprocess.run(
            ["ps", "-eo", "pid=,ppid=,user=,etime=,args="],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if res.returncode != 0:
        return []
    stdout_txt = getattr(res, "stdout", "") or ""
    return parse_ps_ssh_lines(
        stdout_txt.splitlines(),
        include_incoming=include_incoming,
        tunnels_only=tunnels_only,
    )


def match_ssh_connections(
    refs: Sequence[str],
    connections: Sequence[SshConnection],
) -> tuple[list[SshConnection], list[str]]:
    """Resolve user-supplied PIDs or target substrings against *connections*."""
    matched: list[SshConnection] = []
    seen_pids: set[int] = set()
    unmatched: list[str] = []
    by_pid = {c.pid: c for c in connections}

    for ref in refs:
        clean = ref.strip()
        if not clean:
            continue
        found_any = False
        if clean.isdigit():
            pid = int(clean)
            if pid in by_pid:
                if pid not in seen_pids:
                    matched.append(by_pid[pid])
                    seen_pids.add(pid)
                found_any = True
        else:
            needle = clean.lower()
            for conn in connections:
                hay = f"{conn.target} {' '.join(conn.forwards)} {conn.command} {conn.kind}".lower()
                if needle in hay:
                    if conn.pid not in seen_pids:
                        matched.append(conn)
                        seen_pids.add(conn.pid)
                    found_any = True
        if not found_any:
            unmatched.append(clean)
    return matched, unmatched


def _is_pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def close_ssh_connection(
    pid: int,
    *,
    force: bool = False,
    connections: Sequence[SshConnection] | None = None,
) -> dict[str, Any]:
    """Safely terminate a verified active SSH connection by PID."""
    active = list(connections) if connections is not None else list_ssh_connections()
    target = next((c for c in active if c.pid == int(pid)), None)
    if target is None:
        return {
            "ok": False,
            "pid": int(pid),
            "error": (
                f"El PID {pid} no corresponde a ninguna conexión SSH activa "
                "(por seguridad solo se cierran procesos SSH verificados)."
            ),
        }

    if target.is_current_session and not force:
        return {
            "ok": False,
            "pid": target.pid,
            "target": target.target,
            "protected": True,
            "error": (
                f"El PID {target.pid} ({target.target}) es tu sesión SSH actual. "
                "Usa --force si realmente quieres cerrarla."
            ),
        }

    if sys.platform == "win32":
        cmd = ["taskkill", "/PID", str(target.pid), "/T"]
        if force:
            cmd.append("/F")
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=5)
        if res.returncode != 0:
            return {
                "ok": False,
                "pid": target.pid,
                "target": target.target,
                "error": (res.stderr or res.stdout or "taskkill falló").strip(),
            }
        return {"ok": True, "pid": target.pid, "target": target.target, "kind": target.kind}

    try:
        os.kill(target.pid, signal.SIGTERM)
    except ProcessLookupError:
        return {
            "ok": True,
            "pid": target.pid,
            "target": target.target,
            "kind": target.kind,
            "already_closed": True,
        }
    except PermissionError:
        return {
            "ok": False,
            "pid": target.pid,
            "target": target.target,
            "error": (
                f"Sin permisos para cerrar el PID {target.pid} (propietario: {target.user}). "
                "Prueba con sudo o cierra la sesión desde su usuario."
            ),
        }

    # Wait briefly for clean shutdown; escalate to SIGKILL only if force=True
    deadline = time.monotonic() + 1.2
    while time.monotonic() < deadline:
        if not _is_pid_alive(target.pid):
            break
        time.sleep(0.08)

    if _is_pid_alive(target.pid):
        if force:
            kill_sig = getattr(signal, "SIGKILL", signal.SIGTERM)
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(target.pid, kill_sig)
        else:
            return {
                "ok": False,
                "pid": target.pid,
                "target": target.target,
                "error": (
                    f"El proceso SSH {target.pid} no terminó con SIGTERM; reintenta con --force."
                ),
            }

    return {"ok": True, "pid": target.pid, "target": target.target, "kind": target.kind}
