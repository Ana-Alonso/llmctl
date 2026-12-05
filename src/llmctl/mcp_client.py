"""Zero-dependency Model Context Protocol (MCP) client supporting Stdio & HTTP JSON-RPC 2.0."""

from __future__ import annotations

import contextlib
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from llmctl import __version__
from llmctl.config import AppConfig, _restrict_file_permissions
from llmctl.http_client import default_headers, validate_http_url
from llmctl.i18n import tr
from llmctl.troubleshoot import format_error_with_hint, suggest_fix_for_missing_command

MCP_PROTOCOL_VERSION = "2024-11-05"
_SAFE_TOOL_RE = re.compile(r"[^A-Za-z0-9_-]+")

POPULAR_MCP_CATALOG: list[dict[str, Any]] = [
    {
        "id": "fetch",
        "name": "Fetch Web",
        "category": "Web",
        "description": (
            "Lee artículos y páginas web convirtiéndolos en Markdown limpio para el modelo."
        ),
        "transport": "stdio",
        "command": "uvx",
        "args": ["mcp-server-fetch"],
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
    },
    {
        "id": "brave-search",
        "name": "Brave Search",
        "category": "Web",
        "description": "Búsqueda web y local rápida mediante la API de Brave Search.",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-brave-search"],
        "requires_input": True,
        "input_kind": "env",
        "input_label": "Brave API Key",
        "input_placeholder": "BSA...",
        "env_key": "BRAVE_API_KEY",
    },
    {
        "id": "obsidian",
        "name": "Obsidian Vault",
        "category": "Notas",
        "description": (
            "Lee, busca y consulta notas Markdown en tus bóvedas de Obsidian. "
            "Puedes conectar varias bóvedas con distinto nombre o varias rutas."
        ),
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "mcp-obsidian"],
        "requires_input": True,
        "allow_multiple": True,
        "input_kind": "arg",
        "input_label": "Ruta de tu Vault de Obsidian",
        "input_placeholder": "/home/usuario/Obsidian",
        "env_key": "",
        "fields": [
            {
                "key": "name_suffix",
                "label": "Etiqueta opcional (ej: Personal, Trabajo)",
                "placeholder": "Etiqueta opcional (ej: Personal, Trabajo)",
                "kind": "name_suffix",
                "required": False,
                "secret": False,
            },
            {
                "key": "path",
                "label": "Ruta de tu Vault de Obsidian",
                "placeholder": "/home/usuario/Obsidian",
                "kind": "arg",
                "required": True,
                "secret": False,
            },
        ],
    },
    {
        "id": "notion",
        "name": "Notion",
        "category": "Notas",
        "description": "Consulta y organiza tus páginas, apuntes y bases de datos en Notion.",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@notionhq/notion-mcp-server"],
        "requires_input": True,
        "input_kind": "env",
        "input_label": "Notion Integration Token",
        "input_placeholder": "ntn_...",
        "env_key": "NOTION_TOKEN",
    },
    {
        "id": "todoist",
        "name": "Todoist",
        "category": "Productividad",
        "description": "Consulta, crea y completa tus tareas y recordatorios diarios en Todoist.",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@abhiz123/todoist-mcp-server"],
        "requires_input": True,
        "input_kind": "env",
        "input_label": "Todoist API Token",
        "input_placeholder": "Token de integraciones de Todoist",
        "env_key": "TODOIST_API_TOKEN",
    },
    {
        "id": "memory",
        "name": "Memory Graph",
        "category": "Productividad",
        "description": (
            "Grafo de conocimiento persistente para conectar ideas, personas y proyectos."
        ),
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-memory"],
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
    },
    {
        "id": "filesystem",
        "name": "Filesystem",
        "category": "Archivos",
        "description": (
            "Autoriza una o varias carpetas persistentes (separadas por coma o salto de línea). "
            "Para contexto puntual en el chat, usa también @ directamente."
        ),
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem"],
        "requires_input": True,
        "allow_multiple": True,
        "multi_path": True,
        "input_kind": "arg",
        "input_label": "Carpetas permitidas",
        "input_placeholder": "/home/usuario/Documentos, /home/usuario/Notas",
        "env_key": "",
        "fields": [
            {
                "key": "name_suffix",
                "label": "Etiqueta opcional (ej: Documentos, Código)",
                "placeholder": "Etiqueta opcional (ej: Documentos, Código)",
                "kind": "name_suffix",
                "required": False,
                "secret": False,
            },
            {
                "key": "paths",
                "label": "Rutas permitidas (una o varias separadas por coma)",
                "placeholder": "/home/usuario/Documentos, /home/usuario/Notas",
                "kind": "multi_arg",
                "required": True,
                "secret": False,
            },
        ],
    },
    {
        "id": "nextcloud",
        "name": "Nextcloud",
        "category": "Homelab",
        "description": (
            "Conecta directo a tu Nextcloud (calendario, tareas, contactos, notas y archivos) "
            "con URL + usuario + App Password vía uvx."
        ),
        "transport": "stdio",
        "command": "uvx",
        "args": ["--quiet", "nextcloud-mcp-server", "run", "--transport", "stdio", "--no-oauth"],
        "url": "",
        "requires_input": True,
        "input_kind": "env",
        "input_label": "URL de tu Nextcloud",
        "input_placeholder": "https://tu-nextcloud.ejemplo/nextcloud",
        "env_key": "NEXTCLOUD_HOST",
        "fields": [
            {
                "key": "NEXTCLOUD_HOST",
                "label": "URL de tu Nextcloud",
                "placeholder": "https://tu-nextcloud.ejemplo/nextcloud",
                "kind": "env",
                "required": True,
                "secret": False,
            },
            {
                "key": "NEXTCLOUD_USERNAME",
                "label": "Usuario de Nextcloud",
                "placeholder": "usuario",
                "kind": "env",
                "required": True,
                "secret": False,
            },
            {
                "key": "NEXTCLOUD_PASSWORD",
                "label": "Contraseña de aplicación (App Password)",
                "placeholder": "xxxx-xxxx-xxxx-xxxx",
                "kind": "env",
                "required": True,
                "secret": True,
            },
        ],
    },
    {
        "id": "home-assistant",
        "name": "Home Assistant",
        "category": "Homelab",
        "description": "Consulta sensores y controla la domótica de tu homelab vía MCP HTTP.",
        "transport": "http",
        "command": "",
        "args": [],
        "url": "http://homeassistant.local:8123/mcp_server/sse",
        "requires_input": True,
        "input_kind": "url",
        "input_label": "URL MCP de Home Assistant",
        "input_placeholder": "http://192.168.1.50:8123/mcp_server/sse",
        "env_key": "",
        "fields": [
            {
                "key": "url",
                "label": "URL MCP de Home Assistant",
                "placeholder": "http://192.168.1.50:8123/mcp_server/sse",
                "kind": "url",
                "required": True,
                "secret": False,
            },
            {
                "key": "Authorization",
                "label": "Long-Lived Access Token (opcional)",
                "placeholder": "tu-token-home-assistant",
                "kind": "bearer",
                "required": False,
                "secret": True,
            },
        ],
    },
    {
        "id": "paperless-ngx",
        "name": "Paperless-ngx",
        "category": "Homelab",
        "description": (
            "Busca, consulta y resume facturas y documentos escaneados de tu Paperless-ngx."
        ),
        "transport": "http",
        "command": "",
        "args": [],
        "url": "http://paperless.local:8000/mcp",
        "requires_input": True,
        "input_kind": "url",
        "input_label": "URL MCP de Paperless-ngx",
        "input_placeholder": "http://192.168.1.50:8010/mcp",
        "env_key": "",
        "fields": [
            {
                "key": "url",
                "label": "URL MCP de Paperless-ngx",
                "placeholder": "http://192.168.1.50:8010/mcp",
                "kind": "url",
                "required": True,
                "secret": False,
            },
            {
                "key": "Authorization",
                "label": "Bearer Token (opcional)",
                "placeholder": "tu-token-paperless",
                "kind": "bearer",
                "required": False,
                "secret": True,
            },
        ],
    },
]


