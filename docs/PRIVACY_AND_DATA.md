# Privacidad, Control Total de Datos y Contexto Largo

> **Regla de oro:** tus datos son 100% tuyos. `llmctl` no tiene telemetría, no envía nada a servidores externos salvo las búsquedas o MCPs que tú actives, y todo se guarda en archivos locales estándar bajo tu control.

---

## 1. Dónde se guarda exactamente cada dato

Puedes ver las rutas exactas y el tamaño real en disco en cualquier momento desde:
- **Web UI → Privacidad y datos**
- **Terminal:** `llmctl data info`

| Archivo | Contenido | Permisos |
| :--- | :--- | :--- |
| `history.db` (SQLite) | Conversaciones Web, proyectos aislados, informes Deep Research, chats CLI y benchmarks. | `0600` + `secure_delete = ON` |
| `schedules.db` (SQLite) | Tareas programadas y su historial de ejecuciones. | `0600` + `secure_delete = ON` |
| `user_memory.json` | Recuerdos aprendidos sobre tus preferencias (desactivable; nunca guarda nada en Chats temporales). | `0600` |
| `mcp_servers.json` | Servidores MCP configurados y caché de sus herramientas. | `0600` |
| `notifications.json` | Configuración de avisos de navegador, Telegram y Discord. | `0600` |
| `config.toml` y `models.ini` | Configuración de `llmctl`, hash de login Homelab (PBKDF2-SHA256) y presets de modelos. | `0600` |

---

## 2. Exportar, migrar y borrar tus datos

### Desde la Web UI (`Privacidad y datos`)
- **Exportar mis datos (`.zip`)**: descarga un archivo `.zip` con JSONs limpios y legibles (`projects.json`, `conversations.json`, `research_reports.json`, `user_memory.json`, `schedules.json`, `mcp_servers.json`). Por seguridad, los tokens/secretos de MCP se **redactan automáticamente**.
- **Importar copia (`.zip`)**: restaura o migra tus proyectos, chats, recuerdos y tareas a otro equipo o homelab.
- **Borrado definitivo**: elimina categorías concretas o **todos tus datos** con borrado físico real.

### Desde el terminal (`llmctl data`)
```bash
llmctl data info                                # ver rutas, tamaños y conteos
llmctl data export -o copia-llmctl.zip          # exportar copia portable (sin secretos)
llmctl data import copia-llmctl.zip             # restaurar en este u otro equipo
llmctl data purge memory                        # borrar solo memoria aprendida
llmctl data purge conversations projects        # borrar chats y proyectos
llmctl data purge all                           # borrar físicamente todos tus datos
```

---

## 3. Borrado real en cascada (sin datos fantasma)

Cuando borras algo en `llmctl`, **desaparece de las bases de datos y de los contextos** (no solo de la pantalla):
- **SQLite `PRAGMA secure_delete = ON` + `VACUUM`**: los bytes borrados se sobrescriben con ceros y el archivo se compacta físicamente.
- **Borrar una conversación** → elimina la fila en `web_conversations` **y** borra automáticamente cualquier recuerdo en `user_memory.json` aprendido de esa conversación.
- **Borrar un proyecto** → elimina el proyecto, todas sus conversaciones aisladas y los recuerdos derivados de ellas.
- **Borrar una tarea programada** → elimina la tarea y todo su historial en `schedules.db`.

---

## 4. Prompts y documentos largos (`> ctx_size`)

Si pegas un texto enorme, adjuntas un documento largo o mantienes una conversación extensa que supera el `ctx-size` configurado de tu modelo:

1. `llmctl` detecta automáticamente el límite real de contexto del preset activo en `models.ini`.
2. Si el historial previo es largo, compacta los turnos antiguos en un resumen progresivo.
3. Si el prompt/documento actual supera la ventana disponible, lo divide limpiamente por párrafos en **mini-prompts** que sí caben en `ctx_size`, procesa cada parte (mostrándote el progreso en tiempo real: `procesando mini-prompt 1/4...`) y sintetiza la respuesta final completa sin errores de desbordamiento de contexto.
