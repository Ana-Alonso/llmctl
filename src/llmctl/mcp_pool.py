"""Persistent TTL process pool for Stdio MCP servers.

Reuses warm `initialize`d stdio MCP child processes across turns instead of cold-starting
`npx`/`uvx` on every tool call, while cleanly reaping idle processes after *ttl_seconds*
and tearing down all process groups on interpreter exit (`atexit`).
"""

from __future__ import annotations

import atexit
import contextlib
import json
import os
import queue
import signal
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from llmctl import __version__


def _terminate_proc(proc: subprocess.Popen[bytes]) -> None:
    """Terminate *proc* and its POSIX process group cleanly."""
    if proc.stdin is not None:
        with contextlib.suppress(OSError):
            proc.stdin.close()
    if (
        os.name != "nt"
        and isinstance(getattr(proc, "pid", None), int)
        and hasattr(os, "killpg")
        and hasattr(signal, "SIGTERM")
    ):
        with contextlib.suppress(OSError):
            os.killpg(int(proc.pid), signal.SIGTERM)
    with contextlib.suppress(OSError):
        proc.terminate()
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        if (
            os.name != "nt"
            and isinstance(getattr(proc, "pid", None), int)
            and hasattr(os, "killpg")
            and hasattr(signal, "SIGKILL")
        ):
            with contextlib.suppress(OSError):
                os.killpg(int(proc.pid), signal.SIGKILL)
        with contextlib.suppress(OSError):
            proc.kill()
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            proc.wait(timeout=1.5)
    except OSError:
        pass
    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            with contextlib.suppress(OSError):
                stream.close()


