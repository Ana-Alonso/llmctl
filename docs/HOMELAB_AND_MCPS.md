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
2. **Dirección del servidor** (ej. `http://192.168.1.50:8080` o tu host de Tailscale).
3. **¿Activar inicio de sesión con contraseña?**
   - **Sí**: crea un hash seguro `PBKDF2-HMAC-SHA256` en `config.toml` (`0600`), bloquea `/api/*` salvo sesión autenticada (`HttpOnly; SameSite=Strict`) y muestra una pantalla de login en la Web UI.
   - **No**: acceso directo sin contraseña (cómodo si solo lo expones dentro de una red privada como Tailscale o WireGuard).
4. **¿Configurar acceso SSH?** Guarda el destino (`usuario@servidor`) para usar `llmctl tunnel`.

> **Seguridad por defecto:** aunque la Web UI escuche en tu LAN/Tailscale, el binario interno `llama-server` permanece siempre protegido en `127.0.0.1` y la creación remota de MCPs `stdio` está bloqueada (`403`) salvo que actives explícitamente `--allow-remote-stdio`.

### Configuración no interactiva (scripts / Ansible)
```bash
llmctl --set-homelab \
  --bind-host 0.0.0.0 \
  --address http://192.168.1.50:8080 \
  --login --password "tu-clave-segura" \
  --ssh --ssh-target usuario@192.168.1.50

# Para volver a modo 100% local (solo 127.0.0.1):
llmctl --set-homelab --disable-homelab
```

---

## 2. Acceder por túnel SSH desde otro equipo

Si no quieres abrir puertos en el servidor, abre un túnel cifrado desde tu portátil:

```bash
llmctl tunnel usuario@192.168.1.50
# Abre http://127.0.0.1:8080 en tu navegador local
```

Puedes personalizar puertos con `--local-port`, `--remote-port` y `--ssh-port`.

---

## 3. Conectores MCP (1 clic, sin duplicados)

Abre **Conectores MCP** en la Web UI para conectar herramientas personales y de Homelab:

| Categoría | Conectores incluidos | Qué permiten hacer |
| :--- | :--- | :--- |
| **Homelab** | **Nextcloud**, **Home Assistant**, **Paperless-ngx** | Calendario, tareas, contactos, notas, domótica y documentos escaneados vía MCP HTTP. |
| **Web** | **Fetch Web**, **Brave Search** | Leer páginas web en Markdown limpio y buscar en internet. |
| **Notas** | **Obsidian Vault**, **Notion** | Consultar y buscar en tus notas Markdown y páginas de Notion. |
| **Productividad** | **Todoist**, **Memory Graph** | Gestionar tareas diarias y grafo de conocimiento personal. |
| **Archivos** | **Filesystem** | Leer y buscar documentos en una carpeta autorizada. |

- Los conectores ya conectados muestran el estado verde y su comando `/<nombre>`, ocultando botones de conexión duplicados.
- Si un servidor tiene muchas herramientas (>6), verás un botón **`Leer más (+N)`** para mantener la vista limpia.

---

## 4. Invocar un MCP en el chat con `/`

En el chat, escribe `/` para abrir el selector de conectores conectados:

```text
/nextcloud ¿Qué reuniones y tareas pendientes tengo mañana?
/home-assistant ¿Qué temperatura hace en el salón y apaga la luz del pasillo?
/fetch-web Resume este artículo: https://...
```

No tienes que memorizar nombres internos de subherramientas: al escribir `/nextcloud`, `llmctl` da acceso al modelo a todas las herramientas de Nextcloud y **el propio modelo decide cuáles necesita ejecutar** para responderte.

---

## 5. Solución rápida a errores comunes de MCP

Cuando un conector falla, `llmctl` te muestra directamente el comando para solucionarlo. Resumen rápido:

| Error | Solución |
| :--- | :--- |
| `No se pudo arrancar el comando MCP 'uvx'` | Instala **uv** (incluye `uvx`): `curl -LsSf https://astral.sh/uv/install.sh \| sh` (Windows: `irm https://astral.sh/uv/install.ps1 \| iex`), abre nueva terminal y ejecuta `llmctl restart`. |
| `No se pudo arrancar el comando MCP 'npx'` | Instala **Node.js**: Fedora `sudo dnf install nodejs`, Ubuntu `sudo apt install nodejs npm`, macOS `brew install node`, Windows `winget install OpenJS.NodeJS.LTS`, y ejecuta `llmctl restart`. |
| `HTTP 401 / 403` en MCP HTTP | Añade la cabecera `Authorization=Bearer TU_TOKEN` al configurar el servidor MCP o comprueba que tu token no haya caducado. |
| `Connection refused` | Comprueba que el servicio (Nextcloud MCP, Home Assistant, Paperless-ngx) está encendido y accesible desde el equipo donde corre `llmctl`. |
