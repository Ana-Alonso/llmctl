# Modo Homelab, Túnel SSH y Conectores MCP

> Ejecuta `llmctl` en tu servidor doméstico (homelab) y accede desde tu portátil, móvil o tablet de forma segura, conectando servicios como **Nextcloud**, **Home Assistant**, **Paperless-ngx** u **Obsidian**.

---

## 1. Activar el modo Homelab (`--set-homelab`)

En el equipo que actúa como servidor (donde vive tu GPU y `llama-server`), ejecuta:

```bash
llmctl --set-homelab
```

El asistente te preguntará paso a paso:
1. **IP de escucha** (`0.0.0.0` para tu LAN o la IP de tu interfaz Tailscale).
2. **Dirección del servidor** (ej. `http://<ip-servidor>:8080` o tu host de Tailscale).
3. **¿Activar inicio de sesión con contraseña?**
   - **Sí**: crea un hash seguro `PBKDF2-HMAC-SHA256` en `config.toml` (`0600`), bloquea `/api/*` salvo sesión autenticada (`HttpOnly; SameSite=Strict`, añadiendo `; Secure` automáticamente tras proxy HTTPS `X-Forwarded-Proto: https`) y muestra una pantalla de login en la Web UI.
   - **No**: acceso directo sin contraseña (cómodo si solo lo expones dentro de una red privada como Tailscale o WireGuard).
4. **¿Configurar acceso SSH?** Guarda el destino (`usuario@servidor`) para usar `llmctl tunnel`.

> **Seguridad por defecto:** aunque la Web UI escuche en tu LAN/Tailscale, el binario interno `llama-server` permanece siempre protegido en `127.0.0.1` y la creación/importación de MCPs `stdio` exige rol `admin` y está bloqueada en remoto (`403`) salvo que actives explícitamente `--allow-remote-stdio`.

### Configuración no interactiva (scripts / Ansible)
```bash
llmctl --set-homelab \
  --bind-host 0.0.0.0 \
  --address http://<ip-servidor>:8080 \
  --login --password "tu-clave-segura" \
  --ssh --ssh-target <usuario>@<servidor>

# Para volver a modo 100% local (solo 127.0.0.1):
llmctl --set-homelab --disable-homelab
```

---

## 2. Acceder por túnel SSH desde otro equipo

Si no quieres abrir puertos en el servidor, abre un túnel cifrado desde tu portátil:

```bash
llmctl tunnel <usuario>@<servidor>
# Abre http://127.0.0.1:8080 en tu navegador local
```

Puedes personalizar puertos con `--local-port`, `--remote-port` y `--ssh-port`.

---

## 3. Conectores MCP (1 clic, sin duplicados)

Abre **Conectores MCP** en la Web UI para conectar herramientas personales y de Homelab:

| Categoría | Conectores incluidos | Qué permiten hacer |
| :--- | :--- | :--- |
| **Homelab** | **Nextcloud**, **Home Assistant**, **Paperless-ngx** | Nextcloud directo con URL + usuario + App Password (`uvx nextcloud-mcp-server`); Home Assistant y Paperless-ngx vía MCP HTTP con Bearer Token opcional. |
| **Investigación y Equipos** | **BuzzSearch**, **Buzz Team Workspace** | Conectores HTTP listos en 1 clic: análisis de conversaciones y tendencias en redes sociales (`https://buzzsearch.ai/api/mcp`) y espacios colaborativos Buzz (`https://buzz.ferrite.run/mcp`). |
| **Web** | **Fetch Web**, **Brave Search** | Leer páginas web en Markdown limpio y buscar en internet. |
| **Notas** | **Obsidian Vault**, **Notion** | Conecta **una o varias bóvedas** de Obsidian (con etiqueta opcional) y páginas de Notion. |
| **Productividad** | **Todoist**, **Memory Graph** | Gestionar tareas diarias y grafo de conocimiento personal. |
| **Archivos** | **Filesystem** | Autoriza **una o varias carpetas** (separadas por coma o con `+ Ruta` / `llmctl mcp add-path`). Para contexto puntual en el chat, usa también `@`. |

- Los conectores ya conectados muestran el estado verde y su comando `/<nombre>`, ocultando botones de conexión duplicados.
- Si un servidor tiene muchas herramientas (>6), verás un botón **`Leer más (+N)`** para mantener la vista limpia.

---

## 4. Invocar un MCP con `/` y adjuntar rutas con `@` (incluidas rutas mixtas)

### Comandos `/` en el chat
En el chat, escribe `/` para abrir el selector de `/learn` y conectores MCP conectados:

