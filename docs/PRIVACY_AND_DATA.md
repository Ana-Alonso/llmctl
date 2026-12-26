# Privacidad, Control Total de Datos y Contexto Largo

> **Regla de oro:** tus datos son 100% tuyos. `llmctl` no tiene telemetría, no envía nada a servidores externos salvo las búsquedas o MCPs que tú actives, y todo se guarda en archivos locales estándar bajo tu control.

---

## 1. Dónde se guarda exactamente cada dato

Puedes ver las rutas exactas y el tamaño real en disco en cualquier momento desde:
- **Web UI → Privacidad y datos**
- **Terminal:** `llmctl data info`

| Archivo | Contenido | Permisos |
| :--- | :--- | :--- |
| `history.db` (SQLite WAL) | Conversaciones Web, resúmenes rodantes, proyectos aislados, informes Deep Research, chats CLI y benchmarks. | `0600` + `WAL` + `secure_delete = ON` |
| `rag.db` (SQLite WAL + FTS5) | Índice RAG híbrido local (BM25 + embeddings opcionales `array('f')`) aislado por `project_id`. | `0600` + `WAL` + `secure_delete = ON` |
| `schedules.db` / `global_schedules.db` (SQLite WAL) | Tareas programadas por usuario, tareas globales del servidor central e historial de ejecuciones. | `0600` + `WAL` + `secure_delete = ON` |
| `sessions.db` (SQLite WAL) | Sesiones HTTP autenticadas ligadas por usuario (`session_id` + expiración). | `0600` + `WAL` |
| `tombstones.json` | Lápidas de borrado para sincronización bidireccional entre nodos (evita resucitar elementos eliminados). | `0600` |
| `user_memory.json` | Recuerdos aprendidos sobre tus preferencias (desactivable; nunca guarda nada en Chats temporales). | `0600` |
| `mcps.json` | Servidores MCP configurados (Stdio, Streamable HTTP y HTTP+SSE) y caché de sus herramientas. | `0600` |
| `users.json` | Perfiles multiusuario, roles (`admin`/`member`), hashes de contraseña PBKDF2-SHA256 y tokens revocables por nodo. | `0600` |
| `teams.json` | Equipos/grupos reutilizables del Modo Empresa para envío multiusuario de tareas programadas. | `0600` |
| `notifications.json` | Configuración de avisos in-app en la Web UI, Telegram y Discord. | `0600` |
| `clock.json` | Zona horaria y ajuste opcional del reloj usado por el scheduler y el contexto temporal. | `0600` |
| `rag_config.json` | Preferencias del índice RAG local (modelo de embeddings opcional y activación). | `0600` |
| `central_global_schedules.json` | Instantánea de tareas globales sincronizadas desde el servidor central hacia nodos hijos. | `0600` |
| `config.toml` y `models.ini` | Configuración de `llmctl`, modo Homelab y presets de modelos. | `0600` |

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
- **SQLite `PRAGMA secure_delete = ON` + `VACUUM` + invalidación de cachés**: los bytes borrados se sobrescriben con ceros, el archivo se compacta físicamente y las cachés internas de esquema SQLite se invalidan al purgar.
- **Borrar una conversación** → elimina la fila en `web_conversations` **y** borra automáticamente cualquier recuerdo en `user_memory.json` aprendido de esa conversación.
- **Borrar un proyecto** → elimina el proyecto, todas sus conversaciones aisladas y los recuerdos derivados de ellas.
- **Borrar una tarea programada** → elimina la tarea y todo su historial en `schedules.db`.

---

## 4. RAG híbrido local, Presupuesto Dinámico de Contexto y Contexto Largo

1. **RAG híbrido local (`rag.db` — SQLite FTS5 + Embeddings opcionales)**:
   - **Nivel 1 (siempre activo, 0 VRAM extra):** indexa automáticamente conversaciones de proyecto, instrucciones y memoria personal con **SQLite FTS5 + BM25** (`<5 ms`).
   - **Nivel 2 (opcional si tienes un modelo de embeddings en `models.ini`):** usa `/v1/embeddings` de `llama-server` y combina resultados con **Reciprocal Rank Fusion (RRF)**.
   - Respeta siempre el aislamiento estricto por `project_id` y borra físicamente los chunks al eliminar un chat o proyecto.
   - Comandos CLI: `llmctl rag stats`, `llmctl rag reindex [--embed]`, `llmctl rag search "<consulta>" [-p proyecto]`.
2. **Presupuesto dinámico por modelo (Context Budget Manager)**:
   - Calcula automáticamente el `ctx-size` real del modelo activo (`models.ini` o cabecera GGUF) y reparte la ventana: **15% instrucciones/memoria · 25% RAG del proyecto/adjuntos · 45% historial reciente · 15% margen de respuesta**.
   - Si una conversación supera su presupuesto de historial, compacta incrementalmente la cola antigua en un **resumen rodante persistido en SQLite** (`conversation_summaries`).
3. **Prompts y documentos largos (`> ctx_size`)**:
   - Si el prompt/documento actual sigue superando la ventana disponible, lo divide limpiamente en **mini-prompts** (Map-Reduce) mostrando el progreso en vivo antes de sintetizar la respuesta final.
4. **Privacidad en búsquedas web y Deep Research**:
   - Si buscas máxima privacidad al consultar internet sin sufrir los CAPTCHAs habituales de proxies públicos, conecta tu propia instancia autoalojada de **SearXNG** en los ajustes de búsqueda de `llmctl`.
