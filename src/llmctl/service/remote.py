"""Remote HTTP-only service backend for managing a llama-server on another machine."""

from __future__ import annotations

import sys

from llmctl.service.base import (
    ServiceActionResult,
    ServiceBackend,
    ServiceStatus,
    probe_api_status,
    try_api_unload,
)


class RemoteBackend(ServiceBackend):
    """Client-only backend when targeting a remote llama-server via LLMCTL_API_URL."""

    name = "remote"

    def _unsupported(self, action: str) -> ServiceActionResult:
        return ServiceActionResult(
            ok=False,
            message=(
                f"La acción '{action}' no está disponible en modo remoto ({self.config.api_root}). "
                "Gestiona el ciclo de vida en el host del servidor."
            ),
            backend=self.name,
        )

    def start(self) -> ServiceActionResult:
        return self._unsupported("start")

    def stop(self) -> ServiceActionResult:
        return self._unsupported("stop")

    def restart(self) -> ServiceActionResult:
        return self._unsupported("restart")

    def install(self) -> ServiceActionResult:
        return self._unsupported("service install")

    def uninstall(self) -> ServiceActionResult:
        return self._unsupported("service uninstall")

    def status(self) -> ServiceStatus:
        api_ok, models = probe_api_status(self.config)
        return ServiceStatus(
            backend=self.name,
            running=api_ok,
            api_reachable=api_ok,
            api_root=self.config.api_root,
            pid=None,
            detail=(
                f"endpoint remoto accesible ({self.config.api_root})"
                if api_ok
                else f"endpoint remoto no accesible ({self.config.api_root})"
            ),
            loaded_models=models,
        )

    def logs(self, *, follow: bool = True, lines: int = 50) -> int:
        print(
            f"Los logs locales no están disponibles en modo remoto ({self.config.api_root}).",
            file=sys.stderr,
        )
        return 1

    def free_vram(self) -> ServiceActionResult:
        ok, msg = try_api_unload(self.config)
        if ok:
            return ServiceActionResult(ok=True, message=msg, backend=self.name)
        return ServiceActionResult(
            ok=False,
            message=(
                f"No se pudo descargar el modelo vía API en el servidor remoto "
                f"({self.config.api_root}): {msg}"
            ),
            backend=self.name,
        )
