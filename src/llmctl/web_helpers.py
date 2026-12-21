"""Cohesive HTTP proxy, hardware telemetry, reply-sanitization, and argv helpers for `web_ui`."""

from __future__ import annotations

import re
import shlex
import urllib.parse
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from llmctl.config import AppConfig
from llmctl.hardware import HardwareInfo, detect_hardware
from llmctl.service.base import build_server_argv
from llmctl.service.systemd import SystemdBackend

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

_LLAMA_PROXY_EXACT = frozenset(
    {
        "/health",
        "/slots",
        "/props",
        "/metrics",
        "/infill",
        "/tokenize",
        "/detokenize",
        "/completion",
        "/embedding",
        "/lora-adapters",
        "/apply-template",
        "/models",
    }
)
_LLAMA_PROXY_PREFIXES = ("/v1/", "/models/")

_INLINE_THINK_RE = re.compile(
    r"<(?:think|thought|thinking|reasoning)>[\s\S]*?</(?:think|thought|thinking|reasoning)>\s*"
    r"|<\|channel>thought[\s\S]*?<channel\|>\s*"
    r"|<\|thought\|>[\s\S]*?<\|/thought\|>\s*",
    re.IGNORECASE,
)
_ORPHAN_THINK_END_RE = re.compile(
    r"^[\s\S]*?</(?:think|thought|thinking|reasoning)>\s*",
    re.IGNORECASE,
)


def compact_hardware_vram(
    *, detector: Callable[[], HardwareInfo] | None = None
) -> dict[str, object]:
    """Return lightweight GPU VRAM / unified / CPU RAM telemetry for the Web UI."""
    try:
        hw = (detector or detect_hardware)()
        gpu_name = hw.gpus[0].name if hw.gpus else ""
        used = hw.vram_used_gb
        total = hw.vram_total_gb
        ram_total = float(hw.ram_total_gb or 0.0)
        ram_avail = float(hw.ram_available_gb) if hw.ram_available_gb is not None else ram_total
        ram_used = round(max(0.0, ram_total - ram_avail), 2) if ram_total > 0 else None
        has_gpu = bool(hw.gpus) and total > 0
        if has_gpu and not hw.unified_memory:
            memory_mode = "vram"
            memory_label = "VRAM"
            pct = round((used / total) * 100, 1) if (used is not None and total > 0) else None
        elif has_gpu and hw.unified_memory:
            memory_mode = "unified"
            memory_label = "Memoria unificada"
            pct = (
                round((ram_used / ram_total) * 100, 1)
                if (ram_used is not None and ram_total > 0)
                else None
            )
        else:
            memory_mode = "ram"
            memory_label = "RAM (CPU)"
            pct = (
                round((ram_used / ram_total) * 100, 1)
                if (ram_used is not None and ram_total > 0)
                else None
            )
        return {
            "gpu_name": gpu_name,
            "vram_total_gb": round(total, 2),
            "vram_used_gb": round(used, 2) if used is not None else None,
            "vram_pct": pct,
            "unified_memory": hw.unified_memory,
            "ram_total_gb": round(ram_total, 2),
            "ram_available_gb": round(ram_avail, 2),
            "ram_used_gb": ram_used,
            "memory_mode": memory_mode,
            "memory_label": memory_label,
        }
    except Exception:
        return {
            "gpu_name": "",
            "vram_total_gb": 0.0,
            "vram_used_gb": None,
            "vram_pct": None,
            "memory_mode": "ram",
            "memory_label": "RAM (CPU)",
        }


def is_llama_proxy_path(path: str) -> bool:
    """Return True when *path* belongs to llama-server's OpenAI/router API surface."""
    return path in _LLAMA_PROXY_EXACT or path.startswith(_LLAMA_PROXY_PREFIXES)


def same_listen_endpoint(host: str, port: int, upstream_url: str) -> bool:
    """Return True if *(host, port)* collides with *upstream_url*."""
    parsed = urllib.parse.urlparse(upstream_url)
    up_host = (parsed.hostname or "").strip().lower()
    up_port = parsed.port or (443 if parsed.scheme == "https" else 80)
    listen_host = host.strip().lower()
    if up_port != port:
        return False
    if up_host == listen_host:
        return True
    wildcard_hosts = {"0.0.0.0", "::"}  # noqa: S104
    return (up_host in LOOPBACK_HOSTS and listen_host in (LOOPBACK_HOSTS | wildcard_hosts)) or (
        listen_host in LOOPBACK_HOSTS and up_host in wildcard_hosts
    )


def clean_visible_reply(text: str) -> str:
    """Strip any inline reasoning/thinking tags from visible assistant replies."""
    cleaned = _INLINE_THINK_RE.sub("", text)
    cleaned = _ORPHAN_THINK_END_RE.sub("", cleaned)
    return cleaned.strip()


def safe_download_filename(stem: str, ext: str) -> str:
    """Sanitize a filename stem and extension for Content-Disposition attachments."""
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", stem.strip()).strip("-.")[:64]
    return f"{clean or 'llmctl-research'}.{ext.lstrip('.')}"


def override_host_port_argv(argv: list[str], host: str, port: int) -> list[str]:
    """Return *argv* with `--host` and `--port` replaced (or appended) for proxy upstream."""
    out: list[str] = []
    i = 0
    seen_host = False
    seen_port = False
    while i < len(argv):
        tok = argv[i]
        if tok == "--host" and i + 1 < len(argv):
            out.extend(["--host", host])
            seen_host = True
            i += 2
            continue
        if tok.startswith("--host="):
            out.extend(["--host", host])
            seen_host = True
            i += 1
            continue
        if tok == "--port" and i + 1 < len(argv):
            out.extend(["--port", str(port)])
            seen_port = True
            i += 2
            continue
        if tok.startswith("--port="):
            out.extend(["--port", str(port)])
            seen_port = True
            i += 1
            continue
        out.append(tok)
        i += 1
    if not seen_host:
        out.extend(["--host", host])
    if not seen_port:
        out.extend(["--port", str(port)])
    return out


def read_systemd_exec_start(unit_path: Path) -> list[str] | None:
    """Parse `ExecStart=` argv from an existing systemd unit file if executable exists."""
    if not unit_path.is_file():
        return None
    try:
        content = unit_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("ExecStart="):
            raw_cmd = stripped[len("ExecStart=") :].strip().replace("%%", "%")
            if not raw_cmd:
                return None
            try:
                parts = shlex.split(raw_cmd)
            except ValueError:
                return None
            if parts and Path(parts[0]).is_file():
                return parts
    return None


def resolve_managed_server_argv(
    config: AppConfig,
    upstream_host: str,
    upstream_port: int,
    *,
    systemd_unit_path: Path | None = None,
) -> list[str]:
    """Build argv for managed upstream llama-server, reusing systemd ExecStart when available."""
    if config.sys_platform != "win32":
        unit = (
            systemd_unit_path if systemd_unit_path is not None else SystemdBackend(config).unit_path
        )
        unit_argv = read_systemd_exec_start(unit)
        if unit_argv:
            return override_host_port_argv(unit_argv, upstream_host, upstream_port)

    upstream_cfg = replace(
        config,
        host=upstream_host,
        port=upstream_port,
        api_root=f"http://{upstream_host}:{upstream_port}",
    )
    return build_server_argv(upstream_cfg)
