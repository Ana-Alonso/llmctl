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

Tu estudio local y de **Homelab** para ejecutar modelos de IA (`llama.cpp` / GGUF) en **Linux, macOS y Windows** — en Python puro, con **cero dependencias externas**, **0 telemetría** y **control total sobre tus datos**.

---

## ¿Qué puedes hacer con `llmctl`?

| Funcionalidad | Qué te aporta |
| :--- | :--- |
| **Web Studio local y Homelab** | Interfaz oscura estilo ChatGPT/Gemini en `http://localhost:8080` con modo servidor LAN/Tailscale (`llmctl --set-homelab`), login opcional por contraseña, túnel SSH (`llmctl tunnel`), **persistencia de ruta en recargas (hot reload)** para permanecer en tu vista/chat/proyecto y **Modo Híbrido** (`llmctl node`) con identificación clara por nodo (`<modelo> · Nodo <nombre>`). |
| **Proyectos como carpetas aisladas** | Agrupa conversaciones por tema con contexto compartido aislado, color, descripción e instrucciones (o sube un `.md`/`.txt`/`.pdf`/`.docx`). |
| **Memoria y Chats temporales** | Aprende automáticamente tus preferencias en local (`user_memory.json`) — o usa **Chats temporales** sin guardar ni aprender nada. |
| **MCPs (`/`) y contexto con `@`** | Conecta varias bóvedas de **Obsidian**, múltiples rutas de **Filesystem**, **Nextcloud**, **Home Assistant**, **Paperless-ngx**, **Notion**, **Todoist**, **BuzzSearch**, **Buzz Team Workspace** o **Fetch Web** con `/nombre` — y escribe **`@`** en el chat para adjuntar archivos/carpetas locales (rutas mixtas aunque `llmctl` viva en el servidor), explorar rutas del servidor o leer `@nodo:/ruta` vía SSH. |
| **RAG híbrido local y Context Budget** | Presupuesto dinámico por modelo (15% instrucciones/memoria, 25% RAG de proyecto, 45% historial, 15% respuesta), resúmenes rodantes en SQLite, RAG local SQLite FTS5 + embeddings opcionales RRF (`llmctl rag`) y división automática en mini-prompts. |
| **Deep Research multimodal** | Investiga en web y fuentes académicas (OpenAlex, arXiv) + tus PDF/DOCX/XLSX/PPTX/imágenes con rigor 1–5 y exportación nativa a `.docx` y `.md`. |
| **Consola de Servidor Central y Multiusuario** | Los equipos centrales abren una consola directa para gestionar **Usuarios, Tareas, Notificaciones, Memorias, Proyectos, Conversaciones, Modelos, Nodos, Diagnósticos y Datos**, con bóvedas privadas por usuario, contraseñas individuales con sesiones ligadas a rol, tokens revocables por nodo, alertas operativas y backup completo del servidor en `.zip` — manteniendo los nodos secundarios centrados en el chat. |
| **Tareas programadas, Parada inteligente y Modo Empresa** | Rutinas automáticas (diarias, semanales o cron) con cola agrupada por modelo, **condiciones de parada inteligentes** (`contains:`, `regex:` o criterio natural que desactiva la tarea al cumplirse), tareas **globales** (`--global`), **por usuario** o dirigidas a **Equipos / varios usuarios específicos** (una sola inferencia y entrega/aviso a cada destinatario por Web UI, **Telegram** o **Discord**), con reasignación `Global ↔ Usuario`. |
| **Privacidad, borrados sincronizados y control total** | 100% local. Exporta o importa tus datos en `.zip` (por usuario o backup completo del servidor), sincroniza borrados con *tombstones* para evitar resurrecciones entre nodos y borra físicamente en cascada (`secure_delete + VACUUM`) desde la Web UI o `llmctl data`. |
| **Gestión inteligente de modelos** | `llmctl get` inspecciona modelos en Hugging Face antes de descargar, evita OOM, ajusta VRAM/KV-cache automáticamente, muestra **progreso y ETA de descarga GGUF en vivo** en la Web UI, **recarga automáticamente `llama-server`** al cargar modelos recién añadidos, envía GGUFs al servidor tras comprobar su hardware (`llmctl push`) e importa modelos de Ollama/LM Studio/Jan sin duplicar espacio. |

---

## Instalación en 1 comando

