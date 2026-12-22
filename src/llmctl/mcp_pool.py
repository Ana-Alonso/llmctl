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


class _McpApplicationError(Exception):
    """JSON-RPC application-level error returned by a healthy MCP server (must not retry)."""


def _terminate_proc(proc: subprocess.Popen[bytes]) -> None:
    """Terminate *proc* and its POSIX process group cleanly (leaves stdout/stderr open for join)."""
    if proc.stdin is not None:
        with contextlib.suppress(OSError, ValueError):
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
        self._out_q: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=256)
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
                        try:
                            self._out_q.put_nowait(parsed)
                        except queue.Full:
                            with contextlib.suppress(queue.Empty):
                                self._out_q.get_nowait()
                            with contextlib.suppress(queue.Full):
                                self._out_q.put_nowait(parsed)
        except (OSError, ValueError):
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
        except (OSError, ValueError):
            pass

    def _send(self, payload: dict[str, Any]) -> None:
        stdin = self._proc.stdin
        if stdin is None or not self.alive:
            raise self._error_cls("Proceso MCP stdio cerrado inesperadamente.")
        try:
            stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            stdin.flush()
        except (OSError, ValueError) as exc:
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
                raise _McpApplicationError(str(msg["error"]))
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
        try:
            self._wait_id(req_id, timeout)
        except _McpApplicationError as exc:
            raise self._error_cls(str(exc)) from exc
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.last_used = time.monotonic()

    def call_actions(
        self, actions: list[tuple[str, dict[str, Any]]], *, timeout: float
    ) -> list[dict[str, Any]]:
        self.last_used = time.monotonic()
        results: list[dict[str, Any]] = []
        try:
            for method, params in actions:
                req_id = self._next_id
                self._next_id += 1
                self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
                results.append(self._wait_id(req_id, timeout))
        finally:
            self.last_used = time.monotonic()
        return results

    def close(self) -> None:
        _terminate_proc(self._proc)
        # Join reader threads before closing stdout/stderr to avoid ValueError on closed files.
        self._reader.join(timeout=0.5)
        self._err_reader.join(timeout=0.5)
        for stream in (self._proc.stdout, self._proc.stderr):
            if stream is not None:
                with contextlib.suppress(OSError, ValueError):
                    stream.close()


PoolKey = tuple[str, tuple[str, ...], tuple[tuple[str, str], ...]]


