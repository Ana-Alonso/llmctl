"""Main CLI entrypoint, command dispatch, and interactive menu for llmctl."""

from __future__ import annotations

import argparse
import getpass
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

from llmctl import __version__
from llmctl.bench import DEFAULT_BENCH_PROMPT, run_benchmark
from llmctl.cache import (
    delete_cached_models,
    dir_size_bytes,
    find_orphan_models,
    find_repo_cache_matches,
    format_bytes,
    is_repo_shared,
)
from llmctl.chat import run_chat
from llmctl.completions import generate_completion
from llmctl.config import (
    AppConfig,
    delete_profile,
    list_profiles,
    load_config,
    parse_rigor_level,
    save_profile,
    set_active_profile,
    set_config_homelab,
    set_config_web_proxy,
    write_default_config,
)
from llmctl.doctor import run_doctor
from llmctl.gguf import (
    GgufError,
    estimate_vram_fit,
    inspect_hf_repo_gguf,
    parse_gguf_header,
    parse_remote_gguf_url,
    recommend_preset_updates,
    resolve_preset_gguf,
)
from llmctl.hardware import detect_hardware
from llmctl.hf import add_local_model_preset, add_model_preset, run_get_model, run_interactive_add
from llmctl.history import run_history
from llmctl.http_client import HttpError, request_json
from llmctl.i18n import resolve_lang, set_lang, tr
from llmctl.importer import (
    run_import_jan,
    run_import_lmstudio,
    run_import_ollama,
    run_scan_directory,
)
from llmctl.init_wizard import run_init_wizard
from llmctl.integrate import SUPPORTED_INTEGRATIONS, render_shell_env, run_integrate
from llmctl.presets import (
    clone_preset,
    ensure_ini,
    list_presets,
    remove_preset,
    set_preset_options,
)
from llmctl.research import run_research_cli, run_research_history_cli
from llmctl.server_installer import install_llama_server, server_install_info
from llmctl.service import select_backend
from llmctl.service.base import (
    list_loaded_router_models,
    list_router_models,
    load_model_via_api,
    unload_model_via_api,
)
from llmctl.shell_cmd import run_shell_cmd_assistant
from llmctl.skills import add_skill, import_local_skills, list_skills, remove_skill, run_skill
from llmctl.tester import run_test_suite
from llmctl.top import run_top
from llmctl.ui import Console, SelectOption, open_in_editor, suggest_closest
from llmctl.validator import run_validate
from llmctl.web_ui import run_web_server

ALL_KNOWN_COMMANDS = [
    "get",
    "add",
    "buscar",
    "set",
    "show",
    "clone",
    "inspect",
    "tune",
    "validate",
    "cmd",
    "history",
    "rm",
    "borrar",
    "ls",
    "list",
    "ps",
    "load",
    "chat",
    "research",
    "web",
    "work",
    "bench",
    "pull",
    "clean",
    "test",
    "gpu",
    "vram",
    "top",
    "import",
    "scan",
    "doctor",
    "free",
    "unload",
    "on",
    "start",
    "off",
    "stop",
    "restart",
    "status",
    "logs",
    "config",
    "tunnel",
    "ssh",
    "data",
    "learn",
    "memory",
    "project",
    "mcp",
    "schedule",
    "user",
    "notify",
    "rag",
    "node",
    "push",
    "slash",
    "commands",
    "code",
    "update",
    "uninstall",
    "service",
    "profile",
    "server",
    "skill",
    "init",
    "env",
    "integrate",
    "completion",
    "help",
]


def _core_help_groups() -> list[tuple[str, list[tuple[str, str]]]]:
    """Compact daily-use command list shown by default in `llmctl --help`."""
    return [
        (
            tr("Uso diario", "Daily workflow"),
            [
                (
                    "chat [alias] [prompt]",
                    tr(
                        "Chatear en terminal (razonamiento oculto, formato adaptado y @archivos)",
                        "Terminal chat (clean output, thinking spinner, @files & workspace tools)",
                    ),
                ),
                (
                    "code [alias] [prompt]",
                    tr(
                        "Asistente de código en el directorio actual (lee/edita con aprobación)",
                        "Coding agent in the current directory (read/edit with approval)",
                    ),
                ),
                (
                    "web",
                    tr("Abrir la interfaz web local en :8080", "Open the local Web UI on :8080"),
                ),
                (
                    "get [repo/archivo]",
                    tr(
                        "Buscar, ajustar al hardware, descargar y añadir un modelo GGUF",
                        "Search, auto-tune for hardware, download and add a GGUF model",
                    ),
                ),
                (
                    "ls / ps",
                    tr(
                        "Listar modelos locales (ls) o modelos cargados en memoria (ps)",
                        "List local presets (ls) or models loaded in memory (ps)",
                    ),
                ),
            ],
        ),
        (
            tr("Servidor y configuración", "Server & setup"),
            [
                (
                    "on / off / restart",
                    tr(
                        "Encender, apagar o reiniciar el servicio en segundo plano",
                        "Start, stop, or restart the background service",
                    ),
                ),
                (
                    "status / doctor",
                    tr(
                        "Ver estado del servidor o diagnosticar entorno y hardware",
                        "Check server status or diagnose environment & hardware",
                    ),
                ),
                (
                    "config [--port/--host]",
                    tr(
                        "Cambiar puerto/IP, --models-max, --set-homelab o ver config",
                        "Change port/host, --models-max, --set-homelab, or inspect config",
                    ),
                ),
                (
                    "update",
                    tr(
                        "Actualizar llmctl a la última versión (y propagar por SSH)",
                        "Update llmctl to the latest release (and propagate over SSH)",
                    ),
                ),
            ],
        ),
        (
            tr("Red, SSH y nodos", "Network, SSH & nodes"),
            [
                (
                    "node [acción]",
                    tr(
                        "Nodos híbridos: ls, add, edit, bridge, invite, link, transfer-data, rm",
                        "Hybrid nodes: ls, add, edit, bridge, invite, link, transfer-data, rm",
                    ),
                ),
                (
                    "user [acción]",
                    tr(
                        "Usuarios aislados y compartición: ls, add, use, rm, sharing, space",
                        "Isolated users & node sharing: ls, add, use, rm, sharing, space",
                    ),
                ),
                (
                    "ssh [ls|close]",
                    tr(
                        "Ver conexiones/túneles SSH abiertos y cerrarlos de forma segura",
                        "Inspect open SSH connections/tunnels and close them safely",
                    ),
                ),
                (
                    "tunnel [target]",
                    tr(
                        "Abrir túnel SSH seguro hacia tu servidor homelab",
                        "Open a secure SSH tunnel to your homelab server",
                    ),
                ),
            ],
        ),
    ]


def _help_groups() -> list[tuple[str, list[tuple[str, str]]]]:
    return [
        (
            tr("Modelos y presets", "Models & presets"),
            [
                (
                    "get [repo|gguf]",
                    tr(
                        "Todo en uno: inspect + ajuste VRAM/RAM + add + tune + pull (-i buscar)",
                        "All-in-one: inspect + hardware fit + add + tune + pull (-i search)",
                    ),
                ),
                (
                    "add [repo|gguf]",
                    tr(
                        "Añadir modelo HF o .gguf local (-i búsqueda en vivo)",
                        "Add HF repo or local .gguf (-i live search)",
                    ),
                ),
                (
                    "import <src>",
                    tr(
                        "Importar modelos de Ollama, LM Studio o Jan sin duplicar espacio",
                        "Zero-copy import from Ollama, LM Studio, or Jan",
                    ),
                ),
                (
                    "scan <dir>",
                    tr(
                        "Escanear carpeta local buscando .gguf (--add para registrar)",
                        "Scan local folder for .gguf files (--add to register)",
                    ),
                ),
                (
                    "show [alias]",
                    tr(
                        "Ver todas las opciones y archivo GGUF de un preset",
                        "Inspect all options and resolved GGUF for a preset",
                    ),
                ),
                (
                    "set <alias> k=v",
                    tr(
                        "Editar o quitar (--unset) opciones de un preset",
                        "Edit or unset (--unset) preset options",
                    ),
                ),
                (
                    "clone <src> <dst>",
                    tr(
                        "Duplicar un preset con overrides opcionales (k=v)",
                        "Duplicate a preset with optional key=value overrides",
                    ),
                ),
                (
                    "rm [alias]",
                    tr(
                        "Eliminar un preset (-i selector, --purge caché)",
                        "Remove a preset (-i picker, --purge cache)",
                    ),
                ),
                (
                    "ls",
                    tr(
                        "Listar presets configurados y tamaño de caché",
                        "List configured presets and cache footprint",
                    ),
                ),
                (
                    "ps",
                    tr(
                        "Ver modelos cargados y disponibles en el router",
                        "Show loaded and available router models",
                    ),
                ),
                (
                    "load [alias]",
                    tr(
                        "Cargar un modelo concreto en VRAM (selector si se omite)",
                        "Load a specific model into VRAM (picker if omitted)",
                    ),
                ),
                (
                    "unload [alias]",
                    tr(
                        "Descargar un modelo de VRAM (--all libera todos)",
                        "Unload a specific model from VRAM (--all frees all)",
                    ),
                ),
                (
                    "pull [alias]",
                    tr(
                        "Pre-descargar y cargar un modelo vía llama-server",
                        "Pre-download and load a model via llama-server",
                    ),
                ),
                (
                    "clean",
                    tr(
                        "Detectar y limpiar modelos huérfanos en caché",
                        "Find and remove orphaned HF cache folders",
                    ),
                ),
            ],
        ),
        (
            tr("Interacción y pruebas", "Interaction & testing"),
            [
                (
                    "chat | code [alias]",
                    tr(
                        "Chat y agente de código CLI (lee/edita archivos del directorio, "
                        "@ruta, detecta nodo/central)",
                        "Terminal chat & CLI coding agent (read/edit workspace files, "
                        "@path, host/node detection)",
                    ),
                ),
                (
                    "slash [acción]",
                    tr(
                        "Comandos / personalizados de chat y Telegram (ls, add, rm)",
                        "Custom / slash commands for chat & Telegram (ls, add, rm)",
                    ),
                ),
                (
                    "research [alias]",
                    tr(
                        "Deep Research multimodal (PDF/DOCX/img, rigor 1-5, export .md/.docx)",
                        "Multimodal Deep Research (PDF/DOCX/img, rigor 1-5, export .md/.docx)",
                    ),
                ),
                (
                    "web",
                    tr(
                        "Abrir Web UI local estilo Gemini (Chat + Deep Research + .docx/.md)",
                        "Launch local Gemini-style Web UI (Chat + Deep Research + .docx/.md)",
                    ),
                ),
                (
                    "cmd <tarea>",
                    tr(
                        "Asistente de comandos shell en lenguaje natural (con confirmación)",
                        "Natural-language shell command generator (with safe confirmation)",
                    ),
                ),
                (
                    "history",
                    tr(
                        "Buscar historial local SQLite de chats y benchmarks",
                        "Search local SQLite chat & benchmark history",
                    ),
                ),
                (
                    "test [alias]",
                    tr(
                        "Suite auto-detectada (texto, visión, tools, embed, FIM)",
                        "Auto-detected capability suite (text, vision, tools, embed, FIM)",
                    ),
                ),
                (
                    "bench <aliases>",
                    tr(
                        "Comparar TTFT, prompt tok/s, gen tok/s y VRAM",
                        "Compare TTFT, prompt tok/s, gen tok/s, and VRAM",
                    ),
                ),
            ],
        ),
        (
            tr("Hardware, GGUF y monitor", "Hardware, GGUF & monitor"),
            [
                (
                    "inspect [target]",
                    tr(
                        "Leer cabecera GGUF y calcular VRAM + KV cache real",
                        "Parse GGUF metadata and compute exact VRAM + KV-cache fit",
                    ),
                ),
                (
                    "tune [alias]",
                    tr(
                        "Calcular y aplicar (--apply) ajustes óptimos a tu GPU/RAM",
                        "Compute and apply (--apply) optimal GPU/KV settings",
                    ),
                ),
                (
                    "top",
                    tr(
                        "Monitor en vivo a pantalla completa (teclas q/r/f)",
                        "Live fullscreen dashboard (hotkeys q/r/f)",
                    ),
                ),
                (
                    "gpu",
                    tr(
                        "Ver VRAM/Metal/Vulkan, núcleos CPU y RAM",
                        "Show VRAM/Metal/Vulkan, CPU cores, and RAM",
                    ),
                ),
                (
                    "free",
                    tr(
                        "Liberar VRAM vía API router o reinicio",
                        "Reclaim VRAM via router unload or restart",
                    ),
                ),
                (
                    "doctor",
                    tr(
                        "Diagnosticar entorno, binario, hardware y servicio",
                        "Diagnose environment, binary, hardware, and service",
                    ),
                ),
                (
                    "validate",
                    tr(
                        "Auditar models.ini (flags de router, typos, rutas y riesgo OOM)",
                        "Lint models.ini (router flags, typos, broken paths & OOM risks)",
                    ),
                ),
            ],
        ),
        (
            tr("Servicio, perfiles y binarios", "Service, profiles & binaries"),
            [
                (
                    "on | off | restart",
                    tr(
                        "Iniciar, detener o reiniciar llama-server",
                        "Start, stop, or restart llama-server",
                    ),
                ),
                (
                    "status | logs",
                    tr(
                        "Ver estado del servicio y logs en tiempo real",
                        "Inspect service status and follow logs",
                    ),
                ),
                (
                    "config",
                    tr(
                        "Editar config (--port, --host, --models-max, --set-homelab, --show)",
                        "Edit config (--port, --host, --models-max, --set-homelab, --show)",
                    ),
                ),
                (
                    "tunnel [target]",
                    tr(
                        "Abrir túnel SSH seguro al homelab configurado",
                        "Open a secure SSH tunnel to your configured homelab",
                    ),
                ),
                (
                    "ssh [ls|close]",
                    tr(
                        "Listar conexiones/túneles SSH abiertos y cerrarlos por PID o destino",
                        "List open SSH connections/tunnels and close them by PID or target",
                    ),
                ),
                (
                    "node [acción]",
                    tr(
                        "Modo híbrido: ls, add, edit, test, bridge, invite, link, unlink, "
                        "transfer-data, rm",
                        "Hybrid mode: ls, add, edit, test, bridge, invite, link, unlink, "
                        "transfer-data, rm",
                    ),
                ),
                (
                    "push <modelo> [ssh]",
                    tr(
                        "Enviar un .gguf local al servidor tras comprobar si cabe en su hardware",
                        "Push a local .gguf to a remote server after verifying hardware fit",
                    ),
                ),
                (
                    "data [acción]",
                    tr(
                        "Control total de tus datos: ver rutas, exportar ZIP, importar o purgar",
                        "Full data control: inspect paths, export ZIP, import, or purge",
                    ),
                ),
                (
                    "learn <dato>",
                    tr(
                        "Guardar un recuerdo en tu memoria personal (o usa /learn en chat)",
                        "Save a fact to your personal user memory (or use /learn in chat)",
                    ),
                ),
                (
                    "memory [acción]",
                    tr(
                        "Gestionar memoria del usuario (ls, add, rm, clear, on/off)",
                        "Manage user context memory (ls, add, rm, clear, on/off)",
                    ),
                ),
                (
                    "rag [acción]",
                    tr(
                        "RAG híbrido local: stats, reindex (--embed), search",
                        "Local hybrid RAG: stats, reindex (--embed), search",
                    ),
                ),
                (
                    "project [acción]",
                    tr(
                        "Gestionar proyectos aislados (ls, create, show, edit, rm)",
                        "Manage isolated projects (ls, create, show, edit, rm)",
                    ),
                ),
                (
                    "mcp [acción]",
                    tr(
                        "Gestionar conectores MCP (ls, catalog, add, connect, on/off, rm)",
                        "Manage MCP connectors (ls, catalog, add, connect, on/off, rm)",
                    ),
                ),
                (
                    "schedule [acción]",
                    tr(
                        "Tareas programadas (ls, add --offline-policy, run, runs, on/off, rm)",
                        "Scheduled tasks (ls, add --offline-policy, run, runs, on/off, rm)",
                    ),
                ),
                (
                    "notify [acción]",
                    tr(
                        "Configurar y probar avisos por Telegram o Discord (show, set, test)",
                        "Configure and test Telegram or Discord alerts (show, set, test)",
                    ),
                ),
                (
                    "profile",
                    tr(
                        "Gestionar perfiles locales y remotos (con API key)",
                        "Manage local and remote profiles (with API key)",
                    ),
                ),
                (
                    "service",
                    tr(
                        "Instalar/inspeccionar systemd, launchd o proceso",
                        "Install/inspect systemd, launchd, or process service",
                    ),
                ),
                (
                    "server",
                    tr(
                        "Instalar/actualizar binario oficial llama-server (ggml-org/llama.cpp)",
                        "Install/update official llama-server binary (ggml-org/llama.cpp)",
                    ),
                ),
                (
                    "update",
                    tr(
                        "Actualizar llmctl en local o propagar a nodos por SSH (--check, --nodes)",
                        "Update llmctl locally or propagate to nodes via SSH (--check, --nodes)",
                    ),
                ),
                (
                    "uninstall",
                    tr(
                        "Detener servicios y desinstalar llmctl limpiamente (--purge-data)",
                        "Stop services and cleanly uninstall llmctl (--purge-data)",
                    ),
                ),
            ],
        ),
        (
            tr("Skills y utilidades", "Skills & utilities"),
            [
                (
                    "skill",
                    tr(
                        "Instalar, importar, listar y ejecutar bundles SKILL.md",
                        "Install, import, list, and run SKILL.md bundles",
                    ),
                ),
                (
                    "env",
                    tr(
                        "Exportar OPENAI_BASE_URL / OPENAI_API_KEY para tu shell",
                        "Export OPENAI_BASE_URL / OPENAI_API_KEY for your shell",
                    ),
                ),
                (
                    "integrate <tool>",
                    tr(
                        "Config para opencode, continue, cline, aider, zed, claude-code",
                        "Config for opencode, continue, cline, aider, zed, claude-code",
                    ),
                ),
                (
                    "init",
                    tr(
                        "Asistente guiado de configuración inicial",
                        "Guided first-run onboarding wizard",
                    ),
                ),
                (
                    "completion <sh>",
                    tr(
                        "Generar autocompletado (bash, zsh, fish, powershell)",
                        "Generate shell completions (bash, zsh, fish, powershell)",
                    ),
                ),
            ],
        ),
    ]


INVALID_CHOICE_RE = re.compile(r"invalid choice:\s*'([^']+)'")


class FriendlyArgumentParser(argparse.ArgumentParser):
    """ArgumentParser with clean human errors and 'Did you mean?' suggestions."""

    def error(self, message: str) -> NoReturn:
        console = Console(color_mode="auto")
        match = INVALID_CHOICE_RE.search(message)
        if match and self.prog == "llmctl":
            bad = match.group(1)
            console.error(tr("Comando desconocido: '{bad}'", "Unknown command: '{bad}'", bad=bad))
            close = suggest_closest(bad, ALL_KNOWN_COMMANDS)
            if close:
                joined = ", ".join(f"'{c}'" for c in close)
                console.hint(
                    tr("¿Quisiste decir {joined}?", "Did you mean {joined}?", joined=joined)
                )
            console.hint(
                tr(
                    "Usa 'llmctl --help' para ver los comandos o 'llmctl -i' para el menú.",
                    "Run 'llmctl --help' to list commands or 'llmctl -i' for the menu.",
                )
            )
            raise SystemExit(2)

        console.error(message)
        console.hint(
            tr(
                "Usa '{prog} --help' para ver las opciones disponibles.",
                "Run '{prog} --help' to see available options.",
                prog=self.prog,
            )
        )
        raise SystemExit(2)


def render_grouped_help(console: Console, *, extended: bool = False) -> None:
    """Print stylized banner, essential (or full `--extension`) help, flags, and examples."""
    subtitle = tr(
        "Local AI Control Plane · Zero Telemetry",
        "Local AI Control Plane · Zero Telemetry",
    )
    console.banner(__version__, subtitle)
    console.line(f"{console.bold(tr('Uso:', 'Usage:'))}")
    console.line(
        tr(
            "  llmctl <comando> [argumentos] [opciones]",
            "  llmctl <command> [arguments] [options]",
        )
    )
    console.line("  llmctl -i | --interactive")
    console.line("")

    groups = _help_groups() if extended else _core_help_groups()
    for group_title, items in groups:
        bullet = "▸ " if console.unicode else "> "
        console.line(console.bold(console.cyan(f"{bullet}{group_title}")))
        for cmd_col, desc in items:
            console.line(f"  {console.bold(f'{cmd_col:<22}')}  {desc}")
        console.line("")

    if not extended:
        console.line(console.bold(console.cyan(tr("Opciones principales", "Key global options"))))
        short_opts = [
            ("-i, --interactive", tr("Abrir menú interactivo", "Open interactive menu")),
            (
                "--json / -y / -q",
                tr("Salida JSON, auto-confirmar o silencioso", "JSON / yes / quiet"),
            ),
            ("-V, --version", tr("Mostrar versión instalada", "Show installed version")),
            (
                "--help --extension",
                tr(
                    "Mostrar TODOS los comandos avanzados (research, mcp, schedule, push, data...)",
                    "Show ALL advanced commands (research, mcp, schedule, push, data...)",
                ),
            ),
        ]
        for opt_col, desc in short_opts:
            console.line(f"  {opt_col:<22}  {console.dim(desc)}")
        console.line("")
        console.hint(
            tr(
                "Ayuda completa: llmctl --help --extension  |  Por comando: llmctl <cmd> --help",
                "Full command list: llmctl --help --extension  |  Per command: llmctl <cmd> --help",
            )
        )
        return

    console.line(console.bold(console.cyan(tr("Opciones globales", "Global options"))))
    global_opts = [
        (
            "-i, --interactive",
            tr("Abrir menú interactivo con flechas", "Open arrow-key interactive menu"),
        ),
        ("--lang <en|es>", tr("Idioma de la interfaz (auto|en|es)", "UI language (auto|en|es)")),
        ("--json", tr("Salida estructurada en JSON", "Structured JSON output")),
        (
            "-y, --yes",
            tr("Confirmar automáticamente sin preguntar", "Assume yes for confirmations"),
        ),
        (
            "-q, --quiet",
            tr("Reducir salida informativa (ideal para scripts)", "Minimal output for scripts"),
        ),
        ("-v, --verbose", tr("Mostrar trazas de depuración", "Enable debug tracing on stderr")),
        (
            "--profile <name>",
            tr("Usar un perfil de config.toml", "Use a named profile from config.toml"),
        ),
        (
            "--api-url / --api-key",
            tr("Sobrescribir endpoint y Bearer token", "Override API URL and Bearer token"),
        ),
        ("--backend <mode>", "auto | systemd | launchd | process | remote"),
        ("--no-color", tr("Desactivar colores ANSI", "Disable ANSI colors")),
        ("-V, --version", tr("Mostrar versión", "Show version")),
    ]
    for opt_col, desc in global_opts:
        console.line(f"  {opt_col:<22}  {console.dim(desc)}")

    console.line("")
    console.line(console.bold(console.cyan(tr("Ejemplos", "Examples"))))
    console.line(
        console.dim(
            tr(
                "  llmctl init                     # configuración guiada inicial",
                "  llmctl init                     # guided first-run setup",
            )
        )
    )
    console.line(
        console.dim(
            tr(
                "  llmctl inspect qwen             # metadatos GGUF y VRAM/KV cache real",
                "  llmctl inspect qwen             # GGUF metadata & real VRAM/KV fit",
            )
        )
    )
    console.line(
        console.dim(
            tr(
                '  llmctl chat qwen -f main.py "revisa este código"',
                '  llmctl chat qwen -f main.py "review this code"',
            )
        )
    )
    console.line(
        console.dim(
            tr(
                "  llmctl code                     # chat/agente CLI en el directorio actual",
                "  llmctl code                     # CLI coding agent in current directory",
            )
        )
    )
    console.line(
        console.dim(
            tr(
                "  llmctl node link http://ip:8080 # vincular este equipo como nodo híbrido",
                "  llmctl node link http://ip:8080 # link this device as a hybrid node",
            )
        )
    )
    console.line(
        console.dim(
            tr(
                "  llmctl update --nodes           # actualizar local y propagar a nodos SSH",
                "  llmctl update --nodes           # update local & propagate to SSH nodes",
            )
        )
    )
    console.line(
        console.dim(
            tr(
                "  llmctl top                      # monitor en vivo (q/r/f)",
                "  llmctl top                      # live monitor (q/r/f)",
            )
        )
    )
    console.line(
        console.dim(
            tr(
                "  llmctl <comando> --help         # ayuda detallada por comando",
                "  llmctl <command> --help         # detailed per-command help",
            )
        )
    )