```text
/nextcloud ¿Qué reuniones y tareas pendientes tengo mañana?
/home-assistant ¿Qué temperatura hace en el salón y apaga la luz del pasillo?
/learn [preferencia] Responde siempre con ejemplos concisos
```

No tienes que memorizar nombres internos de subherramientas: al escribir `/nextcloud`, `llmctl` da acceso al modelo a todas las herramientas de Nextcloud y **el propio modelo decide cuáles necesita ejecutar** para responderte.

### Adjuntar archivos, carpetas y rutas mixtas con `@`
En lugar de depender de configurar un MCP de Filesystem cada vez, escribe **`@`** directamente en el chat (Web UI o CLI):

- **Archivos o carpetas de tu dispositivo local (Rutas mixtas — 0 configuración):** aunque `llmctl` viva en tu servidor Homelab, escribe `@` en la Web UI y elige **«Archivos de este dispositivo»** o **«Carpeta de este dispositivo (ruta mixta)»** (o arrastra una carpeta directamente al chat). El navegador lee la carpeta de tu portátil/PC y la adjunta al contexto del servidor sin abrir puertos ni SSH.
- **Explorar rutas del servidor en vivo:** escribe `@~/` o `@/ruta/` en el chat para autocompletar archivos y carpetas del servidor (`Tab` abre carpetas, `Enter` o **Adjuntar** las incorpora al contexto).
- **Rutas mixtas por SSH (`@usuario@equipo:/ruta` o `@nodo:/ruta`):** si registraste un nodo híbrido con `--ssh usuario@portatil` (o en la vista *Nodos híbridos*), puedes escribir `@portatil:~/Documentos/notas.md` directamente en el chat del servidor.
- **También en terminal (`llmctl chat`):** usa `@./carpeta`, `@~/archivo.pdf`, `@usuario@equipo:~/notas` o `-f ./carpeta`.

---

## 5. Solución rápida a errores comunes de MCP

Cuando un conector falla, `llmctl` te muestra directamente el comando para solucionarlo. Resumen rápido:

| Error | Solución |
| :--- | :--- |
| `No se pudo arrancar el comando MCP 'uvx'` | Instala **uv** (incluye `uvx`): `curl -LsSf https://astral.sh/uv/install.sh \| sh` (Windows: `irm https://astral.sh/uv/install.ps1 \| iex`), abre nueva terminal y ejecuta `llmctl restart`. |
| `No se pudo arrancar el comando MCP 'npx'` | Instala **Node.js**: Fedora `sudo dnf install nodejs`, Ubuntu `sudo apt install nodejs npm`, macOS `brew install node`, Windows `winget install OpenJS.NodeJS.LTS`, y ejecuta `llmctl restart`. |
| `HTTP 401 / 403` en MCP HTTP | Añade la cabecera `Authorization=Bearer TU_TOKEN` al configurar el servidor MCP o comprueba que tu token no haya caducado. |
| `Connection refused` | Comprueba que el servicio (Nextcloud MCP, Home Assistant, Paperless-ngx) está encendido y accesible desde el equipo donde corre `llmctl`. |
| `La URL devolvió una página web HTML` / `Respuesta JSON-RPC inválida` | Esa URL es la web normal (HTML), no un servidor MCP JSON-RPC. Para **Nextcloud**, usa la tarjeta **Nextcloud** del catálogo (conecta directo con URL + usuario + App Password vía `uvx`). |

### Conectar MCPs del Homelab si ejecutas `llmctl` en local

Si `llmctl` corre en tu portátil pero un MCP vive en tu servidor Homelab, puedes lanzarlo por SSH sin abrir puertos:

```bash
llmctl mcp add Nextcloud --ssh usuario@servidor --command uvx --args "--quiet nextcloud-mcp-server run --transport stdio --no-oauth"
```

---

## 6. Enviar modelos locales al servidor (`llmctl push`)

Si tienes modelos `.gguf` descargados en tu portátil (propios, de `llmctl`, Ollama, LM Studio o Jan) y quieres llevarlos a tu servidor Homelab:

```bash
# Comprueba el hardware del servidor ANTES de copiar ni un solo byte:
llmctl push ./ruta/modelo.gguf usuario@servidor

# También por alias local o desde Ollama / LM Studio / Jan:
llmctl push mi-modelo usuario@servidor
llmctl push llama3 --from ollama usuario@servidor

# Solo comprobar si cabe sin transferir nada:
llmctl push --check-only ./ruta/modelo.gguf usuario@servidor
```

