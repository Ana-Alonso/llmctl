"""macOS launchd LaunchAgent service backend."""

from __future__ import annotations

import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

from llmctl.config import AppConfig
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

LAUNCHD_LABEL = "io.github.ana-alonso.llmctl.llama-server"
LAUNCHD_WEB_LABEL = "io.github.ana-alonso.llmctl.web"


def is_launchd_available() -> bool:
    """Return True on macOS when launchctl is present."""
    return sys.platform == "darwin" and bool(shutil.which("launchctl"))


class LaunchdBackend(ServiceBackend):
    """Manage llama-server as a per-user macOS LaunchAgent."""

    name = "launchd"

    def __init__(self, config: AppConfig, *, agents_dir: Path | None = None) -> None:
        super().__init__(config)
        self.agents_dir = (
            agents_dir if agents_dir is not None else Path.home() / "Library" / "LaunchAgents"
        )

    @property
    def plist_path(self) -> Path:
        return self.agents_dir / f"{LAUNCHD_LABEL}.plist"

    @property
    def web_plist_path(self) -> Path:
        return self.agents_dir / f"{LAUNCHD_WEB_LABEL}.plist"

    @property
    def log_path(self) -> Path:
        return self.config.log_dir / "llama-server.log"

    @property
    def domain_target(self) -> str:
        uid = os.getuid() if hasattr(os, "getuid") else 501
        return f"gui/{uid}"

    @property
    def service_target(self) -> str:
        return f"{self.domain_target}/{LAUNCHD_LABEL}"

    @property
    def web_service_target(self) -> str:
        return f"{self.domain_target}/{LAUNCHD_WEB_LABEL}"

    def build_plist_dict(self) -> dict[str, object]:
        argv = (
            build_server_argv(
                self.config,
                host_override="127.0.0.1",
                port_override=self.config.web_upstream_port,
            )
            if self.config.web_proxy
            else build_server_argv(self.config)
        )
        plist: dict[str, object] = {
            "Label": LAUNCHD_LABEL,
            "ProgramArguments": argv,
            "RunAtLoad": self.config.web_proxy,
            "KeepAlive": {"SuccessfulExit": False},
            "StandardOutPath": str(self.log_path),
            "StandardErrorPath": str(self.log_path),
            "WorkingDirectory": str(Path.home()),
        }
        if argv:
            bin_dir = Path(argv[0]).parent
            if bin_dir.is_dir() and any(bin_dir.glob("*.dylib")):
                plist["EnvironmentVariables"] = {"DYLD_LIBRARY_PATH": str(bin_dir)}
        return plist

    def build_web_plist_dict(self) -> dict[str, object]:
        user_home = Path.home()
        path_parts = [
            str(user_home / ".local" / "bin"),
            str(user_home / ".cargo" / "bin"),
            "/opt/homebrew/bin",
            "/usr/local/bin",
            "/usr/bin",
            "/bin",
            "/usr/sbin",
            "/sbin",
        ]
        return {
            "Label": LAUNCHD_WEB_LABEL,
            "ProgramArguments": build_web_proxy_argv(self.config),
            "EnvironmentVariables": {"PATH": ":".join(dict.fromkeys(path_parts))},
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "StandardOutPath": str(self.log_path),
            "StandardErrorPath": str(self.log_path),
            "WorkingDirectory": str(user_home),
        }

    def _run_launchctl(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["launchctl", *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def install(self) -> ServiceActionResult:
        ensure_ini(self.config.models_ini)
        try:
            payload = self.build_plist_dict()
        except FileNotFoundError as exc:
            return ServiceActionResult(ok=False, message=str(exc), backend=self.name)

        self.agents_dir.mkdir(parents=True, exist_ok=True)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.plist_path.write_bytes(plistlib.dumps(payload, fmt=plistlib.FMT_XML))
        if self.config.web_proxy:
            self.web_plist_path.write_bytes(
                plistlib.dumps(self.build_web_plist_dict(), fmt=plistlib.FMT_XML)
            )
            return ServiceActionResult(
                ok=True,
                message=(
                    f"LaunchAgents instalados: {self.plist_path} + {self.web_plist_path} "
                    f"(Web UI + proxy en :{self.config.port})."
                ),
                backend=self.name,
            )
        elif self.web_plist_path.exists():
            self._run_launchctl("bootout", self.web_service_target)
            self.web_plist_path.unlink(missing_ok=True)
        return ServiceActionResult(
            ok=True,
            message=f"LaunchAgent instalado en {self.plist_path}.",
            backend=self.name,
        )

    def uninstall(self) -> ServiceActionResult:
        self._run_launchctl("bootout", self.web_service_target)
        self._run_launchctl("bootout", self.service_target)
        removed = False
        if self.web_plist_path.exists():
            self.web_plist_path.unlink()
            removed = True
        if self.plist_path.exists():
            self.plist_path.unlink()
            removed = True
        if removed:
            return ServiceActionResult(
                ok=True,
                message=f"LaunchAgent eliminado ({self.plist_path}).",
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message="No había LaunchAgent instalado.",
            backend=self.name,
        )

    def start(self) -> ServiceActionResult:
        if not self.plist_path.exists() or (
            self.config.web_proxy and not self.web_plist_path.exists()
        ):
            installed = self.install()
            if not installed.ok:
                return installed
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        proc = self._run_launchctl("bootstrap", self.domain_target, str(self.plist_path))
        if proc.returncode != 0:
            kick = self._run_launchctl("kickstart", "-k", self.service_target)
            if kick.returncode != 0:
                return ServiceActionResult(
                    ok=False,
                    message=kick.stderr.strip() or proc.stderr.strip() or "Falló launchctl start.",
                    backend=self.name,
                )
        elif not self.config.web_proxy:
            # With RunAtLoad=False, bootstrap registers the job without launching it immediately.
            kick = self._run_launchctl("kickstart", "-k", self.service_target)
            if kick.returncode != 0:
                return ServiceActionResult(
                    ok=False,
                    message=kick.stderr.strip() or "Falló launchctl kickstart.",
                    backend=self.name,
                )
        if self.config.web_proxy:
            wproc = self._run_launchctl("bootstrap", self.domain_target, str(self.web_plist_path))
            if wproc.returncode != 0:
                wkick = self._run_launchctl("kickstart", "-k", self.web_service_target)
                if wkick.returncode != 0:
                    return ServiceActionResult(
                        ok=False,
                        message=(
                            wkick.stderr.strip()
                            or wproc.stderr.strip()
                            or "Falló launchctl start para llmctl-web."
                        ),
                        backend=self.name,
                    )
            return ServiceActionResult(
                ok=True,
                message=f"Web UI + proxy activo en {self.config.api_root} (launchd).",
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message=f"llama-server activo en {self.config.api_root} (launchd).",
            backend=self.name,
        )

    def stop(self) -> ServiceActionResult:
        if self.config.web_proxy or self.web_plist_path.exists():
            self._run_launchctl("bootout", self.web_service_target)
        proc = self._run_launchctl("bootout", self.service_target)
        if proc.returncode != 0 and "Could not find service" not in proc.stderr:
            return ServiceActionResult(
                ok=False,
                message=proc.stderr.strip() or "No se pudo detener el LaunchAgent.",
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message="llama-server detenido (launchd).",
            backend=self.name,
        )

    def restart(self) -> ServiceActionResult:
        if not self.plist_path.exists() or (
            self.config.web_proxy and not self.web_plist_path.exists()
        ):
            return self.start()
        proc = self._run_launchctl("kickstart", "-k", self.service_target)
        if proc.returncode != 0:
            self.stop()
            return self.start()
        if self.config.web_proxy and self.web_plist_path.exists():
            wkick = self._run_launchctl("kickstart", "-k", self.web_service_target)
            if wkick.returncode != 0:
                # Web agent not loaded (or plist changed): reload it from disk.
                self._run_launchctl("bootout", self.web_service_target)
                wproc = self._run_launchctl(
                    "bootstrap", self.domain_target, str(self.web_plist_path)
                )
                if wproc.returncode != 0:
                    return ServiceActionResult(
                        ok=False,
                        message=wproc.stderr.strip()
                        or "No se pudo reiniciar llmctl-web (launchd).",
                        backend=self.name,
                    )
        return ServiceActionResult(
            ok=True,
            message=f"llama-server reiniciado en {self.config.api_root} (launchd).",
            backend=self.name,
        )

    def restart_llama_router(self) -> ServiceActionResult:
        """Restart ONLY the llama-server LaunchAgent without touching llmctl-web."""
        if not self.plist_path.exists():
            return ServiceActionResult(
                ok=False,
                message="LaunchAgent llama-server no instalado.",
                backend=self.name,
            )
        proc = self._run_launchctl("kickstart", "-k", self.service_target)
        if proc.returncode != 0:
            return ServiceActionResult(
                ok=False,
                message=proc.stderr.strip() or "No se pudo reiniciar llama-server (launchd).",
                backend=self.name,
            )
        return ServiceActionResult(
            ok=True,
            message="llama-server recargado con los presets actualizados de models.ini (launchd).",
            backend=self.name,
        )

    def status(self) -> ServiceStatus:
        proc = self._run_launchctl("print", self.service_target)
        running = False
        pid: int | None = None
        if proc.returncode == 0:
            match_pid = re.search(r"\bpid\s*=\s*(\d+)", proc.stdout)
            if match_pid:
                pid = int(match_pid.group(1))
                running = pid > 0
            elif "state = running" in proc.stdout:
                running = True

        api_ok, models = probe_api_status(self.config)
        return ServiceStatus(
            backend=self.name,
            running=running,
            api_reachable=api_ok,
            api_root=self.config.api_root,
            pid=pid,
            detail="activo (launchd)" if running else "detenido (launchd)",
            loaded_models=models,
        )

    def logs(self, *, follow: bool = True, lines: int = 50) -> int:
        return tail_file(self.log_path, lines=lines, follow=follow)

    def info(self) -> dict[str, object]:
        base = super().info()
        base["plist_path"] = str(self.plist_path)
        base["log_path"] = str(self.log_path)
        return base
