# llmctl

CLI multiplataforma (Linux, macOS y Windows) en Python puro (sin dependencias externas en runtime) para gestionar presets del router de `llama-server`, modelos GGUF de Hugging Face, hardware (NVIDIA, Apple Silicon/Metal, AMD, Vulkan/iGPU y CPU), chat/benchmarks en terminal, perfiles locales/remotos con API key, binarios oficiales de `llama.cpp` y skills centralizadas (`SKILL.md`).

## Requisitos

- **Python >= 3.11** (biblioteca estándar; cero dependencias externas en runtime)
- **`llama-server`** (`llama.cpp`): puedes instalarlo automáticamente con `llmctl server install` o usar uno existente en `PATH` (no requerido en modo remoto)
- Opcional: `nvidia-smi` (NVIDIA), `rocm-smi`/`amd-smi` (AMD), `vulkaninfo` (iGPU/Vulkan) o Apple Silicon (`sysctl` integrado en macOS)

## Instalación

### Recomendado (Linux, macOS y Windows) con `uv` o `pipx`

```bash
git clone https://github.com/Ana-Alonso/llmctl.git
cd llmctl
uv tool install .
# o en modo editable para desarrollo:
uv tool install --editable .
```

También funciona con `pipx install .` o `python -m pip install --user .`.

### Instalar `llama-server` oficial (opcional)

```bash
llmctl server install --dry-run   # previsualiza el binario oficial según tu SO/GPU
llmctl server install             # descarga, extrae y guarda la ruta en config.toml
llmctl server update              # actualiza si hay nueva release en ggml-org/llama.cpp
```

### Paquetes nativos (desde GitHub Releases)

- **Fedora / RHEL (`.rpm`):** `sudo dnf install ./llmctl-0.3.0-1.*.noarch.rpm`
- **Debian / Ubuntu (`.deb`):** `sudo apt install ./llmctl_0.3.0_all.deb`
- **macOS / Linux (Homebrew):** usa la fórmula `llmctl.rb` incluida en cada release.
- **Windows (Scoop):** usa el manifiesto `llmctl.json` incluido en cada release, o `uv tool install`.
- **Script POSIX local:** `./install.sh` (`--link` para modo editable, `--uninstall` para desinstalar).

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
  - `llmctl add [repo]` — Añade un modelo HF (`-i` búsqueda en vivo con detección de `mmproj` y optimización CPU-only, `-n <alias>`, `--file`, `--auto-mmproj`, `--mmproj-url`, `--cpu-optimize`, `--cpu-moe`, `--n-cpu-moe <N>`, `--no-restart`)
  - `llmctl set <alias> clave=valor [...] [--unset clave]` — Edita o elimina parámetros de un preset en `models.ini` de forma atómica (p. ej. `llmctl set qwen ctx-size=16384 threads=8`)
  - `llmctl rm [alias]` — Elimina un preset (`-i` interactivo, `--purge` borra caché solo si ningún otro preset comparte el repo)
  - `llmctl ls` — Lista presets y tamaño de caché (`--json`, `--names-only`)
  - `llmctl ps` — Lista modelos cargados y disponibles en el router (`--json`)
  - `llmctl pull <alias>` — Pre-descarga y carga un modelo vía `llama-server`
  - `llmctl clean` — Detecta y borra carpetas huérfanas en caché (`--dry-run`, `--yes`)
- **Chat, benchmark y diagnóstico:**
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
uv sync --all-groups
make lint        # ruff format --check, ruff check, ty check
make test-cov    # pytest con cobertura >= 80%
uv build         # sdist + wheel en dist/
./packaging/build.sh rpm   # o deb / all
```
