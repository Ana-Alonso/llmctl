"""Zero-dependency Model Context Protocol (MCP) client supporting Stdio & HTTP JSON-RPC 2.0."""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from llmctl import __version__
from llmctl.config import AppConfig
from llmctl.http_client import default_headers, safe_urlopen, validate_http_url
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
        "input_placeholder": "http://<ip-servidor>:8123/mcp_server/sse",
        "env_key": "",
        "fields": [
            {
                "key": "url",
                "label": "URL MCP de Home Assistant",
                "placeholder": "http://<ip-servidor>:8123/mcp_server/sse",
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
        "input_placeholder": "http://<ip-servidor>:8010/mcp",
        "env_key": "",
        "fields": [
            {
                "key": "url",
                "label": "URL MCP de Paperless-ngx",
                "placeholder": "http://<ip-servidor>:8010/mcp",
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
    {
        "id": "buzzsearch",
        "name": "BuzzSearch",
        "category": "Investigación",
        "description": (
            "Analiza conversaciones reales, opiniones y tendencias de audiencia en Reddit, "
            "TikTok, YouTube y redes sociales vía MCP HTTP."
        ),
        "transport": "http",
        "command": "",
        "args": [],
        "url": "https://buzzsearch.ai/api/mcp",
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
        "fields": [
            {
                "key": "url",
                "label": "URL MCP de BuzzSearch",
                "placeholder": "https://buzzsearch.ai/api/mcp",
                "kind": "url",
                "required": True,
                "secret": False,
            },
            {
                "key": "Authorization",
                "label": "API Key / Bearer Token (opcional)",
                "placeholder": "tu-token-buzzsearch",
                "kind": "bearer",
                "required": False,
                "secret": True,
            },
        ],
    },
    {
        "id": "buzz-workspace",
        "name": "Buzz Team Workspace",
        "category": "Equipos",
        "description": (
            "Conecta espacios de trabajo colaborativos Buzz entre personas y agentes IA "
            "(relays, compañeros asignados y modelos disponibles) vía MCP HTTP."
        ),
        "transport": "http",
        "command": "",
        "args": [],
        "url": "https://buzz.ferrite.run/mcp",
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
        "fields": [
            {
                "key": "url",
                "label": "URL MCP de Buzz Workspace",
                "placeholder": "https://buzz.ferrite.run/mcp",
                "kind": "url",
                "required": True,
                "secret": False,
            },
            {
                "key": "Authorization",
                "label": "Bearer Token (opcional)",
                "placeholder": "tu-token-buzz",
                "kind": "bearer",
                "required": False,
                "secret": True,
            },
        ],
    },
    {
        "id": "docker",
        "name": "Docker",
        "category": "Homelab",
        "description": (
            "Inspecciona contenedores, logs, imágenes y pilas Docker Compose en tu servidor."
        ),
        "transport": "stdio",
        "command": "uvx",
        "args": ["docker-mcp"],
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
    },
    {
        "id": "n8n",
        "name": "n8n Workflows",
        "category": "Homelab",
        "description": (
            "Lanza y consulta automatizaciones y flujos de trabajo en tu instancia n8n vía MCP."
        ),
        "transport": "http",
        "command": "",
        "args": [],
        "url": "http://n8n.local:5678/mcp",
        "requires_input": True,
        "input_kind": "url",
        "input_label": "URL MCP de n8n",
        "input_placeholder": "http://<ip-servidor>:5678/mcp",
        "env_key": "",
        "fields": [
            {
                "key": "url",
                "label": "URL MCP de n8n",
                "placeholder": "http://<ip-servidor>:5678/mcp",
                "kind": "url",
                "required": True,
                "secret": False,
            },
            {
                "key": "Authorization",
                "label": "Bearer Token (opcional)",
                "placeholder": "tu-token-n8n",
                "kind": "bearer",
                "required": False,
                "secret": True,
            },
        ],
    },
    {
        "id": "grafana",
        "name": "Grafana",
        "category": "Homelab",
        "description": (
            "Consulta paneles, alertas y métricas de monitorización de tu homelab en Grafana."
        ),
        "transport": "http",
        "command": "",
        "args": [],
        "url": "http://grafana.local:3000/mcp",
        "requires_input": True,
        "input_kind": "url",
        "input_label": "URL MCP de Grafana",
        "input_placeholder": "http://<ip-servidor>:3000/mcp",
        "env_key": "",
        "fields": [
            {
                "key": "url",
                "label": "URL MCP de Grafana",
                "placeholder": "http://<ip-servidor>:3000/mcp",
                "kind": "url",
                "required": True,
                "secret": False,
            },
            {
                "key": "Authorization",
                "label": "Service Account Token (opcional)",
                "placeholder": "glsa_...",
                "kind": "bearer",
                "required": False,
                "secret": True,
            },
        ],
    },
    {
        "id": "tavily",
        "name": "Tavily Search",
        "category": "Web",
        "description": (
            "Búsqueda web orientada a investigación y extracción limpia de fuentes para IA."
        ),
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "tavily-mcp@latest"],
        "requires_input": True,
        "input_kind": "env",
        "input_label": "Tavily API Key",
        "input_placeholder": "tvly-...",
        "env_key": "TAVILY_API_KEY",
    },
    {
        "id": "wikipedia",
        "name": "Wikipedia",
        "category": "Web",
        "description": (
            "Busca artículos, resúmenes y secciones de Wikipedia directamente sin clave API."
        ),
        "transport": "stdio",
        "command": "uvx",
        "args": ["wikipedia-mcp"],
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
    },
    {
        "id": "youtube-transcript",
        "name": "YouTube Resúmenes",
        "category": "Web",
        "description": (
            "Extrae transcripciones de vídeos de YouTube para resumirlos y hacer preguntas."
        ),
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@kimtaeyoon83/mcp-server-youtube-transcript"],
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
    },
    {
        "id": "zotero",
        "name": "Zotero Biblioteca",
        "category": "Notas",
        "description": (
            "Busca artículos, PDFs, citas y apuntes guardados en tu biblioteca de Zotero."
        ),
        "transport": "stdio",
        "command": "uvx",
        "args": ["zotero-mcp"],
        "requires_input": True,
        "input_kind": "env",
        "input_label": "Zotero API Key",
        "input_placeholder": "Tu API Key de Zotero",
        "env_key": "ZOTERO_API_KEY",
        "fields": [
            {
                "key": "ZOTERO_API_KEY",
                "label": "Zotero API Key",
                "placeholder": "Tu API Key de Zotero",
                "kind": "env",
                "required": True,
                "secret": True,
            },
            {
                "key": "ZOTERO_LIBRARY_ID",
                "label": "Zotero Library ID",
                "placeholder": "ej: 1234567",
                "kind": "env",
                "required": True,
                "secret": False,
            },
        ],
    },
    {
        "id": "sequential-thinking",
        "name": "Pensamiento Estructurado",
        "category": "Productividad",
        "description": (
            "Descompone problemas complejos en pasos estructurados con revisión de hipótesis."
        ),
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-sequential-thinking"],
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
    },
    {
        "id": "time",
        "name": "Reloj y Zonas Horarias",
        "category": "Productividad",
        "description": (
            "Consulta la hora actual exacta y convierte horarios entre zonas IANA del mundo."
        ),
        "transport": "stdio",
        "command": "uvx",
        "args": ["mcp-server-time"],
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
    },
    {
        "id": "google-calendar",
        "name": "Google Calendar",
        "category": "Productividad",
        "description": (
            "Consulta tu agenda, revisa disponibilidad y crea eventos en Google Calendar."
        ),
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@cocal/google-calendar-mcp"],
        "requires_input": True,
        "input_kind": "env",
        "input_label": "Ruta al archivo OAuth JSON de Google",
        "input_placeholder": "/home/usuario/.config/gcp-oauth.keys.json",
        "env_key": "GOOGLE_OAUTH_CREDENTIALS",
    },
    {
        "id": "slack",
        "name": "Slack",
        "category": "Productividad",
        "description": (
            "Lee canales, busca hilos y publica resúmenes en tu espacio de trabajo de Slack."
        ),
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-slack"],
        "requires_input": True,
        "input_kind": "env",
        "input_label": "Slack Bot Token",
        "input_placeholder": "xoxb-...",
        "env_key": "SLACK_BOT_TOKEN",
        "fields": [
            {
                "key": "SLACK_BOT_TOKEN",
                "label": "Slack Bot Token",
                "placeholder": "xoxb-...",
                "kind": "env",
                "required": True,
                "secret": True,
            },
            {
                "key": "SLACK_TEAM_ID",
                "label": "Slack Team ID",
                "placeholder": "T01234567",
                "kind": "env",
                "required": True,
                "secret": False,
            },
        ],
    },
    {
        "id": "browser-use",
        "name": "Browser Use",
        "category": "Web",
        "description": (
            "Control autónomo del navegador web con IA (requiere uvx + Playwright/Chromium)."
        ),
        "transport": "stdio",
        "command": "uvx",
        "args": ["browser-use[cli]", "--mcp"],
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
    },
    {
        "id": "tokensave",
        "name": "TokenSave (Code Graph)",
        "category": "Desarrollo",
        "description": (
            "Grafo semántico local en Rust para consultar símbolos y referencias ahorrando tokens."
        ),
        "transport": "stdio",
        "command": "tokensave",
        "args": ["mcp"],
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
    },
    {
        "id": "rea",
        "name": "REA (Reverse Engineer Anything)",
        "category": "Seguridad",
        "description": (
            "Ingeniería inversa asistida (ELF, APK, Electron, Ghidra/JADX) mediante npx rea-agents."
        ),
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "rea-agents@latest", "mcp"],
        "requires_input": False,
        "input_kind": "",
        "input_label": "",
        "input_placeholder": "",
        "env_key": "",
    },
]


def slugify_mcp_name(name: str) -> str:
    """Return a clean lowercase slash-command slug for an MCP server name."""
    cleaned = _SAFE_TOOL_RE.sub("-", name.strip().lower()).strip("-")
    return cleaned or "mcp"


def _mcp_fallback_bin_dirs(home: Path | None = None) -> list[str]:
    """Return user/system bin dirs where uvx/npx/node commonly live outside systemd's PATH."""
    user_home = home if home is not None else Path.home()
    dirs = [
        str(user_home / ".local" / "bin"),
        str(user_home / ".cargo" / "bin"),
    ]
    if os.name != "nt":
        dirs.extend(["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"])
    return dirs


def _augment_mcp_path(existing_path: str, *, home: Path | None = None) -> str:
    """Append common user/system bin dirs (such as ~/.local/bin) missing from *existing_path*."""
    parts = [p for p in existing_path.split(os.pathsep) if p] if existing_path else []
    for candidate in _mcp_fallback_bin_dirs(home=home):
        if candidate and candidate not in parts:
            parts.append(candidate)
    return os.pathsep.join(parts)


def resolve_mcp_command(
    command: str,
    *,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> str | None:
    """Locate a Stdio MCP executable, falling back to ~/.local/bin and ~/.cargo/bin."""
    cmd = command.strip()
    if not cmd:
        return None
    if os.sep in cmd or (os.altsep and os.altsep in cmd):
        path_obj = Path(cmd).expanduser()
        return str(path_obj) if path_obj.is_file() else None
    source_env = env if env is not None else os.environ
    search_path = _augment_mcp_path(str(source_env.get("PATH") or ""), home=home)
    return shutil.which(cmd, path=search_path)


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
                else bool(cmd and resolve_mcp_command(cmd)),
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
    from llmctl.fs_atomic import atomic_write_text

    path = mcp_config_path(config)
    payload = {"servers": [s.to_storage_dict() for s in servers]}
    atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n", mode=0o600)


def save_mcp_server(
    config: AppConfig,
    server: McpServerConfig,
    *,
    replace_env: bool = False,
    replace_headers: bool = False,
) -> McpServerConfig:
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
            # Preserve secrets if empty dicts passed during toggle/edit, unless caller explicitly
            # requested replacing them.
            if not replace_headers and not server.headers and existing.headers:
                server.headers = dict(existing.headers)
            if not replace_env and not server.env and existing.env:
                server.env = dict(existing.env)
            servers[idx] = server
            updated = True
            break
    if not updated:
        servers.append(server)
    _save_all_mcp_servers(config, servers)
    with contextlib.suppress(Exception):
        from llmctl.mcp_pool import get_stdio_mcp_pool

        get_stdio_mcp_pool().invalidate_server(server.id)
    return server


def delete_mcp_server(config: AppConfig, server_id: str) -> bool:
    servers = load_mcp_servers(config)
    filtered = [s for s in servers if s.id != server_id]
    if len(filtered) == len(servers):
        return False
    _save_all_mcp_servers(config, filtered)
    with contextlib.suppress(Exception):
        from llmctl.mcp_pool import get_stdio_mcp_pool

        get_stdio_mcp_pool().invalidate_server(server_id)
    return True


def clear_mcp_servers(config: AppConfig) -> int:
    """Remove all configured MCP servers from `mcp_servers.json`."""
    servers = load_mcp_servers(config)
    count = len(servers)
    path = mcp_config_path(config)
    if path.is_file():
        path.unlink(missing_ok=True)
    with contextlib.suppress(Exception):
        from llmctl.mcp_pool import get_stdio_mcp_pool

        pool = get_stdio_mcp_pool()
        for srv in servers:
            pool.invalidate_server(srv.id)
    return count


def toggle_mcp_server(config: AppConfig, server_id: str, enabled: bool) -> McpServerConfig | None:
    servers = load_mcp_servers(config)
    for srv in servers:
        if srv.id == server_id:
            srv.enabled = bool(enabled)
            _save_all_mcp_servers(config, servers)
            with contextlib.suppress(Exception):
                from llmctl.mcp_pool import get_stdio_mcp_pool

                get_stdio_mcp_pool().invalidate_server(server_id)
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
            with contextlib.suppress(Exception):
                from llmctl.mcp_pool import get_stdio_mcp_pool

                get_stdio_mcp_pool().invalidate_server(server_id)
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


def _same_http_origin(base_url: str, target_url: str) -> bool:
    """Return True if *base_url* and *target_url* share the exact same scheme, host, and port."""
    b = urllib.parse.urlparse(base_url)
    t = urllib.parse.urlparse(target_url)
    b_scheme = b.scheme.lower()
    t_scheme = t.scheme.lower()
    if b_scheme != t_scheme:
        return False
    b_port = b.port or (443 if b_scheme == "https" else 80)
    t_port = t.port or (443 if t_scheme == "https" else 80)
    return (b.hostname or "").lower() == (t.hostname or "").lower() and b_port == t_port


def _http_sse_mcp_session(
    server: McpServerConfig,
    actions: list[tuple[str, dict[str, Any]]],
    *,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    """Legacy MCP HTTP+SSE transport (2024-11-05), used e.g. by Home Assistant `/mcp_server/sse`.

    1. Open `GET <url>` with `Accept: text/event-stream` and wait for `event: endpoint`.
    2. POST JSON-RPC messages to the advertised endpoint (resolved against `<url>`).
    3. Match JSON-RPC replies either from the POST response body or from `event: message` on SSE.
    """
    url = validate_http_url(server.url)
    get_hdrs = default_headers(extra={"Accept": "text/event-stream", **server.headers})
    get_req = urllib.request.Request(url, headers=get_hdrs, method="GET")
    try:
        sse_resp = safe_urlopen(get_req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        body = ""
        with contextlib.suppress(Exception):
            body = exc.read().decode("utf-8", errors="replace")
        raise McpError(f"HTTP {exc.code}: {body or exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise McpError(str(exc)) from exc

    endpoint_ready = threading.Event()
    endpoint_holder: list[str] = []
    stream_error: list[str] = []
    msg_queue: queue.Queue[dict[str, Any]] = queue.Queue()
    stop_evt = threading.Event()

    def _read_sse() -> None:
        event_type = ""
        data_lines: list[str] = []

        def _flush() -> None:
            nonlocal event_type, data_lines
            if not data_lines:
                event_type = ""
                return
            payload = "\n".join(data_lines).strip()
            ev = event_type or "message"
            event_type = ""
            data_lines = []
            if not payload:
                return
            if ev == "endpoint" and not endpoint_holder:
                endpoint_holder.append(payload)
                endpoint_ready.set()
                return
            if payload.startswith("{"):
                with contextlib.suppress(json.JSONDecodeError):
                    parsed = json.loads(payload)
                    if isinstance(parsed, dict):
                        msg_queue.put(parsed)

        try:
            for raw_line in sse_resp:
                if stop_evt.is_set():
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    _flush()
                elif line.startswith(":"):
                    continue
                elif line.startswith("event:"):
                    event_type = line[6:].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip(" "))
            _flush()
        except Exception as exc:
            if not stop_evt.is_set():
                stream_error.append(str(exc))
        finally:
            endpoint_ready.set()

    reader = threading.Thread(target=_read_sse, daemon=True)
    reader.start()

    try:
        if not endpoint_ready.wait(timeout=timeout) or not endpoint_holder:
            err = stream_error[0] if stream_error else "No se recibió 'event: endpoint' en SSE."
            raise McpError(err)
        post_url = validate_http_url(urllib.parse.urljoin(url, endpoint_holder[0]))
        if not _same_http_origin(url, post_url):
            raise McpError(
                tr(
                    "El endpoint SSE MCP rechazado: origen distinto al servidor configurado.",
                    "MCP SSE endpoint rejected: cross-origin URL not allowed.",
                )
            )

        def _send_and_wait(
            payload: dict[str, Any], *, expect_id: int | None = None
        ) -> dict[str, Any]:
            hdrs = default_headers(
                extra={
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                    **server.headers,
                }
            )
            req = urllib.request.Request(
                post_url, data=json.dumps(payload).encode("utf-8"), headers=hdrs, method="POST"
            )
            try:
                with safe_urlopen(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace").strip()
            except urllib.error.HTTPError as exc:
                body = ""
                with contextlib.suppress(Exception):
                    body = exc.read().decode("utf-8", errors="replace")
                raise McpError(f"HTTP {exc.code}: {body or exc.reason}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                raise McpError(str(exc)) from exc

            if expect_id is None:
                return {}
            if raw:
                with contextlib.suppress(McpError, json.JSONDecodeError):
                    inline = _parse_jsonrpc_http_body(raw)
                    if inline.get("id") == expect_id or "result" in inline or "error" in inline:
                        return inline

            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise McpError(
                        tr(
                            "Tiempo de espera agotado esperando respuesta SSE MCP.",
                            "Timed out waiting for MCP SSE response.",
                        )
                    )
                try:
                    msg = msg_queue.get(timeout=min(remaining, 0.25))
                except queue.Empty:
                    if not reader.is_alive() and msg_queue.empty():
                        err = stream_error[0] if stream_error else "Conexión SSE cerrada."
                        raise McpError(err) from None
                    continue
                if msg.get("id") == expect_id:
                    return msg

        init_resp = _send_and_wait(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "llmctl", "version": __version__},
                },
            },
            expect_id=1,
        )
        if "error" in init_resp:
            raise McpError(str(init_resp["error"]))
        with contextlib.suppress(McpError):
            _send_and_wait({"jsonrpc": "2.0", "method": "notifications/initialized"})

        results: list[dict[str, Any]] = []
        for idx, (method, params) in enumerate(actions, start=2):
            reply = _send_and_wait(
                {"jsonrpc": "2.0", "id": idx, "method": method, "params": params},
                expect_id=idx,
            )
            if "error" in reply:
                raise McpError(str(reply["error"]))
            results.append(reply.get("result", {}) if isinstance(reply.get("result"), dict) else {})
        return results
    finally:
        stop_evt.set()
        with contextlib.suppress(Exception):
            sse_resp.close()
        reader.join(timeout=0.5)


def _http_mcp_session(
    server: McpServerConfig,
    actions: list[tuple[str, dict[str, Any]]],
    *,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    url = validate_http_url(server.url)
    session_id = ""
    results: list[dict[str, Any]] = []

    def _post(
        payload: dict[str, Any],
        expect_reply: bool = True,
        *,
        allow_405_fallback: bool = False,
    ) -> dict[str, Any]:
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
            with safe_urlopen(req, timeout=timeout) as resp:
                sid = resp.headers.get("Mcp-Session-Id") if hasattr(resp, "headers") else None
                if sid:
                    session_id = str(sid).strip()
                raw = resp.read().decode("utf-8", errors="replace")
                return _parse_jsonrpc_http_body(raw) if expect_reply else {}
        except urllib.error.HTTPError as exc:
            if allow_405_fallback and exc.code == 405:
                raise
            body = ""
            with contextlib.suppress(Exception):
                body = exc.read().decode("utf-8", errors="replace")
            raise McpError(f"HTTP {exc.code}: {body or exc.reason}") from exc
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise McpError(str(exc)) from exc

    try:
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
            },
            allow_405_fallback=True,
        )
    except urllib.error.HTTPError as exc:
        if exc.code == 405:
            return _http_sse_mcp_session(server, actions, timeout=timeout)
        raise McpError(f"HTTP {exc.code}: {exc.reason}") from exc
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
    child_env = dict(os.environ)
    child_env.update(server.env)
    child_env["PATH"] = _augment_mcp_path(child_env.get("PATH", ""))
    resolved_cmd = resolve_mcp_command(server.command, env=child_env) or server.command
    argv = [resolved_cmd, *server.args]
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=child_env,
            start_new_session=(os.name != "nt"),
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
    stderr_lines: deque[str] = deque(maxlen=200)

    def _reader() -> None:
        assert proc.stdout is not None
        try:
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
        except (OSError, ValueError):
            pass
        finally:
            out_q.put(None)

    def _stderr_reader() -> None:
        assert proc.stderr is not None
        with contextlib.suppress(OSError, ValueError):
            for raw_line in proc.stderr:
                line = raw_line.decode("utf-8", errors="replace").rstrip()
                if line:
                    stderr_lines.append(line)

    reader_thread = threading.Thread(target=_reader, daemon=True)
    reader_thread.start()
    stderr_thread = threading.Thread(target=_stderr_reader, daemon=True)
    stderr_thread.start()

    def _send(payload: dict[str, Any]) -> None:
        assert proc.stdin is not None
        try:
            proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
            proc.stdin.flush()
        except OSError as exc:
            stderr_thread.join(timeout=0.3)
            err_txt = "\n".join(stderr_lines).strip()
            raise McpError(
                err_txt or f"Error escribiendo al proceso MCP '{server.command}': {exc}"
            ) from exc

    def _wait_id(req_id: int) -> dict[str, Any]:
        end_time = time.monotonic() + max(0.1, float(timeout))
        while True:
            remaining = end_time - time.monotonic()
            if remaining <= 0:
                raise McpError(
                    tr(
                        "Timeout esperando respuesta MCP ({s}s).",
                        "Timed out waiting for MCP response ({s}s).",
                        s=int(timeout),
                    )
                )
            try:
                msg = out_q.get(timeout=remaining)
            except queue.Empty as exc:
                raise McpError(
                    tr(
                        "Timeout esperando respuesta MCP ({s}s).",
                        "Timed out waiting for MCP response ({s}s).",
                        s=int(timeout),
                    )
                ) from exc
            if msg is None:
                stderr_thread.join(timeout=0.5)
                err_txt = "\n".join(stderr_lines).strip()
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
        if (
            os.name != "nt"
            and isinstance(getattr(proc, "pid", None), int)
            and hasattr(os, "killpg")
            and hasattr(signal, "SIGTERM")
        ):
            with contextlib.suppress(OSError):
                os.killpg(int(proc.pid), signal.SIGTERM)
        with contextlib.suppress(OSError):
            proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            if (
                os.name != "nt"
                and isinstance(getattr(proc, "pid", None), int)
                and hasattr(os, "killpg")
                and hasattr(signal, "SIGKILL")
            ):
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
            with contextlib.suppress(OSError):
                proc.kill()
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                proc.wait(timeout=2.0)
        except OSError:
            pass
        reader_thread.join(timeout=0.5)
        stderr_thread.join(timeout=0.5)
        with contextlib.suppress(OSError):
            proc.stdout.close()
        with contextlib.suppress(OSError):
            proc.stderr.close()
    return results


_REAL_POPEN = subprocess.Popen


def _run_mcp_actions(
    server: McpServerConfig,
    actions: list[tuple[str, dict[str, Any]]],
    *,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    if server.transport == "http":
        return _http_mcp_session(server, actions, timeout=timeout)
    if os.environ.get("LLMCTL_MCP_POOL", "1") != "0" and subprocess.Popen is _REAL_POPEN:
        from llmctl.mcp_pool import get_stdio_mcp_pool

        child_env = dict(os.environ)
        child_env.update(server.env)
        child_env["PATH"] = _augment_mcp_path(child_env.get("PATH", ""))
        resolved_cmd = resolve_mcp_command(server.command, env=child_env) or server.command
        argv = [resolved_cmd, *server.args]

        def _spawn_err(exc: OSError) -> McpError:
            base_msg = tr(
                "No se pudo arrancar el comando MCP '{cmd}': {err}",
                "Could not start MCP command '{cmd}': {err}",
                cmd=server.command,
                err=exc,
            )
            hint = suggest_fix_for_missing_command(server.command)
            return McpError(f"{base_msg}\n\n{hint}")

        return get_stdio_mcp_pool().run_actions(
            server_id=server.id,
            argv=argv,
            env=child_env,
            env_key=tuple(sorted(server.env.items())),
            actions=actions,
            timeout=timeout,
            protocol_version=MCP_PROTOCOL_VERSION,
            error_cls=McpError,
            on_spawn_error=_spawn_err,
        )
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


def _mcp_tool_openai_name(server_id: str, raw_name: str) -> str:
    safe_sid = _SAFE_TOOL_RE.sub("_", server_id)[:18] or "srv"
    safe_full = _SAFE_TOOL_RE.sub("_", raw_name)
    if len(safe_full) <= 36 and safe_full == raw_name:
        return f"mcp_{safe_sid}_{safe_full}"
    # Truncated or sanitized names could collide silently: disambiguate with a short hash.
    digest = hashlib.sha1(f"{server_id}\0{raw_name}".encode(), usedforsecurity=False).hexdigest()[
        :6
    ]
    return f"mcp_{safe_sid}_{safe_full[:29]}_{digest}"


def _extract_mcp_tool_hints(
    servers: Sequence[McpServerConfig],
) -> dict[str, dict[str, Any]]:
    """Collect MCP annotations (readOnlyHint/destructiveHint) and raw names keyed by fn_name."""
    hints: dict[str, dict[str, Any]] = {}
    for srv in servers:
        if not srv.enabled or not srv.cached_tools:
            continue
        for tool in srv.cached_tools:
            raw_name = str(tool.get("name") or "").strip()
            if not raw_name:
                continue
            fn_name = _mcp_tool_openai_name(srv.id, raw_name)
            ann = tool.get("annotations")
            ann_dict: dict[str, Any] = dict(ann) if isinstance(ann, dict) else {}
            if "readOnlyHint" not in ann_dict and isinstance(tool.get("readOnlyHint"), bool):
                ann_dict["readOnlyHint"] = tool["readOnlyHint"]
            if "destructiveHint" not in ann_dict and isinstance(tool.get("destructiveHint"), bool):
                ann_dict["destructiveHint"] = tool["destructiveHint"]
            ann_dict["raw_name"] = raw_name
            hints[fn_name] = ann_dict
    return hints


def build_openai_tools_from_mcps(
    servers: Sequence[McpServerConfig],
) -> tuple[list[dict[str, Any]], dict[str, tuple[McpServerConfig, str]]]:
    """Convert enabled MCP cached tools into OpenAI tool definitions + dispatch table."""
    tool_defs: list[dict[str, Any]] = []
    dispatch: dict[str, tuple[McpServerConfig, str]] = {}

    for srv in servers:
        if not srv.enabled or not srv.cached_tools:
            continue
        for tool in srv.cached_tools:
            raw_name = str(tool.get("name") or "").strip()
            if not raw_name:
                continue
            fn_name = _mcp_tool_openai_name(srv.id, raw_name)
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


SEARCH_TOOLS_FN_NAME = "llmctl__search_tools"
DIRECT_MCP_TOOL_LIMIT = 10
ROUTED_MCP_TOP_K = 8
_MCP_TOKEN_RE = re.compile(r"[A-Za-z0-9À-ÿ_]{2,}")
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_SYNTHESIS_VERBS = frozenset(
    {
        "crea",
        "crear",
        "genera",
        "generar",
        "haz",
        "hacer",
        "prepara",
        "preparar",
        "redacta",
        "redactar",
        "elabora",
        "elaborar",
        "create",
        "generate",
        "make",
        "prepare",
        "draft",
        "write",
    }
)
_SYNTHESIS_FILLERS = frozenset(
    {
        "un",
        "una",
        "el",
        "la",
        "mi",
        "mis",
        "a",
        "an",
        "the",
        "my",
        "breve",
        "corto",
        "diario",
        "diaria",
        "semanal",
        "matutino",
        "matutina",
        "ejecutivo",
        "ejecutiva",
        "daily",
        "weekly",
        "morning",
        "short",
        "quick",
    }
)
_SYNTHESIS_NOUNS = frozenset(
    {
        "resumen",
        "informe",
        "reporte",
        "briefing",
        "cuestionario",
        "plan",
        "menu",
        "menú",
        "lista",
        "listado",
        "sintesis",
        "síntesis",
        "digest",
        "summary",
        "report",
        "overview",
        "brief",
    }
)

_READ_ONLY_TOOL_VERBS = frozenset(
    {
        "get",
        "list",
        "read",
        "search",
        "find",
        "fetch",
        "show",
        "view",
        "query",
        "check",
        "status",
        "info",
        "describe",
        "count",
        "summary",
        "summarize",
        "current",
        "lookup",
        "browse",
        "inspect",
        "ls",
        "cat",
        "stat",
        "load",
        "poll",
        "preview",
        "resolve",
        "convert",
    }
)
_WRITE_TOOL_VERBS = frozenset(
    {
        "create",
        "add",
        "new",
        "write",
        "update",
        "edit",
        "modify",
        "patch",
        "set",
        "put",
        "post",
        "delete",
        "remove",
        "rm",
        "drop",
        "clear",
        "purge",
        "destroy",
        "wipe",
        "bulk",
        "manage",
        "move",
        "rename",
        "copy",
        "share",
        "unshare",
        "send",
        "upload",
        "mkdir",
        "complete",
        "archive",
        "assign",
        "import",
        "toggle",
        "enable",
        "disable",
        "start",
        "stop",
        "restart",
        "kill",
        "exec",
        "run",
        "invite",
        "cancel",
        "decline",
        "accept",
        "reply",
        "forward",
        "publish",
        "revoke",
        "replace",
        "append",
        "insert",
        "save",
    }
)
_DESTRUCTIVE_TOOL_VERBS = frozenset(
    {
        "delete",
        "remove",
        "rm",
        "drop",
        "clear",
        "purge",
        "destroy",
        "wipe",
        "bulk",
        "revoke",
        "kill",
        "cancel",
    }
)
_DESTRUCTIVE_QUERY_VERBS = frozenset(
    {
        "borra",
        "borrar",
        "bórrame",
        "borrame",
        "elimina",
        "eliminar",
        "elimíname",
        "eliminame",
        "suprime",
        "suprimir",
        "vacía",
        "vacia",
        "vaciar",
        "cancela",
        "cancelar",
        "delete",
        "remove",
        "drop",
        "purge",
        "wipe",
        "destroy",
        "cancel",
        "bulk",
    }
)
_WRITE_QUERY_VERBS = _DESTRUCTIVE_QUERY_VERBS | frozenset(
    {
        "crea",
        "crear",
        "créame",
        "creame",
        "añade",
        "anade",
        "añadir",
        "anadir",
        "agrega",
        "agregar",
        "actualiza",
        "actualizar",
        "modifica",
        "modificar",
        "edita",
        "editar",
        "cambia",
        "cambiar",
        "envía",
        "envia",
        "enviar",
        "manda",
        "mandar",
        "escribe",
        "escribir",
        "guarda",
        "guardar",
        "sube",
        "subir",
        "mueve",
        "mover",
        "renombra",
        "renombrar",
        "comparte",
        "compartir",
        "completa",
        "completar",
        "agendar",
        "agéndame",
        "agendame",
        "create",
        "add",
        "update",
        "edit",
        "modify",
        "send",
        "write",
        "save",
        "upload",
        "move",
        "rename",
        "share",
        "complete",
        "book",
    }
)
_QUERY_STOPWORDS = frozenset(
    {
        "de",
        "del",
        "la",
        "las",
        "el",
        "los",
        "un",
        "una",
        "unos",
        "unas",
        "en",
        "con",
        "por",
        "para",
        "que",
        "qué",
        "mi",
        "mis",
        "tu",
        "tus",
        "su",
        "sus",
        "me",
        "te",
        "se",
        "al",
        "lo",
        "es",
        "son",
        "the",
        "and",
        "for",
        "with",
        "from",
        "my",
        "your",
        "this",
        "that",
        "are",
        "is",
        "of",
        "to",
        "in",
        "on",
        "at",
        "dame",
        "hazme",
        "puedes",
        "quiero",
        "necesito",
        "give",
        "please",
        "show",
        "tell",
        "about",
        "what",
        "have",
        "tengo",
        "tienes",
        "hay",
    }
)
_BILINGUAL_TOOL_SYNONYMS: dict[str, tuple[str, ...]] = {
    "calendario": ("calendar", "event", "events"),
    "agenda": ("calendar", "event", "events"),
    "evento": ("calendar", "event", "events"),
    "eventos": ("calendar", "event", "events"),
    "cita": ("calendar", "event", "events"),
    "citas": ("calendar", "event", "events"),
    "reunion": ("calendar", "event", "events", "meeting"),
    "reunión": ("calendar", "event", "events", "meeting"),
    "reuniones": ("calendar", "event", "events", "meeting"),
    "tarea": ("todo", "todos", "task", "tasks"),
    "tareas": ("todo", "todos", "task", "tasks"),
    "pendiente": ("todo", "todos", "task", "tasks"),
    "pendientes": ("todo", "todos", "task", "tasks"),
    "recordatorio": ("todo", "todos", "reminder"),
    "recordatorios": ("todo", "todos", "reminder"),
    "todo": ("todo", "todos", "task", "tasks"),
    "todos": ("todo", "todos", "task", "tasks"),
    "task": ("todo", "todos", "task", "tasks"),
    "tasks": ("todo", "todos", "task", "tasks"),
    "hoy": ("time", "current", "clock", "date"),
    "mañana": ("time", "current", "clock", "date"),
    "manana": ("time", "current", "clock", "date"),
    "hora": ("time", "current", "clock"),
    "reloj": ("time", "current", "clock"),
    "fecha": ("time", "current", "date"),
    "ahora": ("time", "current", "clock"),
    "today": ("time", "current", "clock", "date"),
    "tomorrow": ("time", "current", "clock", "date"),
    "clock": ("time", "current", "clock"),
    "nota": ("note", "notes"),
    "notas": ("note", "notes"),
    "apunte": ("note", "notes"),
    "apuntes": ("note", "notes"),
    "archivo": ("file", "files", "webdav", "document"),
    "archivos": ("file", "files", "webdav", "document"),
    "fichero": ("file", "files", "webdav"),
    "ficheros": ("file", "files", "webdav"),
    "carpeta": ("folder", "directory", "file", "files"),
    "carpetas": ("folder", "directory", "file", "files"),
    "documento": ("document", "file", "files"),
    "documentos": ("document", "file", "files"),
    "contacto": ("contact", "contacts"),
    "contactos": ("contact", "contacts"),
    "telefono": ("contact", "contacts", "phone"),
    "teléfono": ("contact", "contacts", "phone"),
    "correo": ("mail", "email", "message", "messages", "inbox"),
    "correos": ("mail", "email", "message", "messages", "inbox"),
    "mensaje": ("message", "messages", "mail"),
    "mensajes": ("message", "messages", "mail"),
    "tablero": ("deck", "board", "card"),
    "tableros": ("deck", "board", "card"),
    "tarjeta": ("deck", "board", "card"),
    "tarjetas": ("deck", "board", "card"),
    "sensor": ("sensor", "state", "entity"),
    "sensores": ("sensor", "state", "entity"),
    "contenedor": ("container", "docker"),
    "contenedores": ("container", "docker"),
}


def _split_tool_name_tokens(name: str) -> list[str]:
    spaced = _CAMEL_SPLIT_RE.sub(" ", name).replace("_", " ").replace("-", " ")
    return [tok for tok in spaced.lower().split() if tok]


def _classify_tool_access(
    tool_def: dict[str, Any],
    hint: Mapping[str, Any] | None = None,
) -> tuple[str, bool]:
    """Classify a tool as ('read'|'write'|'destructive'|'unknown', is_explicit_readonly)."""
    fn = tool_def.get("function") or {}
    fn_name = str(fn.get("name") or "")
    raw_name = str(hint.get("raw_name") or fn_name) if hint else fn_name
    tokens = _split_tool_name_tokens(raw_name)

    if hint:
        if hint.get("readOnlyHint") is True:
            return "read", True
        if hint.get("destructiveHint") is True:
            return "destructive", False
        if hint.get("readOnlyHint") is False:
            if any(tok in _DESTRUCTIVE_TOOL_VERBS for tok in tokens):
                return "destructive", False
            return "write", False

    if any(tok in _DESTRUCTIVE_TOOL_VERBS for tok in tokens):
        return "destructive", False
    if any(tok in _WRITE_TOOL_VERBS for tok in tokens):
        return "write", False
    if any(tok in _READ_ONLY_TOOL_VERBS for tok in tokens):
        return "read", False
    return "unknown", False


def _detect_query_intent(query: str) -> tuple[bool, bool]:
    """Return (wants_write, wants_destructive) while ignoring benign summary-creation phrases."""
    tokens = _MCP_TOKEN_RE.findall(query.lower())
    filtered: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok in _SYNTHESIS_VERBS:
            j = i + 1
            while j < n and j - i <= 3 and tokens[j] in _SYNTHESIS_FILLERS:
                j += 1
            if j < n and tokens[j] in _SYNTHESIS_NOUNS:
                i = j + 1
                continue
        filtered.append(tok)
        i += 1
    wants_destructive = any(tok in _DESTRUCTIVE_QUERY_VERBS for tok in filtered)
    wants_write = wants_destructive or any(tok in _WRITE_QUERY_VERBS for tok in filtered)
    return wants_write, wants_destructive


def _tool_access_sort_rank(access: str, explicit_ro: bool) -> int:
    if access == "read" and explicit_ro:
        return 0
    if access == "read":
        return 1
    if access == "unknown":
        return 2
    if access == "write":
        return 3
    return 4


_SEARCH_TOOLS_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": SEARCH_TOOLS_FN_NAME,
        "description": (
            "Busca herramientas MCP adicionales disponibles por palabras clave (ej: calendario, "
            "notas, tareas, archivos, correo) y las activa para usarlas en el siguiente paso."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Palabras clave de la acción o recurso que necesitas.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Máximo de herramientas a devolver (default: 8).",
                },
            },
            "required": ["query"],
        },
    },
}