def slugify_mcp_name(name: str) -> str:
    """Return a clean lowercase slash-command slug for an MCP server name."""
    cleaned = _SAFE_TOOL_RE.sub("-", name.strip().lower()).strip("-")
    return cleaned or "mcp"


def list_popular_mcp_catalog() -> list[dict[str, object]]:
    """Return curated personal/productivity/homelab MCP presets with runtime availability."""
    out: list[dict[str, object]] = []
    for item in POPULAR_MCP_CATALOG:
        transport = str(item.get("transport") or "stdio")
        cmd = str(item.get("command") or "")
        out.append(
            {
                **item,
                "slug": slugify_mcp_name(str(item.get("name") or "")),
                "runtime_available": True
                if transport == "http"
                else bool(cmd and shutil.which(cmd)),
            }
        )
    return out


class McpError(RuntimeError):
    """Raised when an MCP handshake, tool discovery, or tool execution fails."""


class McpDuplicateError(ValueError):
    """Raised when attempting to add an MCP server with a name that already exists."""


@dataclass
class McpServerConfig:
    """Persisted configuration and discovered tool cache for one MCP server."""

    id: str
    name: str
    transport: Literal["stdio", "http"] = "stdio"
    command: str = ""
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    enabled: bool = True
    cached_tools: list[dict[str, Any]] = field(default_factory=list)
    last_status: str = "idle"
    last_error: str = ""

    def to_storage_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_public_dict(self) -> dict[str, object]:
        """Return a UI-safe summary that never leaks secret env or header values."""
        return {
            "id": self.id,
            "name": self.name,
            "slug": slugify_mcp_name(self.name),
            "transport": self.transport,
            "command": self.command,
            "args": list(self.args),
            "env_keys": sorted(self.env.keys()),
            "url": self.url,
            "header_keys": sorted(self.headers.keys()),
            "enabled": self.enabled,
            "tools": [
                {
                    "name": str(t.get("name") or ""),
                    "description": str(t.get("description") or ""),
                }
                for t in self.cached_tools
                if isinstance(t, dict)
            ],
            "tool_count": len(self.cached_tools),
            "last_status": self.last_status,
            "last_error": self.last_error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> McpServerConfig:
        transport_raw = str(data.get("transport") or "stdio").strip().lower()
        transport: Literal["stdio", "http"] = "http" if transport_raw == "http" else "stdio"
        raw_args = data.get("args")
        args = [str(a) for a in raw_args] if isinstance(raw_args, list) else []
        raw_env = data.get("env")
        env = {str(k): str(v) for k, v in raw_env.items()} if isinstance(raw_env, dict) else {}
        raw_hdrs = data.get("headers")
        headers = (
            {str(k): str(v) for k, v in raw_hdrs.items()} if isinstance(raw_hdrs, dict) else {}
        )
        raw_tools = data.get("cached_tools")
        tools = [t for t in raw_tools if isinstance(t, dict)] if isinstance(raw_tools, list) else []
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:10]),
            name=str(data.get("name") or "MCP Server").strip(),
            transport=transport,
            command=str(data.get("command") or "").strip(),
            args=args,
            env=env,
            url=str(data.get("url") or "").strip(),
            headers=headers,
            enabled=bool(data.get("enabled", True)),
            cached_tools=tools,
            last_status=str(data.get("last_status") or "idle"),
            last_error=str(data.get("last_error") or ""),
        )