def _add_global_flags(parser: argparse.ArgumentParser, *, suppress_defaults: bool = False) -> None:
    default_bool = argparse.SUPPRESS if suppress_defaults else False
    default_none = argparse.SUPPRESS if suppress_defaults else None
    parser.add_argument(
        "--json",
        dest="json_mode",
        action="store_true",
        default=default_bool,
        help="Formatear salida como JSON",
    )
    parser.add_argument(
        "-y",
        "--yes",
        dest="assume_yes",
        action="store_true",
        default=default_bool,
        help="Confirmar automáticamente",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        default=default_bool,
        help="Modo silencioso (oculta mensajes informativos)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=default_bool,
        help="Mostrar detalles de depuración",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        default=default_bool,
        help="Desactivar colores ANSI en la salida",
    )
    parser.add_argument("--config", default=default_none, help="Ruta alternativa a config.toml")
    parser.add_argument("--ini", default=default_none, help="Ruta alternativa a models.ini")
    parser.add_argument(
        "--api-url",
        default=default_none,
        help="URL base de llama-server (ej: http://127.0.0.1:8080 o servidor remoto)",
    )
    parser.add_argument(
        "--api-key",
        default=default_none,
        help="API key Bearer para servidores protegidos con --api-key",
    )
    parser.add_argument(
        "--profile",
        default=default_none,
        help="Nombre de perfil en config.toml (ej: local, homelab, default)",
    )
    parser.add_argument(
        "--backend",
        choices=["auto", "systemd", "launchd", "process", "remote"],
        default=default_none,
        help="Forzar backend de servicio",
    )
    parser.add_argument(
        "--lang",
        choices=["auto", "en", "es"],
        default=default_none,
        help="Idioma de salida / Output language (auto | en | es)",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = FriendlyArgumentParser(
        prog="llmctl",
        add_help=False,
        description=(
            "Gestor CLI multiplataforma para presets de llama-server (modo router), "
            "modelos GGUF de Hugging Face, hardware y skills."
        ),
    )
    parser.add_argument("-h", "--help", dest="show_help", action="store_true", help="Mostrar ayuda")
    parser.add_argument(
        "--extension",
        "--extended",
        dest="help_extension",
        action="store_true",
        help="Con --help, mostrar todos los comandos avanzados",
    )
    parser.add_argument("-V", "--version", action="version", version=f"llmctl {__version__}")
    parser.add_argument(
        "-i", "--interactive", action="store_true", help="Abrir el menú interactivo principal"
    )
    parser.add_argument(
        "--set-homelab",
        dest="root_set_homelab",
        action="store_true",
        help="Abrir asistente de configuración de modo servidor local (Homelab)",
    )
    _add_global_flags(parser, suppress_defaults=False)

    shared = FriendlyArgumentParser(add_help=False)
    _add_global_flags(shared, suppress_defaults=True)

    sub = parser.add_subparsers(dest="command", metavar="<comando>")

    # get (all-in-one inspect + fit check + add + tune + pull)
    p_get = sub.add_parser(
        "get",
        parents=[shared],
        help="Todo en uno: inspeccionar, comprobar VRAM/RAM, añadir optimizado y cargar un modelo",
    )
    p_get.add_argument(
        "target",
        nargs="?",
        help="Repo HF (org/repo[:quant]), URL o ruta .gguf local (opcional: abre búsqueda HF)",
    )
    p_get.add_argument("-n", "--name", help="Alias/ID personalizado para models.ini")
    p_get.add_argument("--ctx", type=int, help="Tamaño de contexto objetivo")
    p_get.add_argument(
        "--kv-type",
        choices=["f16", "q8_0", "q4_0"],
        help="Cuantización de KV cache (f16 | q8_0 | q4_0)",
    )
    p_get.add_argument(
        "-i", "--interactive", action="store_true", help="Buscar interactivamente en Hugging Face"
    )
    p_get.add_argument(
        "--no-pull",
        action="store_true",
        help="Solo inspeccionar, añadir y optimizar en models.ini sin descargar/cargar",
    )
    p_get.add_argument(
        "--no-restart", action="store_true", help="No reiniciar el router tras añadir el preset"
    )
    p_get.add_argument(
        "--force",
        action="store_true",
        help="Continuar incluso si el modelo supera la VRAM + RAM disponible",
    )

    # add / buscar
    p_add = sub.add_parser(
        "add", aliases=["buscar"], parents=[shared], help="Añadir o buscar un modelo GGUF"
    )
    p_add.add_argument(
        "repo",
        nargs="?",
        help="Repositorio HF (org/modelo:Q4_K_M) o ruta a un archivo .gguf local",
    )
    p_add.add_argument(
        "-i", "--interactive", action="store_true", help="Búsqueda interactiva en vivo en HF"
    )
    p_add.add_argument("-n", "--name", help="Alias personalizado para el preset")
    p_add.add_argument("--file", dest="hf_file", help="Nombre exacto de archivo .gguf (hf-file)")
    p_add.add_argument("--mmproj", dest="mmproj_file", help="Ruta local a un archivo mmproj .gguf")
    p_add.add_argument(
        "--mmproj-url", help="URL directa al proyector multimodal .gguf (mmproj-url)"
    )
    p_add.add_argument(
        "--auto-mmproj",
        action="store_true",
        help="Detectar y añadir automáticamente mmproj-url si existe en el repo HF",
    )
    p_add.add_argument(
        "--cpu-optimize",
        action="store_true",
        help="Configurar threads (núcleos físicos) y ctx-size óptimos para CPU",
    )
    p_add.add_argument(
        "--cpu-moe", action="store_true", help="Activar offload automático de expertos MoE a RAM"
    )
    p_add.add_argument("--n-cpu-moe", type=int, help="Número exacto de capas MoE en RAM (ej: 30)")
    p_add.add_argument(
        "--no-restart", action="store_true", help="No reiniciar el router tras editar models.ini"
    )

    # set
    p_set = sub.add_parser(
        "set", parents=[shared], help="Modificar o eliminar opciones de un preset en models.ini"
    )
    p_set.add_argument("alias", help="Alias del preset existente")
    p_set.add_argument(
        "pairs", nargs="*", help="Pares clave=valor (ej: ctx-size=16384 threads=8 temp=0.2)"
    )
    p_set.add_argument(
        "--unset", action="append", default=[], help="Eliminar una clave del preset (repetible)"
    )
    p_set.add_argument(
        "--no-restart", action="store_true", help="No reiniciar el router tras editar models.ini"
    )

    # show
    p_show = sub.add_parser(
        "show", parents=[shared], help="Mostrar todas las opciones y GGUF resuelto de un preset"
    )
    p_show.add_argument("alias", nargs="?", help="Alias del preset (opcional: abre selector)")

    # clone
    p_clone = sub.add_parser(
        "clone", parents=[shared], help="Duplicar un preset en models.ini con overrides opcionales"
    )
    p_clone.add_argument("source", help="Alias del preset origen")
    p_clone.add_argument("target", help="Nombre del nuevo alias destino")
    p_clone.add_argument("pairs", nargs="*", help="Overrides clave=valor opcionales")
    p_clone.add_argument(
        "--unset", action="append", default=[], help="Eliminar una clave del clon (repetible)"
    )
    p_clone.add_argument(
        "--no-restart", action="store_true", help="No reiniciar el router tras clonar"
    )

    # inspect
    p_insp = sub.add_parser(
        "inspect",
        parents=[shared],
        help="Leer metadatos de cabecera GGUF y calcular VRAM + KV cache real",
    )
    p_insp.add_argument("target", nargs="?", help="Alias de preset o ruta a un archivo .gguf local")
    p_insp.add_argument("--ctx", type=int, help="Tamaño de contexto para estimar KV cache")
    p_insp.add_argument(
        "--kv-type",
        choices=["f16", "q8_0", "q4_0"],
        help="Cuantización de KV cache (f16 | q8_0 | q4_0)",
    )

    # tune
    p_tune = sub.add_parser(
        "tune",
        parents=[shared],
        help="Calcular y aplicar ajustes óptimos (ctx, ngl, KV quant) según tu hardware",
    )
    p_tune.add_argument("alias", nargs="?", help="Alias del preset (opcional: abre selector)")
    p_tune.add_argument("--ctx", type=int, help="Tamaño de contexto objetivo")
    p_tune.add_argument(
        "--kv-type",
        choices=["f16", "q8_0", "q4_0"],
        help="Forzar cuantización de KV cache (f16 | q8_0 | q4_0)",
    )
    p_tune.add_argument(
        "--apply", action="store_true", help="Guardar automáticamente las opciones recomendadas"
    )
    p_tune.add_argument(
        "--no-restart", action="store_true", help="No reiniciar el router tras aplicar"
    )

    # rm / borrar
    p_rm = sub.add_parser(
        "rm", aliases=["borrar"], parents=[shared], help="Eliminar un preset de models.ini"
    )
    p_rm.add_argument("alias", nargs="?", help="Alias del preset a eliminar")
    p_rm.add_argument(
        "-i", "--interactive", action="store_true", help="Elegir modelo de forma interactiva"
    )
    p_rm.add_argument(
        "-p", "--purge", action="store_true", help="Borrar también su carpeta de caché HF"
    )
    p_rm.add_argument(
        "--no-restart", action="store_true", help="No reiniciar el router tras eliminar"
    )

    # ls / list
    p_ls = sub.add_parser(
        "ls", aliases=["list"], parents=[shared], help="Listar presets y espacio en caché"
    )
    p_ls.add_argument(
        "--names-only",
        action="store_true",
        help="Imprimir solo los nombres de alias (útil para autocompletado)",
    )

    # ps
    sub.add_parser("ps", parents=[shared], help="Ver modelos cargados y disponibles en el router")

    # chat (also aliased as `code` for Claude Code / Antigravity CLI workspace mode)
    p_chat = sub.add_parser(
        "chat",
        aliases=["code"],
        parents=[shared],
        help=(
            "Chatear en terminal con acceso al directorio actual "
            "(leer/buscar/editar archivos, modo CLI estilo agente)"
        ),
    )
    p_chat.add_argument("alias", nargs="?", help="Alias del modelo (o alias@nodo; opcional)")
    p_chat.add_argument("prompt", nargs="*", help="Prompt opcional (modo one-shot si se indica)")
    p_chat.add_argument("-s", "--system", default="", help="Prompt de sistema opcional")
    ws_grp = p_chat.add_mutually_exclusive_group()
    ws_grp.add_argument(
        "--workspace",
        "--agent",
        dest="workspace_mode",
        action="store_true",
        default=None,
        help="Activar herramientas de lectura/edición en el directorio actual (activo en TTY)",
    )
    ws_grp.add_argument(
        "--no-workspace",
        "--no-agent",
        dest="workspace_mode",
        action="store_false",
        help="Desactivar herramientas de lectura/edición de archivos en el directorio actual",
    )
    p_chat.add_argument(
        "--cwd",
        dest="workspace_dir",
        default="",
        help="Directorio de trabajo raíz para el agente CLI (default: directorio actual)",
    )
    p_chat.add_argument(
        "-f",
        "--file",
        dest="files",
        action="append",
        default=[],
        help="Adjuntar archivo de texto/código al mensaje (repetible)",
    )
    p_chat.add_argument(
        "--image",
        dest="images",
        action="append",
        default=[],
        help="Adjuntar imagen para modelos multimodales (repetible)",
    )
    p_chat.add_argument("--temp", type=float, default=0.7, help="Temperatura (default: 0.7)")
    p_chat.add_argument("--max-tokens", type=int, help="Límite máximo de tokens generados")
    p_chat.add_argument("--no-stream", action="store_true", help="Desactivar streaming SSE")
    p_chat.add_argument(
        "--show-thinking",
        "--show-think",
        dest="show_think",
        action="store_true",
        help="Mostrar bloques de razonamiento [Thinking] (ocultos por defecto)",
    )
    p_chat.add_argument(
        "--no-think",
        action="store_true",
        help="Ocultar bloques de razonamiento [Thinking] (comportamiento por defecto)",
    )
    p_chat.add_argument(
        "--reasoning-effort",
        "--reasoning",
        dest="reasoning_effort",
        choices=["auto", "low", "medium", "high", "bajo", "medio", "alto"],
        default="auto",
        help="Nivel de razonamiento del modelo (auto, low, medium, high)",
    )
    p_chat.add_argument(
        "--no-log", action="store_true", help="No guardar este turno en el historial SQLite"
    )
    p_chat.add_argument(
        "--ephemeral",
        "--temporary",
        dest="ephemeral",
        action="store_true",
        help="Chat temporal: no guarda historial ni usa/aprende memoria del usuario",
    )
    p_chat.add_argument(
        "--project",
        dest="chat_project",
        default="",
        help="Ejecutar chat dentro de un proyecto aislado (nombre o ID)",
    )

    # research (Gemini-style Deep Research)
    p_res = sub.add_parser(
        "research",
        parents=[shared],
        help=(
            "Deep Research multimodal (Vision+Tools+Thinking) con baremo académico "
            "y export .md/.docx"
        ),
    )
    p_res.add_argument(
        "alias", nargs="?", help="Alias del modelo (requiere visión + tools + thinking)"
    )
    p_res.add_argument(
        "topic", nargs="*", help="Tema de investigación (opcional si adjuntas archivos)"
    )
    p_res.add_argument(
        "-f",
        "--file",
        dest="files",
        action="append",
        default=[],
        help="Adjuntar PDF, DOCX, MD, XLSX, PPTX, ODT, código, carpeta o imagen (repetible)",
    )
    p_res.add_argument(
        "--image",
        dest="images",
        action="append",
        default=[],
        help="Adjuntar imagen para análisis visual (repetible)",
    )
    p_res.add_argument(
        "--depth",
        choices=["quick", "standard", "deep"],
        help="Profundidad de investigación (quick | standard | deep)",
    )
    p_res.add_argument(
        "--rigor",
        help="Baremo académico 1..5 o nombre (general|balanced|technical|academic|strict-academic)",
    )
    p_res.add_argument(
        "--provider",
        choices=["duckduckgo", "searxng", "brave", "tavily"],
        help="Motor de búsqueda web (default: config.toml o duckduckgo)",
    )
    p_res.add_argument(
        "--local-only",
        action="store_true",
        help="Investigar y sintetizar solo a partir de los documentos/imágenes adjuntos (sin web)",
    )
    p_res.add_argument("--max-sources", type=int, help="Máximo de fuentes web a consultar")
    p_res.add_argument("--out", dest="out_md", help="Guardar informe final en Markdown (.md)")
    p_res.add_argument("--docx", dest="out_docx", help="Exportar informe final a Word (.docx)")
    p_res.add_argument(
        "--ignore-capabilities",
        action="store_true",
        help="[Avanzado] Omitir el gate estricto Vision+Tools+Thinking para pruebas locales",
    )
    p_res.add_argument(
        "--list", dest="list_reports", action="store_true", help="Listar informes guardados"
    )
    p_res.add_argument(
        "--show", dest="show_id", type=int, help="Mostrar un informe guardado por ID"
    )
    p_res.add_argument(
        "--export",
        dest="export_args",
        nargs=2,
        metavar=("ID", "PATH"),
        help="Re-exportar un informe guardado por ID a .md o .docx",
    )

    # web (local Web UI + optional transparent reverse proxy on :8080)
    p_web = sub.add_parser(
        "web",
        parents=[shared],
        help="Levantar Web UI local + proxy transparente opcional en :8080 para llama-server",
    )
    p_web.add_argument(
        "--host", default="127.0.0.1", help="Interfaz de escucha (default: 127.0.0.1)"
    )
    p_web.add_argument(
        "--port",
        type=int,
        default=None,
        help="Puerto HTTP local (default: 8765, o 8080 con --proxy)",
    )
    p_web.add_argument(
        "--proxy",
        action="store_true",
        help=(
            "Modo proxy transparente en :8080 (reenvía /v1/*, /models, /slots, /health "
            "a llama-server)"
        ),
    )
    p_web.add_argument(
        "--upstream",
        default="",
        help="URL de llama-server upstream (ej: http://127.0.0.1:8081)",
    )
    p_web.add_argument(
        "--start-server",
        action="store_true",
        help="Arrancar automáticamente llama-server interno en el puerto upstream (ej: 8081)",
    )
    p_web.add_argument("-m", "--model", dest="web_model", help="Alias de modelo inicial")
    p_web.add_argument(
        "--no-open", action="store_true", help="No abrir automáticamente el navegador"
    )

    # cmd (shell assistant)
    p_cmd = sub.add_parser(
        "cmd",
        parents=[shared],
        help="Traducir lenguaje natural a un comando de shell para tu SO",
    )
    p_cmd.add_argument("task", nargs="+", help="Descripción de la tarea en lenguaje natural")
    p_cmd.add_argument("-m", "--model", dest="cmd_model", help="Alias del modelo a usar")
    p_cmd.add_argument("--run", dest="execute", action="store_true", help="Confirmar y ejecutar")
    p_cmd.add_argument("--explain", action="store_true", help="Pedir explicación breve del comando")

    # history
    p_hist = sub.add_parser(
        "history",
        parents=[shared],
        help="Consultar o buscar en el historial local SQLite (chats y benchmarks)",
    )
    p_hist.add_argument("-n", "--limit", type=int, default=20, help="Máximo de entradas")
    p_hist.add_argument("-m", "--model", dest="hist_model", help="Filtrar por alias de modelo")
    p_hist.add_argument("-s", "--search", help="Buscar texto en prompts y respuestas")
    p_hist.add_argument(
        "--bench", dest="show_bench", action="store_true", help="Mostrar historial de benchmarks"
    )
    p_hist.add_argument("--clear", action="store_true", help="Borrar base de datos de historial")

    # validate
    p_val = sub.add_parser(
        "validate",
        parents=[shared],
        help="Auditar models.ini contra flags ignorados, typos, rutas rotas y riesgo OOM",
    )
    p_val.add_argument(
        "--no-vram",
        action="store_true",
        help="Omitir comprobación de ajuste VRAM/GGUF",
    )

    # bench
    p_bench = sub.add_parser(
        "bench", parents=[shared], help="Comparar TTFT y tokens/s entre uno o varios modelos"
    )
    p_bench.add_argument("aliases", nargs="+", help="Uno o más alias de modelos a comparar")
    p_bench.add_argument("--runs", type=int, default=1, help="Repeticiones por modelo (default: 1)")
    p_bench.add_argument(
        "--max-tokens", type=int, default=128, help="Tokens máximos por ejecución (default: 128)"
    )
    p_bench.add_argument(
        "--prompt", default=DEFAULT_BENCH_PROMPT, help="Prompt personalizado para el benchmark"
    )
    p_bench.add_argument(
        "--prompt-tokens",
        type=int,
        help="Generar prompt largo sintético de ~N tokens para medir prefill real",
    )
    p_bench.add_argument(
        "--markdown",
        action="store_true",
        help="Imprimir tabla Markdown lista para compartir en GitHub/Reddit",
    )

    # pull
    p_pull = sub.add_parser(
        "pull", parents=[shared], help="Pre-descargar y cargar un modelo vía llama-server"
    )
    p_pull.add_argument("alias", nargs="?", help="Alias del modelo (opcional: abre selector)")

    # load
    p_load = sub.add_parser(
        "load", parents=[shared], help="Cargar un modelo concreto en VRAM vía llama-server"
    )
    p_load.add_argument("alias", nargs="?", help="Alias del modelo (opcional: abre selector)")

    # unload
    p_unload = sub.add_parser(
        "unload",
        parents=[shared],
        help="Descargar un modelo concreto (o todos con --all) de la VRAM",
    )
    p_unload.add_argument(
        "alias", nargs="?", help="Alias del modelo a descargar (opcional: selector o todos)"
    )
    p_unload.add_argument(
        "--all",
        dest="unload_all",
        action="store_true",
        help="Descargar todos los modelos cargados en VRAM",
    )

    # clean
    p_clean = sub.add_parser(
        "clean", parents=[shared], help="Detectar y borrar modelos huérfanos en caché"
    )
    p_clean.add_argument("--dry-run", action="store_true", help="Mostrar huérfanos sin borrar nada")

    # test
    p_test = sub.add_parser(
        "test", parents=[shared], help="Probar capacidades, rendimiento y VRAM de un modelo"
    )
    p_test.add_argument("alias", nargs="?", help="Alias del modelo (opcional: abre selector)")
    mode_grp = p_test.add_mutually_exclusive_group()
    mode_grp.add_argument("--text", action="store_const", dest="mode", const="text")
    mode_grp.add_argument("--vision", action="store_const", dest="mode", const="vision")
    mode_grp.add_argument("--tools", action="store_const", dest="mode", const="tools")
    mode_grp.add_argument("--embed", action="store_const", dest="mode", const="embed")
    mode_grp.add_argument("--fim", action="store_const", dest="mode", const="fim")
    mode_grp.add_argument("--all", action="store_const", dest="mode", const="all")
    p_test.set_defaults(mode="auto")

    # gpu / vram
    sub.add_parser(
        "gpu", aliases=["vram"], parents=[shared], help="Ver uso actual de VRAM/Metal y RAM"
    )

    # top
    p_top = sub.add_parser(
        "top", parents=[shared], help="Panel en vivo de VRAM, RAM, CPU y modelos cargados"
    )
    p_top.add_argument(
        "-n", "--interval", type=float, default=1.5, help="Intervalo de refresco en segundos"
    )
    p_top.add_argument("--once", action="store_true", help="Mostrar una sola instantánea y salir")

    # import
    p_imp = sub.add_parser(
        "import",
        parents=[shared],
        help="Importar modelos GGUF sin copiar archivos (ollama, lmstudio, jan)",
    )
    imp_sub = p_imp.add_subparsers(dest="import_src", metavar="<fuente>")
    for src_name, src_help, dir_help in (
        ("ollama", "Importar modelos GGUF descargados por Ollama", "Ruta a ~/.ollama/models"),
        (
            "lmstudio",
            "Importar modelos GGUF descargados por LM Studio",
            "Ruta a ~/.lmstudio/models",
        ),
        ("jan", "Importar modelos GGUF descargados por Jan", "Ruta a ~/jan/models"),
    ):
        p_imp_src = imp_sub.add_parser(src_name, parents=[shared], help=src_help)
        p_imp_src.add_argument("--dir", dest="import_dir", help=dir_help)
        p_imp_src.add_argument(
            "--all", dest="import_all", action="store_true", help="Sin confirmar"
        )
        p_imp_src.add_argument(
            "--cpu-optimize", action="store_true", help="Añadir threads y ctx-size"
        )
        p_imp_src.add_argument("--no-restart", action="store_true", help="No reiniciar el router")

    # scan
    p_scan = sub.add_parser(
        "scan", parents=[shared], help="Escanear una carpeta local buscando modelos .gguf"
    )
    p_scan.add_argument("directory", help="Directorio local a escanear recursivamente")
    p_scan.add_argument(
        "--add", dest="register", action="store_true", help="Registrar en models.ini"
    )
    p_scan.add_argument("--cpu-optimize", action="store_true", help="Añadir threads y ctx-size")
    p_scan.add_argument("--no-restart", action="store_true", help="No reiniciar el router")

    # doctor
    sub.add_parser(
        "doctor", parents=[shared], help="Comprobar dependencias, hardware, rutas y servicio"
    )

    # free
    sub.add_parser("free", parents=[shared], help="Liberar toda la VRAM vía API router o reinicio")

    # service lifecycle shortcuts
    sub.add_parser("on", aliases=["start"], parents=[shared], help="Iniciar llama-server")
    sub.add_parser("off", aliases=["stop"], parents=[shared], help="Detener llama-server")
    sub.add_parser("restart", parents=[shared], help="Reiniciar llama-server")
    sub.add_parser("status", parents=[shared], help="Ver estado del servicio y del endpoint")

    p_logs = sub.add_parser("logs", parents=[shared], help="Mostrar logs de llama-server")
    p_logs.add_argument("-n", "--lines", type=int, default=50, help="Número inicial de líneas")
    p_logs.add_argument(
        "--no-follow", action="store_true", help="Mostrar últimas líneas y salir sin seguir"
    )

    # config
    p_cfg = sub.add_parser(
        "config", parents=[shared], help="Editar o inspeccionar models.ini / config.toml"
    )
    p_cfg.add_argument(
        "--app", action="store_true", help="Abrir config.toml en lugar de models.ini"
    )
    p_cfg.add_argument(
        "--init", action="store_true", help="Crear config.toml por defecto si no existe"
    )
    p_cfg.add_argument(
        "--show", action="store_true", help="Mostrar la configuración efectiva resuelta"
    )
    p_cfg.add_argument(
        "--set-homelab",
        dest="set_homelab",
        action="store_true",
        help="Configurar modo servidor local (Homelab): red, login opcional y SSH",
    )
    p_cfg.add_argument("--disable-homelab", action="store_true", help="Desactivar modo Homelab")
    p_cfg.add_argument("--bind-host", help="IP de escucha del servidor Web UI (ej: 0.0.0.0)")
    p_cfg.add_argument(
        "--address", help="Dirección/URL del homelab (ej: http://<ip-servidor>:8080)"
    )
    login_grp = p_cfg.add_mutually_exclusive_group()
    login_grp.add_argument(
        "--login", dest="hl_login", action="store_true", default=None, help="Exigir login en Web UI"
    )
    login_grp.add_argument(
        "--no-login",
        dest="hl_login",
        action="store_false",
        help="Desactivar login (ideal si usas Tailscale/red privada)",
    )
    p_cfg.add_argument("--password", dest="hl_password", help="Contraseña para el login Web UI")
    ssh_grp = p_cfg.add_mutually_exclusive_group()
    ssh_grp.add_argument(
        "--ssh", dest="hl_ssh", action="store_true", default=None, help="Permitir gestión/túnel SSH"
    )
    ssh_grp.add_argument(
        "--no-ssh", dest="hl_ssh", action="store_false", help="Desactivar acceso SSH en homelab"
    )
    p_cfg.add_argument("--ssh-target", help="Destino SSH (ej: <usuario>@<servidor>)")
    p_cfg.add_argument("--ssh-port", type=int, help="Puerto SSH (default: 22)")
    p_cfg.add_argument(
        "--allow-remote-stdio",
        action="store_true",
        default=None,
        help="Permitir añadir MCPs Stdio desde clientes remotos",
    )
    p_cfg.add_argument(
        "--port",
        dest="cfg_port",
        type=int,
        help="Cambiar puerto de escucha de Web UI/API (ej: 8090 si 8080 está ocupado)",
    )
    p_cfg.add_argument(
        "--host",
        dest="cfg_host",
        help="Cambiar IP/host de escucha del servidor (ej: 127.0.0.1 o 0.0.0.0)",
    )
    p_cfg.add_argument(
        "--upstream-port",
        dest="cfg_upstream_port",
        type=int,
        help="Puerto interno de llama-server detrás del proxy Web UI (default: puerto+1)",
    )
    cfg_wp_grp = p_cfg.add_mutually_exclusive_group()
    cfg_wp_grp.add_argument(
        "--web-proxy",
        dest="cfg_web_proxy",
        action="store_true",
        default=None,
        help="Activar Web UI de llmctl + proxy transparente en el puerto configurado",
    )
    cfg_wp_grp.add_argument(
        "--no-web-proxy",
        dest="cfg_web_proxy",
        action="store_false",
        help="Desactivar Web UI proxy (exponer llama-server directamente)",
    )
    p_cfg.add_argument(
        "--models-max",
        dest="models_max",
        type=int,
        help="Límite de modelos cargados en paralelo en RAM/VRAM (1..8)",
    )
    p_cfg.add_argument(
        "--no-restart", action="store_true", help="No reinstalar/reiniciar servicio tras guardar"
    )

    # tunnel (SSH port-forwarding to homelab)
    p_tun = sub.add_parser(
        "tunnel",
        parents=[shared],
        help="Abrir túnel SSH local hacia el servidor homelab (Web UI y API en :8080)",
    )
    p_tun.add_argument("target", nargs="?", help="Destino SSH (ej: usuario@homelab)")
    p_tun.add_argument("--local-port", type=int, help="Puerto local (default: puerto de config)")
    p_tun.add_argument("--remote-port", type=int, help="Puerto remoto (default: puerto de config)")
    p_tun.add_argument("--ssh-port", type=int, help="Puerto SSH remoto (default: 22)")

    # ssh (inspect and close active SSH tunnels / sessions)
    p_ssh = sub.add_parser(
        "ssh",
        parents=[shared],
        help="Ver conexiones/túneles SSH abiertos y cerrarlos de forma segura (ls, close)",
    )
    p_ssh.add_argument(
        "--tunnels",
        dest="tunnels_only",
        action="store_true",
        help="Mostrar/actuar solo sobre túneles SSH (-L/-R/-D)",
    )
    p_ssh.add_argument(
        "--no-incoming",
        dest="no_incoming",
        action="store_true",
        help="Ocultar sesiones SSH entrantes (sshd)",
    )
    ssh_sub = p_ssh.add_subparsers(dest="ssh_cmd", metavar="<acción>")
    p_ssh_ls = ssh_sub.add_parser(
        "ls",
        aliases=["list", "ps", "status"],
        parents=[shared],
        help="Listar conexiones y túneles SSH activos",
    )
    p_ssh_ls.add_argument(
        "--tunnels",
        dest="tunnels_only",
        action="store_true",
        help="Mostrar solo túneles SSH (-L/-R/-D)",
    )
    p_ssh_ls.add_argument(
        "--no-incoming",
        dest="no_incoming",
        action="store_true",
        help="Ocultar sesiones SSH entrantes (sshd)",
    )
    p_ssh_cl = ssh_sub.add_parser(
        "close",
        aliases=["kill", "stop", "rm"],
        parents=[shared],
        help="Cerrar una o varias conexiones SSH abiertas (por PID, destino o --all)",
    )
    p_ssh_cl.add_argument(
        "refs",
        nargs="*",
        help="PID(s) o texto del destino/puerto a cerrar (vacío = selector interactivo)",
    )
    p_ssh_cl.add_argument(
        "--all",
        dest="close_all",
        action="store_true",
        help="Cerrar todas las conexiones SSH (omite tu sesión actual salvo --force)",
    )
    p_ssh_cl.add_argument(
        "--tunnels",
        dest="tunnels_only",
        action="store_true",
        help="Actuar solo sobre túneles SSH (-L/-R/-D)",
    )
    p_ssh_cl.add_argument(
        "--no-incoming",
        dest="no_incoming",
        action="store_true",
        help="Excluir sesiones SSH entrantes (sshd)",
    )
    p_ssh_cl.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="Escalar a SIGKILL si no cierra con SIGTERM y permitir cerrar tu sesión actual",
    )

    # data (privacy & full user data sovereignty)
    p_data = sub.add_parser(
        "data",
        parents=[shared],
        help="Control total de tus datos locales (info, exportar ZIP, importar o purgar)",
    )
    data_sub = p_data.add_subparsers(dest="data_cmd", metavar="<acción>")
    data_sub.add_parser(
        "info", parents=[shared], help="Ver rutas exactas, tamaños y conteos de tus datos locales"
    )
    p_d_exp = data_sub.add_parser(
        "export", parents=[shared], help="Exportar todos tus datos a un archivo .zip portable"
    )
    p_d_exp.add_argument(
        "-o", "--out", dest="export_out", default="llmctl-mis-datos.zip", help="Ruta del ZIP"
    )
    p_d_exp.add_argument(
        "--include-secrets",
        action="store_true",
        help="Incluir tokens/env de MCPs (por defecto se redactan por seguridad)",
    )
    p_d_imp = data_sub.add_parser(
        "import", parents=[shared], help="Importar datos desde un ZIP exportado previamente"
    )
    p_d_imp.add_argument("zip_path", help="Ruta al archivo .zip exportado")
    p_d_prg = data_sub.add_parser(
        "purge",
        parents=[shared],
        help="Borrar físicamente datos de las BBDD (con VACUUM y secure_delete)",
    )
    p_d_prg.add_argument(
        "scopes",
        nargs="+",
        choices=[
            "conversations",
            "projects",
            "research",
            "memory",
            "schedules",
            "mcps",
            "notifications",
            "all",
        ],
        help="Categoría(s) a borrar permanentemente (o 'all' para todo)",
    )

    # learn (shortcut for user memory)
    p_learn = sub.add_parser(
        "learn",
        parents=[shared],
        help="Guardar un recuerdo en tu memoria personal (user_memory.json)",
    )
    p_learn.add_argument("text", nargs="+", help="Dato o preferencia a recordar")
    p_learn.add_argument(
        "-c",
        "--category",
        choices=["perfil", "preferencia", "tecnologia", "proyecto", "contexto"],
        default="contexto",
        help="Categoría del recuerdo (default: contexto)",
    )

    # memory
    p_mem = sub.add_parser(
        "memory",
        parents=[shared],
        help="Gestionar tu memoria personal del usuario (ls, add, rm, clear, on, off)",
    )
    mem_sub = p_mem.add_subparsers(dest="memory_cmd", metavar="<acción>")
    mem_sub.add_parser("ls", aliases=["list"], parents=[shared], help="Listar recuerdos guardados")
    p_mem_add = mem_sub.add_parser("add", parents=[shared], help="Añadir un recuerdo")
    p_mem_add.add_argument("text", nargs="+", help="Texto del recuerdo")
    p_mem_add.add_argument(
        "-c",
        "--category",
        choices=["perfil", "preferencia", "tecnologia", "proyecto", "contexto"],
        default="contexto",
    )
    p_mem_rm = mem_sub.add_parser("rm", parents=[shared], help="Borrar un recuerdo por ID")
    p_mem_rm.add_argument("fact_id", help="ID del recuerdo")
    mem_sub.add_parser("clear", parents=[shared], help="Vaciar toda la memoria del usuario")
    mem_sub.add_parser("on", parents=[shared], help="Activar aprendizaje automático")
    mem_sub.add_parser("off", parents=[shared], help="Pausar aprendizaje automático")

    # project
    p_proj = sub.add_parser(
        "project",
        parents=[shared],
        help="Gestionar proyectos aislados (ls, create, show, edit, rm)",
    )
    proj_sub = p_proj.add_subparsers(dest="project_cmd", metavar="<acción>")
    proj_sub.add_parser("ls", aliases=["list"], parents=[shared], help="Listar proyectos")
    p_proj_cr = proj_sub.add_parser("create", parents=[shared], help="Crear proyecto aislado")
    p_proj_cr.add_argument("name", help="Nombre del proyecto")
    p_proj_cr.add_argument("--desc", dest="description", default="", help="Descripción opcional")
    p_proj_cr.add_argument("--color", default="#6ea8fe", help="Color HEX (ej: #34d399)")
    p_proj_cr.add_argument("--instructions", default="", help="Instrucciones personalizadas")
    p_proj_cr.add_argument(
        "--file",
        dest="instructions_file",
        help="Cargar instrucciones desde archivo (.md/.txt/.pdf/.docx)",
    )
    p_proj_sh = proj_sub.add_parser(
        "show", parents=[shared], help="Ver detalles y chats de un proyecto"
    )
    p_proj_sh.add_argument("project_ref", help="Nombre o ID del proyecto")
    p_proj_ed = proj_sub.add_parser("edit", parents=[shared], help="Editar un proyecto existente")
    p_proj_ed.add_argument("project_ref", help="Nombre o ID del proyecto")
    p_proj_ed.add_argument("--name", help="Nuevo nombre")
    p_proj_ed.add_argument("--desc", dest="description", help="Nueva descripción")
    p_proj_ed.add_argument("--color", help="Nuevo color HEX")
    p_proj_ed.add_argument("--instructions", help="Nuevas instrucciones")
    p_proj_ed.add_argument(
        "--file", dest="instructions_file", help="Cargar instrucciones desde archivo"
    )
    p_proj_rm = proj_sub.add_parser(
        "rm", parents=[shared], help="Eliminar un proyecto y sus conversaciones"
    )
    p_proj_rm.add_argument("project_ref", help="Nombre o ID del proyecto")

    # mcp
    p_mcp = sub.add_parser(
        "mcp",
        parents=[shared],
        help="Gestionar conectores MCP (ls, catalog, add, connect, on, off, rm)",
    )
    mcp_sub = p_mcp.add_subparsers(dest="mcp_cmd", metavar="<acción>")
    mcp_sub.add_parser("ls", aliases=["list"], parents=[shared], help="Listar MCPs configurados")
    mcp_sub.add_parser("catalog", parents=[shared], help="Ver catálogo 1-clic de MCPs")
    p_mcp_add = mcp_sub.add_parser(
        "add", parents=[shared], help="Añadir servidor MCP (Stdio o HTTP)"
    )
    p_mcp_add.add_argument("name", help="Nombre del conector (ej: Nextcloud)")
    p_mcp_add.add_argument("--url", default="", help="URL MCP HTTP (ej: http://servidor:8000/mcp)")
    p_mcp_add.add_argument(
        "--command", dest="mcp_command", default="", help="Comando Stdio (ej: npx, uvx)"
    )
    p_mcp_add.add_argument(
        "--args", dest="mcp_args", default="", help="Argumentos Stdio entre comillas"
    )
    p_mcp_add.add_argument(
        "--env", action="append", default=[], help="Variable CLAVE=valor (repetible)"
    )
    p_mcp_add.add_argument(
        "--header", action="append", default=[], help="Cabecera HTTP K=V (repetible)"
    )
    p_mcp_add.add_argument(
        "--ssh",
        dest="ssh_target",
        default="",
        help="Ejecutar el MCP Stdio en tu homelab vía SSH (ej: usuario@servidor)",
    )
    p_mcp_add.add_argument(
        "--ssh-port",
        dest="ssh_port",
        type=int,
        default=22,
        help="Puerto SSH para --ssh (default: 22)",
    )
    p_mcp_add.add_argument("--no-connect", action="store_true", help="Guardar sin probar conexión")
    p_mcp_con = mcp_sub.add_parser(
        "connect",
        aliases=["test"],
        parents=[shared],
        help="Conectar/probar un MCP y descubrir tools",
    )
    p_mcp_con.add_argument("mcp_ref", help="Nombre, slug o ID del MCP")
    p_mcp_on = mcp_sub.add_parser("on", parents=[shared], help="Activar un MCP en el chat")
    p_mcp_on.add_argument("mcp_ref", help="Nombre, slug o ID del MCP")
    p_mcp_off = mcp_sub.add_parser("off", parents=[shared], help="Desactivar un MCP")
    p_mcp_off.add_argument("mcp_ref", help="Nombre, slug o ID del MCP")
    p_mcp_ap = mcp_sub.add_parser(
        "add-path",
        parents=[shared],
        help="Añadir una o varias rutas adicionales a un MCP Stdio (ej: Filesystem)",
    )
    p_mcp_ap.add_argument("mcp_ref", help="Nombre, slug o ID del MCP")
    p_mcp_ap.add_argument("paths", nargs="+", help="Una o más rutas a añadir")
    p_mcp_ap.add_argument("--no-connect", action="store_true", help="Guardar sin reconectar")
    p_mcp_rm = mcp_sub.add_parser("rm", parents=[shared], help="Eliminar un MCP")
    p_mcp_rm.add_argument("mcp_ref", help="Nombre, slug o ID del MCP")

    # schedule
    p_sch = sub.add_parser(
        "schedule",
        parents=[shared],
        help="Gestionar tareas programadas (ls, add, edit, run, runs, clear-runs, on, off, rm)",
    )
    sch_sub = p_sch.add_subparsers(dest="schedule_cmd", metavar="<acción>")
    p_sch_ls = sch_sub.add_parser(
        "ls", aliases=["list"], parents=[shared], help="Listar tareas programadas"
    )
    p_sch_ls.add_argument(
        "--global",
        "--all-nodes",
        dest="global_scope",
        action="store_true",
        help="Mostrar tareas globales sin usuario (ejecutadas en todos los nodos)",
    )
    p_sch_add = sch_sub.add_parser("add", parents=[shared], help="Crear tarea programada")
    p_sch_add.add_argument("--title", required=True, help="Título corto")
    p_sch_add.add_argument("--prompt", required=True, help="Instrucción a ejecutar")
    p_sch_add.add_argument(
        "--global",
        "--all-nodes",
        dest="global_scope",
        action="store_true",
        help="Sin usuario asignado: ejecutar en todos los nodos del servidor central",
    )
    p_sch_add.add_argument(
        "--user",
        dest="target_user",
        default="",
        help="Usuario propietario en el servidor central (vacío = usuario activo)",
    )
    p_sch_add.add_argument(
        "--preset", choices=["daily", "hourly", "weekly", "custom"], default="daily"
    )
    p_sch_add.add_argument("--time", default="09:00", help="Hora HH:MM (default: 09:00)")
    p_sch_add.add_argument("--weekday", type=int, default=1, help="Día 0=Dom..6=Sáb")
    p_sch_add.add_argument(
        "--cron", default="", help="Expresión cron de 5 campos (si --preset custom)"
    )
    p_sch_add.add_argument("-m", "--model", default="", help="Alias de modelo (o 'auto')")
    p_sch_add.add_argument(
        "--offline-policy",
        choices=["fallback", "defer", "skip"],
        default="fallback",
        help="Qué hacer si el modelo corre en un nodo apagado (default: fallback)",
    )
    p_sch_add.add_argument(
        "--fallback-model",
        default="",
        help="Modelo local de respaldo si el nodo está apagado",
    )
    p_sch_add.add_argument(
        "--max-runs",
        type=int,
        default=50,
        help="Retención: últimas N ejecuciones a conservar por tarea (default: 50)",
    )
    p_sch_add.add_argument(
        "--timeout",
        type=int,
        default=0,
        help="Timeout en segundos por llamada LLM (0 = usar [scheduler].timeout en config.toml)",
    )
    p_sch_ed = sch_sub.add_parser("edit", parents=[shared], help="Editar una tarea programada")
    p_sch_ed.add_argument("task_id", type=int, help="ID numérico de la tarea a editar")
    p_sch_ed.add_argument("--title", default=None, help="Nuevo título corto")
    p_sch_ed.add_argument("--prompt", default=None, help="Nueva instrucción a ejecutar")
    p_sch_ed.add_argument(
        "--preset",
        choices=["daily", "once", "hourly", "weekly", "custom"],
        default=None,
        help="Nueva frecuencia",
    )
    p_sch_ed.add_argument("--time", default=None, help="Nueva hora HH:MM")
    p_sch_ed.add_argument("--weekday", type=int, default=None, help="Nuevo día 0=Dom..6=Sáb")
    p_sch_ed.add_argument("--date", dest="run_date", default=None, help="Fecha YYYY-MM-DD (once)")
    p_sch_ed.add_argument("--cron", default=None, help="Expresión cron de 5 campos")
    p_sch_ed.add_argument("-m", "--model", default=None, help="Nuevo alias de modelo (o 'auto')")
    p_sch_ed.add_argument(
        "--offline-policy",
        choices=["fallback", "defer", "skip"],
        default=None,
        help="Política si el nodo está apagado",
    )
    p_sch_ed.add_argument("--fallback-model", default=None, help="Nuevo modelo de respaldo")
    p_sch_ed.add_argument("--max-runs", type=int, default=None, help="Nuevo límite de historial")
    p_sch_ed.add_argument(
        "--timeout",
        type=int,
        default=None,
        help="Timeout en segundos por llamada LLM (0 = usar config.toml)",
    )
    p_sch_run = sch_sub.add_parser("run", parents=[shared], help="Ejecutar tarea ahora")
    p_sch_run.add_argument("task_id", type=int, help="ID numérico de la tarea")
    p_sch_run.add_argument("--no-notify", action="store_true", help="No enviar avisos externos")
    p_sch_runs = sch_sub.add_parser("runs", parents=[shared], help="Ver historial de ejecuciones")
    p_sch_runs.add_argument("task_id", type=int, help="ID de la tarea")
    p_sch_runs.add_argument("-n", "--limit", type=int, default=15)
    p_sch_clr = sch_sub.add_parser(
        "clear-runs", parents=[shared], help="Borrar historial de una tarea"
    )
    p_sch_clr.add_argument("task_id", type=int, help="ID de la tarea")
    p_sch_on = sch_sub.add_parser("on", parents=[shared], help="Activar tarea")
    p_sch_on.add_argument("task_id", type=int)
    p_sch_off = sch_sub.add_parser("off", parents=[shared], help="Pausar tarea")
    p_sch_off.add_argument("task_id", type=int)
    p_sch_rm = sch_sub.add_parser("rm", parents=[shared], help="Eliminar tarea y su historial")
    p_sch_rm.add_argument("task_id", type=int)

    # notify
    p_not = sub.add_parser(
        "notify",
        parents=[shared],
        help="Configurar y probar avisos por Telegram o Discord (show, set, test)",
    )
    not_sub = p_not.add_subparsers(dest="notify_cmd", metavar="<acción>")
    not_sub.add_parser("show", parents=[shared], help="Ver estado de canales de aviso")
    p_not_set = not_sub.add_parser("set", parents=[shared], help="Configurar Telegram o Discord")
    tg_grp = p_not_set.add_mutually_exclusive_group()
    tg_grp.add_argument("--telegram-on", dest="telegram_on", action="store_true", default=None)
    tg_grp.add_argument("--telegram-off", dest="telegram_on", action="store_false")
    p_not_set.add_argument("--telegram-token", help="Bot Token de @BotFather")
    p_not_set.add_argument("--telegram-chat-id", help="Chat ID de Telegram")
    dc_grp = p_not_set.add_mutually_exclusive_group()
    dc_grp.add_argument("--discord-on", dest="discord_on", action="store_true", default=None)
    dc_grp.add_argument("--discord-off", dest="discord_on", action="store_false")
    p_not_set.add_argument("--discord-webhook", help="URL del Webhook de Discord")
    p_not_tst = not_sub.add_parser("test", parents=[shared], help="Enviar aviso de prueba")
    p_not_tst.add_argument("channel", choices=["telegram", "discord"])

    # rag (local hybrid FTS5 + optional embeddings RRF)
    p_rag = sub.add_parser(
        "rag",
        parents=[shared],
        help="RAG híbrido local SQLite FTS5 + Embeddings opcionales (stats, reindex, search)",
    )
    rag_sub = p_rag.add_subparsers(dest="rag_cmd", metavar="<acción>")
    rag_sub.add_parser("stats", parents=[shared], help="Ver estado y tamaño del índice RAG local")
    p_rag_re = rag_sub.add_parser(
        "reindex", parents=[shared], help="Reconstruir el índice RAG de proyectos, chats y memoria"
    )
    p_rag_re.add_argument(
        "--embed",
        action="store_true",
        help="Calcular embeddings (Nivel 2) si hay un modelo embed en models.ini",
    )
    p_rag_sr = rag_sub.add_parser("search", parents=[shared], help="Buscar fragmentos en el RAG")
    p_rag_sr.add_argument("query", nargs="+", help="Consulta de búsqueda")
    p_rag_sr.add_argument(
        "-p", "--project", dest="rag_project", default="", help="Filtrar por proyecto (nombre o ID)"
    )
    p_rag_sr.add_argument("-n", "--limit", type=int, default=6, help="Máximo de fragmentos")
    p_rag_sr.add_argument(
        "--no-embed", action="store_true", help="Usar solo FTS5 BM25 (sin embeddings)"
    )

    # node (hybrid local + remote inference)
    p_node = sub.add_parser(
        "node",
        parents=[shared],
        help="Modo híbrido: gestionar nodos de inferencia (ls, add, test, on, off, rm, bridge)",
    )
    node_sub = p_node.add_subparsers(dest="node_cmd", metavar="<acción>")
    node_sub.add_parser(
        "ls", aliases=["list"], parents=[shared], help="Listar nodos híbridos registrados"
    )
    p_node_add = node_sub.add_parser(
        "add", parents=[shared], help="Registrar un nodo de inferencia (ej: portátil con GPU)"
    )
    p_node_add.add_argument("name", help="Nombre corto del nodo (ej: mi-nodo, equipo-gpu)")
    p_node_add.add_argument("url", help="URL API del nodo (ej: http://127.0.0.1:18081)")
    p_node_add.add_argument(
        "--key", dest="node_api_key", default="", help="API key Bearer opcional del nodo"
    )
    p_node_add.add_argument(
        "--ssh",
        dest="node_ssh_target",
        default="",
        help="Destino SSH opcional para rutas mixtas @nodo:/ruta (ej: <usuario>@<nodo>)",
    )
    p_node_add.add_argument(
        "--ssh-port",
        dest="node_ssh_port",
        type=int,
        default=22,
        help="Puerto SSH opcional del nodo (default: 22)",
    )
    p_node_add.add_argument("--no-test", action="store_true", help="Guardar sin probar conexión")
    p_node_ed = node_sub.add_parser(
        "edit", parents=[shared], help="Editar alias, URL, API key o SSH de un nodo"
    )
    p_node_ed.add_argument("node_ref", help="Nombre, slug o ID del nodo")
    p_node_ed.add_argument("--name", help="Nuevo nombre/alias del nodo (actualiza tareas @slug)")
    p_node_ed.add_argument("--url", help="Nueva URL API del nodo")
    p_node_ed.add_argument("--key", dest="node_api_key", help="Nueva API key Bearer")
    p_node_ed.add_argument("--clear-key", action="store_true", help="Eliminar la API key guardada")
    p_node_ed.add_argument("--ssh", dest="node_ssh_target", help="Nuevo destino SSH (usuario@host)")
    p_node_ed.add_argument("--ssh-port", dest="node_ssh_port", type=int, help="Nuevo puerto SSH")
    p_node_ed.add_argument("--no-test", action="store_true", help="Guardar sin probar conexión")
    p_node_tst = node_sub.add_parser(
        "test", aliases=["connect"], parents=[shared], help="Probar conexión y listar modelos"
    )
    p_node_tst.add_argument("node_ref", help="Nombre, slug o ID del nodo")
    p_node_on = node_sub.add_parser("on", parents=[shared], help="Activar un nodo híbrido")
    p_node_on.add_argument("node_ref", help="Nombre, slug o ID del nodo")
    p_node_off = node_sub.add_parser("off", parents=[shared], help="Desactivar un nodo híbrido")
    p_node_off.add_argument("node_ref", help="Nombre, slug o ID del nodo")
    p_node_rm = node_sub.add_parser("rm", parents=[shared], help="Eliminar un nodo híbrido")
    p_node_rm.add_argument("node_ref", help="Nombre, slug o ID del nodo")
    p_node_br = node_sub.add_parser(
        "bridge",
        parents=[shared],
        help="Abrir puente SSH inverso para que el servidor use la GPU de este equipo",
    )
    p_node_br.add_argument(
        "target", nargs="?", help="Destino SSH del servidor (ej: usuario@servidor)"
    )
    p_node_br.add_argument(
        "--local-port",
        type=int,
        default=8081,
        help="Puerto local de llama-server en este equipo (default: 8081)",
    )
    p_node_br.add_argument(
        "--remote-port",
        type=int,
        default=None,
        help=(
            "Puerto loopback a abrir en el servidor remoto "
            "(default: 18081 con fallback automático si está ocupado)"
        ),
    )
    p_node_br.add_argument("--ssh-port", type=int, help="Puerto SSH del servidor (default: 22)")
    p_node_br.add_argument(
        "--name",
        dest="bridge_node_name",
        default="",
        help="Alias con el que se identifica este nodo (default: hostname)",
    )
    p_node_br.add_argument(
        "--central-url",
        dest="bridge_central_url",
        default="",
        help="URL Web UI del servidor central (default: http://<host-ssh>:8080)",
    )
    p_node_br.add_argument(
        "-F",
        "--foreground",
        action="store_true",
        help="Mantener el puente SSH en primer plano (por defecto corre en segundo plano)",
    )
    p_node_br.add_argument(
        "-d",
        "--background",
        action="store_true",
        help="Ejecutar el puente SSH en segundo plano (comportamiento por defecto)",
    )
    p_node_br.add_argument(
        "--replace",
        dest="replace_bridge",
        action="store_true",
        help="Cerrar un puente SSH local previo hacia el mismo destino/puerto antes de abrir otro",
    )
    p_node_inv = node_sub.add_parser(
        "invite",
        aliases=["connect-info", "pair"],
        parents=[shared],
        help="Generar la dirección real y comandos listos para conectar un nodo a ESTE servidor",
    )
    p_node_inv.add_argument(
        "node_name",
        nargs="?",
        default="",
        help="Alias sugerido para el nodo que vas a conectar (ej: mi-nodo)",
    )
    p_node_inv.add_argument(
        "--remote-port",
        type=int,
        default=None,
        help=(
            "Puerto loopback del puente SSH en este servidor "
            "(default: siguiente puerto libre desde 18081)"
        ),
    )
    node_sub.add_parser(
        "status",
        aliases=["central", "info"],
        parents=[shared],
        help="Ver a qué servidor central está conectado este nodo y comprobar su conexión",
    )
    p_node_lnk = node_sub.add_parser(
        "link",
        parents=[shared],
        help="Vincular este equipo como nodo híbrido de un servidor central",
    )
    p_node_lnk.add_argument(
        "central_url", help="URL del servidor central (ej: http://<ip-servidor>:8080)"
    )
    p_node_lnk.add_argument("--name", default="", help="Nombre/alias de este nodo")
    p_node_lnk.add_argument(
        "--ssh", dest="central_ssh", default="", help="SSH del servidor central"
    )
    p_node_lnk.add_argument("--ssh-port", type=int, default=22, help="Puerto SSH (default: 22)")
    p_node_lnk.add_argument(
        "--central-user",
        dest="central_user",
        default="default",
        help="Usuario del servidor central al que pertenece este nodo secundario",
    )

    # user (CLI multi-user & node sharing management for headless servers)
    p_user = sub.add_parser(
        "user",
        aliases=["users"],
        parents=[shared],
        help="Gestionar usuarios aislados y compartición de nodos desde CLI",
    )
    user_sub = p_user.add_subparsers(dest="user_cmd", metavar="<acción>")
    user_sub.add_parser(
        "ls", aliases=["list", "whoami"], parents=[shared], help="Listar usuarios y rol del equipo"
    )
    p_u_add = user_sub.add_parser(
        "add", parents=[shared], help="Crear un nuevo usuario con espacio aislado"
    )
    p_u_add.add_argument("username", help="Identificador/usuario (ej: usuario2)")
    p_u_add.add_argument("--name", dest="display_name", default="", help="Nombre visible")
    p_u_add.add_argument(
        "--role",
        choices=["member", "admin"],
        default="member",
        help="Rol del usuario (default: member)",
    )
    p_u_use = user_sub.add_parser(
        "use", aliases=["switch"], parents=[shared], help="Cambiar el usuario activo por defecto"
    )
    p_u_use.add_argument("user_ref", help="ID o username del usuario")
    p_u_ren = user_sub.add_parser(
        "rename",
        aliases=["edit"],
        parents=[shared],
        help="Cambiar el nombre visible (y opcionalmente el @alias) de un usuario",
    )
    p_u_ren.add_argument("user_ref", help="ID o username actual del usuario (ej: default)")
    p_u_ren.add_argument("display_name", help="Nuevo nombre visible")
    p_u_ren.add_argument("--username", default=None, help="Nuevo @alias opcional")
    p_u_rm = user_sub.add_parser(
        "rm", aliases=["delete"], parents=[shared], help="Eliminar un usuario no principal"
    )
    p_u_rm.add_argument("user_ref", help="ID o username del usuario")
    p_u_rm.add_argument(
        "--purge", action="store_true", help="Borrar también su directorio de datos aislados"
    )
    p_u_sh = user_sub.add_parser(
        "sharing",
        parents=[shared],
        help="Ver o configurar la política de compartición entre nodos de un usuario",
    )
    p_u_sh.add_argument("user_ref", nargs="?", default="", help="Usuario (default: activo)")
    p_u_sh.add_argument("--mode", choices=["none", "all", "selected"], default=None)
    p_u_sh.add_argument(
        "--scopes", default=None, help="Lista separada por comas (memory,projects,skills,rag)"
    )
    p_u_sh.add_argument("--root", dest="shared_root", default=None, help="Ruta compartida")
    p_u_sh.add_argument(
        "--nodes", dest="target_nodes", default=None, help="IDs de nodos separados por comas"
    )
    p_u_sp = user_sub.add_parser(
        "space", parents=[shared], help="Gestionar espacios compartidos personalizados"
    )
    sp_sub = p_u_sp.add_subparsers(dest="space_cmd", metavar="<acción>")
    p_sp_ls = sp_sub.add_parser("ls", aliases=["list"], parents=[shared], help="Listar espacios")
    p_sp_ls.add_argument("--user", dest="user_ref", default="", help="Usuario (default: activo)")
    p_sp_add = sp_sub.add_parser("add", parents=[shared], help="Crear espacio compartido")
    p_sp_add.add_argument("space_name", help="Nombre del espacio compartido")
    p_sp_add.add_argument("--location", dest="space_location", default="", help="Ruta o carpeta")
    p_sp_add.add_argument("--nodes", dest="space_nodes", default="", help="IDs de nodos (comas)")
    p_sp_add.add_argument("--desc", dest="space_desc", default="", help="Descripción opcional")
    p_sp_add.add_argument("--user", dest="user_ref", default="", help="Usuario (default: activo)")
    p_sp_rm = sp_sub.add_parser("rm", aliases=["delete"], parents=[shared], help="Eliminar espacio")
    p_sp_rm.add_argument("space_id", help="ID del espacio compartido")
    p_sp_rm.add_argument("--user", dest="user_ref", default="", help="Usuario (default: activo)")
    node_sub.add_parser(
        "unlink",
        parents=[shared],
        help="Desvincular este equipo del servidor central (vuelve a modo independiente)",
    )
    p_node_tx = node_sub.add_parser(
        "transfer-data",
        parents=[shared],
        help="Transferir chats, proyectos, memoria, tareas, MCPs y comandos / al servidor central",
    )
    p_node_tx.add_argument(
        "--central-url", default="", help="URL del servidor central (usa el vinculado si se omite)"
    )
    p_node_tx.add_argument(
        "--password", dest="central_password", default="", help="Contraseña del servidor central"
    )
    p_node_tx.add_argument(
        "--purge-local",
        action="store_true",
        help="Borrar las copias locales en este nodo tras confirmar la transferencia",
    )

    # slash (custom / slash commands)
    p_slash = sub.add_parser(
        "slash",
        aliases=["commands"],
        parents=[shared],
        help="Gestionar comandos / personalizados de chat y Telegram (ls, add, rm)",
    )
    slash_sub = p_slash.add_subparsers(dest="slash_cmd", metavar="<acción>")
    slash_sub.add_parser("ls", aliases=["list"], parents=[shared], help="Listar comandos /")
    p_sl_add = slash_sub.add_parser("add", parents=[shared], help="Crear o actualizar comando /")
    p_sl_add.add_argument("name", help="Nombre del comando (con o sin / inicial)")
    p_sl_add.add_argument("--prompt", required=True, help="Plantilla de prompt (admite {{input}})")
    p_sl_add.add_argument("-d", "--description", default="", help="Descripción corta")
    p_sl_rm = slash_sub.add_parser("rm", parents=[shared], help="Eliminar comando /")
    p_sl_rm.add_argument("name", help="Nombre del comando a eliminar")

    # update (self-updater + SSH propagation to hybrid nodes)
    p_upd = sub.add_parser(
        "update",
        parents=[shared],
        help="Comprobar y actualizar llmctl localmente o propagar la actualización a nodos por SSH",
    )
    p_upd.add_argument(
        "--check", action="store_true", help="Solo comprobar si existe una versión más reciente"
    )
    p_upd.add_argument(
        "--nodes",
        action="store_true",
        help="Propagar también la actualización por SSH a todos los nodos híbridos activos",
    )
    p_upd.add_argument(
        "--node",
        default="",
        help="Actualizar únicamente un nodo híbrido concreto por SSH (nombre, slug o ID)",
    )
    p_upd.add_argument(
        "--restart",
        action="store_true",
        help="Reiniciar el servicio local de llmctl tras actualizar",
    )

    # uninstall (cleanly remove services, llmctl binary/venv, and optionally local data)
    p_uninst = sub.add_parser(
        "uninstall",
        parents=[shared],
        help="Detener servicios y desinstalar llmctl limpiamente desde el propio cliente",
    )
    p_uninst.add_argument(
        "--purge-data",
        action="store_true",
        help="Borrar también configuración, chats, memoria, tareas y binario llama-server",
    )

    # push (verified local -> remote GGUF transfer)
    p_push = sub.add_parser(
        "push",
        parents=[shared],
        help="Comprobar hardware remoto y enviar un modelo .gguf local al servidor por SSH",
    )
    p_push.add_argument("target", help="Archivo .gguf, alias local en models.ini o nombre de app")
    p_push.add_argument(
        "ssh_target",
        nargs="?",
        help="Destino SSH del servidor (ej: usuario@servidor; usa homelab_ssh_target por defecto)",
    )
    p_push.add_argument("-n", "--name", help="Alias con el que registrarlo en el servidor")
    p_push.add_argument("--mmproj", help="Archivo mmproj opcional para modelos de visión")
    p_push.add_argument(
        "--from",
        dest="source_app",
        choices=["ollama", "lmstudio", "jan"],
        help="Resolver el modelo local desde Ollama, LM Studio o Jan",
    )
    p_push.add_argument(
        "--remote-dir",
        default="~/.local/share/llmctl/models",
        help="Carpeta destino en el servidor remoto (default: ~/.local/share/llmctl/models)",
    )
    p_push.add_argument("--ssh-port", type=int, help="Puerto SSH del servidor (default: 22)")
    p_push.add_argument("--ctx", type=int, help="Contexto a evaluar en la comprobación remota")
    p_push.add_argument(
        "--kv", choices=["f16", "q8_0", "q4_0"], help="Cuantización KV cache a evaluar"
    )
    p_push.add_argument(
        "--gpu-only",
        action="store_true",
        help="Exigir que quepa al 100%% en la VRAM del servidor (sin offload a RAM/CPU)",
    )
    p_push.add_argument(
        "--check-only",
        action="store_true",
        help="Solo comprobar compatibilidad remota sin transferir archivos",
    )
    p_push.add_argument(
        "--copy-only",
        action="store_true",
        help="Copiar los archivos sin ejecutar llmctl add/tune en el servidor",
    )
    p_push.add_argument(
        "--force",
        action="store_true",
        help="Forzar la transferencia aunque el modelo no quepa en el servidor remoto",
    )
    p_push.add_argument(
        "--no-restart",
        action="store_true",
        help="No reiniciar llama-server en el servidor tras registrar el modelo",
    )

    # service management
    p_svc = sub.add_parser(
        "service", parents=[shared], help="Gestionar la definición del servicio del SO"
    )
    p_svc.add_argument("action", choices=["install", "uninstall", "info"])
    web_grp = p_svc.add_mutually_exclusive_group()
    web_grp.add_argument(
        "--web-proxy",
        action="store_true",
        help=(
            "Montar automáticamente Web UI + Deep Research como proxy en :8080 "
            "delante de llama-server"
        ),
    )
    web_grp.add_argument(
        "--no-web-proxy",
        action="store_true",
        help="Desactivar el proxy Web UI y dejar llama-server directamente en :8080",
    )
    p_svc.add_argument(
        "--upstream-port",
        type=int,
        help="Puerto interno para llama-server cuando --web-proxy está activo (default: 8081)",
    )

    # profile management
    p_prof = sub.add_parser(
        "profile", parents=[shared], help="Gestionar perfiles locales y remotos en config.toml"
    )
    prof_sub = p_prof.add_subparsers(dest="profile_cmd", metavar="<acción>")
    prof_sub.add_parser("list", aliases=["ls"], parents=[shared], help="Listar perfiles")

    p_prof_set = prof_sub.add_parser("set", parents=[shared], help="Crear o actualizar un perfil")
    p_prof_set.add_argument("name", help="Nombre del perfil (ej: homelab, laptop)")
    p_prof_set.add_argument("--url", dest="prof_api_url", help="URL base del servidor")
    p_prof_set.add_argument(
        "--prof-backend",
        choices=["auto", "systemd", "launchd", "process", "remote"],
        help="Backend de servicio para este perfil",
    )
    p_prof_set.add_argument("--key", dest="prof_api_key", help="API key Bearer del perfil")
    p_prof_set.add_argument("--host", dest="prof_host", help="Host local del perfil")
    p_prof_set.add_argument("--port", dest="prof_port", type=int, help="Puerto local del perfil")
    p_prof_set.add_argument("--models-ini", dest="prof_ini", help="Ruta models.ini del perfil")
    p_prof_set.add_argument("--use", action="store_true", help="Activar este perfil al guardarlo")

    p_prof_use = prof_sub.add_parser(
        "use", parents=[shared], help="Activar un perfil ('default' para volver al base)"
    )
    p_prof_use.add_argument("name", help="Nombre del perfil o 'default'")

    p_prof_rm = prof_sub.add_parser("rm", parents=[shared], help="Eliminar un perfil")
    p_prof_rm.add_argument("name", help="Nombre del perfil a eliminar")

    # official llama-server binary installer
    p_srv = sub.add_parser(
        "server",
        parents=[shared],
        help="Instalar o actualizar binarios oficiales de ggml-org/llama.cpp",
    )
    srv_sub = p_srv.add_subparsers(dest="server_cmd", metavar="<acción>")

    p_srv_inst = srv_sub.add_parser(
        "install", parents=[shared], help="Descargar e instalar llama-server oficial"
    )
    p_srv_inst.add_argument("--tag", help="Tag concreto de release (default: última release)")
    p_srv_inst.add_argument(
        "--accel",
        choices=["auto", "cuda", "metal", "vulkan", "cpu"],
        default="auto",
        help="Sabor del binario (default: auto según hardware)",
    )
    p_srv_inst.add_argument("--install-dir", help="Carpeta destino personalizada")
    p_srv_inst.add_argument("--dry-run", action="store_true", help="Mostrar asset sin descargar")

    p_srv_upd = srv_sub.add_parser(
        "update", parents=[shared], help="Actualizar llama-server si hay nueva release"
    )
    p_srv_upd.add_argument(
        "--accel",
        choices=["auto", "cuda", "metal", "vulkan", "cpu"],
        default="auto",
        help="Sabor del binario (default: auto según hardware)",
    )
    p_srv_upd.add_argument("--install-dir", help="Carpeta destino personalizada")
    p_srv_upd.add_argument("--dry-run", action="store_true", help="Mostrar asset sin descargar")

    srv_sub.add_parser("info", parents=[shared], help="Ver binario detectado y gestionado")

    # skill
    p_skill = sub.add_parser(
        "skill", parents=[shared], help="Gestionar y ejecutar skills centralizadas"
    )
    skill_sub = p_skill.add_subparsers(dest="skill_cmd", metavar="<acción>")

    p_sk_add = skill_sub.add_parser(
        "add", parents=[shared], help="Instalar skill desde GitHub o ruta local"
    )
    p_sk_add.add_argument("source", help="owner/repo[/subpath], URL de GitHub o carpeta local")
    p_sk_add.add_argument(
        "--skill", dest="skill_name", help="Nombre de skill si el repo tiene varias"
    )
    p_sk_add.add_argument(
        "--all",
        dest="install_all",
        action="store_true",
        help="Instalar todas las skills encontradas",
    )
    p_sk_add.add_argument(
        "--via-npx",
        action="store_true",
        help="Usar 'npx skills add' en lugar del descargador nativo",
    )
    p_sk_add.add_argument("extra_args", nargs="*", help="Flags extra para --via-npx")

    skill_sub.add_parser(
        "import", parents=[shared], help="Importar skills locales existentes al almacén central"
    )

    p_sk_ls = skill_sub.add_parser(
        "list", aliases=["ls"], parents=[shared], help="Listar skills centralizadas"
    )
    p_sk_ls.add_argument("--names-only", action="store_true", help="Imprimir solo nombres")

    p_sk_rm = skill_sub.add_parser("rm", parents=[shared], help="Eliminar una skill instalada")
    p_sk_rm.add_argument("name", help="Nombre de la skill a eliminar")

    p_sk_run = skill_sub.add_parser(
        "run", parents=[shared], help="Ejecutar una skill contra el servidor LLM"
    )
    p_sk_run.add_argument("skill_ref", help="Nombre de skill o ruta a SKILL.md")
    p_sk_run.add_argument("alias", help="Alias del modelo configurado")
    p_sk_run.add_argument("-p", "--prompt", default="", help="Instrucción del usuario")
    p_sk_run.add_argument("-f", "--file", dest="file_ctx", help="Archivo de contexto a adjuntar")
    p_sk_run.add_argument("extra_prompt", nargs="*", help="Texto adicional para el prompt")

    # work (isolated agent mode with optional cloud providers)
    p_work = sub.add_parser(
        "work",
        parents=[shared],
        help="Modo agente de trabajo aislado (proveedores Anthropic, Gemini, OpenAI/Codex o local)",
    )
    p_work.add_argument(
        "--provider",
        default="",
        help="Perfil de proveedor a usar (ej. anthropic, gemini, codex, local)",
    )
    p_work.add_argument("--model", default="", help="Modelo override para esta sesión de trabajo")
    p_work.add_argument(
        "--dir",
        dest="workspace_dir",
        default="",
        help="Directorio raíz del workspace (por defecto el directorio actual)",
    )
    p_work.add_argument(
        "--approval",
        choices=["ask", "auto_tests", "auto_all"],
        default="ask",
        help="Política de aprobación de ediciones y comandos (ask, auto_tests, auto_all)",
    )
    p_work.add_argument("--session", dest="session_id", default="", help="Reanudar sesión por ID")
    p_work.add_argument(
        "-p",
        "--prompt",
        nargs="+",
        default=[],
        help="Ejecutar una única instrucción en modo agente (single-shot)",
    )
    p_work.add_argument(
        "--web",
        action="store_true",
        help="Abrir la Web UI dedicada de 3 paneles estilo Cline/Orca (`llmctl work --web`)",
    )
    p_work.add_argument(
        "--work-host",
        default="127.0.0.1",
        help="Host de escucha para `llmctl work --web` (por defecto 127.0.0.1)",
    )
    p_work.add_argument(
        "--work-port",
        type=int,
        default=8090,
        help="Puerto de escucha para `llmctl work --web` (por defecto 8090)",
    )
    p_work.add_argument(
        "--no-open",
        action="store_true",
        help="No abrir automáticamente el navegador al lanzar `llmctl work --web`",
    )
    work_sub = p_work.add_subparsers(dest="work_cmd", metavar="<acción>")
    p_work_prov = work_sub.add_parser(
        "providers",
        aliases=["provider"],
        parents=[shared],
        help="Gestionar proveedores de modelos exclusivos del modo `llmctl work`",
    )
    wp_sub = p_work_prov.add_subparsers(dest="work_providers_cmd", metavar="<acción>")
    wp_sub.add_parser("list", aliases=["ls"], parents=[shared], help="Listar perfiles configurados")
    p_wp_add = wp_sub.add_parser(
        "add", parents=[shared], help="Añadir o actualizar un proveedor para `llmctl work`"
    )
    p_wp_add.add_argument("name", help="Nombre del perfil (ej. anthropic, gemini, codex)")
    p_wp_add.add_argument(
        "--kind",
        required=True,
        choices=["local", "anthropic", "gemini", "openai"],
        help="Tipo de API del proveedor",
    )
    p_wp_add.add_argument("--model", default="", help="Modelo por defecto del perfil")
    p_wp_add.add_argument("--base-url", default="", help="URL base opcional del endpoint")
    p_wp_add.add_argument(
        "--key",
        "--provider-key",
        dest="provider_api_key",
        default=None,
        help="API key del proveedor (guardada solo en work_providers.json con permisos 0600)",
    )
    p_wp_add.add_argument(
        "--api-key-env",
        default="",
        help="Nombre de variable de entorno donde leer la API key",
    )
    p_wp_add.add_argument(
        "--use",
        action="store_true",
        help="Activar este perfil inmediatamente para `llmctl work`",
    )
    p_wp_use = wp_sub.add_parser(
        "use", parents=[shared], help="Seleccionar el proveedor activo de `llmctl work`"
    )
    p_wp_use.add_argument("name", help="Nombre del perfil a activar")
    p_wp_rm = wp_sub.add_parser("rm", parents=[shared], help="Eliminar un perfil de proveedor")
    p_wp_rm.add_argument("name", help="Nombre del perfil a eliminar")
    p_wp_test = wp_sub.add_parser(
        "test", parents=[shared], help="Comprobar conectividad y credenciales de un perfil"
    )
    p_wp_test.add_argument("name", nargs="?", default="", help="Perfil a probar (default: activo)")

    # init
    sub.add_parser("init", parents=[shared], help="Asistente interactivo de inicio rápido")

    # env
    p_env = sub.add_parser(
        "env",
        parents=[shared],
        help="Imprimir exports OPENAI_BASE_URL / OPENAI_API_KEY para eval en tu shell",
    )
    p_env.add_argument(
        "--shell",
        choices=["bash", "zsh", "fish", "powershell"],
        default="bash",
        help="Formato de shell (default: bash)",
    )
    p_env.add_argument("--model", help="Alias de modelo por defecto (LLMCTL_MODEL)")

    # integrate
    p_int = sub.add_parser(
        "integrate",
        parents=[shared],
        help="Generar configuración lista para editores y agentes de código",
    )
    p_int.add_argument("tool", choices=list(SUPPORTED_INTEGRATIONS), help="Herramienta destino")
    p_int.add_argument("--model", help="Alias principal del modelo")
    p_int.add_argument("--write", help="Guardar la configuración directamente en esta ruta")

    # pack (Repomix-style repository packer)
    p_pack = sub.add_parser(
        "pack",
        parents=[shared],
        help="Empaquetar un repositorio o carpeta en Markdown/XML listo para IA",
    )
    p_pack.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Ruta del repositorio o carpeta a empaquetar (por defecto: directorio actual)",
    )
    p_pack.add_argument(
        "--compress",
        action="store_true",
        help="Comprimir código fuente a solo imports, clases y firmas de funciones",
    )
    p_pack.add_argument(
        "--format",
        dest="pack_format",
        choices=["md", "xml"],
        default="md",
        help="Formato de salida: md (Markdown) o xml",
    )
    p_pack.add_argument(
        "--max-tokens",
        type=int,
        default=0,
        help="Límite máximo aproximado de tokens (0 = sin límite)",
    )
    p_pack.add_argument(
        "-o",
        "--output",
        dest="output_file",
        default="",
        help="Guardar la salida en un fichero en lugar de imprimirla por stdout",
    )

    # help
    p_help = sub.add_parser("help", parents=[shared], help="Mostrar ayuda agrupada de comandos")
    p_help.add_argument(
        "--extension",
        "--extended",
        "--all",
        dest="help_extension",
        action="store_true",
        help="Mostrar todos los comandos y opciones avanzadas",
    )

    # completion
    p_comp = sub.add_parser(
        "completion", parents=[shared], help="Generar script de autocompletado de shell"
    )
    p_comp.add_argument("shell", choices=["bash", "zsh", "fish", "powershell"])

    return parser