### Recomendado (PyPI — Linux, macOS y Windows)
```bash
uv tool install llmctl-cli
# o con pipx / pip:
pipx install llmctl-cli
pip install --user llmctl-cli
```

### Instalador rápido
- **Linux / macOS:** `curl -fsSL https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.sh | bash`
- **Windows (PowerShell):** `irm https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.ps1 | iex`
- **Paquetes nativos (`.deb`, `.rpm`, Homebrew, Scoop):** disponibles en [GitHub Releases](https://github.com/Ana-Alonso/llmctl/releases).

---

## Empieza en 2 minutos

```bash
llmctl init                        # 1. Detecta tu GPU/RAM, crea config e instala llama-server
llmctl get -i                      # 2. Busca un modelo en HF, verifica VRAM, optimiza y carga
llmctl service install --web-proxy # 3. Deja la Web UI + API OpenAI listas en http://localhost:8080
```

> ¿Ya usas **Ollama**, **LM Studio** o **Jan**? Importa tus modelos sin duplicar espacio con `llmctl import ollama` (o `lmstudio` / `jan`).

---

## Documentación ordenada por tema

| Guía | Contenido |
| :--- | :--- |
| **[Primeros pasos](docs/GETTING_STARTED.md)** | Instalación, primer modelo adaptado a tu GPU, Web UI y control de VRAM. |
| **[Homelab, SSH y MCPs](docs/HOMELAB_AND_MCPS.md)** | Configurar `llmctl --set-homelab`, login opcional, `llmctl tunnel`, Nextcloud/Home Assistant/Paperless-ngx, `/nombre` y solución de errores frecuentes. |
| **[Privacidad y tus datos](docs/PRIVACY_AND_DATA.md)** | Dónde vive cada archivo, backup/restauración `.zip`, borrado físico en cascada y división automática en mini-prompts (`> ctx_size`). |
| **[Referencia del CLI](docs/CLI_REFERENCE.md)** | Lista completa y ordenada de todos los comandos y opciones. |

---

## Comandos del día a día

```bash
llmctl web                  # Abrir la Web UI local
llmctl get -i               # Instalar y optimizar un modelo nuevo según tu GPU/RAM
llmctl load / unload        # Cargar o liberar un modelo concreto en VRAM
llmctl top                  # Monitor en vivo de GPU/VRAM, RAM y modelos
llmctl chat                 # Chat en terminal (soporta -f archivo, --image y pipes)
llmctl research "Tema"      # Deep Research multimodal con exportación .docx / .md
llmctl --set-homelab        # Exponer la Web UI en tu LAN/Tailscale (con login opcional y SSH)
llmctl tunnel usuario@servidor  # Abrir túnel SSH seguro a tu servidor Homelab
llmctl push modelo.gguf usuario@servidor  # Comprobar hardware remoto y enviar GGUF
llmctl node bridge usuario@servidor       # Modo híbrido: GPU local + datos en servidor
llmctl data info            # Ver tus datos locales (export, import, purge)
llmctl learn "<dato>"       # Guardar un recuerdo en tu memoria (o usa /learn en chat)
llmctl memory / project / mcp / schedule / notify  # Todo lo de la Web UI también en CLI
llmctl doctor               # Diagnosticar entorno, hardware y servicio
```

---

## Requisitos y plataformas

- **Python >= 3.11** (solo biblioteca estándar, **0 dependencias externas**).
- **`llama-server`** (`llama.cpp`), instalable directamente con `llmctl server install`.
- **Servicios nativos:** `systemd --user` (Linux), `launchd` (macOS), `process` (Windows/WSL/contenedores) y `remote` (servidores remotos).

| Plataforma | Estado en `main` | Backend / Paquete |
| :--- | :---: | :--- |
| **Linux** (Python 3.11–3.14 + lint + `ty`) | [![Linux](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-linux.yml) | `systemd --user` / `.deb` / `.rpm` |
| **macOS** (Python 3.11–3.14) | [![macOS](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-macos.yml) | `launchd` + Apple Silicon Metal |
| **Windows** (Python 3.11–3.14) | [![Windows](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml/badge.svg)](https://github.com/Ana-Alonso/llmctl/actions/workflows/ci-windows.yml) | `process` + NVIDIA / Vulkan / CPU |

---

## Licencia

MIT — ver [LICENSE](LICENSE) y [CHANGELOG.md](CHANGELOG.md).