- **Si el modelo cabe en el servidor**: lo transfiere con `rsync --partial --progress` (o `scp`), copia también el `mmproj` si existe, lo registra con `llmctl add` y lo optimiza automáticamente para el hardware del servidor con `llmctl tune --apply`.
- **Si el modelo NO cabe en el servidor**: cancela el envío antes de copiar nada, te avisa de que debe correr en local y te muestra los comandos exactos del **Modo Híbrido**.

---

## 7. Modo Híbrido (inferencia en el portátil, datos en el servidor)

¿Tu portátil tiene más GPU que tu servidor, pero quieres mantener **todas tus conversaciones, proyectos, memoria personal, tareas programadas y conectores MCP** centralizados en el servidor?

1. **En tu portátil (con `llmctl on` corriendo en local)**: abre un puente SSH inverso seguro (sin abrir puertos):
   ```bash
   llmctl node bridge usuario@servidor
   ```
2. **En tu servidor (una sola vez, por CLI o desde la vista _Nodos híbridos_ de la Web UI)**:
   ```bash
   llmctl node add portatil http://127.0.0.1:18081
   # (O directamente con la IP de red local/Tailscale de tu nodo: http://<ip-nodo>:8081)
   ```
3. **Listo**: cuando el portátil esté encendido y enlazado, sus modelos aparecerán automáticamente en el selector de la Web UI y en Tareas programadas claramente identificados por nodo (`<modelo> · Nodo <nombre> (online/offline)` / `alias@portatil`). La inferencia ocurre en la GPU de tu portátil, mientras todo el historial, memoria, proyectos y MCPs permanecen en tu servidor. Si apagas el portátil, el servidor sigue funcionando con normalidad con sus propios modelos.

---

## 8. Consola del Servidor Central, Multiusuario y Tareas Globales

En los dispositivos que actúan como **servidor central** (sin estar vinculados como nodo secundario), la Web UI activa automáticamente la **Consola del Servidor Central**:

- **Navegación directa en 1 clic:** Panel central (KPIs, alertas operativas y matriz por usuario), **Usuarios**, **Tareas**, **Notificaciones**, **Memorias**, **Proyectos**, **Conversaciones**, **Modelos**, **Nodos**, **Diagnósticos** y **Datos** (además de **Conectores MCP** y **Chat e IA**).
- **Seguridad multiusuario:**
  - Puedes asignar una **contraseña propia** a cada usuario desde **Usuarios → Clave** (`PUT /api/users/<id>/password`). Las sesiones quedan ligadas al usuario autenticado: los usuarios con rol `member` no pueden cambiar ni consultar el espacio de otros usuarios.
  - Genera **tokens revocables por nodo** (`llmctl_nt_...`) desde **Usuarios → Tokens revocables para nodos secundarios**. Cada token queda bloqueado exclusivamente al usuario propietario para `/api/nodes/register` y `/api/nodes/sync/bundle`.
- **Tareas programadas globales, por usuario y Modo Empresa (Equipos):**
  - **Sin usuario asignado** (`--global` / `Sin usuario` en la Web UI): se guarda en `global_schedules.db`, se ejecuta en el servidor central y en **todos los nodos habilitados**, y notifica a todos los usuarios por sus propios canales.
  - **Con usuario asignado** (`--user <usuario>`): se ejecuta solo en el espacio aislado de ese usuario y notifica únicamente a sus canales (Web UI, Telegram y Discord).
  - **Modo Empresa / Equipos (varios usuarios específicos):** crea equipos reutilizables en **Cuenta → Equipos y grupos** (`teams.json` / `/api/teams`, ej. *Ingeniería*, *Dirección*) y selecciona **«Varios usuarios / Equipos»** al crear una tarea programada. El servidor ejecuta la inferencia **una sola vez** (sin duplicar carga GPU) y entrega el resultado y la notificación a cada destinatario resuelto.
  - **Condiciones de parada inteligentes:** cualquier tarea puede incluir una condición de parada opcional (`contains:<texto>`, `regex:<patrón>` o un criterio en lenguaje natural evaluado por el modelo). Cuando se cumple, la tarea se desactiva automáticamente (`stopped_by_condition`), guarda el motivo y avisa al usuario.
  - Desde el botón **Editar** de cualquier tarea puedes **reasignarla** entre `Global` y un usuario concreto conservando su historial.
- **Sincronización con borrados (*tombstones*) y backup completo:**
  - Los borrados de conversaciones, proyectos, recuerdos y tareas se registran en `tombstones.json` para propagarse en la sincronización central ↔ nodo sin reaparecer.
  - Los administradores pueden descargar un **backup completo del servidor** (`GET /api/central/backup`) que incluye todas las bóvedas de usuarios, las tareas globales y `models.ini`.
