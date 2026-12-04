"""Live full-screen terminal monitor (`llmctl top`) with hotkeys (q/r/f) and alt-screen buffer."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from llmctl.config import AppConfig
from llmctl.hardware import HardwareInfo, detect_hardware
from llmctl.http_client import check_json_endpoint
from llmctl.service import select_backend
from llmctl.service.base import ServiceStatus, list_router_models
from llmctl.ui import Console, read_key_timeout, terminal_width


def render_bar(
    used: float,
    total: float,
    *,
    width: int = 24,
    console: Console | None = None,
) -> str:
    """Render a colored Unicode/ASCII bar for memory or utilization metrics."""
    use_unicode = console.unicode if console else False
    if total <= 0:
        empty = "░" if use_unicode else "-"
        return f"[{empty * width}] N/A"

    ratio = max(0.0, min(1.0, used / total))
    filled = round(ratio * width)
    fill_ch = "█" if use_unicode else "#"
    empty_ch = "░" if use_unicode else "-"
    filled_part = fill_ch * filled
    empty_part = empty_ch * (width - filled)
    pct = f"{ratio * 100:5.1f}%"

    if console and console.use_color:
        if ratio >= 0.85:
            filled_part = console.red(filled_part)
        elif ratio >= 0.65:
            filled_part = console.yellow(filled_part)
        else:
            filled_part = console.green(filled_part)
        empty_part = console.dim(empty_part)

    return f"[{filled_part}{empty_part}] {pct}"


def collect_snapshot(config: AppConfig) -> tuple[HardwareInfo, ServiceStatus, list[dict[str, str]]]:
    """Gather one point-in-time hardware + service + router-models snapshot."""
    hw = detect_hardware(sys_platform=config.sys_platform)
    backend = select_backend(config)
    svc = backend.status()
    reachable, models = list_router_models(config, timeout=1.5)
    if reachable and not svc.api_reachable:
        svc.api_reachable = True
    return hw, svc, models


def fetch_server_slots(config: AppConfig, *, timeout: float = 1.2) -> list[dict[str, Any]]:
    """Best-effort query of llama-server `/slots` endpoint for live inference slot telemetry."""
    ok, payload = check_json_endpoint(
        f"{config.api_root.rstrip('/')}/slots",
        token=config.api_key,
        timeout=timeout,
    )
    if not ok or not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


def format_snapshot_lines(
    config: AppConfig,
    hw: HardwareInfo,
    svc: ServiceStatus,
    models: list[dict[str, str]],
    *,
    slots: list[dict[str, Any]] | None = None,
    console: Console | None = None,
    now_str: str | None = None,
    status_note: str = "",
) -> list[str]:
    """Format a dashboard frame as a list of terminal lines."""
    ts = now_str or datetime.now().strftime("%H:%M:%S")
    width = min(max(60, terminal_width() - 2), 96)
    rule_ch = "─" if (console and console.unicode) else "="

    def _bold(s: str) -> str:
        return console.bold(s) if console else s

    def _cyan(s: str) -> str:
        return console.cyan(s) if console else s

    def _dim(s: str) -> str:
        return console.dim(s) if console else s

    header = f"llmctl top  |  {ts}  |  perfil: {config.profile or 'default'}  |  {svc.api_root}"
    lines = [_bold(_cyan(header)), _dim(rule_ch * width)]

    if svc.api_reachable:
        api_badge = console.badge("ONLINE", "green") if console else "[ONLINE]"
    else:
        api_badge = console.badge("OFFLINE", "red") if console else "[OFFLINE]"
    pid_part = f" | PID {svc.pid}" if svc.pid else ""
    lines.append(f"Servicio: {api_badge}  backend={svc.backend} ({svc.detail}){pid_part}")
    lines.append("")

    # GPU / VRAM
    lines.append(_bold("Acelerador / VRAM"))
    if hw.gpus:
        for gpu in hw.gpus:
            if gpu.vram_used_gb is not None and gpu.vram_total_gb > 0:
                bar = render_bar(gpu.vram_used_gb, gpu.vram_total_gb, console=console)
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
        lines.append(_dim("  Sin GPU dedicada/Metal/Vulkan (modo CPU/RAM)"))

    # RAM & CPU
    lines.append("")
    lines.append(_bold("Sistema (RAM / CPU)"))
    if hw.ram_available_gb is not None and hw.ram_total_gb > 0:
        ram_used = max(0.0, hw.ram_total_gb - hw.ram_available_gb)
        ram_bar = render_bar(ram_used, hw.ram_total_gb, console=console)
        lines.append(f"  RAM: {ram_bar}  {ram_used:.2f}/{hw.ram_total_gb:.2f} GiB")
    else:
        lines.append(f"  RAM: {hw.ram_total_gb:.2f} GiB total")
    lines.append(
        f"  CPU: {hw.cpu_cores_physical} núcleos físicos / {hw.cpu_cores_logical} hilos lógicos"
    )

    # Router models
    lines.append("")
    lines.append(_bold("Modelos en router"))
    if not models:
        lines.append(_dim("  (Sin modelos reportados o servidor detenido)"))
    else:
        for m in models[:15]:
            status = m.get("status", "unknown")
            is_loaded = status.lower() == "loaded"
            dot = console.green("●") if (console and console.unicode) else "*"
            marker = dot if is_loaded else " "
            badge = (
                console.badge(status, "green" if is_loaded else "dim") if console else f"[{status}]"
            )
            lines.append(f"  {marker} {m['id']:<36}  {badge}")

    if slots:
        busy = sum(1 for s in slots if bool(s.get("is_processing")))
        total_slots = len(slots)
        slot_tone = "yellow" if busy > 0 else "dim"
        slot_badge = (
            console.badge(f"{busy}/{total_slots} active", slot_tone)
            if console
            else f"[{busy}/{total_slots} active]"
        )
        lines.append("")
        lines.append(f"{_bold('Slots de inferencia')}  {slot_badge}")

    if status_note:
        lines.append("")
        lines.append(console.yellow(f"  {status_note}") if console else f"  {status_note}")

    return lines


def run_top(
    config: AppConfig,
    console: Console,
    *,
    interval: float = 1.5,
    once: bool = False,
) -> int:
    """Display a live full-screen (or single-shot) hardware & router monitor."""
    safe_interval = max(0.25, interval)

    if console.json_mode or once or not console.is_interactive():
        hw, svc, models = collect_snapshot(config)
        slots = fetch_server_slots(config) if svc.api_reachable else []
        if console.json_mode:
            console.emit_json(
                {
                    "profile": config.profile or "default",
                    "hardware": hw.to_dict(),
                    "service": svc.to_dict(),
                    "models": models,
                    "slots": slots,
                }
            )
            return 0
        for line in format_snapshot_lines(config, hw, svc, models, slots=slots, console=console):
            console.line(line)
        return 0

    status_note = ""
    use_alt_screen = hasattr(console.stdout, "isatty") and console.stdout.isatty()
    try:
        if use_alt_screen:
            console.stdout.write("\033[?1049h\033[?25l")
            console.stdout.flush()

        while True:
            hw, svc, models = collect_snapshot(config)
            slots = fetch_server_slots(config) if svc.api_reachable else []
            lines = format_snapshot_lines(
                config, hw, svc, models, slots=slots, console=console, status_note=status_note
            )
            footer = console.dim("Teclas: [q] salir  [r] refrescar  [f] liberar VRAM")
            frame = "\n".join(lines) + f"\n\n{footer}\n"
            console.stdout.write("\033[H\033[J" + frame)
            console.stdout.flush()

            key = read_key_timeout(safe_interval)
            if key is None:
                continue
            low = key.lower()
            if low == "q" or key == "ESC":
                return 0
            if low == "r":
                status_note = "Actualizado."
                continue
            if low == "f":
                res = select_backend(config).free_vram()
                status_note = res.message
    except KeyboardInterrupt:
        return 0
    finally:
        if use_alt_screen:
            console.stdout.write("\033[?25h\033[?1049l")
            console.stdout.flush()
