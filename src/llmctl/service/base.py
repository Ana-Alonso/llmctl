"""Base service backend abstraction, API helpers, and portable log tailing."""

from __future__ import annotations

import sys
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, TextIO

from llmctl.config import AppConfig
from llmctl.http_client import HttpError, check_json_endpoint, request_json
from llmctl.i18n import tr
from llmctl.troubleshoot import simplify_error_message


@dataclass
class ServiceStatus:
    """Normalized status of llama-server across backends."""

    backend: str
    running: bool
    api_reachable: bool
    api_root: str
    pid: int | None = None
    detail: str = ""
    loaded_models: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class ServiceActionResult:
    """Result returned by lifecycle actions (start/stop/restart/install/free)."""

    ok: bool
    message: str
    backend: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def is_in_container() -> bool:
    """Detect common container runtimes (Docker, Podman, Kubernetes, LXC)."""
    if Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        return True
    cgroup = Path("/proc/1/cgroup")
    if cgroup.is_file():
        try:
            text = cgroup.read_text(encoding="utf-8", errors="ignore").lower()
            if any(tok in text for tok in ("docker", "podman", "kubepods", "containerd", "lxc")):
                return True
        except OSError:
            pass
    return False


def build_server_argv(
    config: AppConfig,
    *,
    port_override: int | None = None,
    host_override: str | None = None,
) -> list[str]:
    """Construct the argv list to launch llama-server in router mode."""
    if not config.server_binary:
        raise FileNotFoundError(
            "No se encontró el binario 'llama-server'. Ejecuta 'llmctl server install' para "
            "descargarlo automáticamente, o configúralo en PATH, LLMCTL_SERVER_BIN o "
            "[server].binary en config.toml."
        )
    target_host = (host_override or "").strip() or config.host
    target_port = port_override if port_override is not None else config.port
    argv = [
        str(config.server_binary),
        "--models-preset",
        str(config.models_ini),
        "--models-max",
        str(config.models_max),
        "--host",
        target_host,
        "--port",
        str(target_port),
    ]
    if config.api_key:
        argv.extend(["--api-key", config.api_key])
    argv.extend(config.extra_args)
    return argv


def build_web_proxy_argv(config: AppConfig) -> list[str]:
    """Construct the argv list to run `llmctl web --proxy` in front of llama-server."""
    bind_host = config.homelab_bind_host if config.homelab_enabled else config.host
    upstream = f"http://127.0.0.1:{config.web_upstream_port}"
    return [
        sys.executable,
        "-m",
        "llmctl",
        "--config",
        str(config.config_file),
        "--ini",
        str(config.models_ini),
        "web",
        "--proxy",
        "--no-open",
        "--host",
        bind_host,
        "--port",
        str(config.port),
        "--upstream",
        upstream,
    ]


def list_router_models(
    config: AppConfig, *, timeout: float = 3.0
) -> tuple[bool, list[dict[str, str]]]:
    """Query router /models (falling back to /v1/models) and return model status entries."""
    reachable, payload = check_json_endpoint(
        config.router_models_url, token=config.api_key, timeout=timeout
    )
    if reachable and isinstance(payload, dict) and isinstance(payload.get("data"), list):
        rows: list[dict[str, str]] = []
        for item in payload["data"]:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            status_obj = item.get("status")
            status_val = (
                str(
                    status_obj.get("value") if isinstance(status_obj, dict) else status_obj or ""
                ).strip()
                or "unknown"
            )
            rows.append(
                {
                    "id": str(item["id"]),
                    "status": status_val,
                    "owned_by": str(item.get("owned_by") or "llama.cpp"),
                }
            )
        return True, rows

    v1_ok, v1_payload = check_json_endpoint(
        config.models_url, token=config.api_key, timeout=timeout
    )
    if v1_ok and isinstance(v1_payload, dict) and isinstance(v1_payload.get("data"), list):
        rows = [
            {
                "id": str(item["id"]),
                "status": "available",
                "owned_by": str(item.get("owned_by") or "llama.cpp"),
            }
            for item in v1_payload["data"]
            if isinstance(item, dict) and item.get("id")
        ]
        return True, rows
    return False, []