def _cmd_ls(config: AppConfig, console: Console, *, names_only: bool = False) -> int:
    from llmctl.nodes import collect_hybrid_models, load_node_link, load_nodes

    presets = list_presets(config.models_ini)
    has_remote_sources = bool(load_nodes(config) or load_node_link(config))
    hybrid_models: list[dict[str, object]] = []
    if has_remote_sources:
        hybrid_models, _ = collect_hybrid_models(config, timeout=1.2)

    if names_only:
        for p in presets:
            console.raw_line(p.name)
        for hm in hybrid_models:
            alias = str(hm.get("alias") or "").strip()
            if alias:
                console.raw_line(alias)
        return 0

    cache_bytes = dir_size_bytes(config.hf_cache)
    if console.json_mode:
        payload: dict[str, object] = {
            "models_ini": str(config.models_ini),
            "presets": [p.to_dict() for p in presets],
            "cache_dir": str(config.hf_cache),
            "cache_bytes": cache_bytes,
            "cache_human": format_bytes(cache_bytes),
        }
        if hybrid_models:
            payload["hybrid_models"] = hybrid_models
        console.emit_json(payload)
        return 0

    console.header(f"Presets en {config.models_ini}")
    if not presets:
        console.line("  (Ninguno)")
    else:
        rows = [
            [
                p.name,
                p.hf_repo or p.model_path or "-",
                p.hf_file or ("(local)" if p.model_path else "-"),
                "sí" if p.has_vision_config else "-",
            ]
            for p in presets
        ]
        console.print_table(["ALIAS", "ORIGEN (HF / LOCAL)", "ARCHIVO", "MMPROJ"], rows)

    if hybrid_models:
        console.line("")
        console.header(
            tr(
                "Modelos remotos (servidor central / nodos)",
                "Remote models (central server / nodes)",
            )
        )
        hrows = [
            [
                str(hm.get("alias") or "-"),
                tr("Servidor central", "Central server")
                if hm.get("is_central_server")
                else str(hm.get("node_name") or hm.get("node_slug") or "nodo"),
                str(hm.get("remote_model") or "-"),
            ]
            for hm in hybrid_models
        ]
        console.print_table(
            [tr("ALIAS", "ALIAS"), tr("DESTINO", "TARGET"), tr("MODELO REMOTO", "REMOTE MODEL")],
            hrows,
        )

    console.line("")
    console.header(f"Espacio en caché ({config.hf_cache})")
    console.line(f"  {format_bytes(cache_bytes)}")
    return 0