def mcp_config_path(config: AppConfig) -> Path:
    return config.config_file.parent / "mcps.json"


def load_mcp_servers(config: AppConfig) -> list[McpServerConfig]:
    """Read all configured MCP servers from `<config_dir>/mcps.json`."""
    path = mcp_config_path(config)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = raw.get("servers", []) if isinstance(raw, dict) else []
    return [McpServerConfig.from_dict(it) for it in items if isinstance(it, dict)]


def _save_all_mcp_servers(config: AppConfig, servers: Sequence[McpServerConfig]) -> None:
    path = mcp_config_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    payload = {"servers": [s.to_storage_dict() for s in servers]}
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _restrict_file_permissions(tmp)
    os.replace(tmp, path)


def save_mcp_server(config: AppConfig, server: McpServerConfig) -> McpServerConfig:
    """Insert or update an MCP server configuration atomically."""
    if not server.name.strip():
        raise ValueError(tr("El nombre del MCP es obligatorio.", "MCP server name is required."))
    if server.transport == "stdio" and not server.command.strip():
        raise ValueError(
            tr("El comando es obligatorio para MCP Stdio.", "Command is required for Stdio MCP.")
        )
    if server.transport == "http":
        validate_http_url(server.url)

    servers = load_mcp_servers(config)
    new_slug = slugify_mcp_name(server.name)
    for existing in servers:
        if existing.id != server.id and (
            existing.name.strip().lower() == server.name.strip().lower()
            or slugify_mcp_name(existing.name) == new_slug
        ):
            raise McpDuplicateError(
                tr(
                    "Ya existe un conector MCP llamado «{name}».",
                    "An MCP connector named '{name}' already exists.",
                    name=existing.name,
                )
            )
    updated = False
    for idx, existing in enumerate(servers):
        if existing.id == server.id:
            # Preserve secrets if empty dicts passed during toggle/edit
            if not server.headers and existing.headers:
                server.headers = dict(existing.headers)
            if not server.env and existing.env:
                server.env = dict(existing.env)
            servers[idx] = server
            updated = True
            break
    if not updated:
        servers.append(server)
    _save_all_mcp_servers(config, servers)
    return server