def _tool_searchable_tokens(tool_def: dict[str, Any]) -> list[str]:
    fn = tool_def.get("function") or {}
    name = str(fn.get("name") or "").replace("_", " ")
    desc = str(fn.get("description") or "")
    raw_params = fn.get("parameters")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    raw_props = params.get("properties")
    props: dict[str, Any] = raw_props if isinstance(raw_props, dict) else {}
    prop_names = " ".join(str(k).replace("_", " ") for k in props)
    # Weight name tokens slightly higher by repeating once
    blob = f"{name} {name} {desc} {prop_names}".lower()
    return _MCP_TOKEN_RE.findall(blob)


def bm25_rank_openai_tools(
    tool_defs: Sequence[dict[str, Any]],
    query: str,
    *,
    top_k: int = ROUTED_MCP_TOP_K,
    tool_hints: Mapping[str, Mapping[str, Any]] | None = None,
    prefer_read_only: bool | None = None,
) -> list[dict[str, Any]]:
    """Rank OpenAI tool definitions using BM25 + readOnlyHint priority + concept coverage."""
    if not tool_defs:
        return []
    k = max(1, min(len(tool_defs), int(top_k)))
    wants_write, wants_destructive = _detect_query_intent(query)
    read_only_bias = (not wants_write) if prefer_read_only is None else bool(prefer_read_only)

    access_info: list[tuple[str, bool]] = []
    for t in tool_defs:
        fn_name = str((t.get("function") or {}).get("name") or "")
        hint = tool_hints.get(fn_name) if tool_hints else None
        access_info.append(_classify_tool_access(t, hint))

    raw_q_terms = list(dict.fromkeys(_MCP_TOKEN_RE.findall(query.lower())))
    q_terms = [t for t in raw_q_terms if t not in _QUERY_STOPWORDS] or raw_q_terms
    if not q_terms:
        order = list(range(len(tool_defs)))
        if read_only_bias:
            order.sort(key=lambda i: (_tool_access_sort_rank(*access_info[i]), i))
        return [tool_defs[i] for i in order[:k]]

    # Build weighted query terms with ES<->EN domain expansions linked to their source concept
    weighted_terms: list[tuple[str, float, int]] = []
    seen_term_weight: dict[str, int] = {}
    for cid, term in enumerate(q_terms):
        seen_term_weight[term] = len(weighted_terms)
        weighted_terms.append((term, 1.0, cid))
    for cid, term in enumerate(q_terms):
        for syn in _BILINGUAL_TOOL_SYNONYMS.get(term, ()):
            if syn not in seen_term_weight:
                seen_term_weight[syn] = len(weighted_terms)
                weighted_terms.append((syn, 0.75, cid))

    docs = [_tool_searchable_tokens(t) for t in tool_defs]
    n_docs = len(docs)
    avgdl = sum(len(d) for d in docs) / max(1, n_docs)

    df: dict[str, int] = {}
    for d in docs:
        for term in set(d):
            df[term] = df.get(term, 0) + 1

    k1 = 1.5
    b = 0.75
    adj_scores: list[float] = []
    multipliers: list[float] = []
    matched_concepts: list[set[int]] = []

    for idx, doc in enumerate(docs):
        access, explicit_ro = access_info[idx]
        if read_only_bias:
            if access == "read" and explicit_ro:
                mult = 1.8
            elif access == "read":
                mult = 1.5
            elif access == "unknown":
                mult = 1.0
            elif access == "write":
                mult = 0.30
            else:
                mult = 0.15
        elif access == "destructive" and not wants_destructive:
            mult = 0.45
        else:
            mult = 1.0
        multipliers.append(mult)

        if not doc:
            adj_scores.append(0.0)
            matched_concepts.append(set())
            continue
        tf_map: dict[str, int] = {}
        for tok in doc:
            tf_map[tok] = tf_map.get(tok, 0) + 1
        dl = len(doc)
        score = 0.0
        concepts: set[int] = set()
        for term, weight, cid in weighted_terms:
            tf = tf_map.get(term, 0)
            if tf <= 0 and len(term) >= 4:
                # Partial prefix boost for Spanish/English stems (e.g. calend -> calendar)
                for tok, cnt in tf_map.items():
                    if tok.startswith(term[:4]) or (len(tok) >= 4 and term.startswith(tok[:4])):
                        tf += cnt
                        break
            if tf <= 0:
                continue
            concepts.add(cid)
            doc_freq = df.get(term, 1)
            idf = math.log(((n_docs - doc_freq + 0.5) / (doc_freq + 0.5)) + 1.0)
            denom = tf + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += weight * idf * ((tf * (k1 + 1.0)) / max(1e-6, denom))
        adj_scores.append(score * mult)
        matched_concepts.append(concepts)

    # Greedily select up to k positive matches, boosting tools that cover uncovered query concepts
    remaining = [idx for idx, sc in enumerate(adj_scores) if sc > 0.0]
    selected_indices: list[int] = []
    covered_concepts: set[int] = set()
    while remaining and len(selected_indices) < k:
        best_idx = remaining[0]
        best_eff = -1.0
        for idx in remaining:
            new_concepts = matched_concepts[idx] - covered_concepts
            novelty = (
                min(1.8, 1.0 + 0.35 * len(new_concepts))
                if (multipliers[idx] >= 1.0 and new_concepts)
                else 1.0
            )
            eff = adj_scores[idx] * novelty
            if eff > best_eff or (eff == best_eff and idx < best_idx):
                best_eff = eff
                best_idx = idx
        selected_indices.append(best_idx)
        covered_concepts.update(matched_concepts[best_idx])
        remaining.remove(best_idx)

    positive = [tool_defs[idx] for idx in selected_indices]
    if len(positive) >= k:
        return positive

    # Fill remaining slots deterministically without duplicates (read-only tools first when biased)
    seen_names = {str((t.get("function") or {}).get("name") or "") for t in positive}
    fallback_order = list(range(len(tool_defs)))
    if read_only_bias:
        fallback_order.sort(
            key=lambda i: (_tool_access_sort_rank(*access_info[i]), -adj_scores[i], i)
        )
    else:
        fallback_order.sort(key=lambda i: (-adj_scores[i], i))
    for idx in fallback_order:
        cand = tool_defs[idx]
        cname = str((cand.get("function") or {}).get("name") or "")
        if cname not in seen_names:
            positive.append(cand)
            seen_names.add(cname)
        if len(positive) >= k:
            break
    return positive