def _pick_alias_if_missing(
    config: AppConfig,
    console: Console,
    alias: str | None,
    *,
    title: str,
) -> str | None:
    """Return alias if given, otherwise open an interactive preset selector."""
    if alias:
        return alias
    from llmctl.nodes import collect_hybrid_models, load_node_link, load_nodes

    presets = list_presets(config.models_ini)
    hybrid_models: list[dict[str, object]] = []
    if load_nodes(config) or load_node_link(config):
        hybrid_models, _ = collect_hybrid_models(config, timeout=1.2)
    if not presets and not hybrid_models:
        console.error(f"No hay presets configurados en {config.models_ini}.")
        console.hint("Añade uno con 'llmctl add -i' o ejecuta 'llmctl init'.")
        return None
    if console.json_mode:
        console.error("En modo --json debes indicar el alias del modelo explícitamente.")
        return None
    options = [
        SelectOption(
            value=p.name,
            label=p.name,
            description=p.hf_repo or p.model_path or "sin origen",
            badge=console.badge("visión", "magenta") if p.has_vision_config else "",
        )
        for p in presets
    ]
    for hm in hybrid_models:
        h_alias = str(hm.get("alias") or "").strip()
        if not h_alias:
            continue
        is_central = bool(hm.get("is_central_server"))
        options.append(
            SelectOption(
                value=h_alias,
                label=h_alias,
                description=tr("Servidor central", "Central server")
                if is_central
                else f"Nodo {hm.get('node_name') or hm.get('node_slug')}",
                badge=console.badge("central" if is_central else "híbrido", "cyan"),
            )
        )
    picked = console.select(title, options, default_index=0)
    if picked is None:
        console.line("Cancelado.")
        return None
    return str(picked)