def delete_mcp_server(config: AppConfig, server_id: str) -> bool:
    servers = load_mcp_servers(config)
    filtered = [s for s in servers if s.id != server_id]
    if len(filtered) == len(servers):
        return False
    _save_all_mcp_servers(config, filtered)
    return True


def clear_mcp_servers(config: AppConfig) -> int:
    """Remove all configured MCP servers from `mcp_servers.json`."""
    servers = load_mcp_servers(config)
    count = len(servers)
    path = mcp_config_path(config)
    if path.is_file():
        path.unlink(missing_ok=True)
    return count


def toggle_mcp_server(config: AppConfig, server_id: str, enabled: bool) -> McpServerConfig | None:
    servers = load_mcp_servers(config)
    for srv in servers:
        if srv.id == server_id:
            srv.enabled = bool(enabled)
            _save_all_mcp_servers(config, servers)
            return srv
    return None


def split_multi_paths(raw: str | Sequence[str]) -> list[str]:
    """Split a string (newline/comma/semicolon separated) or sequence into clean non-empty paths."""
    parts = re.split(r"[\r\n,;]+", raw) if isinstance(raw, str) else [str(p) for p in raw]
    seen: set[str] = set()
    out: list[str] = []
    for part in parts:
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


def add_mcp_paths(
    config: AppConfig, server_id: str, new_paths: str | Sequence[str]
) -> McpServerConfig | None:
    """Append one or more directory paths to an existing Stdio MCP server's args list."""
    paths = split_multi_paths(new_paths)
    if not paths:
        raise ValueError(tr("Indica al menos una ruta válida.", "Provide at least one valid path."))
    servers = load_mcp_servers(config)
    for srv in servers:
        if srv.id == server_id:
            if srv.transport != "stdio":
                raise ValueError(
                    tr(
                        "Solo se pueden añadir rutas adicionales a conectores MCP Stdio.",
                        "Additional paths can only be appended to Stdio MCP connectors.",
                    )
                )
            existing = set(srv.args)
            for p in paths:
                if p not in existing:
                    srv.args.append(p)
                    existing.add(p)
            _save_all_mcp_servers(config, servers)
            return srv
    return None


