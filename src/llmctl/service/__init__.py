"""Service backend factory and exports."""

from __future__ import annotations

from llmctl.config import AppConfig
from llmctl.service.base import ServiceActionResult, ServiceBackend, ServiceStatus
from llmctl.service.launchd import LaunchdBackend, is_launchd_available
from llmctl.service.process import ProcessBackend
from llmctl.service.remote import RemoteBackend
from llmctl.service.systemd import SystemdBackend, is_systemd_user_available


def select_backend(config: AppConfig) -> ServiceBackend:
    """Choose the right ServiceBackend from explicit config or automatic OS detection."""
    requested = config.backend.strip().lower()
    if requested == "remote" or (requested == "auto" and config.is_remote):
        return RemoteBackend(config)
    if requested == "systemd":
        return SystemdBackend(config)
    if requested == "launchd":
        return LaunchdBackend(config)
    if requested == "process":
        return ProcessBackend(config)

    # Auto-detection for local endpoints
    if config.sys_platform.startswith("linux") and is_systemd_user_available():
        return SystemdBackend(config)
    if config.sys_platform == "darwin" and is_launchd_available():
        return LaunchdBackend(config)
    return ProcessBackend(config)


__all__ = [
    "LaunchdBackend",
    "ProcessBackend",
    "RemoteBackend",
    "ServiceActionResult",
    "ServiceBackend",
    "ServiceStatus",
    "SystemdBackend",
    "select_backend",
]