def _cmd_rm(
    config: AppConfig,
    console: Console,
    *,
    alias: str | None,
    interactive: bool,
    purge: bool,
    no_restart: bool,
) -> int:
    if not config.models_ini.is_file():
        console.error(f"No existe {config.models_ini}")
        return 1

    presets = list_presets(config.models_ini)
    if not presets:
        console.warn("No hay presets configurados para borrar.")
        return 0

    if not interactive and not alias and console.is_interactive():
        interactive = True

    ask_cache = False
    if interactive:
        options = [
            SelectOption(
                value=p.name,
                label=p.name,
                description=p.hf_repo or p.model_path or "sin hf-repo",
            )
            for p in presets
        ]
        picked = console.select(f"¿Qué modelo quieres borrar? ({config.models_ini})", options)
        if picked is None:
            console.line("Cancelado.")
            return 0
        target = next(p for p in presets if p.name == picked)
        ask_cache = True
    else:
        if not alias:
            console.error("Uso: llmctl rm <alias> [--purge] o llmctl rm -i")
            return 1
        match = next((p for p in presets if p.name == alias), None)
        if not match:
            names = [p.name for p in presets]
            available = ", ".join(names)
            console.error(f"No existe el alias [{alias}] en {config.models_ini}.")
            close = suggest_closest(alias, names)
            if close:
                joined = ", ".join(f"'{c}'" for c in close)
                console.hint(f"¿Quisiste decir {joined}?")
            console.info(f"Alias disponibles: {available}")
            return 1
        target = match

    shared = bool(target.hf_repo) and is_repo_shared(
        config.models_ini, target.hf_repo, exclude_alias=target.name
    )
    remove_preset(config.models_ini, target.name)

    freed_bytes = 0
    cache_note = ""
    if target.hf_repo and config.hf_cache.is_dir():
        matches = find_repo_cache_matches(target.hf_repo, config.hf_cache)
        if matches:
            total_bytes = sum(m.size_bytes for m in matches)
            if shared:
                cache_note = (
                    f"Caché conservada ({format_bytes(total_bytes)}): otro preset sigue "
                    f"usando {target.repo_id}."
                )
            else:
                do_delete = purge
                if ask_cache and not purge:
                    console.line(f"Encontrada caché en disco (~{format_bytes(total_bytes)}):")
                    for item in matches:
                        console.line(f"  - {item.name}")
                    do_delete = console.confirm(
                        "¿Borrar también esta carpeta del disco?", default=False
                    )
                if do_delete:
                    freed_bytes = delete_cached_models(matches)
                    cache_note = f"Caché eliminada ({format_bytes(freed_bytes)} liberados)."
                else:
                    cache_note = (
                        f"Nota: hay ~{format_bytes(total_bytes)} en caché. "
                        "Usa '--purge' si quieres borrarlos también."
                    )

    restarted = False
    restart_note = ""
    if not no_restart:
        backend = select_backend(config)
        if backend.name != "remote":
            res = backend.restart()
            restarted = res.ok
            restart_note = res.message

    if console.json_mode:
        console.emit_json(
            {
                "removed": target.name,
                "freed_bytes": freed_bytes,
                "shared_cache_preserved": shared,
                "cache_note": cache_note,
                "restarted": restarted,
            }
        )
        return 0

    console.ok(f"Preset [{target.name}] eliminado de {config.models_ini}.")
    if cache_note:
        console.info(cache_note)
    if restart_note:
        if restarted:
            console.ok(restart_note)
        else:
            console.warn(restart_note)
    return 0


def _cmd_load(config: AppConfig, console: Console, *, alias: str | None) -> int:
    picked = _pick_alias_if_missing(
        config,
        console,
        alias,
        title=tr("Elige modelo para cargar en VRAM", "Choose model to load into VRAM"),
    )
    if not picked:
        return 1

    from llmctl.nodes import resolve_inference_target

    ucfg = _cli_user_config(config)
    infer_cfg, infer_model, _ = resolve_inference_target(ucfg, picked)
    t0 = time.monotonic()
    with console.spinner(
        tr("Cargando [{alias}] en VRAM...", "Loading [{alias}] into VRAM...", alias=picked)
    ):
        ok, detail = load_model_via_api(infer_cfg, infer_model, timeout=300.0)
    elapsed = round(time.monotonic() - t0, 2)
    if console.json_mode:
        console.emit_json(
            {
                "ok": ok,
                "alias": picked,
                "detail": detail,
                "elapsed_s": elapsed,
                "api_root": infer_cfg.api_root,
            }
        )
        return 0 if ok else 1
    if not ok:
        console.error(detail)
        return 1
    console.ok(f"{detail} ({elapsed:.2f}s)")
    return 0


def _cmd_unload(
    config: AppConfig,
    console: Console,
    *,
    alias: str | None,
    unload_all: bool = False,
) -> int:
    if unload_all:
        return _cmd_service_action(config, console, "free_vram")

    target = (alias or "").strip() or None
    if target is None:
        if not console.is_interactive():
            return _cmd_service_action(config, console, "free_vram")
        reachable, loaded_ids = list_loaded_router_models(config, timeout=4.0)
        if not reachable:
            return _cmd_service_action(config, console, "free_vram")
        if not loaded_ids:
            if console.json_mode:
                console.emit_json(
                    {
                        "ok": True,
                        "alias": None,
                        "detail": tr(
                            "No hay modelos cargados en VRAM.",
                            "No models currently loaded in VRAM.",
                        ),
                    }
                )
            else:
                console.info(
                    tr("No hay modelos cargados en VRAM.", "No models currently loaded in VRAM.")
                )
            return 0
        opts = [
            SelectOption(
                label=mid,
                value=mid,
                description=tr("Cargado en VRAM", "Loaded in VRAM"),
            )
            for mid in loaded_ids
        ]
        opts.append(
            SelectOption(
                label=tr("Todos los modelos", "All loaded models"),
                value="__ALL__",
                description=tr("Liberar toda la VRAM", "Free all VRAM"),
            )
        )
        picked = console.select(
            tr("Elige modelo para descargar de VRAM", "Choose model to unload from VRAM"),
            opts,
        )
        if not picked:
            return 1
        if picked == "__ALL__":
            return _cmd_service_action(config, console, "free_vram")
        target = picked

    from llmctl.nodes import resolve_inference_target

    ucfg = _cli_user_config(config)
    infer_cfg, infer_model, _ = resolve_inference_target(ucfg, target)
    with console.spinner(
        tr("Descargando [{alias}] de VRAM...", "Unloading [{alias}] from VRAM...", alias=target)
    ):
        ok, detail = unload_model_via_api(infer_cfg, infer_model, timeout=20.0)
    if console.json_mode:
        console.emit_json(
            {"ok": ok, "alias": target, "detail": detail, "api_root": infer_cfg.api_root}
        )
        return 0 if ok else 1
    if not ok:
        console.error(detail)
        return 1
    console.ok(detail)
    return 0


def _cmd_pull(config: AppConfig, console: Console, *, alias: str) -> int:
    if not console.json_mode:
        console.info(f"Endpoint: {config.api_root} (detalle en vivo: llmctl logs)")

    payload = {
        "model": alias,
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 1,
    }
    t0 = time.monotonic()
    try:
        with console.spinner(f"Descargando/cargando [{alias}]..."):
            request_json(
                config.chat_completions_url,
                method="POST",
                payload=payload,
                token=config.api_key,
                timeout=None,
            )
    except HttpError as exc:
        console.error(str(exc))
        return 1

    elapsed = round(time.monotonic() - t0, 2)
    if console.json_mode:
        console.emit_json(
            {"ok": True, "alias": alias, "api_root": config.api_root, "elapsed_s": elapsed}
        )
    else:
        console.ok(f"Listo: [{alias}] descargado y cargado correctamente ({elapsed:.2f}s).")
    return 0


def _cmd_clean(config: AppConfig, console: Console, *, dry_run: bool = False) -> int:
    if not config.hf_cache.is_dir():
        if console.json_mode:
            console.emit_json({"orphans": [], "freed_bytes": 0, "dry_run": dry_run})
        else:
            console.info(f"La carpeta de caché no existe ({config.hf_cache}).")
        return 0

    orphans = find_orphan_models(config.models_ini, config.hf_cache)
    if not orphans:
        if console.json_mode:
            console.emit_json({"orphans": [], "freed_bytes": 0, "dry_run": dry_run})
        else:
            console.ok("Caché limpia: no hay modelos huérfanos.")
        return 0

    total_bytes = sum(o.size_bytes for o in orphans)
    if dry_run:
        if console.json_mode:
            console.emit_json(
                {
                    "dry_run": True,
                    "orphans": [o.to_dict() for o in orphans],
                    "reclaimable_bytes": total_bytes,
                }
            )
        else:
            console.line(
                f"Encontrados {len(orphans)} modelo(s) huérfanos (~{format_bytes(total_bytes)}):"
            )
            for item in orphans:
                console.line(f"  - {item.name}  ({format_bytes(item.size_bytes)})")
            console.info("Modo --dry-run: no se eliminó ningún archivo.")
        return 0

    if not console.json_mode:
        console.line(
            f"Encontrados {len(orphans)} modelo(s) huérfanos (~{format_bytes(total_bytes)}):"
        )
        for item in orphans:
            console.line(f"  - {item.name}  ({format_bytes(item.size_bytes)})")

    if not console.confirm("\n¿Eliminar estas carpetas del disco?", default=False):
        if console.json_mode:
            console.emit_json({"cancelled": True, "freed_bytes": 0})
        else:
            console.line("Cancelado.")
        return 0

    freed = delete_cached_models(orphans)
    if console.json_mode:
        console.emit_json(
            {"deleted": [o.name for o in orphans], "freed_bytes": freed, "dry_run": False}
        )
    else:
        console.ok(f"Eliminados (~{format_bytes(freed)} liberados).")
    return 0