def _parse_jsonrpc_http_body(raw_text: str) -> dict[str, Any]:
    stripped = raw_text.strip()
    if not stripped:
        return {}
    head = stripped[:200].lower()
    if "<!doctype" in head or "<html" in head:
        raise McpError(
            tr(
                "La URL devolvió una página web HTML en lugar de un servidor MCP JSON-RPC.",
                "The URL returned an HTML web page instead of a JSON-RPC MCP endpoint.",
            )
        )
    if stripped.startswith("{"):
        parsed = json.loads(stripped)
        return parsed if isinstance(parsed, dict) else {}
    # Streamable HTTP MCP may wrap JSON-RPC responses in SSE `data: {...}` lines
    for line in reversed(stripped.splitlines()):
        ln = line.strip()
        if ln.startswith("data:"):
            body = ln[5:].strip()
            if body.startswith("{"):
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    return parsed
    raise McpError(
        tr(
            "Respuesta JSON-RPC inválida desde servidor HTTP MCP.",
            "Invalid JSON-RPC response from HTTP MCP server.",
        )
    )


def _http_mcp_session(
    server: McpServerConfig,
    actions: list[tuple[str, dict[str, Any]]],
    *,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    url = validate_http_url(server.url)
    session_id = ""
    results: list[dict[str, Any]] = []

    def _post(payload: dict[str, Any], expect_reply: bool = True) -> dict[str, Any]:
        nonlocal session_id
        hdrs = default_headers(
            extra={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                **server.headers,
            }
        )
        if session_id:
            hdrs["Mcp-Session-Id"] = session_id
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=hdrs, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                sid = resp.headers.get("Mcp-Session-Id") if hasattr(resp, "headers") else None
                if sid:
                    session_id = str(sid).strip()
                raw = resp.read().decode("utf-8", errors="replace")
                return _parse_jsonrpc_http_body(raw) if expect_reply else {}
        except urllib.error.HTTPError as exc:
            body = ""
            with contextlib.suppress(Exception):
                body = exc.read().decode("utf-8", errors="replace")
            raise McpError(f"HTTP {exc.code}: {body or exc.reason}") from exc
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise McpError(str(exc)) from exc

    init_resp = _post(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "llmctl", "version": __version__},
            },
        }
    )
    if "error" in init_resp:
        raise McpError(str(init_resp["error"]))
    with contextlib.suppress(McpError):
        _post({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect_reply=False)

    for idx, (method, params) in enumerate(actions, start=2):
        reply = _post({"jsonrpc": "2.0", "id": idx, "method": method, "params": params})
        if "error" in reply:
            raise McpError(str(reply["error"]))
        results.append(reply.get("result", {}) if isinstance(reply.get("result"), dict) else {})
    return results


def _stdio_mcp_session(
    server: McpServerConfig,
    actions: list[tuple[str, dict[str, Any]]],
    *,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    argv = [server.command, *server.args]
    child_env = dict(os.environ)
    child_env.update(server.env)
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=child_env,
        )
    except OSError as exc:
        base_msg = tr(
            "No se pudo arrancar el comando MCP '{cmd}': {err}",
            "Could not start MCP command '{cmd}': {err}",
            cmd=server.command,
            err=exc,
        )
        hint = suggest_fix_for_missing_command(server.command)
        raise McpError(f"{base_msg}\n\n{hint}") from exc

    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    out_q: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def _reader() -> None:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            text = raw_line.decode("utf-8", errors="replace").strip()
            if not text or not text.startswith("{"):
                continue
            try:
                msg = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict):
                out_q.put(msg)
        out_q.put(None)

    threading.Thread(target=_reader, daemon=True).start()

    def _send(payload: dict[str, Any]) -> None:
        assert proc.stdin is not None
        proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
        proc.stdin.flush()

    def _wait_id(req_id: int) -> dict[str, Any]:
        deadline = timeout
        while True:
            try:
                msg = out_q.get(timeout=deadline)
            except queue.Empty as exc:
                raise McpError(
                    tr(
                        "Timeout esperando respuesta MCP ({s}s).",
                        "Timed out waiting for MCP response ({s}s).",
                        s=int(timeout),
                    )
                ) from exc
            if msg is None:
                err_txt = (
                    proc.stderr.read().decode("utf-8", errors="replace").strip()
                    if proc.stderr is not None
                    else ""
                )
                raise McpError(err_txt or "El proceso MCP cerró stdout inesperadamente.")
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise McpError(str(msg["error"]))
                res = msg.get("result")
                return res if isinstance(res, dict) else {}

    results: list[dict[str, Any]] = []
    try:
        _send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "llmctl", "version": __version__},
                },
            }
        )
        _wait_id(1)
        _send({"jsonrpc": "2.0", "method": "notifications/initialized"})

        for idx, (method, params) in enumerate(actions, start=2):
            _send({"jsonrpc": "2.0", "id": idx, "method": method, "params": params})
            results.append(_wait_id(idx))
    finally:
        with contextlib.suppress(OSError):
            proc.stdin.close()
        with contextlib.suppress(OSError):
            proc.terminate()
            proc.wait(timeout=3.0)
    return results