def route_mcp_tools(
    servers: Sequence[McpServerConfig],
    user_query: str,
    *,
    direct_limit: int = DIRECT_MCP_TOOL_LIMIT,
    top_k: int = ROUTED_MCP_TOP_K,
    prefer_read_only: bool | None = None,
) -> tuple[
    list[dict[str, Any]],
    dict[str, tuple[McpServerConfig, str]],
    dict[str, dict[str, Any]],
    str,
]:
    """Route MCP tools lazily when total tools exceed *direct_limit* to save context tokens.

    - When total tools <= *direct_limit*: passes all tool schemas directly (0 overhead).
    - When total tools > *direct_limit*: selects top-*top_k* tools by BM25 similarity to
      *user_query* (prioritizing `readOnlyHint: true` tools on read/summary prompts) and appends
      the `llmctl__search_tools` meta-tool for on-demand discovery.

    Returns `(active_tools, full_dispatch, all_tools_by_name, catalog_system_hint)`.
    """
    all_tools, dispatch = build_openai_tools_from_mcps(servers)
    all_by_name = {
        str((t.get("function") or {}).get("name") or ""): t
        for t in all_tools
        if str((t.get("function") or {}).get("name") or "")
    }
    if len(all_tools) <= max(1, int(direct_limit)):
        return all_tools, dispatch, all_by_name, ""

    tool_hints = _extract_mcp_tool_hints(servers)
    selected = bm25_rank_openai_tools(
        all_tools,
        user_query,
        top_k=top_k,
        tool_hints=tool_hints,
        prefer_read_only=prefer_read_only,
    )
    active = [*selected, _SEARCH_TOOLS_SCHEMA]
    srv_summary = ", ".join(
        f"{s.name} ({len(s.cached_tools)})" for s in servers if s.enabled and s.cached_tools
    )
    hint = (
        f"Conectores MCP activos ({len(all_tools)} herramientas totales: {srv_summary}). "
        f"Para ahorrar contexto se han precargado las {len(selected)} más relevantes para esta "
        f"consulta. Si necesitas otra herramienta, invoca `{SEARCH_TOOLS_FN_NAME}(query=...)`."
    )
    return active, dispatch, all_by_name, hint


def execute_search_tools_call(
    query: str,
    all_tools_by_name: dict[str, dict[str, Any]],
    active_tools: list[dict[str, Any]],
    *,
    limit: int = ROUTED_MCP_TOP_K,
) -> str:
    """Resolve a `llmctl__search_tools` call and dynamically inject matched schemas."""
    matches = bm25_rank_openai_tools(
        list(all_tools_by_name.values()),
        query,
        top_k=max(1, min(12, int(limit))),
    )
    active_names = {str((t.get("function") or {}).get("name") or "") for t in active_tools}
    found_summary: list[dict[str, str]] = []
    for tool_def in matches:
        fn = tool_def.get("function") or {}
        name = str(fn.get("name") or "")
        desc = str(fn.get("description") or "")
        if name and name not in active_names:
            active_tools.insert(max(0, len(active_tools) - 1), tool_def)
            active_names.add(name)
        found_summary.append({"name": name, "description": desc})
    return json.dumps(
        {
            "ok": True,
            "query": query,
            "activated_tools": found_summary,
            "note": "Las herramientas devueltas ya están activas y listas para invocarlas.",
        },
        ensure_ascii=False,
    )