def _cmd_gpu(config: AppConfig, console: Console) -> int:
    hw = detect_hardware(sys_platform=config.sys_platform)
    if console.json_mode:
        console.emit_json(hw.to_dict())
        return 0

    console.header("Acelerador / VRAM")
    if hw.gpus:
        rows = []
        for g in hw.gpus:
            used_str = f"{g.vram_used_gb:.2f} GiB" if g.vram_used_gb is not None else "N/A"
            util_str = f"{g.utilization_pct:.0f}%" if g.utilization_pct is not None else "N/A"
            rows.append(
                [g.vendor.upper(), g.name, used_str, f"{g.vram_total_gb:.2f} GiB", util_str]
            )
        console.print_table(["VENDOR", "DISPOSITIVO", "USADA", "TOTAL", "USO"], rows)
        if hw.unified_memory:
            console.info(f"Memoria unificada: presupuesto acelerador ~{hw.vram_safe_gb:.1f} GiB.")
    else:
        console.line("  Sin GPU dedicada/Metal/Vulkan detectada (modo CPU/RAM).")

    console.line("")
    console.header("RAM y CPU (Sistema)")
    avail_str = f"{hw.ram_available_gb:.2f} GiB" if hw.ram_available_gb is not None else "N/A"
    console.line(
        f"  RAM Total: {hw.ram_total_gb:.2f} GiB | Disponible: {avail_str} | "
        f"Presupuesto modelos: ~{hw.ram_usable_gb:.2f} GiB"
    )
    console.line(
        f"  CPU: {hw.cpu_cores_physical} núcleos físicos / {hw.cpu_cores_logical} hilos lógicos"
    )
    return 0


def _cmd_set(
    config: AppConfig,
    console: Console,
    *,
    alias: str,
    pairs: list[str],
    unset_keys: list[str],
    no_restart: bool,
) -> int:
    updates: dict[str, str | None] = {}
    for pair in pairs:
        if "=" not in pair:
            console.error(f"Formato inválido {pair!r}. Usa clave=valor (ej: ctx-size=16384).")
            return 1
        k, v = pair.split("=", 1)
        key = k.strip()
        if not key:
            console.error(f"Clave vacía en {pair!r}.")
            return 1
        updates[key] = v.strip()

    for key in unset_keys:
        clean_key = key.strip()
        if clean_key:
            updates[clean_key] = None

    if not updates:
        console.error("Indica al menos un par clave=valor o --unset <clave>.")
        return 1

    try:
        preset = set_preset_options(config.models_ini, alias, updates)
    except FileNotFoundError as exc:
        console.error(str(exc))
        return 1
    except KeyError as exc:
        console.error(str(exc))
        presets = list_presets(config.models_ini)
        close = suggest_closest(alias, [p.name for p in presets])
        if close:
            joined = ", ".join(f"'{c}'" for c in close)
            console.hint(f"¿Quisiste decir {joined}?")
        return 1

    restarted = False
    restart_note = ""
    if not no_restart:
        backend = select_backend(config)
        if backend.name != "remote":
            res = backend.restart()
            restarted = res.ok
            restart_note = res.message

    if console.json_mode:
        console.emit_json(
            {
                "updated": preset.to_dict(),
                "changes": updates,
                "restarted": restarted,
            }
        )
        return 0

    console.ok(f"Preset [{preset.name}] actualizado en {config.models_ini}.")
    if restart_note:
        if restarted:
            console.ok(restart_note)
        else:
            console.warn(restart_note)
    return 0


def _cmd_ps(config: AppConfig, console: Console) -> int:
    reachable, models = list_router_models(config)
    if not reachable:
        if console.json_mode:
            console.emit_json({"reachable": False, "api_root": config.api_root, "models": []})
        else:
            console.error(f"No se pudo conectar con {config.api_root}.")
            console.hint(
                tr(
                    "Si el servidor está detenido, arráncalo con 'llmctl on' "
                    "(o revisa 'llmctl status' / 'llmctl doctor').",
                    "If the server is stopped, start it with 'llmctl on' "
                    "(or inspect 'llmctl status' / 'llmctl doctor').",
                )
            )
        return 1

    if console.json_mode:
        console.emit_json({"reachable": True, "api_root": config.api_root, "models": models})
        return 0

    console.header(f"Modelos en router ({config.api_root})")
    if not models:
        console.line("  (Ninguno reportado)")
        return 0
    rows = [[m["id"], m["status"], m["owned_by"]] for m in models]
    console.print_table(["MODELO", "ESTADO", "PROVEEDOR"], rows)
    return 0


def _redact_profile_entry(entry: dict[str, object]) -> dict[str, object]:
    allowed = (
        "api_url",
        "backend",
        "host",
        "port",
        "models_ini",
        "binary",
        "models_max",
        "extra_args",
    )
    safe: dict[str, object] = {k: entry[k] for k in allowed if k in entry and entry[k] is not None}
    safe["has_api_key"] = bool(entry.get("has_api_key") or entry.get("api_key"))
    return safe


def _cmd_profile(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    sub_cmd = args.profile_cmd or "list"
    if sub_cmd in {"list", "ls"}:
        active, profiles = list_profiles(config.config_file)
        if console.json_mode:
            redacted = {name: _redact_profile_entry(sec) for name, sec in profiles.items()}
            console.emit_json(
                {
                    "config_file": str(config.config_file),
                    "active": active or "default",
                    "profiles": redacted,
                }
            )
            return 0
        console.header(f"Perfiles en {config.config_file}")
        if not profiles:
            console.line(
                "  (Solo perfil 'default'; crea uno con 'llmctl profile set <nombre> ...')"
            )
            return 0
        rows = []
        for name, sec in sorted(profiles.items()):
            mark = "*" if name == active else ""
            url = str(sec.get("api_url") or "-")
            bck = str(sec.get("backend") or "auto")
            has_key = "sí" if sec.get("api_key") else "-"
            rows.append([mark, name, url, bck, has_key])
        console.print_table(["ACT", "PERFIL", "API URL", "BACKEND", "API KEY"], rows)
        return 0

    if sub_cmd == "set":
        try:
            saved = save_profile(
                config.config_file,
                args.name,
                api_url=args.prof_api_url,
                backend=args.prof_backend,
                api_key=args.prof_api_key,
                host=args.prof_host,
                port=args.prof_port,
                models_ini=args.prof_ini,
                activate=args.use,
            )
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json(
                {
                    "profile": args.name,
                    "activated": args.use,
                    "settings": _redact_profile_entry(saved),
                }
            )
        else:
            console.ok(f"Perfil '{args.name}' guardado en {config.config_file}.")
            if args.use:
                console.info(f"Perfil '{args.name}' activado.")
        return 0

    if sub_cmd == "use":
        try:
            active_name = set_active_profile(config.config_file, args.name)
        except KeyError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"active": active_name})
        else:
            console.ok(f"Perfil activo: '{active_name}'.")
        return 0

    if sub_cmd == "rm":
        removed = delete_profile(config.config_file, args.name)
        if console.json_mode:
            console.emit_json({"removed": removed, "name": args.name})
        elif removed:
            console.ok(f"Perfil '{args.name}' eliminado.")
        else:
            console.error(f"No existe el perfil '{args.name}' en {config.config_file}.")
        return 0 if removed else 1

    console.error(f"Acción de perfil desconocida: {sub_cmd}")
    return 1


