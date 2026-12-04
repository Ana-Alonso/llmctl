"""Cross-platform environment diagnostics (`llmctl doctor`)."""

from __future__ import annotations

import platform
import shutil
import subprocess
from dataclasses import asdict, dataclass

from llmctl.config import AppConfig
from llmctl.hardware import detect_hardware
from llmctl.presets import list_presets
from llmctl.service import select_backend
from llmctl.service.base import is_in_container
from llmctl.ui import Console


@dataclass
class CheckResult:
    """Single diagnostic check outcome."""

    name: str
    status: str  # "ok" | "warn" | "info" | "error"
    message: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def _is_ollama_running(sys_platform: str) -> bool:
    if sys_platform == "win32":
        if not shutil.which("tasklist"):
            return False
        proc = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq ollama.exe"],
            capture_output=True,
            text=True,
            check=False,
        )
        return "ollama.exe" in proc.stdout.lower()

    if shutil.which("pgrep"):
        proc = subprocess.run(["pgrep", "-x", "ollama"], capture_output=True, check=False)
        if proc.returncode == 0:
            return True
    if sys_platform.startswith("linux") and shutil.which("systemctl"):
        for args in (
            ["is-active", "--quiet", "ollama"],
            ["--user", "is-active", "--quiet", "ollama"],
        ):
            if (
                subprocess.run(["systemctl", *args], capture_output=True, check=False).returncode
                == 0
            ):
                return True
    return False


def collect_diagnostics(config: AppConfig) -> list[CheckResult]:
    """Run all cross-platform environment checks and return structured results."""
    checks: list[CheckResult] = []
    in_container = is_in_container()
    env_label = "Contenedor" if in_container else "Host local"
    py_ver = platform.python_version()
    checks.append(
        CheckResult(
            name="environment",
            status="info",
            message=f"{env_label} | {platform.system()} {platform.machine()} | Python {py_ver}",
        )
    )

    checks.append(CheckResult("python", "ok", f"Python {py_ver} compatible (>= 3.11)"))

    if config.is_remote:
        checks.append(
            CheckResult(
                "server_binary",
                "info",
                f"Modo remoto ({config.api_root}); binario local no requerido",
            )
        )
    elif config.server_binary:
        checks.append(CheckResult("server_binary", "ok", f"llama-server en {config.server_binary}"))
    else:
        checks.append(
            CheckResult(
                "server_binary",
                "warn",
                "llama-server no encontrado en PATH (configura LLMCTL_SERVER_BIN o config.toml)",
            )
        )

    if config.models_ini.is_file():
        presets = list_presets(config.models_ini)
        checks.append(
            CheckResult(
                "models_ini",
                "ok",
                f"{config.models_ini} ({len(presets)} preset(s) configurados)",
            )
        )
    else:
        checks.append(
            CheckResult(
                "models_ini",
                "warn",
                f"No existe {config.models_ini} (se creará automáticamente al añadir un modelo)",
            )
        )

    if config.hf_token:
        checks.append(CheckResult("hf_token", "ok", "Token de Hugging Face configurado"))
    else:
        checks.append(
            CheckResult(
                "hf_token",
                "warn",
                "HF_TOKEN / token local no detectado (solo requerido para repos privados)",
            )
        )

    checks.append(
        CheckResult(
            "profile",
            "info",
            f"Perfil activo: {config.profile or 'default'} | API: {config.api_root}"
            + (" (con API key)" if config.api_key else ""),
        )
    )

    hw = detect_hardware(sys_platform=config.sys_platform)
    if hw.gpus:
        gpu_desc = ", ".join(f"{g.name} ({g.vram_total_gb:.1f} GiB)" for g in hw.gpus)
        checks.append(CheckResult("gpu", "ok", f"Acelerador detectado: {gpu_desc}"))
    else:
        checks.append(
            CheckResult(
                "gpu",
                "warn",
                f"Sin GPU dedicada/Metal/Vulkan detectada (modo CPU/RAM, "
                f"{hw.cpu_cores_physical} núcleos físicos)",
            )
        )
    checks.append(
        CheckResult(
            "ram",
            "ok" if hw.ram_total_gb > 0 else "warn",
            f"RAM total: {hw.ram_total_gb:.1f} GiB (útil ~{hw.ram_usable_gb:.1f} GiB) | "
            f"CPU: {hw.cpu_cores_physical}C/{hw.cpu_cores_logical}T",
        )
    )

    backend = select_backend(config)
    svc_status = backend.status()
    checks.append(
        CheckResult(
            "service_backend",
            "ok" if (svc_status.running or svc_status.api_reachable) else "warn",
            f"Backend '{backend.name}': {svc_status.detail}",
        )
    )

    if not in_container and not config.is_remote:
        if _is_ollama_running(config.sys_platform):
            checks.append(
                CheckResult(
                    "ollama",
                    "warn",
                    "Ollama está en ejecución en segundo plano (puede competir por RAM/VRAM).",
                )
            )
        else:
            checks.append(CheckResult("ollama", "ok", "Ollama no está corriendo en segundo plano"))

    return checks


def run_doctor(config: AppConfig, console: Console) -> int:
    """Execute diagnostics and print results in human or JSON format."""
    checks = collect_diagnostics(config)
    has_errors = any(c.status == "error" for c in checks)

    if console.json_mode:
        console.emit_json(
            {
                "ok": not has_errors,
                "checks": [c.to_dict() for c in checks],
                "config": config.to_dict(),
            }
        )
        return 1 if has_errors else 0

    console.header("llmctl doctor")
    for check in checks:
        if check.status == "ok":
            console.ok(check.message)
        elif check.status == "warn":
            console.warn(check.message)
        elif check.status == "error":
            console.error(check.message)
        else:
            console.info(check.message)
    return 1 if has_errors else 0
