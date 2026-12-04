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
    probe_api_status,
    tail_file,
)

LAUNCHD_LABEL = "io.github.ana-alonso.llmctl.llama-server"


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
    def log_path(self) -> Path:
        return self.config.log_dir / "llama-server.log"

    @property
    def domain_target(self) -> str:
        uid = os.getuid() if hasattr(os, "getuid") else 501
        return f"gui/{uid}"

    @property
    def service_target(self) -> str:
        return f"{self.domain_target}/{LAUNCHD_LABEL}"

    def build_plist_dict(self) -> dict[str, object]:
        argv = build_server_argv(self.config)
        return {
            "Label": LAUNCHD_LABEL,
            "ProgramArguments": argv,
            "RunAtLoad": False,
            "KeepAlive": {"SuccessfulExit": False},
            "StandardOutPath": str(self.log_path),
            "StandardErrorPath": str(self.log_path),
            "WorkingDirectory": str(Path.home()),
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
        return ServiceActionResult(
            ok=True,
            message=f"LaunchAgent instalado en {self.plist_path}.",
            backend=self.name,
        )

    def uninstall(self) -> ServiceActionResult:
        self._run_launchctl("bootout", self.service_target)
        if self.plist_path.exists():
            self.plist_path.unlink()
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
        if not self.plist_path.exists():
            installed = self.install()
            if not installed.ok:
                return installed
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        proc = self._run_launchctl("bootstrap", self.domain_target, str(self.plist_path))
        if proc.returncode != 0:
            # Already bootstrapped: kickstart it instead
            kick = self._run_launchctl("kickstart", "-k", self.service_target)
            if kick.returncode != 0:
                return ServiceActionResult(
                    ok=False,
                    message=kick.stderr.strip() or proc.stderr.strip() or "Falló launchctl start.",
                    backend=self.name,
                )
        return ServiceActionResult(
            ok=True,
            message=f"llama-server activo en {self.config.api_root} (launchd).",
            backend=self.name,
        )

    def stop(self) -> ServiceActionResult:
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
        if not self.plist_path.exists():
            return self.start()
        proc = self._run_launchctl("kickstart", "-k", self.service_target)
        if proc.returncode != 0:
            self.stop()
            return self.start()
        return ServiceActionResult(
            ok=True,
            message=f"llama-server reiniciado en {self.config.api_root} (launchd).",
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
