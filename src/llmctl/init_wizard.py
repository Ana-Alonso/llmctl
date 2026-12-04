"""Guided first-run onboarding wizard (`llmctl init`)."""

from __future__ import annotations

import os
from pathlib import Path

from llmctl.config import AppConfig, write_default_config
from llmctl.hardware import detect_hardware
from llmctl.hf import run_interactive_add
from llmctl.i18n import tr
from llmctl.importer import resolve_ollama_models_dir, run_import_ollama
from llmctl.presets import ensure_ini, list_presets
from llmctl.server_installer import install_llama_server
from llmctl.ui import Console


def detect_shell_completion_hint(sys_platform: str) -> tuple[str, str]:
    """Return (shell_name, one_line_activation_command) for the user's current shell."""
    if sys_platform == "win32":
        return (
            "powershell",
            "llmctl completion powershell | Out-String | Invoke-Expression",
        )
    shell_path = os.environ.get("SHELL", "").lower()
    if "zsh" in shell_path:
        return ("zsh", "llmctl completion zsh > ~/.zsh/completions/_llmctl")
    if "fish" in shell_path:
        return ("fish", "llmctl completion fish > ~/.config/fish/completions/llmctl.fish")
    return ("bash", 'eval "$(llmctl completion bash)"')


def run_init_wizard(config: AppConfig, console: Console) -> int:
    """Interactive (or --yes non-interactive) first-run setup for llmctl."""
    hw = detect_hardware(sys_platform=config.sys_platform)
    cfg_created = not config.config_file.exists()
    ini_created = not config.models_ini.exists()

    write_default_config(config.config_file)
    ensure_ini(config.models_ini)

    shell_name, completion_cmd = detect_shell_completion_hint(config.sys_platform)
    presets = list_presets(config.models_ini)
    ollama_dir: Path | None = resolve_ollama_models_dir()

    if console.json_mode:
        console.emit_json(
            {
                "config_file": str(config.config_file),
                "config_created": cfg_created,
                "models_ini": str(config.models_ini),
                "models_ini_created": ini_created,
                "server_binary": str(config.server_binary) if config.server_binary else None,
                "preset_count": len(presets),
                "ollama_detected": str(ollama_dir) if ollama_dir else None,
                "hardware": hw.to_dict(),
                "completion": {"shell": shell_name, "command": completion_cmd},
            }
        )
        return 0

    console.header(
        tr("Asistente de inicio rápido — llmctl", "Quick-start onboarding wizard — llmctl")
    )
    gpu_summary = (
        ", ".join(f"{g.name} ({g.vram_total_gb:.1f} GiB)" for g in hw.gpus)
        if hw.gpus
        else tr(
            "Sin GPU dedicada (CPU {p}C/{l}T)",
            "No dedicated GPU (CPU {p}C/{l}T)",
            p=hw.cpu_cores_physical,
            l=hw.cpu_cores_logical,
        )
    )
    console.info(f"Hardware: {gpu_summary} | RAM {hw.ram_total_gb:.1f} GiB")
    console.ok(
        tr("Configuración lista: {path}", "Config ready:   {path}", path=config.config_file)
        + (tr(" (creada)", " (created)") if cfg_created else tr(" (existente)", " (existing)"))
    )
    console.ok(
        tr("Presets listos:      {path}", "Presets ready:  {path}", path=config.models_ini)
        + (
            tr(" (creado)", " (created)")
            if ini_created
            else tr(" ({n} preset/s)", " ({n} preset(s))", n=len(presets))
        )
    )

    # Step 2: llama-server binary
    if config.server_binary:
        console.ok(
            tr(
                "llama-server detectado en {path}",
                "llama-server detected at {path}",
                path=config.server_binary,
            )
        )
    else:
        console.warn(
            tr(
                "No se detectó 'llama-server' en PATH.",
                "'llama-server' was not found on PATH.",
            )
        )
        if console.is_interactive() and not console.assume_yes:
            if console.confirm(
                tr(
                    "¿Descargar e instalar el binario oficial de llama.cpp ahora?",
                    "Download and install the official llama.cpp binary now?",
                ),
                default=True,
            ):
                install_llama_server(config, console)
        else:
            console.info(
                tr(
                    "Instálalo cuando quieras con: llmctl server install",
                    "Install it anytime with: llmctl server install",
                )
            )

    # Step 3: Initial models
    if not presets:
        if ollama_dir is not None:
            console.info(
                tr(
                    "Se detectaron modelos de Ollama en {path}.",
                    "Detected Ollama models in {path}.",
                    path=ollama_dir,
                )
            )
            if (
                console.is_interactive()
                and not console.assume_yes
                and console.confirm(
                    tr(
                        "¿Importar tus modelos de Ollama a models.ini sin copiar archivos?",
                        "Import your Ollama models into models.ini without copying files?",
                    ),
                    default=True,
                )
            ):
                run_import_ollama(config, console, ollama_dir=ollama_dir, import_all=True)
        elif (
            console.is_interactive()
            and not console.assume_yes
            and console.confirm(
                tr(
                    "¿Quieres buscar y añadir tu primer modelo desde Hugging Face ahora?",
                    "Search and add your first model from Hugging Face now?",
                ),
                default=False,
            )
        ):
            run_interactive_add(config, console)

    # Step 4: Completion & next steps
    console.line("")
    console.header(tr("Siguientes pasos", "Next steps"))
    console.info(
        tr(
            "Autocompletado ({sh}):  {cmd}",
            "Shell completion ({sh}): {cmd}",
            sh=shell_name,
            cmd=completion_cmd,
        )
    )
    console.info(
        tr(
            "Arrancar servidor:        llmctl on && llmctl top",
            "Start server:            llmctl on && llmctl top",
        )
    )
    console.info(
        tr(
            "Buscar modelos en vivo:   llmctl add -i",
            "Browse models live:      llmctl add -i",
        )
    )
    console.info(
        tr(
            "Chatear en terminal:      llmctl chat",
            "Chat in terminal:        llmctl chat",
        )
    )
    return 0