class _PooledStdioSession:
    """Single warm, serialized JSON-RPC 2.0 stdio MCP process."""

    def __init__(
        self,
        argv: list[str],
        env: dict[str, str],
        *,
        protocol_version: str,
        error_cls: type[Exception],
    ) -> None:
        self._argv = list(argv)
        self._env = dict(env)
        self._protocol_version = protocol_version
        self._error_cls = error_cls
        self.lock = threading.Lock()
        self.last_used = time.monotonic()
        self._next_id = 1
        self._out_q: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._stderr_lines: deque[str] = deque(maxlen=64)
        self._proc = subprocess.Popen(
            self._argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self._env,
            start_new_session=(os.name != "nt"),
        )
        self._reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._err_reader = threading.Thread(target=self._read_stderr, daemon=True)
        self._reader.start()
        self._err_reader.start()

    @property
    def alive(self) -> bool:
        return self._proc.poll() is None

    def _read_stdout(self) -> None:
        stdout = self._proc.stdout
        if stdout is None:
            self._out_q.put(None)
            return
        try:
            for raw_line in stdout:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("{"):
                    continue
                with contextlib.suppress(json.JSONDecodeError):
                    parsed = json.loads(line)
                    if isinstance(parsed, dict):
                        self._out_q.put(parsed)
        except OSError:
            pass
        finally:
            self._out_q.put(None)

    def _read_stderr(self) -> None:
        stderr = self._proc.stderr
        if stderr is None:
            return
        try:
            for raw_line in stderr:
                text = raw_line.decode("utf-8", errors="replace").strip()
                if text:
                    self._stderr_lines.append(text)
        except OSError:
            pass

    def _send(self, payload: dict[str, Any]) -> None:
        stdin = self._proc.stdin
        if stdin is None or not self.alive:
            raise self._error_cls("Proceso MCP stdio cerrado inesperadamente.")
        try:
            stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            stdin.flush()
        except OSError as exc:
            err_tail = " ".join(self._stderr_lines)[-200:]
            raise self._error_cls(
                f"Error escribiendo a MCP stdio: {exc} {err_tail}".strip()
            ) from exc

    def _wait_id(self, expected_id: int, timeout: float) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise self._error_cls("Tiempo de espera agotado esperando respuesta MCP stdio.")
            try:
                msg = self._out_q.get(timeout=min(rem, 0.25))
            except queue.Empty:
                if not self.alive and self._out_q.empty():
                    err_tail = " ".join(self._stderr_lines)[-200:]
                    raise self._error_cls(
                        f"Proceso MCP stdio terminado. {err_tail}".strip()
                    ) from None
                continue
            if msg is None:
                err_tail = " ".join(self._stderr_lines)[-200:]
                raise self._error_cls(f"EOF en proceso MCP stdio. {err_tail}".strip())
            if msg.get("id") != expected_id:
                continue
            if "error" in msg:
                raise self._error_cls(str(msg["error"]))
            res = msg.get("result")
            return res if isinstance(res, dict) else {}

    def initialize(self, timeout: float) -> None:
        req_id = self._next_id
        self._next_id += 1
        self._send(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": self._protocol_version,
                    "capabilities": {},
                    "clientInfo": {"name": "llmctl", "version": __version__},
                },
            }
        )
        self._wait_id(req_id, timeout)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.last_used = time.monotonic()

    def call_actions(
        self, actions: list[tuple[str, dict[str, Any]]], *, timeout: float
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for method, params in actions:
            req_id = self._next_id
            self._next_id += 1
            self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
            results.append(self._wait_id(req_id, timeout))
        self.last_used = time.monotonic()
        return results

    def close(self) -> None:
        _terminate_proc(self._proc)
        self._reader.join(timeout=0.5)
        self._err_reader.join(timeout=0.5)


PoolKey = tuple[str, tuple[str, ...], tuple[tuple[str, str], ...]]


class StdioMcpPool:
    """Thread-safe pool of warm Stdio MCP sessions with idle TTL eviction."""

    def __init__(self, *, ttl_seconds: float = 120.0) -> None:
        self.ttl_seconds = max(5.0, float(ttl_seconds))
        self._lock = threading.Lock()
        self._sessions: dict[PoolKey, _PooledStdioSession] = {}

    def evict_expired(self, *, now: float | None = None) -> int:
        """Close and remove sessions idle longer than `self.ttl_seconds`."""
        ts = time.monotonic() if now is None else now
        stale: list[_PooledStdioSession] = []
        with self._lock:
            for key in list(self._sessions):
                sess = self._sessions[key]
                if not sess.alive or (ts - sess.last_used) >= self.ttl_seconds:
                    stale.append(self._sessions.pop(key))
        for sess in stale:
            sess.close()
        return len(stale)

    def invalidate_server(self, server_id: str) -> int:
        """Close all pooled sessions belonging to *server_id*."""
        with self._lock:
            removed = [
                self._sessions.pop(key) for key in list(self._sessions) if key[0] == server_id
            ]
        for sess in removed:
            sess.close()
        return len(removed)

    def close_all(self) -> int:
        """Shut down every pooled session cleanly."""
        with self._lock:
            all_sess = list(self._sessions.values())
            self._sessions.clear()
        for sess in all_sess:
            sess.close()
        return len(all_sess)

    def run_actions(
        self,
        *,
        server_id: str,
        argv: list[str],
        env: dict[str, str],
        env_key: tuple[tuple[str, str], ...],
        actions: list[tuple[str, dict[str, Any]]],
        timeout: float,
        protocol_version: str,
        error_cls: type[Exception],
        on_spawn_error: Callable[[OSError], Exception] | None = None,
    ) -> list[dict[str, Any]]:
        """Execute *actions* against a warm session (spawning/retrying once if needed)."""
        self.evict_expired()
        key: PoolKey = (server_id, tuple(argv), env_key)

        for attempt in range(2):
            with self._lock:
                sess = self._sessions.get(key)
                if sess is not None and not sess.alive:
                    self._sessions.pop(key, None)
                    sess.close()
                    sess = None
                if sess is None:
                    try:
                        sess = _PooledStdioSession(
                            argv,
                            env,
                            protocol_version=protocol_version,
                            error_cls=error_cls,
                        )
                    except OSError as exc:
                        if on_spawn_error is not None:
                            raise on_spawn_error(exc) from exc
                        raise error_cls(str(exc)) from exc
                    try:
                        sess.initialize(timeout)
                    except Exception:
                        sess.close()
                        raise
                    self._sessions[key] = sess

            with sess.lock:
                try:
                    return sess.call_actions(actions, timeout=timeout)
                except error_cls:
                    with self._lock:
                        if self._sessions.get(key) is sess:
                            self._sessions.pop(key, None)
                    sess.close()
                    if attempt == 0:
                        continue
                    raise
        raise error_cls("No se pudo ejecutar la sesión MCP stdio.")


_GLOBAL_STDIO_POOL = StdioMcpPool(ttl_seconds=120.0)
atexit.register(_GLOBAL_STDIO_POOL.close_all)


def get_stdio_mcp_pool() -> StdioMcpPool:
    """Return the process-wide Stdio MCP pool."""
    return _GLOBAL_STDIO_POOL
