# llmctl

[![Linux](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml)
[![macOS](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml)
[![Windows](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml)
[![Release](https://github.com/Ana-Alonso/llmctl/actions/workflows/release.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/release.yml)
[![PyPI](https://img.shields.io/pypi/v/llmctl-cli.svg)](https://pypi.org/project/llmctl-cli/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Zero Runtime Deps](https://img.shields.io/badge/dependencies-0%20runtime-brightgreen.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

> [Read in English (README.md)](README.md)

CLI y Web Studio local multiplataforma (**Linux, macOS y Windows**) en Python puro (**cero dependencias externas en runtime**) para gestionar presets del router de `llama-server`, modelos GGUF de Hugging Face, Ollama, LM Studio, Jan o carpetas locales, **Deep Research multimodal** (PDF/DOCX/XLSX/PPTX/EPUB/imágenes, baremo académico 1–5 con OpenAlex y arXiv, exportación nativa `.docx`/`.md`), **tareas programadas**, **conectores MCP** (Stdio y HTTP), proxy transparente automático en `:8080` para Cline/OpenCode/etc., hardware (NVIDIA, Apple Silicon/Metal, AMD, Vulkan/iGPU y CPU), panel `top` en vivo, chat/benchmarks en terminal y skills centralizadas (`SKILL.md`).

## Estado por plataforma y empaquetado (CI en vivo)

| Objetivo | Estado en `main` | Backend / Artefacto |
| :--- | :---: | :--- |
| **Linux** (Ubuntu, Python 3.11–3.13 + lint + `ty`) | [![Linux](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml) | `systemd --user` / `process` |
| **macOS** (Python 3.11–3.13) | [![macOS](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml) | `launchd` + Apple Silicon Metal |
| **Windows** (Python 3.11–3.13) | [![Windows](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml) | `process` + NVIDIA/Vulkan/CPU |
| **Paquete `.deb`** (Debian / Ubuntu) | [![Package .deb](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-deb.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-deb.yml) | `llmctl_<ver>_all.deb` |
| **Paquete `.rpm`** (Fedora / RHEL) | [![Package .rpm](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-rpm.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-rpm.yml) | `llmctl-<ver>-1.*.noarch.rpm` |

## Instalación en 1 comando (sin descargar ni clonar el repo)

### Universal desde PyPI (Linux, macOS y Windows)
```bash
uv tool install llmctl-cli
# o con pipx / pip:
pipx install llmctl-cli
pip install --user llmctl-cli
```
*(El paquete en PyPI se llama `llmctl-cli`, pero el comando instalado en tu terminal sigue siendo **`llmctl`**).*

### Script directo Linux y macOS
```bash
curl -fsSL https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.sh | bash
```

### Script directo Windows (PowerShell)
```powershell
irm https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.ps1 | iex
```

### Paquetes nativos (desde [GitHub Releases](https://github.com/Ana-Alonso/llmctl/releases))
- **Fedora / RHEL (`.rpm`):** `sudo dnf install ./llmctl-0.11.0-1.*.noarch.rpm`
- **Debian / Ubuntu (`.deb`):** `sudo apt install ./llmctl_0.11.0_all.deb`
- **macOS / Linux (Homebrew):** fórmula `llmctl.rb` adjunta en cada release.
- **Windows (Scoop):** manifiesto `llmctl.json` adjunto en cada release.

## Inicio rápido

Lanza el asistente guiado para detectar tu GPU/CPU, inicializar `config.toml` y `models.ini`, instalar `llama-server` si falta e importar tus modelos de Ollama o añadir tu primer preset de Hugging Face:

```bash
llmctl init
```

O paso a paso:

```bash
llmctl server install              # opcional: descarga el binario oficial de llama.cpp para tu SO/GPU
llmctl doctor                      # comprueba entorno, hardware, configuración y servicio
llmctl add -i                      # búsqueda interactiva con flechas en Hugging Face y auto-mmproj
llmctl service install --web-proxy # arranque automático de Web UI + proxy OpenAI en http://localhost:8080
llmctl research "Cuantización en LLMs locales" --rigor 4 --out informe.docx
llmctl top                         # panel en vivo de VRAM/RAM/CPU y modelos cargados
```

## Requisitos

- **Python >= 3.11** (biblioteca estándar; cero dependencias externas en runtime)
- **`llama-server`** (`llama.cpp`): instalable con `llmctl server install` o detectado en `PATH` (no requerido en modo remoto)
- Opcional: `nvidia-smi` (NVIDIA), `rocm-smi`/`amd-smi` (AMD), `vulkaninfo` (iGPU/Vulkan) o Apple Silicon (`sysctl` integrado en macOS)

## Backends de servicio multiplataforma

`llmctl` selecciona automáticamente el backend adecuado (o puedes forzarlo con `--backend` / `LLMCTL_BACKEND` / `config.toml`):

| Plataforma / Entorno | Backend | Gestión |
| :--- | :--- | :--- |
| **Linux (host)** | `systemd` | `systemd --user` + `journalctl` (`llmctl service install` genera la unit con la ruta real de `llama-server`) |
| **macOS** | `launchd` | `LaunchAgent` en `~/Library/LaunchAgents/` + logs en `~/Library/Logs/llmctl/` |
| **Windows / Contenedores / WSL** | `process` | Proceso en segundo plano con PID file + logs con `tail -f` nativo en Python |
| **Servidor remoto** | `remote` | Activado al usar `--backend remote`, un perfil remoto o `LLMCTL_API_URL` no-loopback |

## Comandos principales

> Consejo: si omites `<alias>` en `load`, `unload`, `pull`, `test`, `chat`, `rm`, `show`, `inspect`, `tune` o `set`, se abre un selector interactivo con flechas y filtrado en vivo. Flags globales: `--lang auto|en|es`, `--json`, `-q/--quiet`, `-v/--verbose`, `--no-color`, `--yes`, `--profile`, `--api-url` y `--api-key`.

- **Inicio y configuración:**
  - `llmctl init` — Asistente guiado de primera ejecución (hardware, `config.toml`, `models.ini`, `llama-server`, importación de Ollama o alta en HF y autocompletado)
  - `llmctl doctor` — Comprueba entorno, binario, perfil, `models.ini`, hardware y servicio (`--json`)
  - `llmctl config` — Abre `models.ini` (`--app` abre `config.toml`, `--init` crea `config.toml`, `--show` muestra configuración efectiva, `--set-homelab` configura el modo Homelab LAN/Tailscale con login opcional y SSH)
  - `llmctl tunnel [user@host]` — Abre un túnel SSH local (`ssh -N -L`) hacia tu servidor Homelab para usar la Web UI de forma segura en `127.0.0.1`
  - `llmctl data info|export|import|purge` — Control total de tus datos locales (100% local, 0 telemetría): rutas/tamaños, exportación/importación `.zip` portable y borrado físico en cascada (`secure_delete + VACUUM`)
- **Modelos y presets:**
  - `llmctl get [org/repo[:quant]|archivo.gguf]` — Flujo todo en uno: `inspect` remoto sin descarga + comprobación real de VRAM/RAM (sugiere cuantizaciones menores si no cabe) + `add` ya optimizado con `tune` (`n-gpu-layers`, `cpu-moe`, cuantización KV, auto-`mmproj`) + `pull`/`load` (`-i` búsqueda HF en vivo, `-n alias`, `--ctx`, `--kv-type`, `--no-pull`, `--force`, `--json`)
  - `llmctl add [repo|archivo.gguf]` — Añade un modelo de Hugging Face o un `.gguf` local (`-i` búsqueda en vivo con selector de flechas, auto-`mmproj` y optimización CPU-only, `-n <alias>`, `--file`, `--mmproj`, `--auto-mmproj`, `--mmproj-url`, `--cpu-optimize`, `--cpu-moe`, `--n-cpu-moe <N>`, `--no-restart`)
  - `llmctl import ollama | lmstudio | jan` — Importa a `models.ini` modelos GGUF (y `mmproj`) ya descargados por **Ollama, LM Studio o Jan** sin duplicar espacio en disco (`--all`, `--dir`, `--cpu-optimize`)
  - `llmctl scan <carpeta>` — Escanea recursivamente cualquier carpeta (LM Studio, Jan, descargas) en busca de `.gguf` y los registra con `--add`
  - `llmctl show [alias]` — Muestra todas las opciones configuradas, el archivo `.gguf` en disco y resumen de cabecera GGUF (`--json`)
  - `llmctl set [alias] clave=valor [...] [--unset clave]` — Edita o elimina parámetros de un preset en `models.ini` de forma atómica (p. ej. `llmctl set qwen ctx-size=16384 threads=8`)
  - `llmctl clone <origen> <destino> [clave=valor ...]` — Duplica un preset bajo un nuevo alias con overrides opcionales (p. ej. `llmctl clone qwen qwen-long ctx-size=32768 cache-type-k=q8_0 cache-type-v=q8_0`)
  - `llmctl rm [alias]` — Elimina un preset (`-i` interactivo, `--purge` borra caché solo si ningún otro preset comparte el repo)
  - `llmctl ls` — Lista presets (HF y locales) y tamaño de caché (`--json`, `--names-only`)
  - `llmctl ps` — Lista modelos cargados y disponibles en el router (`--json`)
  - `llmctl load [alias]` — Carga un modelo concreto en VRAM vía `/models/load` (con selector interactivo, `--json`)
  - `llmctl unload [alias | --all]` — Descarga un modelo concreto (o todos con `--all`) de la VRAM (`--json`)
  - `llmctl pull [alias]` — Pre-descarga y carga un modelo vía `llama-server` con spinner de progreso en vivo
  - `llmctl clean` — Detecta y borra carpetas huérfanas en caché (`--dry-run`, `--yes`)
- **Deep Research, Web UI local, Tareas Programadas y MCPs (sin dependencias externas):**
  - `llmctl research [alias] "<tema>"` — Deep Research multimodal con plan editable, búsqueda web agéntica (DuckDuckGo / SearXNG / Brave / Tavily + APIs científicas OpenAlex y arXiv), baremo de rigor académico 1–5 (`--rigor 1..5`), adjuntos multiformato (`-f informe.pdf -f slides.pptx -f datos.xlsx -f img.png`), `--local-only`, filtro estricto `Vision + Tools + Thinking` (`--ignore-capabilities`), citas verificadas clicables y exportación nativa a `.docx` / `.md` (`--out informe.docx`, `--list`, `--show <id>`, `--export <id>`)
  - `llmctl web [--port 8080] [--proxy] [--start-server] [--no-open]` — Interfaz Web local/Homelab (con login opcional por contraseña) con Chat, **comandos `/mcp` con autocompletado**, **Chats temporales**, **Memoria del usuario** (aprende tu contexto automáticamente), **Proyectos como carpetas aisladas** (editables en nombre, color, descripción, instrucciones o carga de archivo `.md`/`.txt`/`.pdf`/`.docx`), Deep Research multimodal, **Programado** (historial desplegable, borrado individual/total y avisos por Telegram HTML, Discord y navegador), **Conectores MCP de productividad y hogar en 1 clic** (sin duplicados), carga/descarga de modelos en VRAM en vivo e inspector de capacidades de 4 estados
  - `llmctl service install --web-proxy` — Instala el arranque automático al iniciar sesión sirviendo la Web UI en `http://localhost:8080` y reenviando `/v1/*`, `/models*`, `/slots` y `/health` a `llama-server` en `:8081` (Cline, OpenCode, Continue, Aider y `llmctl` siguen funcionando en `:8080` sin cambiar nada)
- **Monitor, inspector GGUF, chat, benchmark y diagnóstico:**
  - `llmctl inspect [alias|archivo.gguf|org/repo[:quant]|url]` — Lee cabeceras GGUF v2/v3 locales **o remotas en Hugging Face vía HTTP `Range`** (sin descargar el modelo) y calcula VRAM + KV cache real (`--ctx N`, `--kv-type f16|q8_0|q4_0`, `--json`)
  - `llmctl tune [alias]` — Calcula los ajustes óptimos (`ctx-size`, `n-gpu-layers`, `flash-attn`, cuantización KV, `threads`, `cpu-moe`) para tu hardware y los aplica con `--apply`
  - `llmctl top` — Panel en vivo de VRAM/Metal/Vulkan, RAM, CPU, telemetría `/slots`, estado del servicio y modelos cargados con barras de color y atajos de teclado (`-n 1.5`, `--once`, `--json`)
  - `llmctl chat [alias] [prompt...]` — Chat interactivo REPL (`/help`, `/model`, `/attach`, `/research`, `/export`, `/save`, `/stats`, `/think`, `/clear`) o *one-shot* con streaming SSE, `--image`, `-f/--file` multiformato (PDF/DOCX/XLSX/PPTX/ODT/EPUB/código), `--no-think`, `--no-log` y soporte de pipes (`git diff | llmctl chat qwen "revisa este diff"`)
  - `llmctl cmd <tarea...>` — Asistente de comandos de shell en lenguaje natural adaptado a tu SO/shell con `--explain` y confirmación segura antes de ejecutar
  - `llmctl history [--search texto] [--bench] [--clear]` — Consulta el historial local SQLite (`0600`) de chats y benchmarks
  - `llmctl validate` — Linter estático para `models.ini` (detecta flags de router ignorados, typos, archivos rotos y riesgo de OOM)
  - `llmctl bench <alias1> [alias2 ...]` — Compara TTFT, `prompt tok/s`, `gen tok/s` (con delta respecto a la corrida anterior) y VRAM entre modelos (`--runs N`, `--max-tokens N`, `--prompt-tokens N`, `--markdown`, `--json`)
  - `llmctl test [alias]` — Suite auto-detectada (`--text`, `--vision`, `--tools`, `--embed`, `--fim`, `--all`, `--json`)
  - `llmctl gpu` — Muestra VRAM/Metal/Vulkan, CPU (núcleos físicos/lógicos) y RAM (`--json`)
  - `llmctl free` — Libera VRAM vía API router (`/models/unload`) o reiniciando el router
- **Perfiles, servidor remoto y API key:**
  - `llmctl profile set homelab --url http://192.168.1.50:8080 --key mi-token --prof-backend remote --use`
  - `llmctl profile list | use <nombre|default> | rm <nombre>`
  - Variables de entorno: `LLMCTL_PROFILE`, `LLMCTL_API_URL`, `LLMCTL_API_KEY` (`config.toml` se guarda con permisos `0600` en POSIX)
- **Servicio y binarios:**
  - `llmctl on | off | restart | status | logs [-n N] [--no-follow]`
  - `llmctl service install [--web-proxy | --no-web-proxy] [--upstream-port 8081] | uninstall | info`
  - `llmctl server install | update | info`
- **Integración con editores y agentes de código:**
  - `eval "$(llmctl env)"` — Exporta `OPENAI_BASE_URL`, `OPENAI_API_KEY` y `LLMCTL_MODEL` (`--shell bash|zsh|fish|powershell`)
  - `llmctl integrate <opencode|continue|cline|aider|zed|claude-code|llama-swap> [--model alias] [--write ruta]` — Genera configuraciones listas con tus presets de `models.ini`
- **Skills centralizadas (sin requerir `npx`):**
  - `llmctl skill add <owner/repo|url|ruta>` (`--skill <nombre>`, `--all`, opcional `--via-npx`)
  - `llmctl skill import | list | rm <nombre> | run <skill> <alias> [-p "prompt"] [-f archivo]`
- **Autocompletado e interactivo:**
  - `llmctl completion bash | zsh | fish | powershell`
  - `llmctl -i` / `--interactive`

### Activar autocompletado

```bash
# Bash
eval "$(llmctl completion bash)"

# Zsh
llmctl completion zsh > ~/.zsh/completions/_llmctl

# Fish
llmctl completion fish > ~/.config/fish/completions/llmctl.fish
```

```powershell
# PowerShell (añadir a $PROFILE)
llmctl completion powershell | Out-String | Invoke-Expression
```

## Desarrollo y empaquetado local

```bash
git clone https://github.com/Ana-Alonso/llmctl.git
cd llmctl
uv sync --all-groups
make lint                  # ruff format --check, ruff check, ty check
make test-cov              # pytest con cobertura >= 80%
uv build                   # sdist + wheel en dist/
./packaging/build.sh rpm   # o deb / all
```

Ver guía de contribución en [CONTRIBUTING.md](CONTRIBUTING.md), política de seguridad en [SECURITY.md](SECURITY.md) e historial de cambios en [CHANGELOG.md](CHANGELOG.md). Licencia [MIT](LICENSE).