def probe_api_status(config: AppConfig, *, timeout: float = 2.0) -> tuple[bool, list[str]]:
    """Check whether llama-server HTTP API responds and list any reported models."""
    reachable, payload = check_json_endpoint(
        config.models_url, token=config.api_key, timeout=timeout
    )
    if reachable and isinstance(payload, dict):
        data = payload.get("data")
        models = (
            [str(entry["id"]) for entry in data if isinstance(entry, dict) and entry.get("id")]
            if isinstance(data, list)
            else []
        )
        return True, models

    health_ok, _ = check_json_endpoint(config.health_url, token=config.api_key, timeout=timeout)
    return health_ok, []


def list_loaded_router_models(config: AppConfig, *, timeout: float = 5.0) -> tuple[bool, list[str]]:
    """Return `(reachable, loaded_model_ids)` from llama-server router `/models`."""
    reachable, payload = check_json_endpoint(
        config.router_models_url, token=config.api_key, timeout=timeout
    )
    if not reachable or not isinstance(payload, dict):
        return False, []

    entries = payload.get("data") if isinstance(payload.get("data"), list) else []
    loaded_ids: list[str] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        model_id = str(item.get("id") or "").strip()
        status_obj = item.get("status")
        status_val = (
            str(status_obj.get("value") if isinstance(status_obj, dict) else status_obj or "")
            .strip()
            .lower()
        )
        if model_id and status_val == "loaded":
            loaded_ids.append(model_id)
    return True, loaded_ids


def load_model_via_api(
    config: AppConfig,
    alias: str,
    *,
    timeout: float | None = 300.0,
    requester: Callable[..., Any] | None = None,
) -> tuple[bool, str]:
    """Load a specific model preset into VRAM via router `/models/load` (auto-swapping on limit)."""
    req_fn = request_json if requester is None else requester
    target = alias.strip()
    if not target:
        return False, tr("Falta el alias del modelo.", "Missing model alias.")

    load_url = f"{config.api_root}/models/load"
    unload_url = f"{config.api_root}/models/unload"

    def _evict_other_loaded() -> int:
        evicted = 0
        try:
            data = req_fn(config.router_models_url, token=config.api_key, timeout=5.0)
        except (HttpError, ValueError, OSError):
            return 0
        entries = data.get("data") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            return 0
        for item in entries:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            status_obj = item.get("status")
            status_val = (
                str(status_obj.get("value") if isinstance(status_obj, dict) else status_obj or "")
                .strip()
                .lower()
            )
            if mid and mid != target and status_val in {"loaded", "loading"}:
                try:
                    req_fn(
                        unload_url,
                        method="POST",
                        payload={"model": mid},
                        token=config.api_key,
                        timeout=20.0,
                    )
                    evicted += 1
                except (HttpError, OSError):
                    pass
        return evicted

    try:
        req_fn(
            load_url,
            method="POST",
            payload={"model": target},
            token=config.api_key,
            timeout=timeout,
        )
        return True, tr(
            "Modelo {m} cargado en VRAM.",
            "Model {m} loaded into VRAM.",
            m=target,
        )
    except HttpError as exc:
        err_low = f"{exc} {exc.body}".lower()
        # Router enforces --models-max (default 1): auto-unload other models and retry once
        if "model limit reached" in err_low:
            if _evict_other_loaded() > 0:
                try:
                    req_fn(
                        load_url,
                        method="POST",
                        payload={"model": target},
                        token=config.api_key,
                        timeout=timeout,
                    )
                    return True, tr(
                        "Modelo {m} cargado en VRAM.",
                        "Model {m} loaded into VRAM.",
                        m=target,
                    )
                except HttpError as exc_retry:
                    return False, simplify_error_message(str(exc_retry))
            return False, simplify_error_message(str(exc))

        if exc.status in {404, 405, 501}:
            try:
                req_fn(
                    config.chat_completions_url,
                    method="POST",
                    payload={
                        "model": target,
                        "messages": [{"role": "user", "content": "hi"}],
                        "max_tokens": 1,
                        "stream": False,
                    },
                    token=config.api_key,
                    timeout=timeout,
                )
                return True, tr(
                    "Modelo {m} cargado en VRAM.",
                    "Model {m} loaded into VRAM.",
                    m=target,
                )
            except HttpError as exc2:
                return False, simplify_error_message(str(exc2))
        return False, simplify_error_message(str(exc))


