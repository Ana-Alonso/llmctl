"""Actionable troubleshooting hints for common runtime, MCP, network, and model errors."""

from __future__ import annotations

import json
import platform
import re

from llmctl.i18n import tr

_HTTP_PREFIX_RE = re.compile(r"^HTTP\s+\d{3}\s*:\s*", re.IGNORECASE)
_EMBEDDED_HTTP_JSON_RE = re.compile(r"HTTP\s+\d{3}\s*:\s*(\{.*\})\s*$", re.IGNORECASE | re.DOTALL)
_CTX_OVERFLOW_MSG_RE = re.compile(
    r"request\s*\((\d+)\s*tokens?\)\s*exceeds\s*(?:the\s*)?available\s*context\s*size\s*\((\d+)\s*tokens?\)",
    re.IGNORECASE,
)
_ERRNO_RE = re.compile(r"\[Errno\s+\d+\]\s*", re.IGNORECASE)
_URL_CONN_RE = re.compile(
    r"^(?:Error de conexión con|Connection error (?:to|with))\s+https?://\S+\s*:\s*",
    re.IGNORECASE,
)


def _unwrap_error_envelope(text: str) -> str:
    """Extract clean message from raw JSON error envelopes (even after prefixes)."""
    clean = text.strip()
    m_emb = _EMBEDDED_HTTP_JSON_RE.search(clean)
    candidate = m_emb.group(1).strip() if m_emb else _HTTP_PREFIX_RE.sub("", clean).strip()
    if candidate.startswith("{") and candidate.endswith("}"):
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                err = obj.get("error")
                if isinstance(err, dict) and err.get("message"):
                    return str(err["message"]).strip()
                if isinstance(err, str) and err.strip():
                    return err.strip()
                if obj.get("message"):
                    return str(obj["message"]).strip()
                if obj.get("detail"):
                    return str(obj["detail"]).strip()
        except json.JSONDecodeError:
            pass
    return _HTTP_PREFIX_RE.sub("", clean).strip()


def simplify_error_message(raw: str) -> str:
    """Extract a short, clean, human-readable error message suitable for UI banners/toasts."""
    text = str(raw or "").strip()
    if not text:
        return tr("Ha ocurrido un error inesperado.", "An unexpected error occurred.")

    # Drop multi-line troubleshooting appendices for clean UI presentation
    for marker in ("\n\nCómo solucionarlo:", "\n\nHow to fix:"):
        idx = text.find(marker)
        if idx > 0:
            text = text[:idx].strip()

    # Strip bold markdown wrappers around prefixes & unwrap HTTP/JSON error envelopes
    text = re.sub(r"^\*{1,2}Error ejecutando tarea:\*{0,2}\s*", "", text, flags=re.IGNORECASE)
    text = _unwrap_error_envelope(text)

    m_ctx = _CTX_OVERFLOW_MSG_RE.search(text)
    if m_ctx:
        req_t, avail_t = m_ctx.group(1), m_ctx.group(2)
        return tr(
            "La petición ({req} tokens) supera la ventana de contexto del modelo ({avail} tokens). "
            "Sube ctx-size en Ajustes → Modelos o usa un modelo con mayor contexto.",
            "Request ({req} tokens) exceeds the model context window ({avail} tokens). "
            "Increase ctx-size in Settings → Models or pick a larger-context model.",
            req=req_t,
            avail=avail_t,
        )

    low = text.lower()
    if "exceed_context_size" in low or "exceeds the available context" in low:
        return tr(
            "La petición supera el tamaño de contexto configurado para este modelo. "
            "Sube ctx-size en Ajustes → Modelos o reduce el texto/herramientas.",
            "The request exceeds this model's configured context size. "
            "Increase ctx-size in Settings → Models or shorten the prompt/tools.",
        )
    if "loading model" in low:
        return tr(
            "El modelo aún se está cargando en memoria. Espera unos segundos e inténtalo de nuevo.",
            "The model is still loading into memory. Wait a few seconds and try again.",
        )
    if "model limit reached" in low:
        return tr(
            "Límite de modelos en memoria alcanzado. Libera el modelo actual o espera un momento.",
            "Loaded model limit reached. Free the current model or try again in a moment.",
        )
    if "connection refused" in low or "errno 111" in low or "winerror 10061" in low:
        return tr(
            "No se pudo conectar con el servidor. Comprueba que esté iniciado.",
            "Could not connect to the server. Check that it is running.",
        )
    if "timed out" in low or "timeout" in low:
        return tr(
            "El servidor tardó demasiado en responder.",
            "The server took too long to respond.",
        )
    if "out of memory" in low or "cuda_error_out_of_memory" in low:
        return tr(
            "No hay suficiente memoria VRAM disponible para cargar este modelo.",
            "Not enough VRAM available to load this model.",
        )

    # Strip verbose internal URLs / errno tags and keep only the first concise line
    text = _URL_CONN_RE.sub("", text).strip()
    text = _ERRNO_RE.sub("", text).strip()
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), text)
    if len(first_line) > 220:
        first_line = first_line[:217].rstrip() + "..."
    return first_line


