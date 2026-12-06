"""Linux systemd --user service backend."""

from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

from llmctl.config import AppConfig
from llmctl.presets import ensure_ini
from llmctl.service.base import (
    ServiceActionResult,
    ServiceBackend,
    ServiceStatus,
    build_server_argv,
    build_web_proxy_argv,
    is_in_container,
    probe_api_status,
)

UNIT_NAME = "llama-server.service"
WEB_UNIT_NAME = "llmctl-web.service"


def _systemd_quote(arg: str) -> str:
    if not arg or any(ch.isspace() or ch in {'"', "'", "\\", "$", "%"} for ch in arg):
        escaped = arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
        return f'"{escaped}"'
    return arg


def is_systemd_user_available() -> bool:
    """Return True when systemd --user is present and responsive on the host."""
    if is_in_container() or not shutil.which("systemctl"):
        return False
    try:
        proc = subprocess.run(
            ["systemctl", "--user", "list-units", "--no-pager"],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class SystemdBackend(ServiceBackend):
    """Manage llama-server as a systemd --user unit on Linux."""

    name = "systemd"

    def __init__(self, config: AppConfig, *, unit_dir: Path | None = None) -> None:
        super().__init__(config)
        self.unit_dir = (
            unit_dir if unit_dir is not None else Path.home() / ".config" / "systemd" / "user"
        )

    @property
    def unit_path(self) -> Path:
        return self.unit_dir / UNIT_NAME

    @property
    def web_unit_path(self) -> Path:
        return self.unit_dir / WEB_UNIT_NAME

    def _existing_exec_argv(self) -> list[str] | None:
        if not self.unit_path.is_file():
            return None
        try:
            text = self.unit_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("ExecStart="):
                raw = stripped[len("ExecStart=") :].strip().replace("%%", "%")
                try:
                    parts = shlex.split(raw)
                except ValueError:
                    return None
                if parts and Path(parts[0]).is_file():
                    return parts
        return None

    @staticmethod
    def _replace_port_in_argv(argv: list[str], port: int) -> list[str]:
        out: list[str] = []
        i = 0
        replaced = False
        while i < len(argv):
            tok = argv[i]
            if tok == "--port" and i + 1 < len(argv):
                out.extend(["--port", str(port)])
                replaced = True
                i += 2
                continue
            if tok.startswith("--port="):
                out.extend(["--port", str(port)])
                replaced = True
                i += 1
                continue
            out.append(tok)
            i += 1
        if not replaced:
            out.extend(["--port", str(port)])
        return out

    def render_unit(self) -> str:
        target_port = self.config.web_upstream_port if self.config.web_proxy else self.config.port
        existing = self._existing_exec_argv()
        if (
            existing
            and self.config.web_proxy
            and (
                self.config.server_binary is None or Path(existing[0]) == self.config.server_binary
            )
        ):
            argv = self._replace_port_in_argv(existing, target_port)
        else:
            argv = build_server_argv(self.config, port_override=target_port)
        exec_start = " ".join(_systemd_quote(part) for part in argv)
        return (
            "[Unit]\n"
            "Description=llama.cpp Local Router Server (managed by llmctl)\n"
            "After=network.target\n\n"
            "[Service]\n"
            "Type=simple\n"
            f"ExecStart={exec_start}\n"
            "Restart=on-failure\n"
            "RestartSec=5\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )

    def render_web_unit(self) -> str:
        argv = build_web_proxy_argv(self.config)
        exec_start = " ".join(_systemd_quote(part) for part in argv)
        return (
            "[Unit]\n"
            "Description=llmctl Web UI & Deep Research Proxy (managed by llmctl)\n"
            "After=network.target llama-server.service\n"
            "Requires=llama-server.service\n\n"
            "[Service]\n"
            "Type=simple\n"
            f"ExecStart={exec_start}\n"
            "Restart=on-failure\n"
            "RestartSec=3\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )

    def _run_systemctl(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["systemctl", "--user", *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def install(self) -> ServiceActionResult:
        ensure_ini(self.config.models_ini)
        try:
            content = self.render_unit()
        except FileNotFoundError as exc:
            return ServiceActionResult(ok=False, message=str(exc), backend=self.name)

        self.unit_dir.mkdir(parents=True, exist_ok=True)
        self.unit_path.write_text(content, encoding="utf-8")
        if self.config.web_proxy:
            self.web_unit_path.write_text(self.render_web_unit(), encoding="utf-8")
        elif self.web_unit_path.exists():
            self._run_systemctl("disable", "--now", "llmctl-web")
            self.web_unit_path.unlink(missing_ok=True)

        proc = self._run_systemctl("daemon-reload")
        if proc.returncode != 0:
            err = proc.stderr.strip()
            return ServiceActionResult(
                ok=False,
                message=f"Unit escrita en {self.unit_path}, pero falló daemon-reload: {err}",
                backend=self.name,
            )
        if self.config.web_proxy:
            self._run_systemctl("enable", "llama-server", "llmctl-web")
            return ServiceActionResult(
                ok=True,
                message=(
                    f"Servicios systemd instalados y habilitados: {self.unit_path} "
                    f"(:{self.config.web_upstream_port}) + {self.web_unit_path} "
                    f"(Web UI + proxy en :{self.config.port})."
                ),
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message=f"Servicio systemd instalado en {self.unit_path}.",
            backend=self.name,
        )

    def uninstall(self) -> ServiceActionResult:
        self._run_systemctl("disable", "--now", "llmctl-web")
        self._run_systemctl("disable", "--now", "llama-server")
        removed = False
        if self.web_unit_path.exists():
            self.web_unit_path.unlink()
            removed = True
        if self.unit_path.exists():
            self.unit_path.unlink()
            removed = True
        if removed:
            self._run_systemctl("daemon-reload")
            return ServiceActionResult(
                ok=True,
                message=f"Servicio systemd eliminado ({self.unit_path}).",
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message="No había unit systemd instalada en el usuario.",
            backend=self.name,
        )

    def start(self) -> ServiceActionResult:
        if not self.unit_path.exists() or (
            self.config.web_proxy and not self.web_unit_path.exists()
        ):
            installed = self.install()
            if not installed.ok:
                return installed
        proc = self._run_systemctl("start", "llama-server")
        if proc.returncode != 0:
            return ServiceActionResult(
                ok=False,
                message=proc.stderr.strip() or "No se pudo iniciar llama-server vía systemd.",
                backend=self.name,
            )
        if self.config.web_proxy:
            wproc = self._run_systemctl("start", "llmctl-web")
            if wproc.returncode != 0:
                return ServiceActionResult(
                    ok=False,
                    message=wproc.stderr.strip() or "No se pudo iniciar llmctl-web vía systemd.",
                    backend=self.name,
                )
            return ServiceActionResult(
                ok=True,
                message=(
                    f"Web UI + proxy activo en {self.config.api_root} "
                    f"(llama-server interno en :{self.config.web_upstream_port}, systemd --user)."
                ),
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message=f"llama-server activo en {self.config.api_root} (systemd --user).",
            backend=self.name,
        )

    def stop(self) -> ServiceActionResult:
        if self.config.web_proxy or self.web_unit_path.exists():
            self._run_systemctl("stop", "llmctl-web")
        proc = self._run_systemctl("stop", "llama-server")
        if proc.returncode != 0:
            return ServiceActionResult(
                ok=False,
                message=proc.stderr.strip() or "No se pudo detener llama-server.",
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message="llama-server detenido (VRAM libre).",
            backend=self.name,
        )

    def restart(self) -> ServiceActionResult:
        if not self.unit_path.exists() or (
            self.config.web_proxy and not self.web_unit_path.exists()
        ):
            return self.start()
        proc = self._run_systemctl("restart", "llama-server")
        if proc.returncode != 0:
            return ServiceActionResult(
                ok=False,
                message=proc.stderr.strip() or "No se pudo reiniciar llama-server.",
                backend=self.name,
            )
        if self.config.web_proxy:
            if not self.web_unit_path.exists():
                self.install()
            wproc = self._run_systemctl("restart", "llmctl-web")
            if wproc.returncode != 0:
                return ServiceActionResult(
                    ok=False,
                    message=wproc.stderr.strip() or "No se pudo reiniciar llmctl-web.",
                    backend=self.name,
                )
            return ServiceActionResult(
                ok=True,
                message=(
                    f"Web UI + proxy reiniciado en {self.config.api_root} "
                    f"(llama-server interno en :{self.config.web_upstream_port}, systemd --user)."
                ),
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message=f"llama-server reiniciado en {self.config.api_root} (systemd --user).",
            backend=self.name,
        )

    def status(self) -> ServiceStatus:
        active_proc = self._run_systemctl("is-active", "llama-server")
        is_running = active_proc.returncode == 0
        pid: int | None = None
        if is_running:
            pid_proc = self._run_systemctl("show", "-p", "MainPID", "--value", "llama-server")
            raw_pid = pid_proc.stdout.strip()
            if raw_pid.isdigit() and int(raw_pid) > 0:
                pid = int(raw_pid)

        web_running = False
        if self.config.web_proxy or self.web_unit_path.exists():
            web_running = self._run_systemctl("is-active", "llmctl-web").returncode == 0

        api_ok, models = probe_api_status(self.config)
        if is_running and self.config.web_proxy:
            web_tag = "Web UI+proxy ON" if web_running else "Web UI+proxy OFF"
            detail = f"activo (systemd --user, {web_tag})"
        elif is_running:
            detail = "activo (systemd --user)"
        else:
            detail = f"inactivo ({active_proc.stdout.strip() or 'stopped'})"
        return ServiceStatus(
            backend=self.name,
            running=is_running,
            api_reachable=api_ok,
            api_root=self.config.api_root,
            pid=pid,
            detail=detail,
            loaded_models=models,
        )

    def logs(self, *, follow: bool = True, lines: int = 50) -> int:
        if not shutil.which("journalctl"):
            return 1
        cmd = ["journalctl", "--user", "-u", "llama-server"]
        if self.config.web_proxy or self.web_unit_path.exists():
            cmd.extend(["-u", "llmctl-web"])
        cmd.extend(["-n", str(lines), "--no-pager"])
        if follow:
            cmd.append("-f")
        try:
            return subprocess.run(cmd, check=False).returncode
        except KeyboardInterrupt:
            return 0

    def info(self) -> dict[str, object]:
        base = super().info()
        base["unit_path"] = str(self.unit_path)
        base["unit_installed"] = self.unit_path.exists()
        base["web_proxy"] = self.config.web_proxy
        base["web_unit_path"] = str(self.web_unit_path)
        base["web_unit_installed"] = self.web_unit_path.exists()
        return base