class StdioMcpPool:
    """Thread-safe pool of warm Stdio MCP sessions with idle TTL eviction."""

    def __init__(self, *, ttl_seconds: float = 120.0, max_sessions: int = 16) -> None:
        self.ttl_seconds = max(5.0, float(ttl_seconds))
        self.max_sessions = max(1, int(max_sessions))
        self._lock = threading.Lock()
        self._sessions: dict[PoolKey, _PooledStdioSession] = {}
        self._key_locks: dict[PoolKey, threading.Lock] = {}
        self._stop_reaper = threading.Event()
        self._reaper_thread: threading.Thread | None = None

    def _ensure_reaper_started(self) -> None:
        """Start a lightweight background reaper once any session is pooled."""
        if self._reaper_thread is not None and self._reaper_thread.is_alive():
            return
        self._stop_reaper.clear()
        interval = min(30.0, max(5.0, self.ttl_seconds / 2.0))

        def _loop() -> None:
            while not self._stop_reaper.wait(interval):
                self.evict_expired()
                with self._lock:
                    if not self._sessions:
                        return

        self._reaper_thread = threading.Thread(target=_loop, daemon=True)
        self._reaper_thread.start()

    def _get_key_lock(self, key: PoolKey) -> threading.Lock:
        with self._lock:
            kl = self._key_locks.get(key)
            if kl is None:
                kl = threading.Lock()
                self._key_locks[key] = kl
            return kl

    def evict_expired(self, *, now: float | None = None) -> int:
        """Close and remove idle sessions past `self.ttl_seconds` (never evicts in-flight)."""
        ts = time.monotonic() if now is None else now
        stale: list[_PooledStdioSession] = []
        with self._lock:
            for key in list(self._sessions):
                sess = self._sessions[key]
                if sess.lock.locked():
                    continue
                if not sess.alive or (ts - sess.last_used) >= self.ttl_seconds:
                    stale.append(self._sessions.pop(key))
                    self._key_locks.pop(key, None)
        for sess in stale:
            sess.close()
        return len(stale)

    def invalidate_server(self, server_id: str) -> int:
        """Close all pooled sessions belonging to *server_id*."""
        with self._lock:
            removed = [
                self._sessions.pop(key) for key in list(self._sessions) if key[0] == server_id
            ]
            for key in [k for k in self._key_locks if k[0] == server_id]:
                self._key_locks.pop(key, None)
        for sess in removed:
            sess.close()
        return len(removed)

    def close_all(self) -> int:
        """Shut down every pooled session and stop the background reaper cleanly."""
        self._stop_reaper.set()
        with self._lock:
            all_sess = list(self._sessions.values())
            self._sessions.clear()
            self._key_locks.clear()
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
        """Execute *actions* against a warm session (spawning/retrying once on transport crash)."""
        self.evict_expired()
        key: PoolKey = (server_id, tuple(argv), env_key)
        key_lock = self._get_key_lock(key)

        for attempt in range(2):
            dead_sess: _PooledStdioSession | None = None
            with self._lock:
                sess = self._sessions.get(key)
                if sess is not None and not sess.alive and not sess.lock.locked():
                    dead_sess = self._sessions.pop(key, None)
                    sess = None
            if dead_sess is not None:
                dead_sess.close()

            if sess is None:
                # Serialize cold-start per PoolKey without holding pool-global self._lock.
                with key_lock:
                    with self._lock:
                        sess = self._sessions.get(key)
                    if sess is None or not sess.alive:
                        if sess is not None:
                            with self._lock:
                                if self._sessions.get(key) is sess:
                                    self._sessions.pop(key, None)
                            sess.close()
                        try:
                            new_sess = _PooledStdioSession(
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
                            new_sess.initialize(timeout)
                        except Exception:
                            new_sess.close()
                            raise
                        evicted_lru: list[_PooledStdioSession] = []
                        with self._lock:
                            while len(self._sessions) >= self.max_sessions:
                                idle_keys = [
                                    (s.last_used, k)
                                    for k, s in self._sessions.items()
                                    if not s.lock.locked()
                                ]
                                if not idle_keys:
                                    break
                                idle_keys.sort(key=lambda item: item[0])
                                old_key = idle_keys[0][1]
                                evicted_lru.append(self._sessions.pop(old_key))
                                self._key_locks.pop(old_key, None)
                            self._sessions[key] = new_sess
                            self._ensure_reaper_started()
                        for old_s in evicted_lru:
                            old_s.close()
                        sess = new_sess

            with sess.lock:
                try:
                    return sess.call_actions(actions, timeout=timeout)
                except _McpApplicationError as app_exc:
                    # Valid JSON-RPC error from a healthy server: never kill or double-execute.
                    raise error_cls(str(app_exc)) from None
                except error_cls as exc:
                    with self._lock:
                        if self._sessions.get(key) is sess:
                            self._sessions.pop(key, None)
                    sess.close()
                    err_low = str(exc).lower()
                    is_timeout = "timeout" in err_low or "timed out" in err_low
                    if attempt == 0 and not is_timeout:
                        continue
                    raise
        raise error_cls("No se pudo ejecutar la sesión MCP stdio.")


_GLOBAL_STDIO_POOL = StdioMcpPool(ttl_seconds=120.0)
atexit.register(_GLOBAL_STDIO_POOL.close_all)


def get_stdio_mcp_pool() -> StdioMcpPool:
    """Return the process-wide Stdio MCP pool."""
    return _GLOBAL_STDIO_POOL