def _install_cmd_for_binary(binary: str) -> str:
    """Return a copy-pasteable install command tailored to the current OS."""
    sys_name = platform.system().lower()
    b = binary.strip().lower()

    if b in {"uvx", "uv"}:
        if sys_name == "windows":
            return (
                'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
            )
        if sys_name == "darwin":
            return "brew install uv   # o: curl -LsSf https://astral.sh/uv/install.sh | sh"
        return "curl -LsSf https://astral.sh/uv/install.sh | sh"

    if b in {"npx", "node", "npm"}:
        if sys_name == "windows":
            return "winget install OpenJS.NodeJS.LTS"
        if sys_name == "darwin":
            return "brew install node"
        return "sudo dnf install nodejs   # Debian/Ubuntu: sudo apt install nodejs npm"

    if b in {"llama-server", "llama-server.exe"}:
        return "llmctl server install"

    if b == "ssh":
        if sys_name == "windows":
            return "Add-WindowsCapability -Online -Name OpenSSH.Client~~~~0.0.1.0"
        if sys_name == "darwin":
            return "xcode-select --install"
        return "sudo dnf install openssh-clients   # Debian/Ubuntu: sudo apt install openssh-client"

    return ""


def suggest_fix_for_missing_command(command: str) -> str:
    """Build a clear, user-friendly fix message when an executable is missing from PATH."""
    clean = command.strip().split()[0] if command.strip() else ""
    install_cmd = _install_cmd_for_binary(clean)
    if clean.lower() in {"uvx", "uv"}:
        return tr(
            f"Cómo solucionarlo: instala 'uv' (incluye 'uvx') ejecutando:\n"
            f"  {install_cmd}\n"
            "Después abre una terminal nueva y reinicia el servicio con: llmctl restart",
            f"How to fix: install 'uv' (which includes 'uvx') by running:\n"
            f"  {install_cmd}\n"
            "Then open a new terminal and restart the service with: llmctl restart",
        )
    if clean.lower() in {"npx", "node", "npm"}:
        return tr(
            f"Cómo solucionarlo: instala Node.js (incluye 'npx') ejecutando:\n"
            f"  {install_cmd}\n"
            "Después abre una terminal nueva y reinicia el servicio con: llmctl restart",
            f"How to fix: install Node.js (which includes 'npx') by running:\n"
            f"  {install_cmd}\n"
            "Then open a new terminal and restart the service with: llmctl restart",
        )
    if install_cmd:
        return tr(
            f"Cómo solucionarlo: instala '{clean}' ejecutando:\n  {install_cmd}",
            f"How to fix: install '{clean}' by running:\n  {install_cmd}",
        )
    return tr(
        f"Cómo solucionarlo: instala '{clean}' y asegúrate de que esté en tu PATH "
        "(luego reinicia con 'llmctl restart').",
        f"How to fix: install '{clean}' and make sure it is available in your PATH "
        "(then run 'llmctl restart').",
    )


