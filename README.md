# llmctl

[![Linux](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml)
[![macOS](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml)
[![Windows](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml)
[![Release](https://github.com/Ana-Alonso/llmctl/actions/workflows/release.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/release.yml)
[![PyPI](https://img.shields.io/pypi/v/llmctl-cli.svg)](https://pypi.org/project/llmctl-cli/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Zero Runtime Deps](https://img.shields.io/badge/dependencies-0%20runtime-brightgreen.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

CLI multiplataforma (**Linux, macOS y Windows**) en Python puro (sin dependencias externas en runtime) para gestionar presets del router de `llama-server`, modelos GGUF de Hugging Face, Ollama o carpetas locales, hardware (NVIDIA, Apple Silicon/Metal, AMD, Vulkan/iGPU y CPU), panel `top` en vivo, chat/benchmarks en terminal, perfiles locales/remotos con API key, binarios oficiales de `llama.cpp` y skills centralizadas (`SKILL.md`).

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
- **Fedora / RHEL (`.rpm`):** `sudo dnf install ./llmctl-0.5.0-1.*.noarch.rpm`
- **Debian / Ubuntu (`.deb`):** `sudo apt install ./llmctl_0.5.0_all.deb`
- **macOS / Linux (Homebrew):** fórmula `llmctl.rb` adjunta en cada release.
- **Windows (Scoop):** manifiesto `llmctl.json` adjunto en cada release.

### Instalar `llama-server` oficial automáticamente (opcional)
Si todavía no tienes `llama.cpp` instalado en tu equipo:
```bash
llmctl server install --dry-run   # previsualiza el binario oficial según tu SO/GPU
llmctl server install             # descarga, extrae y guarda la ruta en config.toml
llmctl server update              # actualiza si hay nueva release en ggml-org/llama.cpp
```

## Requisitos

- **Python >= 3.11** (biblioteca estándar; cero dependencias externas en runtime)
- **`llama-server`** (`llama.cpp`): instalable con `llmctl server install` o detectado en `PATH` (no requerido en modo remoto)
- Opcional: `nvidia-smi` (NVIDIA), `rocm-smi`/`amd-smi` (AMD), `vulkaninfo` (iGPU/Vulkan) o Apple Silicon (`sysctl` integrado en macOS)

## Verificación inicial

```bash
llmctl --version
llmctl doctor
llmctl gpu
llmctl status
```

## Backends de servicio multiplataforma

`llmctl` selecciona automáticamente el backend adecuado (o puedes forzarlo con `--backend` / `LLMCTL_BACKEND` / `config.toml`):

| Plataforma / Entorno | Backend | Gestión |
| :--- | :--- | :--- |
| **Linux (host)** | `systemd` | `systemd --user` + `journalctl` (`llmctl service install` genera la unit con la ruta real de `llama-server`) |
| **macOS** | `launchd` | `LaunchAgent` en `~/Library/LaunchAgents/` + logs en `~/Library/Logs/llmctl/` |
| **Windows / Contenedores / WSL** | `process` | Proceso en segundo plano con PID file + logs con `tail -f` nativo en Python |
| **Servidor remoto** | `remote` | Activado al usar `--backend remote`, un perfil remoto o `LLMCTL_API_URL` no-loopback |

## Comandos principales

- **Modelos y presets:**
  - `llmctl add [repo|archivo.gguf]` — Añade un modelo de Hugging Face o un `.gguf` local (`-i` búsqueda en vivo con auto-`mmproj` y optimización CPU-only, `-n <alias>`, `--file`, `--mmproj`, `--auto-mmproj`, `--mmproj-url`, `--cpu-optimize`, `--cpu-moe`, `--n-cpu-moe <N>`, `--no-restart`)
  - `llmctl import ollama` — Importa a `models.ini` los modelos GGUF (y proyectores de visión) ya descargados por **Ollama** sin duplicar espacio en disco (`--all`, `--dir`, `--cpu-optimize`)
  - `llmctl scan <carpeta>` — Escanea recursivamente cualquier carpeta (LM Studio, Jan, descargas) en busca de `.gguf` y los registra con `--add`
  - `llmctl set <alias> clave=valor [...] [--unset clave]` — Edita o elimina parámetros de un preset en `models.ini` de forma atómica (p. ej. `llmctl set qwen ctx-size=16384 threads=8`)
  - `llmctl rm [alias]` — Elimina un preset (`-i` interactivo, `--purge` borra caché solo si ningún otro preset comparte el repo)
  - `llmctl ls` — Lista presets (HF y locales) y tamaño de caché (`--json`, `--names-only`)
  - `llmctl ps` — Lista modelos cargados y disponibles en el router (`--json`)
  - `llmctl pull <alias>` — Pre-descarga y carga un modelo vía `llama-server` con indicador de progreso en vivo
  - `llmctl clean` — Detecta y borra carpetas huérfanas en caché (`--dry-run`, `--yes`)
- **Monitor, chat, benchmark y diagnóstico:**
  - `llmctl top` — Panel en vivo de VRAM/Metal/Vulkan, RAM, CPU, estado del servicio y modelos cargados (`-n 1.5`, `--once`, `--json`)
  - `llmctl chat <alias> [prompt...]` — Chat interactivo o *one-shot* con streaming SSE y soporte de pipes (`git diff | llmctl chat qwen "revisa este diff"`)
  - `llmctl bench <alias1> [alias2 ...]` — Compara TTFT, `prompt tok/s`, `gen tok/s` y VRAM entre modelos (`--runs N`, `--max-tokens N`, `--json`)
  - `llmctl test <alias>` — Suite auto-detectada (`--text`, `--vision`, `--tools`, `--embed`, `--fim`, `--all`, `--json`)
  - `llmctl gpu` — Muestra VRAM/Metal/Vulkan, CPU (núcleos físicos/lógicos) y RAM (`--json`)
  - `llmctl doctor` — Comprueba entorno, binario, perfil, `models.ini`, hardware y servicio (`--json`)
  - `llmctl free` — Libera VRAM vía API router (`/models/unload`) o reiniciando el router
- **Perfiles, servidor remoto y API key:**
  - `llmctl profile set homelab --url http://192.168.1.50:8080 --key mi-token --prof-backend remote --use`
  - `llmctl profile list | use <nombre|default> | rm <nombre>`
  - Flags globales: `--profile <nombre>`, `--api-url <url>`, `--api-key <token>` (o `LLMCTL_PROFILE`, `LLMCTL_API_URL`, `LLMCTL_API_KEY`)
- **Servicio y binarios:**
  - `llmctl on | off | restart | status | logs [-n N] [--no-follow]`
  - `llmctl service install | uninstall | info`
  - `llmctl server install | update | info`
  - `llmctl config` — Abre `models.ini` (`--app` abre `config.toml`, `--init` crea `config.toml`, `--show` muestra configuración efectiva)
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

Ver historial de cambios en [CHANGELOG.md](CHANGELOG.md). Licencia [MIT](LICENSE).
