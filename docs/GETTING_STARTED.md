# Primeros pasos con `llmctl`

> Guía rápida para instalar `llmctl`, descargar tu primer modelo adaptado a tu GPU/RAM y abrir la Web UI en menos de 2 minutos.

---

## 1. Instalación (sin clonar el repositorio)

`llmctl` funciona en **Linux, macOS y Windows** con Python 3.11+ y **cero dependencias externas**.

### Opción recomendada (PyPI)
```bash
uv tool install llmctl-cli
# Alternativas:
pipx install llmctl-cli
pip install --user llmctl-cli
```

### Instalador rápido en 1 línea
- **Linux / macOS:**
  ```bash
  curl -fsSL https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.sh | bash
  ```
- **Windows (PowerShell):**
  ```powershell
  irm https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.ps1 | iex
  ```

### Paquetes nativos
Disponibles en cada [GitHub Release](https://github.com/Ana-Alonso/llmctl/releases):
- **Fedora / RHEL (`.rpm`):** `sudo dnf install ./llmctl-0.44.1-1.*.noarch.rpm`
- **Debian / Ubuntu (`.deb`):** `sudo apt install ./llmctl_0.44.1_all.deb`
- **Homebrew / Scoop:** manifiestos adjuntos en cada release.

---

## 2. Configuración inicial guiada

Ejecuta el asistente interactivo una sola vez:

```bash
llmctl init
```

El asistente detecta tu GPU/RAM, crea `config.toml` y `models.ini`, instala `llama-server` si te falta y puede importar modelos que ya tengas en **Ollama, LM Studio o Jan** sin duplicar espacio en disco.

---

## 3. Descargar tu primer modelo (ajustado automáticamente a tu equipo)

Usa **`llmctl get`**: inspecciona el modelo en Hugging Face *antes* de descargarlo, comprueba si cabe en tu VRAM/RAM, aplica los mejores ajustes (`ctx-size`, capas GPU, caché KV, proyector de visión `mmproj`) y lo deja listo para usar:

```bash
llmctl get -i                          # buscador interactivo en vivo en Hugging Face
# o indicando el repo directamente:
llmctl get unsloth/gemma-3-12b-it-GGUF
```

Si ya tienes modelos en Ollama, LM Studio o Jan:
```bash
llmctl import ollama
llmctl import lmstudio
llmctl import jan
```

---

## 4. Abrir la Web UI local (y dejarla en arranque automático)

Para arrancarla manualmente:
```bash
llmctl web
```

Para dejar **Web UI + API OpenAI en `http://localhost:8080`** arrancando automáticamente al iniciar sesión (manteniendo compatibilidad total con Cline, OpenCode, Continue, Aider y `llmctl`):
```bash
llmctl service install --web-proxy
```

Dentro de la Web UI encontrarás:
- **Chat local** con adjuntos (PDF, DOCX, XLSX, PPTX, ODT, imágenes) y **división automática en mini-prompts** si un documento supera el `ctx_size` del modelo.
- **Proyectos como carpetas aisladas**: organiza chats por tema con nombre, color, descripción e instrucciones (o sube un archivo `.md`/`.txt`/`.pdf`/`.docx`).
- **Memoria del usuario** (y **Chats temporales** que no guardan ni aprenden nada).
- **Deep Research multimodal**: investigación web/científica con baremo de rigor 1–5 y exportación directa a `.docx` y `.md`.
- **Programado (con condición de parada y Modo Empresa)**: tareas recurrentes con avisos in-app en la Web UI, Telegram (HTML enriquecido) o Discord, **condiciones de parada automáticas** (`contains:`, `regex:` o criterio en lenguaje natural) y envío multiusuario/por equipos.
- **Control de VRAM, progreso de descarga y recarga automática**: carga o descarga modelos de tu GPU desde el selector o con `llmctl load` / `llmctl unload`, visualiza en vivo el **porcentaje, velocidad y tiempo restante (ETA)** cuando un GGUF se está descargando, y recarga automáticamente los presets de `llama-server` al cargar un modelo recién añadido sin cortar la Web UI.
- **Persistencia de página (hot reload)**: al recargar el navegador o tras un reinicio del servicio, la Web UI permanece exactamente en la vista, chat o proyecto en el que estabas.

---

## Siguientes guías

- [Modo Homelab, Login, SSH y Conectores MCP (Nextcloud, Home Assistant...)](HOMELAB_AND_MCPS.md)
- [Privacidad, Control Total de Datos y Contexto Largo](PRIVACY_AND_DATA.md)
- [Referencia Completa del CLI](CLI_REFERENCE.md)