def diagnose_error(message: str, *, context: str = "") -> str:
    """Return a concise, actionable troubleshooting hint for a raw error string (or '')."""
    raw = str(message or "").strip()
    low = raw.lower()
    if not low:
        return ""

    # Missing executable (uvx, npx, node, ssh, llama-server)
    if (
        "no such file or directory" in low
        or "cannot find the file" in low
        or "not found" in low
        or "no se encontró" in low
    ):
        for bin_name in ("uvx", "uv", "npx", "node", "npm", "llama-server", "ssh"):
            if f"'{bin_name}'" in low or f'"{bin_name}"' in low or f" {bin_name}" in low:
                return suggest_fix_for_missing_command(bin_name)

    # Connection refused / unreachable server
    if "connection refused" in low or "errno 111" in low or "failed to establish" in low:
        if context == "mcp" or "/mcp" in low:
            return tr(
                "Cómo solucionarlo: comprueba que el servidor MCP remoto esté encendido, "
                "que la IP/puerto sean accesibles desde este equipo y que el firewall permita "
                "el puerto.",
                "How to fix: verify the remote MCP server is running, reachable from this host, "
                "and allowed by your firewall.",
            )
        return tr(
            "Cómo solucionarlo: el servidor llama-server no responde. Ejecuta 'llmctl status' "
            "para comprobarlo o 'llmctl on' para arrancarlo.",
            "How to fix: llama-server is not responding. Run 'llmctl status' to check it or "
            "'llmctl on' to start it.",
        )

    # HTML web page / invalid JSON-RPC returned by HTTP MCP URL
    if (
        "página web html" in low
        or "html web page" in low
        or "json-rpc inválida" in low
        or "invalid json-rpc" in low
    ):
        return tr(
            "Cómo solucionarlo: esa URL corresponde a una aplicación web normal (HTML), no a un "
            "endpoint MCP JSON-RPC.\n"
            "  • Para Nextcloud: usa la tarjeta «Nextcloud» del catálogo (conecta directo vía "
            "'uvx nextcloud-mcp-server' con tu URL, usuario y App Password).\n"
            "  • Para otros servicios HTTP: introduce la ruta exacta del servidor MCP "
            "(ej: http://<ip-servidor>:8000/mcp) y añade el Bearer Token si lo requiere.",
            "How to fix: that URL serves a regular HTML web app, not a JSON-RPC MCP endpoint.\n"
            "  • For Nextcloud: use the 'Nextcloud' catalog card (connects directly via "
            "'uvx nextcloud-mcp-server' with your URL, username, and App Password).\n"
            "  • For other HTTP services: enter the dedicated MCP endpoint URL "
            "(e.g. http://<server-ip>:8000/mcp) and add a Bearer token if required.",
        )

    # Auth errors (401 / 403)
    if "http 401" in low or "http 403" in low or "unauthorized" in low or "forbidden" in low:
        if context == "mcp":
            return tr(
                "Cómo solucionarlo: este servidor MCP requiere autenticación. Añade la cabecera "
                "'Authorization=Bearer TU_TOKEN' o revisa que el token no haya caducado.",
                "How to fix: this MCP server requires authentication. Add an "
                "'Authorization=Bearer YOUR_TOKEN' header or verify your token.",
            )
        return tr(
            "Cómo solucionarlo: revisa tu contraseña/API key o inicia sesión de nuevo.",
            "How to fix: check your password/API key or sign in again.",
        )

    # Context size overflow (llama-server exceed_context_size_error)
    if (
        "exceed_context_size" in low
        or "exceeds the available context" in low
        or "supera la ventana de contexto" in low
    ):
        return tr(
            "Cómo solucionarlo: sube la ventana de contexto del modelo con "
            "'llmctl set <alias> ctx-size 16384' (o 'llmctl tune <alias>' / Ajustes → Modelos) "
            "y recarga el modelo, o reduce los conectores MCP activos.",
            "How to fix: increase the model context window with "
            "'llmctl set <alias> ctx-size 16384' (or 'llmctl tune <alias>' / Settings → Models) "
            "and reload the model, or disable unused MCP connectors.",
        )

    # Model limit reached (llama-server --models-max)
    if "model limit reached" in low:
        return tr(
            "Cómo solucionarlo: llama-server tiene configurado un máximo de modelos simultáneos "
            "en VRAM (por defecto models_max=1). Libera el modelo actual con 'llmctl unload --all' "
            "o aumenta el límite con 'llmctl config set models_max 2' y 'llmctl restart'.",
            "How to fix: llama-server enforces a local simultaneous loaded-model cap "
            "(default models_max=1). Free the current model with 'llmctl unload --all' "
            "or raise the limit via 'llmctl config set models_max 2' and 'llmctl restart'.",
        )

    # Context window overflow
    if "exceeds the available context" in low or "context size" in low or "n_ctx" in low:
        return tr(
            "Cómo solucionarlo: aumenta el contexto del modelo con "
            "'llmctl set <alias> ctx-size=32768' o 'llmctl tune <alias> --apply'.",
            "How to fix: increase the model context window with "
            "'llmctl set <alias> ctx-size=32768' or 'llmctl tune <alias> --apply'.",
        )

    # VRAM / Out of memory
    if "out of memory" in low or "cuda_error_out_of_memory" in low or "oom" in low:
        return tr(
            "Cómo solucionarlo: libera memoria con 'llmctl unload --all', ajusta el preset con "
            "'llmctl tune <alias> --apply' o prueba una cuantización más ligera con 'llmctl get'.",
            "How to fix: free VRAM with 'llmctl unload --all', optimize the preset with "
            "'llmctl tune <alias> --apply', or try a smaller quantization via 'llmctl get'.",
        )

    # Timeouts
    if "timed out" in low or "timeout" in low:
        if context == "mcp":
            return tr(
                "Cómo solucionarlo: el servidor MCP tardó demasiado en responder. La primera vez "
                "con 'npx'/'uvx' puede tardar mientras descarga el paquete; prueba a reconectar "
                "en unos segundos o comprueba tu conexión.",
                "How to fix: the MCP server timed out. First-time 'npx'/'uvx' launches may take "
                "longer while downloading packages; try reconnecting in a few seconds.",
            )
        return tr(
            "Cómo solucionarlo: el modelo tardó demasiado en responder (puede estar cargando en "
            "VRAM). Comprueba el estado con 'llmctl ps' o 'llmctl logs'.",
            "How to fix: the model timed out (it may still be loading into VRAM). Check "
            "'llmctl ps' or 'llmctl logs'.",
        )

    # DNS / host resolution
    if "name or service not known" in low or "getaddrinfo failed" in low or "nodename" in low:
        return tr(
            "Cómo solucionarlo: no se pudo resolver el nombre del servidor. Prueba usando su IP "
            "local o de Tailscale (ej: http://<ip-servidor>:8000/mcp).",
            "How to fix: hostname could not be resolved. Try using its local LAN or Tailscale IP "
            "(e.g. http://<server-ip>:8000/mcp).",
        )

    return ""


def format_error_with_hint(message: str, *, context: str = "") -> str:
    """Append an actionable troubleshooting hint to *message* if one matches."""
    clean = str(message or "").strip()
    if not clean or "cómo solucionarlo:" in clean.lower() or "how to fix:" in clean.lower():
        return clean
    hint = diagnose_error(clean, context=context)
    return f"{clean}\n\n{hint}" if hint else clean
