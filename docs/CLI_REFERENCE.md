# Referencia completa del CLI (`llmctl`)

> Consejo: si omites `<alias>` en `load`, `unload`, `pull`, `test`, `chat`, `rm`, `show`, `inspect`, `tune` o `set`, se abre un selector interactivo con flechas y búsqueda en vivo.

### Flags globales
`--lang auto|en|es` · `--json` · `-y/--yes` · `-q/--quiet` · `-v/--verbose` · `--no-color` · `--profile <nombre>` · `--api-url <url>` · `--api-key <token>` · `--backend auto|systemd|launchd|process|remote` · `-i/--interactive` · `-V/--version`

---

## Modelos y presets

| Comando | Descripción |
| :--- | :--- |
| `llmctl get [org/repo[:quant]\|archivo.gguf]` | Todo en uno: inspecciona sin descargar, verifica VRAM/RAM, registra con `tune` óptimo y carga (`-i`, `-n`, `--ctx`, `--kv-type`, `--no-pull`, `--force`). |
| `llmctl add [repo\|archivo.gguf]` | Añade modelo de Hugging Face o `.gguf` local (`-i`, `-n`, `--file`, `--mmproj`, `--auto-mmproj`, `--cpu-optimize`, `--cpu-moe`, `--no-restart`). |
| `llmctl import ollama \| lmstudio \| jan` | Importa modelos GGUF ya descargados sin duplicar espacio (`--all`, `--dir`, `--cpu-optimize`). |
| `llmctl scan <carpeta>` | Escanea recursivamente una carpeta buscando `.gguf` y los registra con `--add`. |
| `llmctl ls` | Lista presets configurados y tamaño de caché (`--json`, `--names-only`). |
| `llmctl ps` | Muestra modelos cargados en VRAM y disponibles en el router. |
| `llmctl show [alias]` | Ver todas las opciones, ruta `.gguf` y cabecera GGUF de un preset. |
| `llmctl set [alias] k=v [--unset k]` | Edita o quita parámetros de un preset en `models.ini` de forma atómica. |
| `llmctl clone <origen> <destino> [k=v]` | Duplica un preset con overrides opcionales. |
| `llmctl load [alias]` | Carga un modelo concreto en VRAM vía `/models/load` (en Web UI recarga automáticamente `llama-server` si el preset recién añadido aún no estaba registrado y muestra progreso/ETA de descarga). |
| `llmctl unload [alias \| --all]` | Descarga un modelo concreto (o todos con `--all`) de la VRAM. |
| `llmctl pull [alias]` | Pre-descarga y carga un modelo con progreso en vivo. |
| `llmctl rm [alias]` | Elimina un preset (`-i` interactivo, `--purge` borra caché si nadie más la usa). |
| `llmctl clean` | Detecta y limpia carpetas huérfanas en caché (`--dry-run`, `--yes`). |

---

## Interacción, Web UI e investigación

| Comando | Descripción |
| :--- | :--- |
| `llmctl web` | Abre la Web UI local (`--port`, `--host`, `--proxy`, `--start-server`, `--no-open`). |
| `llmctl chat [alias] [prompt]` | Chat en terminal con SSE, `--image`, `-f archivo\|carpeta`, `@ruta` (local o `usuario@equipo:/ruta`), `--project`, `--ephemeral`, `/learn`, `/<mcp>` y pipes. |
| `llmctl research [alias] "<tema>"` | Deep Research multimodal (PDF/DOCX/XLSX/PPTX/EPUB/imágenes, rigor `--rigor 1..5`, `--out informe.docx`, `--local-only`). |
| `llmctl cmd "<tarea>"` | Asistente de comandos shell en lenguaje natural con confirmación previa. |
| `llmctl history` | Consulta historial local SQLite de chats y benchmarks (`--bench`, `--search`, `--clear`). |
| `llmctl test [alias]` | Suite auto-detectada (texto, visión, tools, embeddings, FIM). |
| `llmctl bench <aliases>` | Compara TTFT, prompt tok/s, generación tok/s y uso de VRAM. |

---

## Hardware, GGUF y diagnóstico

| Comando | Descripción |
| :--- | :--- |
| `llmctl inspect [target]` | Lee cabecera GGUF local o remota (HTTP `Range`, sin descargar) y calcula VRAM + KV cache real. |
| `llmctl tune [alias]` | Calcula ajustes óptimos (`ctx-size`, capas GPU, KV quant, MoE, threads) y los aplica con `--apply`. |
| `llmctl top` | Monitor en vivo a pantalla completa de GPU/VRAM, RAM, CPU y modelos cargados (`-n`, `--once`). |
| `llmctl gpu` | Muestra VRAM/Metal/Vulkan, núcleos CPU y RAM disponible. |
| `llmctl free` | Libera toda la VRAM vía API router o reinicio. |
| `llmctl doctor` | Diagnostica entorno, binario, hardware, configuración y servicio. |
| `llmctl validate` | Audita `models.ini` buscando typos, rutas rotas y riesgos de OOM. |