def unload_model_via_api(
    config: AppConfig,
    alias: str,
    *,
    timeout: float = 20.0,
    requester: Callable[..., Any] | None = None,
) -> tuple[bool, str]:
    """Unload a specific model preset from VRAM via router `/models/unload`."""
    req_fn = request_json if requester is None else requester
    target = alias.strip()
    if not target:
        return False, tr("Falta el alias del modelo.", "Missing model alias.")

    unload_url = f"{config.api_root}/models/unload"
    try:
        req_fn(
            unload_url,
            method="POST",
            payload={"model": target},
            token=config.api_key,
            timeout=timeout,
        )
        return True, tr(
            "Modelo {m} liberado de VRAM.",
            "Model {m} unloaded from VRAM.",
            m=target,
        )
    except HttpError as exc:
        return False, simplify_error_message(str(exc))


def try_api_unload(config: AppConfig, *, timeout: float = 5.0) -> tuple[bool, str]:
    """Try unloading active models via llama-server router API before falling back to restart."""
    reachable, loaded_ids = list_loaded_router_models(config, timeout=timeout)
    if not reachable:
        return False, "Endpoint /models no disponible."

    if not loaded_ids:
        return True, "No había modelos cargados en VRAM (router activo)."

    unload_url = f"{config.api_root}/models/unload"
    unloaded: list[str] = []
    for model_id in loaded_ids:
        try:
            request_json(
                unload_url,
                method="POST",
                payload={"model": model_id},
                token=config.api_key,
                timeout=timeout,
            )
            unloaded.append(model_id)
        except HttpError:
            return False, f"El servidor no soportó /models/unload para {model_id}."

    return True, f"VRAM liberada vía API (descargados: {', '.join(unloaded)})."


def tail_file(
    log_path: Path,
    *,
    lines: int = 50,
    follow: bool = False,
    stream: TextIO | None = None,
    poll_interval: float = 0.25,
) -> int:
    """Portable pure-Python implementation of `tail -n <lines> [-f]`."""
    out = sys.stdout if stream is None else stream
    if not log_path.is_file():
        print(f"No existe el archivo de logs: {log_path}", file=sys.stderr)
        return 1

    with log_path.open("r", encoding="utf-8", errors="replace") as fh:
        recent = deque(fh, maxlen=max(0, lines))
        for line in recent:
            out.write(line)
        out.flush()

        if not follow:
            return 0

        try:
            while True:
                chunk = fh.readline()
                if chunk:
                    out.write(chunk)
                    out.flush()
                else:
                    time.sleep(poll_interval)
        except KeyboardInterrupt:
            return 0


class ServiceBackend(ABC):
    """Abstract interface implemented by platform-specific service backends."""

    name: str = "base"

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    @abstractmethod
    def start(self) -> ServiceActionResult:
        """Start llama-server."""

    @abstractmethod
    def stop(self) -> ServiceActionResult:
        """Stop llama-server."""

    @abstractmethod
    def restart(self) -> ServiceActionResult:
        """Restart llama-server."""

    def restart_llama_router(self) -> ServiceActionResult:
        """Restart ONLY llama-server (reloading models.ini) without restarting llmctl-web."""
        return self.restart()

    @abstractmethod
    def status(self) -> ServiceStatus:
        """Return normalized service & API status."""

    @abstractmethod
    def logs(self, *, follow: bool = True, lines: int = 50) -> int:
        """Stream or print server logs and return an exit code."""

    @abstractmethod
    def install(self) -> ServiceActionResult:
        """Install/write OS service definition if applicable."""

    @abstractmethod
    def uninstall(self) -> ServiceActionResult:
        """Remove OS service definition if applicable."""

    def info(self) -> dict[str, object]:
        """Return diagnostic metadata about this backend."""
        return {
            "backend": self.name,
            "api_root": self.config.api_root,
            "server_binary": str(self.config.server_binary) if self.config.server_binary else None,
        }

    def free_vram(self) -> ServiceActionResult:
        """Unload active model from VRAM via router API, falling back to restart."""
        ok, msg = try_api_unload(self.config)
        if ok:
            return ServiceActionResult(ok=True, message=msg, backend=self.name)
        res = self.restart()
        if res.ok:
            return ServiceActionResult(
                ok=True,
                message="VRAM liberada reiniciando el router (listo bajo demanda).",
                backend=self.name,
            )
        return res