def _run_mcp_actions(
    server: McpServerConfig,
    actions: list[tuple[str, dict[str, Any]]],
    *,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    if server.transport == "http":
        return _http_mcp_session(server, actions, timeout=timeout)
    return _stdio_mcp_session(server, actions, timeout=timeout)


def test_and_discover_mcp(
    config: AppConfig, server_id: str, *, timeout: float = 45.0
) -> McpServerConfig:
    """Connect to *server_id*, list its tools, persist status/tools, and return updated config."""
    servers = load_mcp_servers(config)
    target = next((s for s in servers if s.id == server_id), None)
    if target is None:
        raise KeyError(f"MCP '{server_id}' no encontrado.")

    try:
        results = _run_mcp_actions(target, [("tools/list", {})], timeout=timeout)
        tools_raw = results[0].get("tools", []) if results else []
        target.cached_tools = (
            [t for t in tools_raw if isinstance(t, dict) and t.get("name")]
            if isinstance(tools_raw, list)
            else []
        )
        target.last_status = "connected"
        target.last_error = ""
    except (McpError, ValueError) as exc:
        target.last_status = "error"
        target.last_error = format_error_with_hint(str(exc), context="mcp")

    _save_all_mcp_servers(config, servers)
    return target


def call_mcp_tool(
    server: McpServerConfig,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    timeout: float = 25.0,
) -> str:
    """Execute one MCP tool call and return plain text content for the LLM."""
    results = _run_mcp_actions(
        server,
        [("tools/call", {"name": tool_name, "arguments": arguments})],
        timeout=timeout,
    )
    if not results:
        return ""
    res = results[0]
    content = res.get("content")
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
            elif isinstance(item, dict):
                parts.append(json.dumps(item, ensure_ascii=False))
        return "\n".join(p for p in parts if p).strip()
    return json.dumps(res, ensure_ascii=False)


def build_openai_tools_from_mcps(
    servers: Sequence[McpServerConfig],
) -> tuple[list[dict[str, Any]], dict[str, tuple[McpServerConfig, str]]]:
    """Convert enabled MCP cached tools into OpenAI tool definitions + dispatch table."""
    tool_defs: list[dict[str, Any]] = []
    dispatch: dict[str, tuple[McpServerConfig, str]] = {}

    for srv in servers:
        if not srv.enabled or not srv.cached_tools:
            continue
        safe_sid = _SAFE_TOOL_RE.sub("_", srv.id)[:18] or "srv"
        for tool in srv.cached_tools:
            raw_name = str(tool.get("name") or "").strip()
            if not raw_name:
                continue
            safe_tname = _SAFE_TOOL_RE.sub("_", raw_name)[:36]
            fn_name = f"mcp_{safe_sid}_{safe_tname}"
            params = tool.get("inputSchema")
            if not isinstance(params, dict):
                params = {"type": "object", "properties": {}}
            tool_defs.append(
                {
                    "type": "function",
                    "function": {
                        "name": fn_name,
                        "description": f"[{srv.name}] {tool.get('description') or raw_name}",
                        "parameters": params,
                    },
                }
            )
            dispatch[fn_name] = (srv, raw_name)
    return tool_defs, dispatch


def _count_enabled_tools(servers: Sequence[McpServerConfig]) -> int:
    """Count total enabled MCP tools across all servers."""
    count = 0
    for srv in servers:
        if srv.enabled and srv.cached_tools:
            n = len(
                [
                    t
                    for t in srv.cached_tools
                    if isinstance(t, dict) and str(t.get("name") or "").strip()
                ]
            )
            count += n
    return count


def select_lmcp_tools(
    servers: Sequence[McpServerConfig],
    user_message: str | None = None,
    *,
    top_k: int = 10,
) -> tuple[list[dict[str, Any]], dict[str, tuple[McpServerConfig, str]]]:
    """Select a subset of MCP tools using BM25/lexical similarity when there are many.

    - If total enabled tools <= *top_k*: return all tools (no filtering).
    - If user_message is provided and total > top_k: rank tools by overlap with
      the user message tokens and return the top-*k* most relevant.
    - Returns the same format as ``build_openai_tools_from_mcps``.
    """
    total = _count_enabled_tools(servers)
    if total <= top_k:
        return build_openai_tools_from_mcps(servers)

    # Build a token set from the user message for lexical matching
    if not user_message:
        return build_openai_tools_from_mcps(servers)

    user_toks = {w.lower() for w in re.findall(r"[A-Za-z0-9À-ÿ_]{2,}", user_message)}

    # Score each tool by token overlap in its name + description
    scored: list[tuple[int, dict[str, Any], tuple[McpServerConfig, str]]] = []
    for srv in servers:
        if not srv.enabled or not srv.cached_tools:
            continue
        for tool in srv.cached_tools:
            raw_name = str(tool.get("name") or "").strip()
            if not raw_name:
                continue
            tname_toks = {w.lower() for w in re.findall(r"[A-Za-z0-9À-ÿ_]{2,}", raw_name)}
            desc_toks = {
                w.lower()
                for w in re.findall(r"[A-Za-z0-9À-ÿ_]{2,}", str(tool.get("description") or ""))
            }
            overlap = len(user_toks & (tname_toks | desc_toks))
            if overlap > 0:
                scored.append((overlap, tool, (srv, raw_name)))

    # Sort by overlap descending, take top_k
    scored.sort(key=lambda x: x[0], reverse=True)
    top_tools = scored[:top_k]

    tool_defs: list[dict[str, Any]] = []
    dispatch: dict[str, tuple[McpServerConfig, str]] = {}
    for _, tool, (srv, raw_name) in top_tools:
        safe_tname = _SAFE_TOOL_RE.sub("_", raw_name)[:36]
        fn_name = f"mcp_{_SAFE_TOOL_RE.sub('_', srv.id)[:18] or 'srv'}_{safe_tname}"
        params = tool.get("inputSchema")
        if not isinstance(params, dict):
            params = {"type": "object", "properties": {}}
        tool_defs.append(
            {
                "type": "function",
                "function": {
                    "name": fn_name,
                    "description": f"[{srv.name}] {tool.get('description') or raw_name}",
                    "parameters": params,
                },
            }
        )
        dispatch[fn_name] = (srv, raw_name)
    return tool_defs, dispatch


def parse_slash_mcp_command(
    text: str,
    servers: Sequence[McpServerConfig],
) -> tuple[McpServerConfig | None, str | None, str]:
    """Parse `/mcp-slug [prompt]` or `/mcp-slug:tool_name [prompt]` from chat input.

    Returns `(matched_server, matched_tool_name, cleaned_prompt)`.
    """
    stripped = text.strip()
    if not stripped.startswith("/") or len(stripped) < 2:
        return None, None, text

    parts = stripped.split(None, 1)
    token = parts[0][1:].strip()
    rest = parts[1].strip() if len(parts) > 1 else ""
    if not token:
        return None, None, text

    if ":" in token:
        srv_key, tool_key = token.split(":", 1)
    else:
        srv_key, tool_key = token, ""
    srv_norm = srv_key.strip().lower()
    tool_norm = tool_key.strip().lower()

    for srv in servers:
        if not srv.enabled:
            continue
        if slugify_mcp_name(srv.name) != srv_norm and srv.name.strip().lower() != srv_norm:
            continue
        if tool_norm:
            for t in srv.cached_tools:
                tname = str(t.get("name") or "").strip()
                if tname.lower() == tool_norm:
                    return srv, tname, rest
            return srv, None, rest
        return srv, None, rest
    return None, None, text
