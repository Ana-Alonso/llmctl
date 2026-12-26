"""Portable background-process backend (Windows, containers, WSL, and POSIX fallback)."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import TextIO

from llmctl.config import AppConfig, ensure_available_server_ports
from llmctl.presets import ensure_ini
from llmctl.service.base import (
    ServiceActionResult,
    ServiceBackend,
    ServiceStatus,
    build_server_argv,
    build_web_proxy_argv,
    probe_api_status,
    tail_file,
)


def is_pid_alive(pid: int, *, sys_platform: str | None = None) -> bool:
    """Check whether *pid* is currently running on POSIX or Windows."""
    if pid <= 0:
        return False
    plat = sys.platform if sys_platform is None else sys_platform
    if plat == "win32":
        try:
            import ctypes

            windll = getattr(ctypes, "windll", None)
            if windll is None:
                return False
            kernel32 = windll.kernel32
            process_query_limited_info = 0x1000
            still_active = 259
            handle = kernel32.OpenProcess(process_query_limited_info, False, pid)
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return False
                return exit_code.value == still_active
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False

    # On Linux, a terminated but unreaped child (zombie) still responds to os.kill(pid, 0).
    stat_path = Path(f"/proc/{pid}/status")
    if stat_path.is_file():
        try:
            for line in stat_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if (line.startswith("State:") and "\tZ" in line) or line.startswith("State: Z"):
                    return False
        except OSError:
            pass
    return True


def _reap_if_child(pid: int) -> None:
    if hasattr(os, "waitpid") and hasattr(os, "WNOHANG"):
        with contextlib.suppress(ChildProcessError, OSError):
            os.waitpid(pid, os.WNOHANG)


def terminate_pid(pid: int, *, timeout: float = 5.0, sys_platform: str | None = None) -> bool:
    """Gracefully terminate *pid*, escalating to force-kill if needed."""
    plat = sys.platform if sys_platform is None else sys_platform
    if not is_pid_alive(pid, sys_platform=plat):
        return True

    if plat == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
        return not is_pid_alive(pid, sys_platform=plat)

    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        _reap_if_child(pid)
        return not is_pid_alive(pid, sys_platform=plat)

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _reap_if_child(pid)
        if not is_pid_alive(pid, sys_platform=plat):
            return True
        time.sleep(0.1)

    sigkill = getattr(signal, "SIGKILL", signal.SIGTERM)
    with contextlib.suppress(OSError):
        os.kill(pid, sigkill)
    time.sleep(0.1)
    _reap_if_child(pid)
    return not is_pid_alive(pid, sys_platform=plat)


class ProcessBackend(ServiceBackend):
    """Manage llama-server as a detached user process with PID file and log file."""

    name = "process"

    def __init__(self, config: AppConfig) -> None:
        super().__init__(config)

    @property
    def pid_file(self) -> Path:
        return self.config.state_dir / "llama-server.pid.json"

    @property
    def log_path(self) -> Path:
        return self.config.log_dir / "llama-server.log"

    def _read_pid_state(self) -> dict[str, object] | None:
        if not self.pid_file.is_file():
            return None
        try:
            data = json.loads(self.pid_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _active_pid(self) -> int | None:
        state = self._read_pid_state()
        if not state:
            return None
        raw_pid = state.get("pid")
        if not isinstance(raw_pid, int):
            return None
        if is_pid_alive(raw_pid, sys_platform=self.config.sys_platform):
            return raw_pid
        # llama-server died: clean up any orphaned web proxy before removing the PID file.
        raw_web_pid = state.get("web_pid")
        if (
            isinstance(raw_web_pid, int)
            and raw_web_pid > 0
            and is_pid_alive(raw_web_pid, sys_platform=self.config.sys_platform)
        ):
            terminate_pid(raw_web_pid, sys_platform=self.config.sys_platform)
        # Clean up stale PID file
        self.pid_file.unlink(missing_ok=True)
        return None

    def _write_pid_state(self, pid: int, argv: list[str], *, web_pid: int | None = None) -> None:
        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, object] = {
            "pid": pid,
            "argv": argv,
            "api_root": self.config.api_root,
            "log_path": str(self.log_path),
            "started_at": time.time(),
        }
        if web_pid is not None:
            payload["web_pid"] = web_pid
        from llmctl.fs_atomic import atomic_write_text

        atomic_write_text(self.pid_file, json.dumps(payload, indent=2) + "\n", mode=0o600)

    def _spawn_detached(self, argv: list[str], log_fh: TextIO) -> subprocess.Popen[bytes]:
        if self.config.sys_platform == "win32":
            create_new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            detached = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            return subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                close_fds=True,
                creationflags=create_new_group | detached,
            )
        spawn_env = None
        if argv:
            try:
                bin_dir = Path(argv[0]).resolve().parent
                if bin_dir.is_dir() and (
                    any(bin_dir.glob("*.so*")) or any(bin_dir.glob("*.dylib"))
                ):
                    spawn_env = dict(os.environ)
                    env_var = (
                        "DYLD_LIBRARY_PATH"
                        if self.config.sys_platform == "darwin"
                        else "LD_LIBRARY_PATH"
                    )
                    prev_ld = spawn_env.get(env_var, "")
                    spawn_env[env_var] = f"{bin_dir}:{prev_ld}" if prev_ld else str(bin_dir)
            except OSError:
                pass
        return subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            close_fds=True,
            start_new_session=True,
            env=spawn_env,
        )

    def start(self) -> ServiceActionResult:
        existing = self._active_pid()
        if existing is not None:
            return ServiceActionResult(
                ok=True,
                message=(
                    f"llama-server ya está en ejecución (PID {existing}, {self.config.api_root})."
                ),
                backend=self.name,
            )

        ensure_ini(self.config.models_ini)
        old_port = self.config.port
        reassigned_from: int | None = None
        try:
            changed_ports, _np, _nu = ensure_available_server_ports(self.config)
            if changed_ports:
                reassigned_from = old_port
        except OSError:
            pass
        try:
            argv = (
                build_server_argv(
                    self.config,
                    host_override="127.0.0.1",
                    port_override=self.config.web_upstream_port,
                )
                if self.config.web_proxy
                else build_server_argv(self.config)
            )
        except FileNotFoundError as exc:
            return ServiceActionResult(ok=False, message=str(exc), backend=self.name)

        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        proc: subprocess.Popen[bytes] | None = None
        web_pid: int | None = None
        try:
            with self.log_path.open("a", encoding="utf-8") as log_fh:
                proc = self._spawn_detached(argv, log_fh)
                if self.config.web_proxy:
                    web_proc = self._spawn_detached(build_web_proxy_argv(self.config), log_fh)
                    web_pid = web_proc.pid
        except OSError as exc:
            if proc is not None and proc.pid > 0:
                terminate_pid(proc.pid, sys_platform=self.config.sys_platform)
            return ServiceActionResult(
                ok=False,
                message=f"No se pudo lanzar llama-server: {exc}",
                backend=self.name,
            )

        self._write_pid_state(proc.pid, argv, web_pid=web_pid)
        port_note = (
            f" [puerto {reassigned_from} ocupado; reasignado a :{self.config.port}]"
            if reassigned_from is not None
            else ""
        )
        if web_pid is not None:
            return ServiceActionResult(
                ok=True,
                message=(
                    f"Web UI + proxy iniciado en {self.config.api_root} "
                    f"(web PID {web_pid}, llama-server PID {proc.pid} en "
                    f":{self.config.web_upstream_port}).{port_note}"
                ),
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message=(
                f"llama-server iniciado en segundo plano "
                f"(PID {proc.pid}, {self.config.api_root}).{port_note}"
            ),
            backend=self.name,
        )

    def stop(self) -> ServiceActionResult:
        state = self._read_pid_state() or {}
        raw_web_pid = state.get("web_pid")
        if isinstance(raw_web_pid, int) and raw_web_pid > 0:
            terminate_pid(raw_web_pid, sys_platform=self.config.sys_platform)

        pid = self._active_pid()
        if pid is None:
            self.pid_file.unlink(missing_ok=True)
            return ServiceActionResult(
                ok=True,
                message="llama-server ya estaba detenido.",
                backend=self.name,
            )

        stopped = terminate_pid(pid, sys_platform=self.config.sys_platform)
        self.pid_file.unlink(missing_ok=True)
        if not stopped:
            return ServiceActionResult(
                ok=False,
                message=f"No se pudo detener el proceso PID {pid}.",
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message=f"llama-server detenido (PID {pid}).",
            backend=self.name,
        )

    def restart(self) -> ServiceActionResult:
        stop_res = self.stop()
        if not stop_res.ok:
            return stop_res
        return self.start()

    def restart_llama_router(self) -> ServiceActionResult:
        """Restart ONLY the managed llama-server process, preserving any running llmctl-web."""
        state = self._read_pid_state() or {}
        raw_web_pid = state.get("web_pid")
        web_pid = raw_web_pid if isinstance(raw_web_pid, int) and raw_web_pid > 0 else None
        pid = self._active_pid()
        if pid is not None:
            terminate_pid(pid, sys_platform=self.config.sys_platform)
        ensure_ini(self.config.models_ini)
        try:
            argv = (
                build_server_argv(
                    self.config,
                    host_override="127.0.0.1",
                    port_override=self.config.web_upstream_port,
                )
                if self.config.web_proxy
                else build_server_argv(self.config)
            )
        except FileNotFoundError as exc:
            return ServiceActionResult(ok=False, message=str(exc), backend=self.name)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.log_path.open("a", encoding="utf-8") as log_fh:
                proc = self._spawn_detached(argv, log_fh)
        except OSError as exc:
            return ServiceActionResult(
                ok=False,
                message=f"No se pudo reiniciar llama-server: {exc}",
                backend=self.name,
            )
        self._write_pid_state(proc.pid, argv, web_pid=web_pid)
        return ServiceActionResult(
            ok=True,
            message=f"llama-server recargado (PID {proc.pid}).",
            backend=self.name,
        )

    def status(self) -> ServiceStatus:
        pid = self._active_pid()
        api_ok, models = probe_api_status(self.config)
        running = pid is not None
        if running:
            detail = f"activo (proceso gestionado PID {pid})"
        elif api_ok:
            detail = "endpoint accesible (proceso externo)"
        else:
            detail = "detenido (modo proceso)"
        return ServiceStatus(
            backend=self.name,
            running=running,
            api_reachable=api_ok,
            api_root=self.config.api_root,
            pid=pid,
            detail=detail,
            loaded_models=models,
        )

    def logs(self, *, follow: bool = True, lines: int = 50) -> int:
        return tail_file(self.log_path, lines=lines, follow=follow)

    def install(self) -> ServiceActionResult:
        self.config.state_dir.mkdir(parents=True, exist_ok=True)
        self.config.log_dir.mkdir(parents=True, exist_ok=True)
        ensure_ini(self.config.models_ini)
        return ServiceActionResult(
            ok=True,
            message=(
                f"Backend 'process' listo (estado: {self.pid_file}, logs: {self.log_path}). "
                "No requiere instalación de servicio del sistema."
            ),
            backend=self.name,
        )

    def uninstall(self) -> ServiceActionResult:
        res = self.stop()
        self.pid_file.unlink(missing_ok=True)
        return ServiceActionResult(
            ok=res.ok,
            message="Estado del backend 'process' limpiado.",
            backend=self.name,
        )

    def info(self) -> dict[str, object]:
        base = super().info()
        base["pid_file"] = str(self.pid_file)
        base["log_path"] = str(self.log_path)
        return base
