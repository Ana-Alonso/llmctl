"""Cross-platform RAM and GPU/VRAM hardware probing (Linux, macOS, Windows)."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

GIB = 1024**3
MIB_PER_GIB = 1024.0


@dataclass
class GpuInfo:
    """Single detected GPU / accelerator device."""

    vendor: str
    name: str
    vram_total_gb: float
    vram_used_gb: float | None = None
    utilization_pct: float | None = None
    unified_memory: bool = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class HardwareInfo:
    """Summary of host RAM and GPU capacity for model sizing."""

    os_name: str
    arch: str
    ram_total_gb: float
    ram_available_gb: float | None
    ram_usable_gb: float
    vram_total_gb: float
    vram_used_gb: float | None
    vram_safe_gb: float
    unified_memory: bool = False
    cpu_cores_physical: int = 1
    cpu_cores_logical: int = 1
    gpus: list[GpuInfo] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["gpus"] = [gpu.to_dict() for gpu in self.gpus]
        return data


def _run_text(cmd: list[str], *, timeout: float = 5.0) -> str | None:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()


def _parse_float(raw: str) -> float | None:
    cleaned = raw.strip().rstrip("%").strip()
    if not cleaned or cleaned.upper() in {"N/A", "[N/A]", "NONE", "UNKNOWN"}:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _detect_ram_linux(meminfo_path: Path = Path("/proc/meminfo")) -> tuple[float, float | None]:
    total_kb: int | None = None
    avail_kb: int | None = None
    free_kb: int | None = None
    try:
        text = meminfo_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0.0, None

    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        key, value = parts[0], parts[1]
        if not value.isdigit():
            continue
        if key == "MemTotal:":
            total_kb = int(value)
        elif key == "MemAvailable:":
            avail_kb = int(value)
        elif key == "MemFree:":
            free_kb = int(value)

    total_gb = (total_kb / (1024 * 1024)) if total_kb is not None else 0.0
    avail_val = avail_kb if avail_kb is not None else free_kb
    avail_gb = (avail_val / (1024 * 1024)) if avail_val is not None else None
    return total_gb, avail_gb


def _detect_ram_macos() -> tuple[float, float | None]:
    memsize_out = _run_text(["sysctl", "-n", "hw.memsize"])
    if not memsize_out or not memsize_out.isdigit():
        return 0.0, None
    total_gb = int(memsize_out) / GIB

    vm_out = _run_text(["vm_stat"])
    if not vm_out:
        return total_gb, None

    page_size = 4096
    m_page = re.search(r"page size of (\d+) bytes", vm_out)
    if m_page:
        page_size = int(m_page.group(1))

    free_pages = 0
    for key in ("Pages free", "Pages inactive", "Pages speculative"):
        match = re.search(rf"^{re.escape(key)}:\s+(\d+)\.", vm_out, re.MULTILINE)
        if match:
            free_pages += int(match.group(1))
    avail_gb = (free_pages * page_size) / GIB if free_pages > 0 else None
    return total_gb, avail_gb


def _detect_ram_windows() -> tuple[float, float | None]:
    try:
        import ctypes

        class MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatusEx()
        status.dwLength = ctypes.sizeof(MemoryStatusEx)
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return 0.0, None
        if not windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return 0.0, None
        return status.ullTotalPhys / GIB, status.ullAvailPhys / GIB
    except Exception:
        return 0.0, None


def detect_ram(*, sys_platform: str | None = None) -> tuple[float, float | None]:
    """Return (total_ram_gb, available_ram_gb) portably across Linux, macOS, and Windows."""
    plat = sys.platform if sys_platform is None else sys_platform
    if plat == "darwin":
        return _detect_ram_macos()
    if plat == "win32":
        return _detect_ram_windows()
    return _detect_ram_linux()


def _detect_nvidia_gpus() -> list[GpuInfo]:
    if not shutil.which("nvidia-smi"):
        return []
    out = _run_text(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.used,memory.total,utilization.gpu",
            "--format=csv,noheader,nounits",
        ]
    )
    if not out:
        return []

    gpus: list[GpuInfo] = []
    for line in out.splitlines():
        cols = [c.strip() for c in line.split(",")]
        if len(cols) < 3:
            continue
        name = cols[0]
        used_mib = _parse_float(cols[1])
        total_mib = _parse_float(cols[2])
        util_pct = _parse_float(cols[3]) if len(cols) >= 4 else None
        if total_mib is None or total_mib <= 0:
            continue
        gpus.append(
            GpuInfo(
                vendor="nvidia",
                name=name,
                vram_total_gb=total_mib / MIB_PER_GIB,
                vram_used_gb=(used_mib / MIB_PER_GIB) if used_mib is not None else None,
                utilization_pct=util_pct,
                unified_memory=False,
            )
        )
    return gpus


def _detect_amd_gpus() -> list[GpuInfo]:
    if shutil.which("amd-smi"):
        out = _run_text(["amd-smi", "static", "--asic", "--vram", "--json"])
        if out:
            try:
                data = json.loads(out)
                items = data if isinstance(data, list) else data.get("gpu_data", [])
                gpus: list[GpuInfo] = []
                for idx, entry in enumerate(items):
                    if not isinstance(entry, dict):
                        continue
                    asic = entry.get("asic", {})
                    vram = entry.get("vram", {})
                    name = str(asic.get("market_name") or f"AMD GPU #{idx}")
                    size_obj = vram.get("size", {})
                    total_mib = _parse_float(
                        str(size_obj.get("value") if isinstance(size_obj, dict) else size_obj)
                    )
                    if total_mib and total_mib > 0:
                        gpus.append(
                            GpuInfo(
                                vendor="amd",
                                name=name,
                                vram_total_gb=total_mib / MIB_PER_GIB,
                            )
                        )
                if gpus:
                    return gpus
            except (json.JSONDecodeError, TypeError, AttributeError):
                pass

    if shutil.which("rocm-smi"):
        out = _run_text(["rocm-smi", "--showmeminfo", "vram", "--showproductname", "--json"])
        if out:
            try:
                data = json.loads(out)
                gpus = []
                if isinstance(data, dict):
                    for key, info in data.items():
                        if not isinstance(info, dict):
                            continue
                        total_b = _parse_float(str(info.get("VRAM Total Memory (B)", "")))
                        used_b = _parse_float(str(info.get("VRAM Total Used Memory (B)", "")))
                        name = str(info.get("Card Series") or info.get("Card Model") or key)
                        if total_b and total_b > 0:
                            gpus.append(
                                GpuInfo(
                                    vendor="amd",
                                    name=name,
                                    vram_total_gb=total_b / GIB,
                                    vram_used_gb=(used_b / GIB) if used_b is not None else None,
                                )
                            )
                if gpus:
                    return gpus
            except (json.JSONDecodeError, TypeError):
                pass

    return []


def _detect_apple_silicon(ram_total_gb: float, *, arch: str) -> list[GpuInfo]:
    if arch.lower() not in {"arm64", "aarch64"}:
        return []
    brand = _run_text(["sysctl", "-n", "machdep.cpu.brand_string"]) or "Apple Silicon"
    wired_mib_raw = _run_text(["sysctl", "-n", "iogpu.wired_limit_mb"])
    wired_mib = _parse_float(wired_mib_raw) if wired_mib_raw else None
    if wired_mib and wired_mib > 0:
        gpu_budget_gb = wired_mib / MIB_PER_GIB
    else:
        # macOS allows Metal to wire ~75% of unified memory by default
        gpu_budget_gb = round(ram_total_gb * 0.75, 2)

    return [
        GpuInfo(
            vendor="apple",
            name=f"{brand} (Metal Unified)",
            vram_total_gb=gpu_budget_gb,
            vram_used_gb=None,
            utilization_pct=None,
            unified_memory=True,
        )
    ]


def detect_cpu_cores(*, sys_platform: str | None = None) -> tuple[int, int]:
    """Return (physical_cores, logical_cores) portably across Linux, macOS, and Windows."""
    plat = sys.platform if sys_platform is None else sys_platform
    logical = max(1, os.cpu_count() or 1)

    if plat == "darwin":
        phys_out = _run_text(["sysctl", "-n", "hw.physicalcpu"])
        if phys_out and phys_out.isdigit() and int(phys_out) > 0:
            return int(phys_out), logical
        return logical, logical

    if plat.startswith("linux"):
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.is_file():
            try:
                text = cpuinfo.read_text(encoding="utf-8", errors="ignore")
                pairs: set[tuple[str, str]] = set()
                phys_id = "0"
                for line in text.splitlines():
                    if line.startswith("physical id"):
                        phys_id = line.split(":", 1)[1].strip()
                    elif line.startswith("core id"):
                        pairs.add((phys_id, line.split(":", 1)[1].strip()))
                if pairs:
                    return len(pairs), logical
            except OSError:
                pass

    return max(1, logical // 2) if logical >= 4 else logical, logical


def recommended_cpu_threads(hw: HardwareInfo) -> int:
    """Return recommended llama-server --threads count for CPU inference."""
    return max(1, min(hw.cpu_cores_physical, hw.cpu_cores_logical))


def recommended_cpu_ctx_size(hw: HardwareInfo) -> int:
    """Return a conservative context size for CPU-only execution."""
    return 4096 if hw.ram_total_gb <= 16.0 else 8192


def _read_sysfs_discrete_vram_gb() -> list[float]:
    """Read discrete GPU VRAM totals (GiB) from Linux DRM sysfs when vendor CLIs are absent."""
    drm_root = Path("/sys/class/drm")
    if not drm_root.is_dir():
        return []
    totals: list[float] = []
    for vram_file in sorted(drm_root.glob("card*/device/mem_info_vram_total")):
        try:
            raw_bytes = int(vram_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if raw_bytes > 0:
            totals.append(round(raw_bytes / (1024**3), 2))
    return totals


def _detect_vulkan_gpus(ram_total_gb: float) -> tuple[list[GpuInfo], bool]:
    """Detect discrete or integrated GPUs exposed via Vulkan (Intel Arc/Iris, AMD iGPU)."""
    if not shutil.which("vulkaninfo"):
        return [], False
    out = _run_text(["vulkaninfo", "--summary"])
    if not out:
        return [], False

    devices: list[tuple[str, str]] = []
    cur_type = ""
    cur_name = ""
    for line in out.splitlines():
        stripped = line.strip()
        if stripped.startswith("deviceType"):
            cur_type = stripped.split("=", 1)[1].strip()
        elif stripped.startswith("deviceName"):
            cur_name = stripped.split("=", 1)[1].strip()
            if cur_name and cur_type:
                devices.append((cur_type, cur_name))
                cur_type, cur_name = "", ""

    sysfs_vrams = _read_sysfs_discrete_vram_gb()
    discrete_idx = 0
    gpus: list[GpuInfo] = []
    any_integrated = False
    for dev_type, dev_name in devices:
        lower = dev_name.lower()
        if "CPU" in dev_type or any(sw in lower for sw in ("llvmpipe", "lavapipe", "swiftshader")):
            continue
        is_integrated = "INTEGRATED" in dev_type
        if is_integrated:
            any_integrated = True
            budget_gb = round(max(1.0, ram_total_gb * 0.5), 2)
        else:
            budget_gb = sysfs_vrams[discrete_idx] if discrete_idx < len(sysfs_vrams) else 0.0
            discrete_idx += 1
        gpus.append(
            GpuInfo(
                vendor="vulkan",
                name=f"{dev_name} ({'Vulkan iGPU' if is_integrated else 'Vulkan'})",
                vram_total_gb=budget_gb,
                vram_used_gb=None,
                utilization_pct=None,
                unified_memory=is_integrated,
            )
        )
    return gpus, any_integrated and all(g.unified_memory for g in gpus)


def _detect_windows_cim_gpus(ram_total_gb: float) -> tuple[list[GpuInfo], bool]:
    """Best-effort Windows GPU/iGPU probe via PowerShell CIM when nvidia-smi/vulkaninfo absent."""
    if not shutil.which("powershell"):
        return [], False
    out = _run_text(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            (
                "Get-CimInstance Win32_VideoController | "
                "Select-Object Name,AdapterRAM | ConvertTo-Json"
            ),
        ],
        timeout=6.0,
    )
    if not out:
        return [], False
    try:
        parsed = json.loads(out)
    except json.JSONDecodeError:
        return [], False
    items = parsed if isinstance(parsed, list) else [parsed]
    gpus: list[GpuInfo] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("Name") or "").strip()
        if not name or "microsoft basic" in name.lower():
            continue
        adapter_ram = _parse_float(str(item.get("AdapterRAM") or ""))
        is_igpu = any(k in name.lower() for k in ("intel", "uhd", "iris", "radeon(tm) graphics"))
        vram_gb = (
            round(max(1.0, ram_total_gb * 0.5), 2)
            if is_igpu
            else round((adapter_ram or 0.0) / GIB, 2)
        )
        gpus.append(
            GpuInfo(
                vendor="igpu" if is_igpu else "gpu",
                name=name,
                vram_total_gb=vram_gb,
                unified_memory=is_igpu,
            )
        )
    return gpus, bool(gpus) and all(g.unified_memory for g in gpus)


def detect_gpus(
    *,
    sys_platform: str | None = None,
    arch: str | None = None,
    ram_total_gb: float = 0.0,
) -> tuple[list[GpuInfo], bool]:
    """Detect available GPUs (Metal, NVIDIA, AMD, Vulkan/iGPU) and return (gpus, unified_memory)."""
    plat = sys.platform if sys_platform is None else sys_platform
    machine = platform.machine() if arch is None else arch

    if plat == "darwin":
        apple_gpus = _detect_apple_silicon(ram_total_gb, arch=machine)
        if apple_gpus:
            return apple_gpus, True

    nvidia = _detect_nvidia_gpus()
    if nvidia:
        return nvidia, False

    amd = _detect_amd_gpus()
    if amd:
        return amd, False

    vulkan_gpus, vulkan_unified = _detect_vulkan_gpus(ram_total_gb)
    if vulkan_gpus:
        return vulkan_gpus, vulkan_unified

    if plat == "win32":
        win_gpus, win_unified = _detect_windows_cim_gpus(ram_total_gb)
        if win_gpus:
            return win_gpus, win_unified

    return [], False


def detect_hardware(
    *,
    sys_platform: str | None = None,
    arch: str | None = None,
) -> HardwareInfo:
    """Probe host RAM, CPU cores, and GPU capacity and compute safe sizing budgets."""
    plat = sys.platform if sys_platform is None else sys_platform
    machine = platform.machine() if arch is None else arch
    ram_total_gb, ram_avail_gb = detect_ram(sys_platform=plat)
    phys_cores, log_cores = detect_cpu_cores(sys_platform=plat)
    gpus, unified = detect_gpus(sys_platform=plat, arch=machine, ram_total_gb=ram_total_gb)

    if gpus:
        vram_total_gb = sum(g.vram_total_gb for g in gpus)
        used_vals = [g.vram_used_gb for g in gpus if g.vram_used_gb is not None]
        vram_used_gb = sum(used_vals) if len(used_vals) == len(gpus) else None
    else:
        vram_total_gb = 0.0
        vram_used_gb = None

    if unified:
        vram_safe_gb = max(0.0, vram_total_gb - 1.0)
        ram_usable_gb = vram_safe_gb
    else:
        vram_safe_gb = max(0.0, vram_total_gb - 1.5) if vram_total_gb > 0 else 0.0
        ram_reserve = 4.0 if ram_total_gb <= 16.0 else 5.0
        ram_usable_gb = max(0.0, ram_total_gb - ram_reserve)

    return HardwareInfo(
        os_name=plat,
        arch=machine,
        ram_total_gb=round(ram_total_gb, 2),
        ram_available_gb=round(ram_avail_gb, 2) if ram_avail_gb is not None else None,
        ram_usable_gb=round(ram_usable_gb, 2),
        vram_total_gb=round(vram_total_gb, 2),
        vram_used_gb=round(vram_used_gb, 2) if vram_used_gb is not None else None,
        vram_safe_gb=round(vram_safe_gb, 2),
        unified_memory=unified,
        cpu_cores_physical=phys_cores,
        cpu_cores_logical=log_cores,
        gpus=gpus,
    )
