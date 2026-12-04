"""Live terminal monitor (`llmctl top`) for hardware, llama-server, and loaded models."""

from __future__ import annotations

import time
from datetime import datetime

from llmctl.config import AppConfig
from llmctl.hardware import HardwareInfo, detect_hardware
from llmctl.service import select_backend
from llmctl.service.base import ServiceStatus, list_router_models
from llmctl.ui import Console


def render_bar(used: float, total: float, *, width: int = 24) -> str:
    """Render an ASCII/Unicode progress bar for memory or utilization metrics."""
    if total <= 0:
        return "[" + "-" * width + "] N/A"
    ratio = max(0.0, min(1.0, used / total))
    filled = round(ratio * width)
    bar = "#" * filled + "-" * (width - filled)
    return f"[{bar}] {ratio * 100:5.1f}%"


def collect_snapshot(config: AppConfig) -> tuple[HardwareInfo, ServiceStatus, list[dict[str, str]]]:
    """Gather one point-in-time hardware + service + router-models snapshot."""
    hw = detect_hardware(sys_platform=config.sys_platform)
    backend = select_backend(config)
    svc = backend.status()
    reachable, models = list_router_models(config, timeout=1.5)
    if reachable and not svc.api_reachable:
        svc.api_reachable = True
    return hw, svc, models


def format_snapshot_lines(
    config: AppConfig,
    hw: HardwareInfo,
    svc: ServiceStatus,
    models: list[dict[str, str]],
    *,
    now_str: str | None = None,
) -> list[str]:
    """Format a human-readable dashboard frame as a list of lines."""
    ts = now_str or datetime.now().strftime("%H:%M:%S")
    lines = [
        f"llmctl top  |  {ts}  |  perfil: {config.profile or 'default'}  |  {svc.api_root}",
        "=" * 74,
    ]

    # Service summary
    api_state = "ONLINE" if svc.api_reachable else "OFFLINE"
    pid_part = f" | PID {svc.pid}" if svc.pid else ""
    lines.append(f"Servicio: [{api_state}] backend={svc.backend} ({svc.detail}){pid_part}")
    lines.append("")

    # GPU / VRAM
    lines.append("Acelerador / VRAM:")
    if hw.gpus:
        for gpu in hw.gpus:
            if gpu.vram_used_gb is not None and gpu.vram_total_gb > 0:
                bar = render_bar(gpu.vram_used_gb, gpu.vram_total_gb)
                util = (
                    f" | GPU {gpu.utilization_pct:.0f}%" if gpu.utilization_pct is not None else ""
                )
                lines.append(
                    f"  {gpu.name}: {bar}  {gpu.vram_used_gb:.2f}/{gpu.vram_total_gb:.2f} GiB{util}"
                )
            else:
                kind = "unificada" if gpu.unified_memory else "total"
                lines.append(f"  {gpu.name}: {gpu.vram_total_gb:.2f} GiB ({kind})")
    else:
        lines.append("  Sin GPU dedicada/Metal/Vulkan (modo CPU/RAM)")

    # RAM & CPU
    lines.append("")
    lines.append("Sistema (RAM / CPU):")
    if hw.ram_available_gb is not None and hw.ram_total_gb > 0:
        ram_used = max(0.0, hw.ram_total_gb - hw.ram_available_gb)
        ram_bar = render_bar(ram_used, hw.ram_total_gb)
        lines.append(f"  RAM: {ram_bar}  {ram_used:.2f}/{hw.ram_total_gb:.2f} GiB")
    else:
        lines.append(f"  RAM: {hw.ram_total_gb:.2f} GiB total")
    lines.append(
        f"  CPU: {hw.cpu_cores_physical} núcleos físicos / {hw.cpu_cores_logical} hilos lógicos"
    )

    # Router models
    lines.append("")
    lines.append("Modelos en router:")
    if not models:
        lines.append("  (Sin modelos reportados o servidor detenido)")
    else:
        for m in models[:15]:
            status = m.get("status", "unknown")
            marker = "*" if status.lower() == "loaded" else " "
            lines.append(f"  {marker} {m['id']:<36}  [{status}]")

    return lines


def run_top(
    config: AppConfig,
    console: Console,
    *,
    interval: float = 1.5,
    once: bool = False,
) -> int:
    """Display a live-refreshing (or single-shot) hardware & router monitor."""
    safe_interval = max(0.25, interval)

    if console.json_mode or once or not console.is_interactive():
        hw, svc, models = collect_snapshot(config)
        if console.json_mode:
            console.emit_json(
                {
                    "profile": config.profile or "default",
                    "hardware": hw.to_dict(),
                    "service": svc.to_dict(),
                    "models": models,
                }
            )
            return 0
        for line in format_snapshot_lines(config, hw, svc, models):
            console.line(line)
        return 0

    try:
        while True:
            hw, svc, models = collect_snapshot(config)
            frame = "\n".join(format_snapshot_lines(config, hw, svc, models))
            console.stdout.write("\033[2J\033[H")
            console.stdout.write(frame + "\n\nPulsa Ctrl+C para salir.\n")
            console.stdout.flush()
            time.sleep(safe_interval)
    except KeyboardInterrupt:
        console.line("")
        return 0
