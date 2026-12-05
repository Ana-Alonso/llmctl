"""Actionable troubleshooting hints for common runtime, MCP, network, and model errors."""

from __future__ import annotations

import platform

from llmctl.i18n import tr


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
            "(ej: http://192.168.1.50:8000/mcp) y añade el Bearer Token si lo requiere.",
            "How to fix: that URL serves a regular HTML web app, not a JSON-RPC MCP endpoint.\n"
            "  • For Nextcloud: use the 'Nextcloud' catalog card (connects directly via "
            "'uvx nextcloud-mcp-server' with your URL, username, and App Password).\n"
            "  • For other HTTP services: enter the dedicated MCP endpoint URL "
            "(e.g. http://192.168.1.50:8000/mcp) and add a Bearer token if required.",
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
            "local o de Tailscale (ej: http://192.168.1.20:8000/mcp).",
            "How to fix: hostname could not be resolved. Try using its local LAN or Tailscale IP "
            "(e.g. http://192.168.1.20:8000/mcp).",
        )

    return ""


def format_error_with_hint(message: str, *, context: str = "") -> str:
    """Append an actionable troubleshooting hint to *message* if one matches."""
    clean = str(message or "").strip()
    if not clean or "cómo solucionarlo:" in clean.lower() or "how to fix:" in clean.lower():
        return clean
    hint = diagnose_error(clean, context=context)
    return f"{clean}\n\n{hint}" if hint else clean