---

## Servicio, Homelab, Privacidad y utilidades

| Comando | Descripción |
| :--- | :--- |
| `llmctl init` | Asistente guiado de configuración inicial. |
| `llmctl on \| off \| restart` | Inicia, detiene o reinicia `llama-server` (y el proxy Web UI si está activo). |
| `llmctl status \| logs` | Estado del servicio y logs en tiempo real (`--no-follow`, `-n`). |
| `llmctl config` | Abre `models.ini` (`--app` abre `config.toml`, `--show` muestra config efectiva, `--set-homelab` configura Homelab). |
| `llmctl --set-homelab` | Asistente de modo servidor local (LAN/Tailscale, login PBKDF2 opcional, SSH). |
| `llmctl tunnel [usuario@servidor]` | Abre un túnel SSH local (`ssh -N -L`) hacia tu servidor Homelab. |
| `llmctl push <modelo> [usuario@servidor]` | Comprueba el hardware remoto por SSH antes de copiar un `.gguf`, registrarlo y optimizarlo (`--check-only`, `--gpu-only`, `--from ollama\|lmstudio\|jan`). |
| `llmctl node ls\|add\|edit\|test\|on\|off\|rm\|bridge\|invite\|link\|unlink\|status\|transfer-data` | Modo híbrido: enlaza un portátil/PC con GPU al servidor (invitación con token, puente SSH inverso o Tailscale), sincronización incremental y transferencia de datos. |
| `llmctl help [comando]` | Muestra la ayuda detallada de `llmctl` o de cualquier subcomando específico. |
| `llmctl user ls\|whoami\|add\|use\|switch\|rename\|edit\|sharing\|space\|rm` | Gestión multiusuario (roles `admin`/`member`, contraseñas por usuario, tokens por nodo y espacios compartidos). |
| `llmctl slash ls\|add\|rm` | Gestiona comandos `/` personalizados disponibles en Web UI, CLI y Telegram. |
| `llmctl ssh ls\|close` | Inspecciona y cierra túneles o puentes SSH gestionados. |
| `llmctl data info\|export\|import\|purge` | Inventario de archivos locales, backup/restauración `.zip` y borrado físico en cascada. |
| `llmctl learn "<dato>" [-c cat]` | Guarda un recuerdo en tu memoria personal (también disponible como `/learn` en Web UI y chat). |
| `llmctl memory ls\|add\|rm\|clear\|on\|off` | Gestiona los recuerdos de tu memoria personal y el aprendizaje automático. |
| `llmctl rag stats\|reindex\|search` | Inspecciona, reconstruye (`--embed`) o consulta el índice RAG híbrido local (SQLite FTS5 + RRF). |
| `llmctl project ls\|create\|show\|edit\|rm` | Gestiona proyectos aislados (con `--file` para cargar instrucciones desde archivo). |
| `llmctl mcp ls\|catalog\|add\|add-path\|connect\|on\|off\|rm` | Gestiona conectores MCP (Stdio, múltiples rutas con `add-path`, HTTP o remoto vía `--ssh usuario@servidor`) e invócalos con `/<mcp>` en el chat. |
| `llmctl schedule ls\|add\|edit\|run\|runs\|clear-runs\|on\|off\|rm` | Gestiona y ejecuta tareas programadas (ámbito `--global`, `--user`, envío multiusuario/equipos y condiciones de parada inteligentes desde Web UI, cola agrupada por modelo y retención configurable `--max-runs`). |
| `llmctl notify show\|set\|test` | Configura y prueba avisos por Telegram o Discord. |
| `llmctl service install\|uninstall\|info` | Gestiona el servicio del SO (`systemd`, `launchd` o proceso; `--web-proxy`). |
| `llmctl profile list\|set\|use\|rm` | Gestiona perfiles locales y remotos (con API key). |
| `llmctl server install\|update\|status` | Instala o actualiza binarios oficiales de `llama.cpp`. |
| `llmctl skill add\|import\|list\|rm\|run` | Gestiona y ejecuta bundles `SKILL.md`. |
| `llmctl update` | Comprueba o instala actualizaciones de `llmctl` (local y propagación a nodos SSH). |
| `llmctl uninstall` | Desinstala `llmctl` (conserva datos salvo con `--purge-data`). Nota: en `install.sh`/`install.ps1`, detener Ollama es opt-in (`--stop-ollama` / `-StopOllama`). |
| `llmctl integrate <tool>` | Genera config para `opencode`, `continue`, `cline`, `aider`, `zed`, `claude-code`, `llama-swap`. |
| `llmctl env` | Exporta `OPENAI_BASE_URL` y `OPENAI_API_KEY` para tu shell. |
| `llmctl completion bash\|zsh\|fish\|powershell` | Genera script de autocompletado para tu shell. |