def _cmd_server(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    sc = args.server_cmd or "info"
    if sc == "info":
        return server_install_info(config, console)
    if sc == "install":
        dest = Path(args.install_dir).expanduser() if args.install_dir else None
        return install_llama_server(
            config,
            console,
            tag=args.tag,
            backend_pref=args.accel,
            install_dir=dest,
            dry_run=args.dry_run,
            update_only_if_newer=False,
        )
    if sc == "update":
        dest = Path(args.install_dir).expanduser() if args.install_dir else None
        return install_llama_server(
            config,
            console,
            tag=None,
            backend_pref=args.accel,
            install_dir=dest,
            dry_run=args.dry_run,
            update_only_if_newer=True,
        )
    console.error(f"Acción de server desconocida: {sc}")
    return 1


def _cmd_service_action(config: AppConfig, console: Console, action: str) -> int:
    backend = select_backend(config)
    if action == "status":
        st = backend.status()
        if console.json_mode:
            console.emit_json(st.to_dict())
            return 0 if (st.running or st.api_reachable) else 1
        console.line(f"Backend:  {st.backend}")
        console.line(f"Estado:   {st.detail}")
        console.line(
            f"Endpoint: {st.api_root} ({'accesible' if st.api_reachable else 'no accesible'})"
        )
        if st.pid:
            console.line(f"PID:      {st.pid}")
        if st.loaded_models:
            console.line(f"Modelos:  {', '.join(st.loaded_models)}")
        from llmctl.nodes import load_node_link

        cur_link = load_node_link(config)
        if cur_link is not None and cur_link.enabled:
            console.line(
                f"Central:  {cur_link.central_url} "
                f"(nodo secundario @{cur_link.slug}, usuario: {cur_link.central_user})"
            )
        return 0 if (st.running or st.api_reachable) else 1

    if action == "info":
        info = backend.info()
        if console.json_mode:
            console.emit_json(info)
        else:
            console.header(f"Servicio ({backend.name})")
            for key, val in info.items():
                console.line(f"  {key}: {val}")
        return 0

    fn = getattr(backend, action)
    res = fn()
    if console.json_mode:
        console.emit_json(res.to_dict())
    elif res.ok:
        console.ok(res.message)
    else:
        console.error(res.message)
    return 0 if res.ok else 1


def _cmd_set_homelab(
    config: AppConfig,
    console: Console,
    *,
    disable: bool = False,
    bind_host: str | None = None,
    address: str | None = None,
    require_login: bool | None = None,
    password: str | None = None,
    ssh_enabled: bool | None = None,
    ssh_target: str | None = None,
    ssh_port: int | None = None,
    allow_remote_stdio: bool | None = None,
    no_restart: bool = False,
) -> int:
    """Interactive (or flag-driven) wizard to configure local Homelab server mode."""
    if disable:
        set_config_homelab(
            config.config_file,
            enabled=False,
            bind_host="127.0.0.1",
            server_address="",
            require_login=False,
            ssh_enabled=False,
            ssh_target="",
            ssh_port=22,
            enable_web_proxy=False,
        )
        if console.json_mode:
            console.emit_json({"ok": True, "homelab_enabled": False})
        else:
            console.ok(
                tr(
                    "Modo Homelab desactivado (Web UI vuelve a escuchar solo en 127.0.0.1).",
                    "Homelab mode disabled (Web UI binds to 127.0.0.1 only).",
                )
            )
        return 0

    interactive_flow = (
        not console.json_mode
        and not console.assume_yes
        and bind_host is None
        and address is None
        and require_login is None
        and ssh_enabled is None
    )

    if interactive_flow:
        console.header(tr("Configuración de modo Homelab", "Homelab server setup"))
        console.info(
            tr(
                "Expón la Web UI de llmctl en tu red local o Tailscale para usarla desde "
                "otros dispositivos, manteniendo llama-server interno protegido en 127.0.0.1.",
                "Expose the llmctl Web UI on your LAN or Tailscale to use it from other devices "
                "while keeping internal llama-server bound to 127.0.0.1.",
            )
        )

    default_bind = "0.0.0.0"  # noqa: S104 - explicit opt-in homelab LAN/Tailscale bind
    eff_bind = (
        bind_host.strip()
        if bind_host is not None
        else (
            console.prompt(
                tr("IP de escucha (0.0.0.0 para LAN/Tailscale)", "Bind host (0.0.0.0 for LAN)"),
                default=config.homelab_bind_host if config.homelab_enabled else default_bind,
            )
            if interactive_flow
            else default_bind
        )
    )
    eff_addr = (
        address.strip()
        if address is not None
        else (
            console.prompt(
                tr(
                    "Dirección/URL del servidor (ej: http://<ip-servidor>:8080 o Tailscale)",
                    "Server address/URL (e.g. http://<server-ip>:8080 or Tailscale)",
                ),
                default=config.homelab_address or f"http://localhost:{config.port}",
            )
            if interactive_flow
            else config.homelab_address
        )
    )

    if require_login is not None:
        eff_login = bool(require_login)
    elif interactive_flow:
        eff_login = console.confirm(
            tr(
                "¿Habilitar inicio de sesión con contraseña en la Web UI? "
                "(No hace falta si solo accedes por Tailscale privado)",
                "Require password login on the Web UI? (Optional if using private Tailscale)",
            ),
            default=config.homelab_require_login,
        )
    else:
        eff_login = config.homelab_require_login

    eff_password = password
    if eff_login and not (eff_password and eff_password.strip()):
        if config.homelab_password_hash and not interactive_flow:
            eff_password = None
        elif interactive_flow:
            hint_pw = (
                tr(
                    "Nueva contraseña Web UI (vacío para conservar la actual): ",
                    "New Web UI password (blank to keep current): ",
                )
                if config.homelab_password_hash
                else tr("Contraseña para iniciar sesión en la Web UI: ", "Web UI login password: ")
            )
            entered = getpass.getpass(hint_pw)
            if entered.strip():
                eff_password = entered.strip()
            elif not config.homelab_password_hash:
                console.error(
                    tr(
                        "Debes indicar una contraseña para activar el login.",
                        "A password is required when enabling login.",
                    )
                )
                return 1
        elif not config.homelab_password_hash:
            console.error(
                tr(
                    "Pasa --password <clave> para activar --login en modo no interactivo.",
                    "Pass --password <secret> to enable --login non-interactively.",
                )
            )
            return 1

    if allow_remote_stdio is not None:
        eff_stdio = bool(allow_remote_stdio)
    elif interactive_flow:
        eff_stdio = console.confirm(
            tr(
                "¿Permitir añadir conectores MCP Stdio desde clientes remotos? "
                "(Recomendado: No por seguridad)",
                "Allow adding Stdio MCP connectors from remote clients? (Recommended: No)",
            ),
            default=config.homelab_allow_remote_stdio_mcp,
        )
    else:
        eff_stdio = config.homelab_allow_remote_stdio_mcp

    if ssh_enabled is not None:
        eff_ssh = bool(ssh_enabled)
    elif interactive_flow:
        eff_ssh = console.confirm(
            tr(
                "¿Habilitar conexión/túnel SSH para administrar este homelab desde la CLI?",
                "Enable SSH tunnel/management for this homelab from remote CLI clients?",
            ),
            default=config.homelab_ssh_enabled,
        )
    else:
        eff_ssh = config.homelab_ssh_enabled

    eff_ssh_target = (
        ssh_target.strip()
        if ssh_target is not None
        else (
            console.prompt(
                tr(
                    "Destino SSH (ej: <usuario>@<servidor>)",
                    "SSH target (e.g. <user>@<server>)",
                ),
                default=config.homelab_ssh_target,
            )
            if (interactive_flow and eff_ssh)
            else config.homelab_ssh_target
        )
    )
    eff_ssh_port = (
        int(ssh_port)
        if ssh_port is not None
        else (
            int(
                console.prompt(
                    tr("Puerto SSH", "SSH port"),
                    default=str(config.homelab_ssh_port or 22),
                )
                or 22
            )
            if (interactive_flow and eff_ssh)
            else config.homelab_ssh_port
        )
    )

    try:
        set_config_homelab(
            config.config_file,
            enabled=True,
            bind_host=eff_bind,
            server_address=eff_addr,
            require_login=eff_login,
            password=eff_password,
            allow_remote_stdio_mcp=eff_stdio,
            ssh_enabled=eff_ssh,
            ssh_target=eff_ssh_target,
            ssh_port=eff_ssh_port,
            enable_web_proxy=True,
        )
    except ValueError as exc:
        console.error(str(exc))
        return 1

    reloaded = load_config(config_path=config.config_file, ini_override=config.models_ini)
    restarted = False
    if not no_restart and select_backend(reloaded).name != "remote":
        should_apply_svc = (
            True
            if console.assume_yes or not interactive_flow
            else console.confirm(
                tr(
                    "¿Aplicar y reiniciar ahora el servicio Web UI en el nuevo host?",
                    "Reinstall and restart the Web UI service on the new bind host now?",
                ),
                default=True,
            )
        )
        if should_apply_svc:
            rc_inst = _cmd_service_action(reloaded, console, "install")
            if rc_inst == 0:
                restarted = _cmd_service_action(reloaded, console, "restart") == 0

    if console.json_mode:
        console.emit_json(
            {
                "ok": True,
                "config_file": str(config.config_file),
                "homelab": {
                    "enabled": reloaded.homelab_enabled,
                    "bind_host": reloaded.homelab_bind_host,
                    "server_address": reloaded.homelab_address,
                    "require_login": reloaded.homelab_require_login,
                    "has_password": bool(reloaded.homelab_password_hash),
                    "allow_remote_stdio_mcp": reloaded.homelab_allow_remote_stdio_mcp,
                    "ssh_enabled": reloaded.homelab_ssh_enabled,
                    "ssh_target": reloaded.homelab_ssh_target,
                    "ssh_port": reloaded.homelab_ssh_port,
                },
                "restarted": restarted,
            }
        )
        return 0

    console.ok(
        tr(
            "Modo Homelab guardado en {cfg} (permisos 0600).",
            "Homelab settings saved to {cfg} (0600 permissions).",
            cfg=config.config_file,
        )
    )
    if eff_addr:
        console.info(f"Web UI: {eff_addr}")
    if eff_login:
        console.info(
            tr(
                "Login Web UI activado (hash PBKDF2-SHA256 guardado en config.toml).",
                "Web UI login enabled (PBKDF2-SHA256 hash stored in config.toml).",
            )
        )
    else:
        console.info(
            tr(
                "Login Web UI desactivado (acceso directo en tu red privada / Tailscale).",
                "Web UI login disabled (direct access on your private network / Tailscale).",
            )
        )
    if eff_ssh and eff_ssh_target:
        console.info(
            f"Túnel SSH desde otro equipo: llmctl tunnel {eff_ssh_target}"
            + (f" --ssh-port {eff_ssh_port}" if eff_ssh_port != 22 else "")
        )
    return 0


def _cmd_tunnel(
    config: AppConfig,
    console: Console,
    *,
    target: str | None = None,
    local_port: int | None = None,
    remote_port: int | None = None,
    ssh_port: int | None = None,
) -> int:
    """Open an SSH local port-forwarding tunnel (`ssh -N -L`) to a homelab server."""
    ssh_bin = shutil.which("ssh")
    if not ssh_bin:
        console.error(tr("No se encontró el binario 'ssh' en PATH.", "'ssh' binary not found."))
        return 1
    eff_target = (target or config.homelab_ssh_target or "").strip()
    if not eff_target:
        console.error(
            tr(
                "Indica destino SSH (ej: llmctl tunnel usuario@homelab) o configúralo con "
                "'llmctl --set-homelab'.",
                "Provide an SSH target (e.g. llmctl tunnel user@homelab) or configure it with "
                "'llmctl --set-homelab'.",
            )
        )
        return 1
    lport = int(local_port or config.port)
    rport = int(remote_port or config.port)
    sport = int(ssh_port or config.homelab_ssh_port or 22)
    argv = [
        ssh_bin,
        "-N",
        "-L",
        f"127.0.0.1:{lport}:127.0.0.1:{rport}",
        "-p",
        str(sport),
        eff_target,
    ]
    console.info(
        tr(
            "Abriendo túnel SSH hacia {t} (http://127.0.0.1:{lp} -> remoto :{rp}). "
            "Pulsa Ctrl+C para cerrar.",
            "Opening SSH tunnel to {t} (http://127.0.0.1:{lp} -> remote :{rp}). "
            "Press Ctrl+C to stop.",
            t=eff_target,
            lp=lport,
            rp=rport,
        )
    )
    proc = subprocess.run(argv, check=False)
    return int(proc.returncode)


def _cmd_data(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Full user data sovereignty CLI: info, export ZIP, import ZIP, and physical purge."""
    from llmctl.privacy import (
        export_user_data_zip,
        get_data_inventory,
        import_user_data_zip,
        purge_user_data,
    )

    action = getattr(args, "data_cmd", None) or "info"
    if action == "info":
        inv = get_data_inventory(config)
        if console.json_mode:
            console.emit_json(inv)
            return 0
        console.header(tr("Privacidad y tus datos locales", "Privacy & your local data"))
        console.info(
            tr(
                "100% local · 0 telemetría. Eres propietario total de estos archivos:",
                "100% local · 0 telemetry. You own all of these files completely:",
            )
        )
        rows = [
            [
                str(f["label"]),
                f"{int(f['size_bytes']) / 1024:.1f} KiB" if f["exists"] else "-",
                str(f["path"]),
            ]
            for f in inv["files"]
        ]
        console.print_table(
            [tr("ALMACÉN", "STORE"), tr("TAMAÑO", "SIZE"), tr("RUTA", "PATH")], rows
        )
        c = inv["counts"]
        console.info(
            f"Conversaciones: {c['conversations_total']} · Proyectos: {c['projects']} · "
            f"Recuerdos: {c['memory_facts']} · Tareas: {c['scheduled_tasks']} "
            f"({c['scheduled_runs']} ejecuciones) · Informes: {c['research_reports']} · "
            f"MCPs: {c['mcp_servers']}"
        )
        return 0

    if action == "export":
        out_path = Path(args.export_out).expanduser()
        zip_bytes = export_user_data_zip(config, include_secrets=bool(args.include_secrets))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(zip_bytes)
        if console.json_mode:
            console.emit_json(
                {
                    "ok": True,
                    "path": str(out_path),
                    "size_bytes": len(zip_bytes),
                    "secrets_redacted": not bool(args.include_secrets),
                }
            )
        else:
            console.ok(
                tr(
                    "Datos exportados a {p} ({kb:.1f} KiB).",
                    "User data exported to {p} ({kb:.1f} KiB).",
                    p=out_path,
                    kb=len(zip_bytes) / 1024,
                )
            )
        return 0

    if action == "import":
        src_path = Path(args.zip_path).expanduser()
        if not src_path.is_file():
            console.error(tr("Archivo no encontrado: {p}", "File not found: {p}", p=src_path))
            return 1
        try:
            imported = import_user_data_zip(config, src_path.read_bytes())
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "imported": imported})
        else:
            console.ok(
                tr(
                    "Importación completada: {p} proyectos, {c} conversaciones, "
                    "{m} recuerdos, {s} tareas.",
                    "Import complete: {p} projects, {c} conversations, {m} facts, {s} schedules.",
                    p=imported["projects"],
                    c=imported["conversations"],
                    m=imported["memory_facts"],
                    s=imported["schedules"],
                )
            )
        return 0

    if action == "purge":
        scopes = list(args.scopes or [])
        if not console.assume_yes and not console.json_mode:
            ok = console.confirm(
                tr(
                    "¿Borrar físicamente y de forma irreversible [{s}] de disco y BBDD?",
                    "Permanently and irreversibly purge [{s}] from disk and databases?",
                    s=", ".join(scopes),
                ),
                default=False,
            )
            if not ok:
                console.info(tr("Operación cancelada.", "Cancelled."))
                return 0
        try:
            purged = purge_user_data(config, scopes)
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "purged": purged})
        else:
            console.ok(
                tr(
                    "Borrado físico completado (secure_delete + VACUUM).",
                    "Physical purge complete (secure_delete + VACUUM).",
                )
            )
        return 0

    return 1


def _cmd_config(
    config: AppConfig,
    console: Console,
    *,
    app_cfg: bool,
    init_cfg: bool,
    show_cfg: bool,
) -> int:
    if init_cfg:
        created = write_default_config(config.config_file)
        if console.json_mode:
            console.emit_json({"config_file": str(created)})
        else:
            console.ok(f"Archivo de configuración listo en {created}.")
        return 0

    if show_cfg:
        data = config.to_dict()
        if console.json_mode:
            console.emit_json(data)
        else:
            console.header("Configuración efectiva")
            for k, v in data.items():
                console.line(f"  {k}: {v}")
        return 0

    target = write_default_config(config.config_file) if app_cfg else ensure_ini(config.models_ini)
    return open_in_editor(
        target,
        configured_editor=config.editor,
        console=console,
        sys_platform=config.sys_platform,
    )


def _cmd_skill(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    sc = args.skill_cmd or "list"
    if sc == "add":
        return add_skill(
            args.source,
            config.skills_dir,
            console,
            skill_filter=args.skill_name,
            install_all=args.install_all,
            via_npx=args.via_npx,
            npx_extra_args=args.extra_args,
        )
    if sc == "import":
        imported = import_local_skills(config.skills_dir)
        if console.json_mode:
            console.emit_json({"imported": imported, "skills_dir": str(config.skills_dir)})
        elif imported:
            console.ok(f"Importadas {len(imported)} skills en {config.skills_dir}:")
            for name in imported:
                console.line(f"  - {name}")
        else:
            console.info(f"No se encontraron skills locales para importar en {config.skills_dir}.")
        return 0
    if sc in {"list", "ls"}:
        entries = list_skills(config.skills_dir)
        if getattr(args, "names_only", False):
            for entry in entries:
                console.raw_line(entry.name)
            return 0
        if console.json_mode:
            console.emit_json(
                {"skills_dir": str(config.skills_dir), "skills": [e.to_dict() for e in entries]}
            )
            return 0
        if not entries:
            console.info(f"No hay skills centralizadas en {config.skills_dir}.")
            console.info("Usa 'llmctl skill add <owner/repo>' o 'llmctl skill import'.")
            return 0
        rows = [[e.name, e.description or str(e.path)] for e in entries]
        console.print_table(["SKILL", "DESCRIPCIÓN / RUTA"], rows)
        return 0
    if sc == "rm":
        removed = remove_skill(config.skills_dir, args.name)
        if console.json_mode:
            console.emit_json({"removed": removed, "name": args.name})
        elif removed:
            console.ok(f"Skill '{args.name}' eliminada.")
        else:
            console.error(f"No se encontró la skill '{args.name}' en {config.skills_dir}.")
        return 0 if removed else 1
    if sc == "run":
        extra = " ".join(args.extra_prompt).strip()
        full_prompt = " ".join(p for p in (args.prompt, extra) if p).strip()
        return run_skill(
            args.skill_ref,
            args.alias,
            config,
            console,
            prompt=full_prompt,
            file_ctx=args.file_ctx,
        )

    console.error(f"Subcomando skill desconocido: {sc}")
    return 1


def _run_interactive_menu(config: AppConfig, console: Console) -> int:
    console.banner(__version__, tr("Menú interactivo", "Interactive menu"))
    options = [
        SelectOption(label="Buscar / añadir modelos", value="add", description="llmctl add -i"),
        SelectOption(label="Borrar un modelo", value="rm", description="llmctl rm -i"),
        SelectOption(
            label="Listar modelos y espacio en disco", value="ls", description="llmctl ls"
        ),
        SelectOption(label="Ver uso de VRAM, CPU y RAM", value="gpu", description="llmctl gpu"),
        SelectOption(label="Limpiar caché huérfana", value="clean", description="llmctl clean"),
        SelectOption(
            label="Vaciar VRAM sin apagar el router", value="free", description="llmctl free"
        ),
        SelectOption(
            label="Encender / Apagar servidor", value="toggle", description="llmctl on / off"
        ),
        SelectOption(label="Ver logs en directo", value="logs", description="llmctl logs"),
        SelectOption(label="Diagnóstico del entorno", value="doctor", description="llmctl doctor"),
        SelectOption(label="Chatear con un modelo", value="chat", description="llmctl chat"),
        SelectOption(
            label="Monitor en vivo (pantalla completa)", value="top", description="llmctl top"
        ),
        SelectOption(label="Modelos cargados en el router", value="ps", description="llmctl ps"),
        SelectOption(
            label="Importar modelos desde Ollama",
            value="import_ollama",
            description="llmctl import ollama",
        ),
        SelectOption(
            label="Asistente de configuración inicial", value="init", description="llmctl init"
        ),
    ]
    choice = console.select("Gestor IA Local (llama-server)", options, default_index=0)

    if choice == "add":
        return run_interactive_add(config, console)
    if choice == "rm":
        return _cmd_rm(config, console, alias=None, interactive=True, purge=False, no_restart=False)
    if choice == "ls":
        return _cmd_ls(config, console)
    if choice == "gpu":
        return _cmd_gpu(config, console)
    if choice == "clean":
        return _cmd_clean(config, console)
    if choice == "free":
        return _cmd_service_action(config, console, "free_vram")
    if choice == "toggle":
        backend = select_backend(config)
        st = backend.status()
        return _cmd_service_action(config, console, "stop" if st.running else "start")
    if choice == "logs":
        return select_backend(config).logs(follow=True, lines=50)
    if choice == "doctor":
        return run_doctor(config, console)
    if choice == "chat":
        picked = _pick_alias_if_missing(config, console, None, title="Elige modelo para chatear")
        if not picked:
            return 1
        return run_chat(picked, _cli_user_config(config), console)
    if choice == "top":
        return run_top(config, console)
    if choice == "ps":
        return _cmd_ps(config, console)
    if choice == "import_ollama":
        return run_import_ollama(config, console)
    if choice == "init":
        return run_init_wizard(config, console)

    console.line("Cancelado.")
    return 0


def _extract_cli_lang(raw_args: Sequence[str]) -> str | None:
    """Pre-scan argv for `--lang <val>` or `--lang=<val>` so errors/help use it immediately."""
    for idx, tok in enumerate(raw_args):
        if tok == "--lang" and idx + 1 < len(raw_args):
            return raw_args[idx + 1]
        if tok.startswith("--lang="):
            return tok.split("=", 1)[1]
    return None


def _cmd_show(config: AppConfig, console: Console, *, alias: str | None) -> int:
    picked = _pick_alias_if_missing(
        config,
        console,
        alias,
        title=tr("Elige preset para inspeccionar", "Choose preset to inspect"),
    )
    if not picked:
        return 1

    presets = list_presets(config.models_ini)
    preset = next((p for p in presets if p.name == picked), None)
    if not preset:
        names = [p.name for p in presets]
        console.error(
            tr(
                "No existe el alias [{alias}] en {ini}.",
                "Alias [{alias}] not found in {ini}.",
                alias=picked,
                ini=config.models_ini,
            )
        )
        close = suggest_closest(picked, names)
        if close:
            joined = ", ".join(f"'{c}'" for c in close)
            console.hint(tr("¿Quisiste decir {joined}?", "Did you mean {joined}?", joined=joined))
        return 1

    gguf_path = resolve_preset_gguf(preset, config.hf_cache)
    gguf_info = None
    if gguf_path is not None:
        try:
            gguf_info = parse_gguf_header(gguf_path)
        except GgufError:
            gguf_info = None

    if console.json_mode:
        console.emit_json(
            {
                "alias": preset.name,
                "models_ini": str(config.models_ini),
                "options": dict(preset.options),
                "resolved_gguf": str(gguf_path) if gguf_path else None,
                "gguf": gguf_info.to_dict() if gguf_info else None,
            }
        )
        return 0

    console.header(
        tr(
            "Preset [{alias}] ({ini})",
            "Preset [{alias}] ({ini})",
            alias=preset.name,
            ini=config.models_ini,
        )
    )
    rows = [[k, v] for k, v in preset.options.items()]
    if rows:
        console.print_table([tr("CLAVE", "KEY"), tr("VALOR", "VALUE")], rows)
    else:
        console.info(tr("(Sección vacía)", "(Empty section)"))

    if gguf_path is not None:
        size_lbl = format_bytes(gguf_path.stat().st_size) if gguf_path.is_file() else "?"
        console.info(
            tr(
                "GGUF en disco: {path} ({size})",
                "GGUF on disk: {path} ({size})",
                path=gguf_path,
                size=size_lbl,
            )
        )
        if gguf_info is not None:
            moe_str = (
                f" | MoE {gguf_info.expert_used_count}/{gguf_info.expert_count}"
                if gguf_info.is_moe
                else ""
            )
            console.info(
                f"GGUF: {gguf_info.architecture} | {gguf_info.quantization} | "
                f"ctx={gguf_info.context_length} | layers={gguf_info.block_count}{moe_str}"
            )
    else:
        console.info(
            tr(
                "GGUF no descargado todavía en caché local (usa 'llmctl pull {alias}').",
                "GGUF not cached locally yet (run 'llmctl pull {alias}').",
                alias=preset.name,
            )
        )
    return 0


def _cmd_clone(
    config: AppConfig,
    console: Console,
    *,
    source: str,
    target: str,
    pairs: Sequence[str],
    unset_keys: Sequence[str],
    no_restart: bool,
) -> int:
    updates: dict[str, str | None] = {}
    for pair in pairs:
        if "=" not in pair:
            console.error(
                tr(
                    "Formato inválido '{pair}'. Usa clave=valor (ej: ctx-size=16384).",
                    "Invalid format '{pair}'. Use key=value (e.g. ctx-size=16384).",
                    pair=pair,
                )
            )
            return 1
        k, v = pair.split("=", 1)
        clean_k = k.strip()
        if not clean_k:
            console.error(tr("Clave vacía en '{pair}'.", "Empty key in '{pair}'.", pair=pair))
            return 1
        updates[clean_k] = v.strip()
    for key in unset_keys:
        clean_k = key.strip()
        if clean_k:
            updates[clean_k] = None

    try:
        created = clone_preset(
            config.models_ini,
            source,
            target,
            updates=updates or None,
        )
    except (FileNotFoundError, KeyError, ValueError) as exc:
        console.error(str(exc))
        if isinstance(exc, KeyError):
            names = [p.name for p in list_presets(config.models_ini)]
            close = suggest_closest(source, names)
            if close:
                joined = ", ".join(f"'{c}'" for c in close)
                console.hint(
                    tr("¿Quisiste decir {joined}?", "Did you mean {joined}?", joined=joined)
                )
        return 1

    restarted = False
    if not no_restart:
        backend = select_backend(config)
        if backend.name != "remote":
            restarted = backend.restart().ok

    if console.json_mode:
        console.emit_json(
            {
                "source": source,
                "alias": created.name,
                "options": dict(created.options),
                "restarted": restarted,
            }
        )
        return 0

    console.ok(
        tr(
            "Preset [{src}] clonado como [{dst}] en {ini}.",
            "Cloned preset [{src}] to [{dst}] in {ini}.",
            src=source,
            dst=created.name,
            ini=config.models_ini,
        )
    )
    return 0


def _resolve_gguf_target(
    config: AppConfig, console: Console, target: str | None
) -> tuple[Path | None, str]:
    """Resolve either a local `.gguf` path or a preset alias to `(gguf_path, label)`."""
    if target:
        cand = Path(target).expanduser()
        if cand.is_file() or target.lower().endswith(".gguf"):
            if not cand.is_file():
                console.error(
                    tr(
                        "Archivo GGUF no encontrado: {path}",
                        "GGUF file not found: {path}",
                        path=cand,
                    )
                )
                return None, target
            return cand, cand.name

    picked = _pick_alias_if_missing(
        config,
        console,
        target,
        title=tr("Elige preset GGUF para inspeccionar", "Choose GGUF preset to inspect"),
    )
    if not picked:
        return None, ""

    presets = list_presets(config.models_ini)
    preset = next((p for p in presets if p.name == picked), None)
    if not preset:
        console.error(
            tr(
                "No existe el alias [{alias}] en {ini}.",
                "Alias [{alias}] not found in {ini}.",
                alias=picked,
                ini=config.models_ini,
            )
        )
        close = suggest_closest(picked, [p.name for p in presets])
        if close:
            joined = ", ".join(f"'{c}'" for c in close)
            console.hint(tr("¿Quisiste decir {joined}?", "Did you mean {joined}?", joined=joined))
        return None, picked

    gguf_path = resolve_preset_gguf(preset, config.hf_cache)
    if gguf_path is None:
        console.error(
            tr(
                "No se encontró .gguf en disco para [{alias}]. "
                "Descárgalo con 'llmctl pull {alias}'.",
                "No local .gguf file found for [{alias}]. "
                "Download it first with 'llmctl pull {alias}'.",
                alias=picked,
            )
        )
        return None, picked
    return gguf_path, picked


def _cmd_inspect(
    config: AppConfig,
    console: Console,
    *,
    target: str | None,
    ctx_size: int | None,
    kv_type: str | None,
) -> int:
    remote_mode = False
    info = None
    label = ""

    if target and (target.startswith("http://") or target.startswith("https://")):
        remote_mode = True
        label = target
        try:
            with console.spinner(
                tr("Leyendo cabecera GGUF remota...", "Reading remote GGUF header...")
            ):
                info = parse_remote_gguf_url(target, token=config.hf_token)
        except GgufError as exc:
            console.error(str(exc))
            return 1
    elif target and (
        target.lower().startswith("hf:")
        or (
            "/" in target and not Path(target).expanduser().is_file() and not target.startswith(".")
        )
    ):
        remote_mode = True
        try:
            with console.spinner(
                tr(
                    "Inspeccionando cabecera GGUF en Hugging Face...",
                    "Inspecting GGUF header on Hugging Face...",
                )
            ):
                info, label = inspect_hf_repo_gguf(target, token=config.hf_token)
        except (GgufError, HttpError) as exc:
            console.error(str(exc))
            return 1
    else:
        gguf_path, label = _resolve_gguf_target(config, console, target)
        if gguf_path is None:
            return 1
        try:
            info = parse_gguf_header(gguf_path)
        except GgufError as exc:
            console.error(str(exc))
            return 1

    hw = detect_hardware(sys_platform=config.sys_platform)
    est = estimate_vram_fit(info, hw, ctx_size=ctx_size, kv_type=kv_type)
    rec = recommend_preset_updates(est)

    if console.json_mode:
        console.emit_json(
            {
                "target": label,
                "remote": remote_mode,
                "gguf": info.to_dict(),
                "estimate": est.to_dict(),
                "recommended_options": rec,
            }
        )
        return 0

    console.header(tr("Inspección GGUF — {label}", "GGUF Inspection — {label}", label=label))
    moe_desc = (
        f"{info.expert_used_count}/{info.expert_count} experts"
        if info.is_moe
        else tr("No (denso)", "No (dense)")
    )
    meta_rows = [
        [tr("Nombre", "Name"), info.name],
        [tr("Arquitectura", "Architecture"), info.architecture],
        [tr("Cuantización", "Quantization"), info.quantization],
        [
            tr("Tamaño pesos", "Weights size"),
            f"{info.weights_gb:.2f} GiB"
            + (f" ({info.shard_count} shards)" if info.shard_count > 1 else ""),
        ],
        [tr("Capas (blocks)", "Layers (blocks)"), str(info.block_count)],
        [
            tr("Atención (Q / KV / dim)", "Attention (Q / KV / dim)"),
            f"{info.head_count} / {info.head_count_kv} / {info.head_dim}",
        ],
        [tr("Contexto nativo", "Native context"), f"{info.context_length:,} tokens"],
        ["MoE", moe_desc],
        [
            "Chat template",
            tr("Sí", "Yes") if info.has_chat_template else tr("No", "No"),
        ],
    ]
    console.print_table([tr("CAMPO", "FIELD"), tr("VALOR", "VALUE")], meta_rows)

    console.line("")
    console.header(
        tr(
            "Estimación VRAM + KV Cache (ctx={ctx}, kv={kv})",
            "VRAM + KV-Cache Estimate (ctx={ctx}, kv={kv})",
            ctx=est.ctx_size,
            kv=est.kv_type,
        )
    )
    tone = (
        "green"
        if est.fit_status == "100% GPU"
        else ("yellow" if est.fit_status == "GPU + RAM" else "cyan")
    )
    fit_rows = [
        [tr("Ajuste hardware", "Hardware fit"), console.badge(est.fit_status, tone)],
        [tr("Pesos modelo", "Model weights"), f"{est.weights_gb:.2f} GiB"],
        [f"KV cache ({est.kv_type}, ctx={est.ctx_size})", f"{est.kv_cache_gb:.2f} GiB"],
        [tr("Overhead cómputo", "Compute overhead"), f"{est.overhead_gb:.2f} GiB"],
        [tr("Total estimado", "Estimated total"), f"{est.total_vram_gb:.2f} GiB"],
        [
            tr("VRAM segura / RAM útil", "Safe VRAM / Usable RAM"),
            f"{est.available_vram_gb:.2f} GiB / {est.available_ram_gb:.2f} GiB",
        ],
        [
            tr("Capas GPU recomendadas", "Recommended GPU layers"),
            f"{est.recommended_gpu_layers}"
            + (
                tr(" (todas)", " (all)")
                if est.recommended_gpu_layers >= est.total_layers
                else f" / {est.total_layers}"
            ),
        ],
    ]
    console.print_table([tr("MÉTRICA", "METRIC"), tr("VALOR", "VALUE")], fit_rows)
    return 0


def _cmd_tune(
    config: AppConfig,
    console: Console,
    *,
    alias: str | None,
    ctx_size: int | None,
    kv_type: str | None,
    apply_changes: bool,
    no_restart: bool,
) -> int:
    picked = _pick_alias_if_missing(
        config,
        console,
        alias,
        title=tr("Elige preset para optimizar", "Choose preset to tune"),
    )
    if not picked:
        return 1

    presets = list_presets(config.models_ini)
    preset = next((p for p in presets if p.name == picked), None)
    if not preset:
        console.error(
            tr(
                "No existe el alias [{alias}] en {ini}.",
                "Alias [{alias}] not found in {ini}.",
                alias=picked,
                ini=config.models_ini,
            )
        )
        return 1

    gguf_path = resolve_preset_gguf(preset, config.hf_cache)
    if gguf_path is None:
        console.error(
            tr(
                "No se encontró .gguf local para [{alias}]. "
                "Descárgalo antes con 'llmctl pull {alias}'.",
                "No local .gguf file found for [{alias}]. "
                "Download it first with 'llmctl pull {alias}'.",
                alias=picked,
            )
        )
        return 1

    try:
        info = parse_gguf_header(gguf_path)
    except GgufError as exc:
        console.error(str(exc))
        return 1

    hw = detect_hardware(sys_platform=config.sys_platform)
    est = estimate_vram_fit(info, hw, ctx_size=ctx_size, kv_type=kv_type)
    rec = recommend_preset_updates(est)

    should_apply = apply_changes or console.assume_yes
    if not should_apply and not console.json_mode:
        console.header(
            tr(
                "Ajustes recomendados para [{alias}] ({fit})",
                "Recommended tuning for [{alias}] ({fit})",
                alias=picked,
                fit=est.fit_status,
            )
        )
        diff_rows = [[k, preset.options.get(k, "-"), v] for k, v in rec.items()]
        console.print_table(
            [tr("OPCIÓN", "OPTION"), tr("ACTUAL", "CURRENT"), tr("RECOMENDADO", "RECOMMENDED")],
            diff_rows,
        )
        if console.is_interactive():
            should_apply = console.confirm(
                tr(
                    "¿Aplicar estos ajustes a [{alias}] en models.ini?",
                    "Apply these settings to [{alias}] in models.ini?",
                    alias=picked,
                ),
                default=True,
            )
        else:
            console.info(
                tr(
                    "Usa '--apply' para guardar estos cambios en models.ini.",
                    "Pass '--apply' to write these changes to models.ini.",
                )
            )

    applied = False
    restarted = False
    if should_apply:
        set_preset_options(config.models_ini, picked, dict(rec))
        applied = True
        if not no_restart:
            backend = select_backend(config)
            if backend.name != "remote":
                restarted = backend.restart().ok

    if console.json_mode:
        console.emit_json(
            {
                "alias": picked,
                "applied": applied,
                "restarted": restarted,
                "estimate": est.to_dict(),
                "recommended_options": rec,
            }
        )
        return 0

    if applied:
        console.ok(
            tr(
                "Ajustes óptimos aplicados a [{alias}] en {ini}.",
                "Optimal settings applied to [{alias}] in {ini}.",
                alias=picked,
                ini=config.models_ini,
            )
        )
    return 0


def _cli_user_config(config: AppConfig) -> AppConfig:
    """Resolve the active isolated CLI user config (set via `llmctl user switch`)."""
    from llmctl.users import config_for_user, get_active_cli_user_id

    uid = get_active_cli_user_id(config)
    return config_for_user(config, uid) if uid != "default" else config


_WORK_FLAGS_WITH_VALUE = frozenset(
    {
        "--provider",
        "--model",
        "--dir",
        "--approval",
        "--session",
        "--work-host",
        "--work-port",
        "--config",
        "--ini",
        "--api-url",
        "--api-key",
        "--backend",
        "--profile",
        "--lang",
    }
)


def _normalize_work_argv(raw_args: list[str]) -> list[str]:
    """Rewrite `llmctl work [--web] <path>` into `--dir <path>` when <path> is not `providers`."""
    # Only activate when `work` is the actual top-level subcommand (first positional token)
    w_idx = -1
    k = 0
    while k < len(raw_args):
        tok = raw_args[k]
        if tok in _WORK_FLAGS_WITH_VALUE and k + 1 < len(raw_args):
            k += 2
            continue
        if tok.startswith("-"):
            k += 1
            continue
        if tok == "work":
            w_idx = k
        break
    if w_idx < 0:
        return raw_args
    out = list(raw_args[: w_idx + 1])
    rest = raw_args[w_idx + 1 :]
    i = 0
    saw_dir = "--dir" in rest or any(a.startswith("--dir=") for a in rest)
    converted = False
    while i < len(rest):
        tok = rest[i]
        if tok in {"-p", "--prompt"}:
            out.extend(rest[i:])
            break
        if tok in _WORK_FLAGS_WITH_VALUE and i + 1 < len(rest):
            out.extend([tok, rest[i + 1]])
            i += 2
            continue
        if tok.startswith("-"):
            out.append(tok)
            i += 1
            continue
        if not converted and tok in {"providers", "provider"}:
            out.extend(rest[i:])
            break
        if not converted:
            converted = True
            if not saw_dir:
                out.extend(["--dir", tok])
            i += 1
            continue
        out.append(tok)
        i += 1
    return out


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning a POSIX-style exit code."""
    raw_args = list(sys.argv[1:] if argv is None else argv)
    set_lang(resolve_lang(cli_lang=_extract_cli_lang(raw_args)))

    parser = _build_parser()
    if not raw_args:
        render_grouped_help(Console(color_mode="auto"))
        return 0

    if "--set-homelab" in raw_args and "config" not in raw_args:
        idx = raw_args.index("--set-homelab")
        raw_args = [*raw_args[:idx], "config", *raw_args[idx:]]

    raw_args = _normalize_work_argv(raw_args)

    args = parser.parse_args(raw_args)
    config = load_config(
        config_path=args.config,
        ini_override=args.ini,
        api_url_override=args.api_url,
        api_key_override=args.api_key,
        backend_override=args.backend,
        profile_override=args.profile,
        lang_override=args.lang,
        no_color=args.no_color,
    )
    set_lang(config.lang)
    console = Console(
        json_mode=args.json_mode,
        color_mode=config.color,
        assume_yes=args.assume_yes,
        quiet=args.quiet,
        verbose=args.verbose,
    )
    console.debug(
        f"profile={config.profile or 'default'} api={config.api_root} "
        f"backend={config.backend} ini={config.models_ini}"
    )

    try:
        if args.show_help or args.command == "help":
            render_grouped_help(console, extended=bool(getattr(args, "help_extension", False)))
            return 0

        if getattr(args, "root_set_homelab", False):
            return _cmd_set_homelab(config, console)

        if args.interactive and not args.command:
            return _run_interactive_menu(config, console)

        cmd = args.command
        if not cmd:
            render_grouped_help(console)
            return 0

        if cmd == "init":
            return run_init_wizard(config, console)

        if cmd == "pack":
            from llmctl.repo_packer import pack_repository

            res = pack_repository(
                args.path,
                compress=bool(args.compress),
                fmt=str(args.pack_format),
                max_tokens=int(args.max_tokens or 0),
            )
            if args.output_file:
                out_p = Path(args.output_file).expanduser().resolve()
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(res.output, encoding="utf-8")
                console.ok(
                    f"Empaquetados {len(res.files)} archivos "
                    f"(~{res.total_tokens} tokens) -> {out_p}"
                )
            else:
                print(res.output)
            return 0

        if cmd == "get":
            return run_get_model(
                config,
                console,
                target=args.target,
                name=args.name,
                ctx_size=args.ctx,
                kv_type=args.kv_type,
                interactive=args.interactive,
                no_pull=args.no_pull,
                no_restart=args.no_restart,
                force=args.force,
            )

        if cmd in {"add", "buscar"}:
            if args.interactive:
                return run_interactive_add(config, console, no_restart=args.no_restart)
            if not args.repo:
                console.line(
                    "Uso: llmctl add <repo|archivo.gguf> [-n alias] [--cpu-moe] o llmctl add -i"
                )
                return 0
            local_candidate = Path(args.repo).expanduser()
            if local_candidate.is_file() or args.repo.lower().endswith(".gguf"):
                return add_local_model_preset(
                    config,
                    console,
                    model_file=local_candidate,
                    name=args.name,
                    mmproj_file=Path(args.mmproj_file) if args.mmproj_file else None,
                    auto_mmproj=args.auto_mmproj,
                    cpu_moe=args.cpu_moe,
                    n_cpu_moe=args.n_cpu_moe,
                    cpu_optimize=args.cpu_optimize,
                    no_restart=args.no_restart,
                )
            return add_model_preset(
                config,
                console,
                repo=args.repo,
                name=args.name,
                hf_file=args.hf_file,
                cpu_moe=args.cpu_moe,
                n_cpu_moe=args.n_cpu_moe,
                mmproj_url=args.mmproj_url,
                auto_mmproj=args.auto_mmproj,
                cpu_optimize=args.cpu_optimize,
                no_restart=args.no_restart,
            )

        if cmd == "set":
            return _cmd_set(
                config,
                console,
                alias=args.alias,
                pairs=args.pairs,
                unset_keys=args.unset,
                no_restart=args.no_restart,
            )

        if cmd == "show":
            return _cmd_show(config, console, alias=args.alias)

        if cmd == "clone":
            return _cmd_clone(
                config,
                console,
                source=args.source,
                target=args.target,
                pairs=args.pairs,
                unset_keys=args.unset,
                no_restart=args.no_restart,
            )

        if cmd == "inspect":
            return _cmd_inspect(
                config,
                console,
                target=args.target,
                ctx_size=args.ctx,
                kv_type=args.kv_type,
            )

        if cmd == "tune":
            return _cmd_tune(
                config,
                console,
                alias=args.alias,
                ctx_size=args.ctx,
                kv_type=args.kv_type,
                apply_changes=args.apply,
                no_restart=args.no_restart,
            )

        if cmd in {"rm", "borrar"}:
            return _cmd_rm(
                config,
                console,
                alias=args.alias,
                interactive=args.interactive,
                purge=args.purge,
                no_restart=args.no_restart,
            )

        if cmd in {"ls", "list"}:
            return _cmd_ls(config, console, names_only=args.names_only)

        if cmd == "ps":
            return _cmd_ps(config, console)

        if cmd in {"chat", "code"}:
            alias = _pick_alias_if_missing(
                config,
                console,
                args.alias,
                title=tr("Elige modelo para chatear", "Choose model to chat with"),
            )
            if not alias:
                return 1
            ws_mode_arg = getattr(args, "workspace_mode", None)
            if cmd == "code" and ws_mode_arg is None:
                ws_mode_arg = True
            raw_ws_dir = str(getattr(args, "workspace_dir", "") or "").strip()
            ws_dir_path = Path(raw_ws_dir).expanduser() if raw_ws_dir else None
            return run_chat(
                alias,
                _cli_user_config(config),
                console,
                prompt=" ".join(args.prompt).strip(),
                system_prompt=args.system,
                temperature=args.temp,
                max_tokens=args.max_tokens,
                stream=not args.no_stream,
                show_thinking=bool(getattr(args, "show_think", False))
                and not bool(getattr(args, "no_think", False)),
                reasoning_effort=str(getattr(args, "reasoning_effort", "auto") or "auto"),
                log_history=not args.no_log,
                ephemeral=bool(args.ephemeral),
                project_ref=str(args.chat_project or ""),
                files=[Path(f).expanduser() for f in args.files],
                images=[Path(i).expanduser() for i in args.images],
                workspace_mode=ws_mode_arg,
                workspace_dir=ws_dir_path,
                auto_approve=bool(getattr(args, "assume_yes", False)),
            )

        if cmd == "research":
            if args.list_reports or args.show_id is not None or args.export_args:
                export_spec: tuple[int, Path] | None = None
                if args.export_args:
                    try:
                        export_spec = (
                            int(args.export_args[0]),
                            Path(args.export_args[1]).expanduser(),
                        )
                    except ValueError:
                        console.error(
                            tr(
                                "ID de informe inválido: {raw}",
                                "Invalid report ID: {raw}",
                                raw=args.export_args[0],
                            )
                        )
                        return 1
                return run_research_history_cli(
                    _cli_user_config(config),
                    console,
                    show_id=args.show_id,
                    export_spec=export_spec,
                )

            alias = _pick_alias_if_missing(
                config,
                console,
                args.alias,
                title=tr(
                    "Elige modelo para Deep Research (requiere Visión + Tools + Thinking)",
                    "Choose model for Deep Research (requires Vision + Tools + Thinking)",
                ),
            )
            if not alias:
                return 1
            piped_text = ""
            if not console.is_interactive():
                try:
                    piped_text = sys.stdin.read()
                except OSError:
                    piped_text = ""
            rigor_val = parse_rigor_level(args.rigor) if args.rigor is not None else None
            report = run_research_cli(
                alias,
                " ".join(args.topic).strip(),
                _cli_user_config(config),
                console,
                files=[Path(f).expanduser() for f in args.files],
                images=[Path(i).expanduser() for i in args.images],
                stdin_text=piped_text,
                depth=args.depth,
                rigor_level=rigor_val,
                provider_name=args.provider,
                local_only=args.local_only,
                max_sources=args.max_sources,
                out_md=Path(args.out_md).expanduser() if args.out_md else None,
                out_docx=Path(args.out_docx).expanduser() if args.out_docx else None,
                ignore_capabilities=args.ignore_capabilities,
            )
            return 0 if report is not None else 1

        if cmd == "web":
            effective_port = args.port if args.port is not None else (8080 if args.proxy else 8765)
            return run_web_server(
                config,
                console,
                host=args.host,
                port=effective_port,
                default_model=args.web_model or "",
                upstream_url=args.upstream or "",
                proxy_mode=args.proxy,
                start_server=args.start_server,
                open_browser=not args.no_open,
            )

        if cmd == "cmd":
            alias = _pick_alias_if_missing(
                config,
                console,
                args.cmd_model,
                title=tr("Elige modelo para generar el comando", "Choose model for shell command"),
            )
            if not alias:
                return 1
            return run_shell_cmd_assistant(
                alias,
                " ".join(args.task),
                _cli_user_config(config),
                console,
                execute=args.execute,
                explain=args.explain,
            )

        if cmd == "history":
            return run_history(
                _cli_user_config(config),
                console,
                limit=args.limit,
                alias=args.hist_model,
                search=args.search,
                show_bench=args.show_bench,
                clear=args.clear,
            )

        if cmd == "validate":
            return run_validate(config, console, check_vram=not args.no_vram)

        if cmd == "bench":
            return run_benchmark(
                args.aliases,
                _cli_user_config(config),
                console,
                runs=args.runs,
                max_tokens=args.max_tokens,
                prompt=args.prompt,
                prompt_tokens=args.prompt_tokens,
                markdown=args.markdown,
            )

        if cmd == "pull":
            alias = _pick_alias_if_missing(
                config, console, args.alias, title="Elige modelo para pre-cargar"
            )
            if not alias:
                return 1
            return _cmd_pull(config, console, alias=alias)

        if cmd == "load":
            return _cmd_load(config, console, alias=args.alias)

        if cmd == "unload":
            return _cmd_unload(
                config,
                console,
                alias=args.alias,
                unload_all=bool(args.unload_all),
            )

        if cmd == "clean":
            return _cmd_clean(config, console, dry_run=args.dry_run)

        if cmd == "test":
            alias = _pick_alias_if_missing(
                config, console, args.alias, title="Elige modelo para probar"
            )
            if not alias:
                return 1
            return run_test_suite(alias, _cli_user_config(config), console, mode=args.mode)

        if cmd in {"gpu", "vram"}:
            return _cmd_gpu(config, console)

        if cmd == "top":
            return run_top(config, console, interval=args.interval, once=args.once)

        if cmd == "import":
            imp_dir = (
                Path(args.import_dir).expanduser() if getattr(args, "import_dir", None) else None
            )
            if args.import_src == "ollama":
                return run_import_ollama(
                    config,
                    console,
                    ollama_dir=imp_dir,
                    import_all=args.import_all,
                    cpu_optimize=args.cpu_optimize,
                    no_restart=args.no_restart,
                )
            if args.import_src == "lmstudio":
                return run_import_lmstudio(
                    config,
                    console,
                    models_dir=imp_dir,
                    import_all=args.import_all,
                    cpu_optimize=args.cpu_optimize,
                    no_restart=args.no_restart,
                )
            if args.import_src == "jan":
                return run_import_jan(
                    config,
                    console,
                    models_dir=imp_dir,
                    import_all=args.import_all,
                    cpu_optimize=args.cpu_optimize,
                    no_restart=args.no_restart,
                )
            console.line(
                "Uso: llmctl import <ollama|lmstudio|jan> [--dir <ruta>] [--all] [--cpu-optimize]"
            )
            return 0

        if cmd == "scan":
            return run_scan_directory(
                Path(args.directory),
                config,
                console,
                register=args.register,
                cpu_optimize=args.cpu_optimize,
                no_restart=args.no_restart,
            )

        if cmd == "doctor":
            return run_doctor(config, console)

        if cmd == "free":
            return _cmd_service_action(config, console, "free_vram")

        if cmd in {"on", "start"}:
            return _cmd_service_action(config, console, "start")

        if cmd in {"off", "stop"}:
            return _cmd_service_action(config, console, "stop")

        if cmd == "restart":
            return _cmd_service_action(config, console, "restart")

        if cmd == "status":
            return _cmd_service_action(config, console, "status")

        if cmd == "logs":
            return select_backend(config).logs(follow=not args.no_follow, lines=args.lines)

        if cmd == "config":
            if (
                getattr(args, "cfg_port", None) is not None
                or getattr(args, "cfg_host", None) is not None
                or getattr(args, "cfg_upstream_port", None) is not None
                or getattr(args, "cfg_web_proxy", None) is not None
            ):
                from llmctl.config import set_config_server_endpoint

                try:
                    ep = set_config_server_endpoint(
                        config.config_file,
                        host=getattr(args, "cfg_host", None),
                        port=getattr(args, "cfg_port", None),
                        upstream_port=getattr(args, "cfg_upstream_port", None),
                        web_proxy=getattr(args, "cfg_web_proxy", None),
                    )
                except ValueError as exc:
                    console.error(str(exc))
                    return 1
                config.host = str(ep["host"])
                config.port = int(ep["port"])
                config.web_upstream_port = int(ep["web_upstream_port"])
                config.web_proxy = bool(ep["web_proxy"])
                config.api_root = str(ep["api_root"])
                restarted = False
                restart_err = ""
                if not getattr(args, "no_restart", False):
                    backend = select_backend(config)
                    if hasattr(backend, "install"):
                        backend.install()
                    rst_res = backend.restart()
                    restarted = rst_res.ok
                    if not rst_res.ok:
                        restart_err = rst_res.message
                if console.json_mode:
                    console.emit_json({"ok": True, **ep, "restarted": restarted})
                else:
                    proxy_lbl = (
                        tr("Web UI + proxy ON", "Web UI + proxy ON")
                        if config.web_proxy
                        else tr("llama-server directo", "raw llama-server")
                    )
                    console.ok(
                        tr(
                            "Dirección del servidor guardada: {url} "
                            "(host {h}, {mode}, interno :{up}{rst}).",
                            "Server address saved: {url} (host {h}, {mode}, internal :{up}{rst}).",
                            url=ep["api_root"],
                            h=ep["host"],
                            mode=proxy_lbl,
                            up=ep["web_upstream_port"],
                            rst=" · servicio reiniciado" if restarted else "",
                        )
                    )
                    if restart_err:
                        console.warn(restart_err)
                return 0
            if getattr(args, "models_max", None) is not None:
                from llmctl.web_models import recommend_parallel_models, update_models_max_from_web

                res = update_models_max_from_web(config, int(args.models_max))
                rec = recommend_parallel_models(config)
                if console.json_mode:
                    console.emit_json({"ok": True, **res, "parallel_recommendation": rec})
                else:
                    console.ok(
                        tr(
                            "Límite de modelos en paralelo guardado: {n}.",
                            "Parallel models limit saved: {n}.",
                            n=res["models_max"],
                        )
                    )
                    if rec["exceeds_recommended"]:
                        console.warn(rec["advice"])
                    else:
                        console.info(rec["advice"])
                return 0
            if getattr(args, "set_homelab", False) or getattr(args, "disable_homelab", False):
                return _cmd_set_homelab(
                    config,
                    console,
                    disable=bool(args.disable_homelab),
                    bind_host=args.bind_host,
                    address=args.address,
                    require_login=args.hl_login,
                    password=args.hl_password,
                    ssh_enabled=args.hl_ssh,
                    ssh_target=args.ssh_target,
                    ssh_port=args.ssh_port,
                    allow_remote_stdio=args.allow_remote_stdio,
                    no_restart=bool(args.no_restart),
                )
            return _cmd_config(
                config,
                console,
                app_cfg=args.app,
                init_cfg=args.init,
                show_cfg=args.show,
            )

        if cmd == "tunnel":
            return _cmd_tunnel(
                config,
                console,
                target=args.target,
                local_port=args.local_port,
                remote_port=args.remote_port,
                ssh_port=args.ssh_port,
            )

        if cmd == "work":
            w_cmd = str(getattr(args, "work_cmd", None) or "").strip().lower()
            if w_cmd in {"providers", "provider"}:
                from llmctl.work_providers import run_work_providers_cmd

                return run_work_providers_cmd(config, console, args)
            if getattr(args, "web", False):
                from llmctl.work_web import run_work_web_server

                raw_dir = str(getattr(args, "workspace_dir", "") or "").strip()
                ws_root = Path(raw_dir).expanduser().resolve() if raw_dir else Path.cwd().resolve()
                return run_work_web_server(
                    config,
                    console,
                    workspace_root=ws_root,
                    host=str(getattr(args, "work_host", "127.0.0.1") or "127.0.0.1"),
                    port=int(getattr(args, "work_port", 8090) or 8090),
                    approval_policy=str(getattr(args, "approval", "ask") or "ask"),
                    open_browser=not bool(getattr(args, "no_open", False)),
                )
            from llmctl.work_agent import run_work_cli

            return run_work_cli(config, console, args)

        if cmd == "data":
            return _cmd_data(_cli_user_config(config), console, args)

        if cmd == "learn":
            from llmctl.cli_workspace import run_learn_cmd

            return run_learn_cmd(
                _cli_user_config(config),
                console,
                text=" ".join(args.text).strip(),
                category=args.category,
            )

        if cmd == "memory":
            from llmctl.cli_workspace import run_memory_cmd

            return run_memory_cmd(_cli_user_config(config), console, args)

        if cmd == "project":
            from llmctl.cli_workspace import run_project_cmd

            return run_project_cmd(_cli_user_config(config), console, args)

        if cmd == "mcp":
            from llmctl.cli_workspace import run_mcp_cmd

            return run_mcp_cmd(_cli_user_config(config), console, args)

        if cmd == "schedule":
            from llmctl.cli_workspace import run_schedule_cmd

            return run_schedule_cmd(_cli_user_config(config), console, args, base_config=config)

        if cmd in {"user", "users"}:
            from llmctl.cli_workspace import run_user_cmd

            return run_user_cmd(config, console, args)

        if cmd == "notify":
            from llmctl.cli_workspace import run_notify_cmd

            return run_notify_cmd(_cli_user_config(config), console, args)

        if cmd == "rag":
            from llmctl.cli_workspace import run_rag_cmd

            return run_rag_cmd(_cli_user_config(config), console, args)

        if cmd == "node":
            from llmctl.cli_workspace import run_node_cmd

            return run_node_cmd(config, console, args)

        if cmd == "ssh":
            from llmctl.cli_workspace import run_ssh_cmd

            return run_ssh_cmd(config, console, args)

        if cmd in {"slash", "commands"}:
            from llmctl.cli_workspace import run_slash_cmd

            return run_slash_cmd(_cli_user_config(config), console, args)

        if cmd == "update":
            from llmctl.cli_workspace import run_update_cmd

            return run_update_cmd(config, console, args)

        if cmd == "uninstall":
            from llmctl.cli_workspace import run_uninstall_cmd

            return run_uninstall_cmd(config, console, args)

        if cmd == "push":
            from llmctl.push import run_push_model

            return run_push_model(
                config,
                console,
                target=args.target,
                ssh_target=args.ssh_target,
                name=args.name,
                mmproj=args.mmproj,
                source_app=args.source_app,
                remote_dir=args.remote_dir,
                ssh_port=args.ssh_port,
                ctx_size=args.ctx,
                kv_type=args.kv,
                gpu_only=bool(args.gpu_only),
                check_only=bool(args.check_only),
                copy_only=bool(args.copy_only),
                force=bool(args.force),
                no_restart=bool(args.no_restart),
            )

        if cmd == "service":
            if args.action == "install" and (args.web_proxy or args.no_web_proxy):
                enabled = bool(args.web_proxy)
                up_port = args.upstream_port or config.web_upstream_port
                if up_port == config.port:
                    up_port = config.port + 1 if config.port < 65535 else 8081
                set_config_web_proxy(config.config_file, enabled=enabled, upstream_port=up_port)
                config.web_proxy = enabled
                config.web_upstream_port = up_port
                rc_inst = _cmd_service_action(config, console, "install")
                if rc_inst != 0:
                    return rc_inst
                return _cmd_service_action(config, console, "restart")
            return _cmd_service_action(config, console, args.action)

        if cmd == "profile":
            return _cmd_profile(config, console, args)

        if cmd == "server":
            return _cmd_server(config, console, args)

        if cmd == "skill":
            return _cmd_skill(_cli_user_config(config), console, args)

        if cmd == "env":
            console.raw_line(
                render_shell_env(config, shell=args.shell, model=args.model).rstrip("\n")
            )
            return 0

        if cmd == "integrate":
            return run_integrate(
                args.tool,
                config,
                console,
                alias=args.model,
                write_path=Path(args.write) if args.write else None,
            )

        if cmd == "completion":
            console.raw_line(generate_completion(args.shell).rstrip("\n"))
            return 0

        render_grouped_help(console)
        return 1
    except KeyboardInterrupt:
        console.line("\nCancelado.")
        return 130


def main_add_compat(argv: Sequence[str] | None = None) -> int:
    """Backwards-compatible console script entrypoint for `llmctl-hf`."""
    raw = list(sys.argv[1:] if argv is None else argv)
    return main(["add", *raw])


def main_rm_compat(argv: Sequence[str] | None = None) -> int:
    """Backwards-compatible console script entrypoint for `llmctl-rm`."""
    raw = list(sys.argv[1:] if argv is None else argv)
    return main(["rm", *raw])
