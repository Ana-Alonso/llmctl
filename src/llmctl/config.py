"""Cross-platform configuration, path resolution, and settings loading."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import ipaddress
import os
import secrets
import shutil
import socket
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
DEFAULT_WEB_UPSTREAM_PORT = 8081
DEFAULT_MODELS_MAX = 1
DEFAULT_SEARCH_PROVIDER = "duckduckgo"
DEFAULT_RESEARCH_DEPTH = "standard"
DEFAULT_RESEARCH_RIGOR = 3
DEFAULT_SCHEDULER_TIMEOUT = 300
DEFAULT_SCHEDULER_MCP_TOP_K = 0  # 0 = auto (5 on CPU-only, 6 with GPU/remote node)
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_LOCAL_ONLY_BIND_HOSTS = {"127.0.0.1", "localhost", "::1"}

_RIGOR_ALIASES: dict[str, int] = {
    "1": 1,
    "general": 1,
    "open": 1,
    "divulgativo": 1,
    "2": 2,
    "balanced": 2,
    "equilibrado": 2,
    "3": 3,
    "technical": 3,
    "tecnico": 3,
    "técnico": 3,
    "professional": 3,
    "4": 4,
    "academic": 4,
    "academico": 4,
    "académico": 4,
    "5": 5,
    "strict-academic": 5,
    "strict": 5,
    "estricto": 5,
    "peer-reviewed": 5,
}


def parse_rigor_level(raw: str | int | None, *, default: int = DEFAULT_RESEARCH_RIGOR) -> int:
    """Parse a Deep Research rigor level ('1'..'5' or named preset) into an integer 1..5."""
    if raw is None:
        return default
    if isinstance(raw, int) and not isinstance(raw, bool):
        return max(1, min(5, raw))
    key = str(raw).strip().lower()
    if not key:
        return default
    if key in _RIGOR_ALIASES:
        return _RIGOR_ALIASES[key]
    try:
        return max(1, min(5, int(key)))
    except ValueError:
        return default


def _env_map(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def _platform(sys_platform: str | None) -> str:
    return sys.platform if sys_platform is None else sys_platform


def _home_dir(home: Path | None) -> Path:
    return Path.home() if home is None else home


def platform_config_dir(
    app: str,
    *,
    sys_platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return the OS-idiomatic user configuration directory for *app*."""
    plat = _platform(sys_platform)
    environ = _env_map(env)
    user_home = _home_dir(home)

    if plat == "win32":
        appdata = environ.get("APPDATA", "").strip()
        base = Path(appdata) if appdata else user_home / "AppData" / "Roaming"
        return base / app
    if plat == "darwin":
        return user_home / "Library" / "Application Support" / app

    xdg = environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else user_home / ".config"
    return base / app


def platform_state_dir(
    app: str,
    *,
    sys_platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return the OS-idiomatic runtime state directory (PIDs, metadata)."""
    plat = _platform(sys_platform)
    environ = _env_map(env)
    user_home = _home_dir(home)

    if plat == "win32":
        local = environ.get("LOCALAPPDATA", "").strip()
        base = Path(local) if local else user_home / "AppData" / "Local"
        return base / app
    if plat == "darwin":
        return user_home / "Library" / "Application Support" / app / "state"

    xdg = environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg) if xdg else user_home / ".local" / "state"
    return base / app


def platform_log_dir(
    app: str,
    *,
    sys_platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return the OS-idiomatic user log directory."""
    plat = _platform(sys_platform)
    environ = _env_map(env)
    user_home = _home_dir(home)

    if plat == "win32":
        local = environ.get("LOCALAPPDATA", "").strip()
        base = Path(local) if local else user_home / "AppData" / "Local"
        return base / app / "logs"
    if plat == "darwin":
        return user_home / "Library" / "Logs" / app

    return platform_state_dir(app, sys_platform=plat, env=environ, home=user_home) / "logs"


def default_models_ini(
    *,
    sys_platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Resolve models.ini path, preserving legacy ~/.config/llama.cpp/models.ini if present."""
    user_home = _home_dir(home)
    legacy = user_home / ".config" / "llama.cpp" / "models.ini"
    if legacy.exists():
        return legacy
    return (
        platform_config_dir("llama.cpp", sys_platform=sys_platform, env=env, home=user_home)
        / "models.ini"
    )


def default_hf_cache(
    *,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Resolve Hugging Face Hub cache directory following official HF env vars."""
    environ = _env_map(env)
    user_home = _home_dir(home)

    hub_cache = environ.get("HF_HUB_CACHE", "").strip()
    if hub_cache:
        return Path(hub_cache).expanduser()
    hf_home = environ.get("HF_HOME", "").strip()
    if hf_home:
        return Path(hf_home).expanduser() / "hub"
    return user_home / ".cache" / "huggingface" / "hub"


def resolve_hf_token(
    *,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> str | None:
    """Read HF token from HF_TOKEN env var or token file on disk."""
    environ = _env_map(env)
    user_home = _home_dir(home)

    token = environ.get("HF_TOKEN", "").strip()
    if token:
        return token

    candidates: list[Path] = []
    hf_home = environ.get("HF_HOME", "").strip()
    if hf_home:
        candidates.append(Path(hf_home).expanduser() / "token")
    candidates.append(user_home / ".cache" / "huggingface" / "token")

    for candidate in candidates:
        if candidate.is_file():
            try:
                content = candidate.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if content:
                return content
    return None


def default_skills_dir(
    *,
    sys_platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Resolve central skills store, preserving legacy ~/.config/llmctl/skills if present."""
    user_home = _home_dir(home)
    legacy = user_home / ".config" / "llmctl" / "skills"
    if legacy.is_dir():
        return legacy
    return (
        platform_config_dir("llmctl", sys_platform=sys_platform, env=env, home=user_home) / "skills"
    )


def normalize_api_root(raw_url: str) -> str:
    """Normalize an API URL (accepting full endpoint URLs like .../v1/chat/completions).

    Rewrites server wildcard bind hosts (`0.0.0.0`, `::`, `*`) to `127.0.0.1` so outbound
    CLI/HTTP clients never attempt to connect to a listen-only wildcard address.
    """
    cleaned = raw_url.strip().rstrip("/")
    if not cleaned:
        return f"http://{DEFAULT_HOST}:{DEFAULT_PORT}"
    if "://" not in cleaned:
        cleaned = f"http://{cleaned}"
    parsed = urlparse(cleaned)
    hostname = (parsed.hostname or "").strip()
    netloc = parsed.netloc
    if hostname in {"0.0.0.0", "::", "*"}:  # noqa: S104
        port_part = f":{parsed.port}" if parsed.port else ""
        netloc = f"127.0.0.1{port_part}"
    path = parsed.path
    if "/v1/" in path:
        path = path.split("/v1/", 1)[0]
    elif path.endswith("/v1"):
        path = path[:-3]
    elif path in {"/infill", "/health", "/models"}:
        path = ""
    path = path.rstrip("/")
    return f"{parsed.scheme}://{netloc}{path}"


def is_remote_api_url(api_root: str) -> bool:
    """Return True if *api_root* targets a non-loopback host."""
    parsed = urlparse(api_root)
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return host not in LOOPBACK_HOSTS


def find_llama_server(
    configured: str = "",
    *,
    sys_platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path | None:
    """Locate the llama-server executable across Linux, macOS, and Windows."""
    plat = _platform(sys_platform)
    environ = _env_map(env)
    user_home = _home_dir(home)

    explicit = configured.strip() or environ.get("LLMCTL_SERVER_BIN", "").strip()
    if explicit:
        explicit_path = Path(explicit).expanduser()
        if explicit_path.is_file():
            return explicit_path
        found_explicit = shutil.which(explicit)
        if found_explicit:
            return Path(found_explicit)

    exe_name = "llama-server.exe" if plat == "win32" else "llama-server"
    managed = (
        platform_state_dir("llmctl", sys_platform=plat, env=environ, home=user_home)
        / "bin"
        / "llama.cpp"
        / "current"
        / exe_name
    )
    user_candidates = [
        managed,
        user_home / "llama.cpp" / "build" / "bin" / exe_name,
        user_home / "llama.cpp" / "build" / "bin" / "Release" / exe_name,
        user_home / ".local" / "bin" / exe_name,
    ]
    for candidate in user_candidates:
        if candidate.is_file():
            return candidate

    in_path = shutil.which(exe_name) or shutil.which("llama-server")
    if in_path:
        return Path(in_path)

    candidates: list[Path] = []
    if plat == "darwin":
        candidates.extend(
            [
                Path("/opt/homebrew/bin/llama-server"),
                Path("/usr/local/bin/llama-server"),
            ]
        )
    elif plat == "win32":
        local = environ.get("LOCALAPPDATA", "").strip()
        if local:
            candidates.append(Path(local) / "llama.cpp" / exe_name)
    else:
        candidates.extend(
            [
                Path("/usr/local/bin/llama-server"),
                Path("/usr/bin/llama-server"),
            ]
        )

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


@dataclass
class AppConfig:
    """Resolved runtime configuration for llmctl."""

    config_file: Path
    models_ini: Path
    hf_cache: Path
    skills_dir: Path
    state_dir: Path
    log_dir: Path
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    models_max: int = DEFAULT_MODELS_MAX
    extra_args: list[str] = field(default_factory=list)
    backend: str = "auto"
    api_root: str = f"http://{DEFAULT_HOST}:{DEFAULT_PORT}"
    api_key: str | None = None
    profile: str = ""
    server_binary: Path | None = None
    editor: str = ""
    color: str = "auto"
    lang: str = "auto"
    caveman: str = "off"
    hf_token: str | None = None
    search_provider: str = DEFAULT_SEARCH_PROVIDER
    searxng_url: str = ""
    search_api_key: str | None = None
    research_depth: str = DEFAULT_RESEARCH_DEPTH
    research_rigor: int = DEFAULT_RESEARCH_RIGOR
    web_proxy: bool = False
    web_upstream_port: int = DEFAULT_WEB_UPSTREAM_PORT
    homelab_enabled: bool = False
    homelab_bind_host: str = DEFAULT_HOST
    homelab_address: str = ""
    homelab_require_login: bool = False
    homelab_password_hash: str = ""
    homelab_allow_remote_stdio_mcp: bool = False
    homelab_ssh_enabled: bool = False
    homelab_ssh_target: str = ""
    homelab_ssh_port: int = 22
    scheduler_timeout: int = DEFAULT_SCHEDULER_TIMEOUT
    scheduler_mcp_top_k: int = DEFAULT_SCHEDULER_MCP_TOP_K
    sys_platform: str = field(default_factory=lambda: sys.platform)

    @property
    def chat_completions_url(self) -> str:
        return f"{self.api_root}/v1/chat/completions"

    @property
    def embeddings_url(self) -> str:
        return f"{self.api_root}/v1/embeddings"

    @property
    def infill_url(self) -> str:
        return f"{self.api_root}/infill"

    @property
    def models_url(self) -> str:
        return f"{self.api_root}/v1/models"

    @property
    def router_models_url(self) -> str:
        return f"{self.api_root}/models"

    @property
    def health_url(self) -> str:
        return f"{self.api_root}/health"

    @property
    def is_remote(self) -> bool:
        return self.backend == "remote" or is_remote_api_url(self.api_root)

    def to_dict(self) -> dict[str, object]:
        return {
            "config_file": str(self.config_file),
            "profile": self.profile or "default",
            "models_ini": str(self.models_ini),
            "hf_cache": str(self.hf_cache),
            "skills_dir": str(self.skills_dir),
            "state_dir": str(self.state_dir),
            "log_dir": str(self.log_dir),
            "host": self.host,
            "port": self.port,
            "models_max": self.models_max,
            "extra_args": list(self.extra_args),
            "backend": self.backend,
            "api_root": self.api_root,
            "has_api_key": bool(self.api_key),
            "server_binary": str(self.server_binary) if self.server_binary else None,
            "editor": self.editor,
            "color": self.color,
            "lang": self.lang,
            "caveman": self.caveman,
            "has_hf_token": bool(self.hf_token),
            "search_provider": self.search_provider,
            "searxng_url": self.searxng_url,
            "has_search_api_key": bool(self.search_api_key),
            "research_depth": self.research_depth,
            "research_rigor": self.research_rigor,
            "web_proxy": self.web_proxy,
            "web_upstream_port": self.web_upstream_port,
            "homelab_enabled": self.homelab_enabled,
            "homelab_bind_host": self.homelab_bind_host,
            "homelab_address": self.homelab_address,
            "homelab_require_login": self.homelab_require_login,
            "homelab_has_password": bool(self.homelab_password_hash),
            "homelab_allow_remote_stdio_mcp": self.homelab_allow_remote_stdio_mcp,
            "homelab_ssh_enabled": self.homelab_ssh_enabled,
            "homelab_ssh_target": self.homelab_ssh_target,
            "homelab_ssh_port": self.homelab_ssh_port,
            "scheduler_timeout": self.scheduler_timeout,
            "scheduler_mcp_top_k": self.scheduler_mcp_top_k,
            "is_remote": self.is_remote,
        }


DEFAULT_CONFIG_TEMPLATE = """# llmctl configuration file
[server]
# Path to llama-server binary (empty = auto-detect in PATH / managed dir)
binary = ""
host = "127.0.0.1"
port = 8080
models_max = 1
extra_args = []
# Service backend: auto | systemd | launchd | process | remote
backend = "auto"
# Optional API URL override (e.g. "http://<server-ip>:8080" for remote servers)
api_url = ""
# Optional bearer token if llama-server runs with --api-key
api_key = ""

[paths]
# Leave empty to use platform defaults
models_ini = ""
hf_cache = ""
skills_dir = ""

[ui]
# Preferred editor (empty = $VISUAL / $EDITOR / OS default)
editor = ""
# auto | always | never
color = "auto"
# auto | en | es
lang = "auto"
# off | lite | full | ultra (ultra-concise responses preserving code/commands verbatim)
caveman = "off"

[profiles]
# Active profile name (empty = default [server] settings)
active = ""

[search]
# Web search provider for Deep Research: duckduckgo | searxng | brave | tavily
provider = "duckduckgo"
# Self-hosted SearXNG base URL (used when provider = "searxng")
searxng_url = ""
# API key for brave or tavily (or set LLMCTL_SEARCH_API_KEY)
api_key = ""
# Default Deep Research depth: quick | standard | deep
research_depth = "standard"
# Default academic rigor scale (1=general .. 5=strict-academic)
research_rigor = 3

[web]
# Auto-mount llmctl Web UI + Deep Research proxy on [server].port (e.g. 8080)
# while llama-server runs internally on upstream_port (e.g. 8081)
proxy = false
upstream_port = 8081

[scheduler]
# Timeout in seconds for each scheduled task LLM request (default: 300; e.g. 600 on slow CPUs)
timeout = 300
# Max MCP tools routed via BM25 per scheduled task (0 = auto: 5 on CPU-only, 6 with GPU)
mcp_top_k = 0
"""


def _restrict_file_permissions(path: Path) -> None:
    """Apply owner-only (0600) permissions on POSIX since config.toml may hold API keys."""
    if os.name == "nt":
        return
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


def write_default_config(path: Path, *, overwrite: bool = False) -> Path:
    """Create a starter config.toml if it does not already exist."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if overwrite or not path.exists():
        path.write_text(DEFAULT_CONFIG_TEMPLATE, encoding="utf-8")
        _restrict_file_permissions(path)
    return path


def _toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, list):
        inner = ", ".join(_toml_value(v) for v in val)
        return f"[{inner}]"
    escaped = (
        str(val)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _dump_toml(data: dict[str, Any]) -> str:
    """Minimal stdlib TOML serializer supporting flat tables and [profiles.<name>]."""
    lines: list[str] = []

    def emit_table(header: str, tbl: dict[str, Any]) -> None:
        scalar_items = [(k, v) for k, v in tbl.items() if not isinstance(v, dict)]
        sub_tables = [(k, v) for k, v in tbl.items() if isinstance(v, dict)]
        if scalar_items or not sub_tables:
            lines.append(f"[{header}]")
            for key, val in scalar_items:
                if val is not None:
                    lines.append(f"{key} = {_toml_value(val)}")
            lines.append("")
        for sub_key, sub_tbl in sub_tables:
            emit_table(f"{header}.{sub_key}", sub_tbl)

    for top_key, top_val in data.items():
        if isinstance(top_val, dict):
            emit_table(top_key, top_val)
        elif top_val is not None:
            lines.append(f"{top_key} = {_toml_value(top_val)}")
    return "\n".join(lines).rstrip() + "\n"


def _save_toml_file(path: Path, data: dict[str, Any]) -> None:
    from llmctl.fs_atomic import atomic_write_text

    atomic_write_text(path, _dump_toml(data), mode=0o600)


def _load_toml_file(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _toml_section(raw: dict[str, Any], key: str) -> dict[str, Any]:
    val = raw.get(key)
    return val if isinstance(val, dict) else {}


def list_profiles(config_file: Path) -> tuple[str, dict[str, dict[str, Any]]]:
    """Return (active_profile_name, {profile_name: profile_settings})."""
    raw = _load_toml_file(config_file)
    profiles_sec = _toml_section(raw, "profiles")
    active = str(profiles_sec.get("active") or "").strip()
    profiles = {
        k: dict(v) for k, v in profiles_sec.items() if k != "active" and isinstance(v, dict)
    }
    return active, profiles


_PUBLIC_PROFILE_KEYS = (
    "api_url",
    "backend",
    "host",
    "port",
    "models_ini",
    "binary",
    "models_max",
    "extra_args",
)


def _public_profile_summary(entry: Mapping[str, Any]) -> dict[str, Any]:
    """Build a new dict with only non-sensitive profile fields (never exposes api_key)."""
    summary: dict[str, Any] = {
        key: entry[key] for key in _PUBLIC_PROFILE_KEYS if key in entry and entry[key] is not None
    }
    summary["has_api_key"] = bool(entry.get("api_key"))
    return summary


def save_profile(
    config_file: Path,
    name: str,
    *,
    api_url: str | None = None,
    backend: str | None = None,
    api_key: str | None = None,
    host: str | None = None,
    port: int | None = None,
    models_ini: str | None = None,
    activate: bool = False,
) -> dict[str, Any]:
    """Create or update a named profile in config.toml and return a redacted summary."""
    clean = name.strip()
    if not clean or clean in {"active", "default"} or any(c.isspace() or c in ".[]" for c in clean):
        raise ValueError(f"Nombre de perfil inválido: {name!r}")

    raw = _load_toml_file(config_file)
    profiles_sec = dict(_toml_section(raw, "profiles"))
    existing = profiles_sec.get(clean)
    entry: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}

    if api_url is not None:
        entry["api_url"] = api_url.strip()
    if backend is not None:
        entry["backend"] = backend.strip().lower()
    if api_key is not None:
        entry["api_key"] = api_key.strip()
    if host is not None:
        entry["host"] = host.strip()
    if port is not None:
        entry["port"] = int(port)
    if models_ini is not None:
        entry["models_ini"] = models_ini.strip()

    profiles_sec[clean] = entry
    if activate:
        profiles_sec["active"] = clean
    raw["profiles"] = profiles_sec
    _save_toml_file(config_file, raw)
    return _public_profile_summary(entry)


def set_active_profile(config_file: Path, name: str) -> str:
    """Switch the active profile in config.toml ('default' or '' resets to default)."""
    clean = name.strip()
    raw = _load_toml_file(config_file)
    profiles_sec = dict(_toml_section(raw, "profiles"))
    if clean in {"", "default"}:
        profiles_sec["active"] = ""
        raw["profiles"] = profiles_sec
        _save_toml_file(config_file, raw)
        return "default"

    if not isinstance(profiles_sec.get(clean), dict):
        raise KeyError(f"El perfil '{clean}' no existe en {config_file}.")
    profiles_sec["active"] = clean
    raw["profiles"] = profiles_sec
    _save_toml_file(config_file, raw)
    return clean


def delete_profile(config_file: Path, name: str) -> bool:
    """Delete a named profile from config.toml."""
    clean = name.strip()
    raw = _load_toml_file(config_file)
    profiles_sec = dict(_toml_section(raw, "profiles"))
    if clean not in profiles_sec or not isinstance(profiles_sec.get(clean), dict):
        return False
    del profiles_sec[clean]
    if profiles_sec.get("active") == clean:
        profiles_sec["active"] = ""
    raw["profiles"] = profiles_sec
    _save_toml_file(config_file, raw)
    return True


def set_config_server_binary(config_file: Path, binary_path: Path) -> None:
    """Persist [server].binary in config.toml after installing llama-server."""
    raw = _load_toml_file(config_file)
    server_sec = dict(_toml_section(raw, "server"))
    server_sec["binary"] = str(binary_path)
    raw["server"] = server_sec
    _save_toml_file(config_file, raw)


_WILDCARD_BIND_HOSTS = frozenset({"", "0.0.0.0", "::", "*"})  # noqa: S104


def _linux_proc_port_in_use(port: int) -> bool:
    """Check Linux `/proc/net/tcp{,6}` for any listening socket on *port* across all interfaces."""
    hex_port = f"{int(port):04X}"
    for proc_file in (Path("/proc/net/tcp"), Path("/proc/net/tcp6")):
        if not proc_file.is_file():
            continue
        try:
            lines = proc_file.read_text(encoding="ascii", errors="ignore").splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if len(parts) < 4:
                continue
            local_addr = parts[1]
            state = parts[3]
            if state == "0A" and local_addr.endswith(f":{hex_port}"):
                return True
    return False


def _resolve_probe_bind_host(host: str) -> tuple[str, bool]:
    """Map *host* to a concrete non-wildcard IPv4 probe address and wildcard flag."""
    clean = host.strip()
    if clean in _WILDCARD_BIND_HOSTS:
        return "127.0.0.1", True
    if clean.lower() == "localhost":
        return "127.0.0.1", False
    try:
        parsed = ipaddress.ip_address(clean)
    except ValueError:
        return "127.0.0.1", False
    if parsed.is_unspecified:
        return "127.0.0.1", True
    if isinstance(parsed, ipaddress.IPv4Address):
        return socket.inet_ntop(socket.AF_INET, parsed.packed), False
    return "127.0.0.1", False


def is_port_free(host: str, port: int) -> bool:
    """Return True when TCP *port* can be bound cleanly on *host* (no listener active)."""
    port_num = int(port)
    bind_host, is_wildcard = _resolve_probe_bind_host(host)
    if is_wildcard and _linux_proc_port_in_use(port_num):
        return False

    excl_opt = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if excl_opt is not None:
                sock.setsockopt(socket.SOL_SOCKET, excl_opt, 1)
            sock.bind((bind_host, port_num))
    except OSError:
        return False

    if is_wildcard and socket.has_ipv6:
        try:
            with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as sock6:
                if excl_opt is not None:
                    sock6.setsockopt(socket.SOL_SOCKET, excl_opt, 1)
                sock6.bind(("::1", port_num))
        except OSError:
            return False
    return True


def is_llmctl_listening_on(port: int, *, timeout: float = 0.6) -> bool:
    """Return True if an existing llmctl Web UI or llama-server instance answers on *port*."""
    import contextlib
    import json

    from llmctl.http_client import safe_urlopen

    def _get_json(path: str) -> dict[str, Any] | None:
        with (
            contextlib.suppress(Exception),
            safe_urlopen(f"http://127.0.0.1:{int(port)}{path}", timeout=timeout) as r,
        ):
            raw = r.read().decode("utf-8", errors="replace").strip()
            if raw.startswith("{"):
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return parsed
        return None

    # 1. llmctl Web UI signature
    auth_st = _get_json("/api/auth/status")
    if auth_st is not None and "homelab_enabled" in auth_st:
        return True

    # 2. llama-server unique /props signature
    props = _get_json("/props")
    if props is not None and (
        "default_generation_settings" in props or "build_info" in props or "total_slots" in props
    ):
        return True

    # 3. Fallback: llama-server /health + /models router/OpenAI list
    health = _get_json("/health")
    if health is not None and "status" in health:
        models = _get_json("/models")
        if models is not None and (
            isinstance(models.get("data"), list) or isinstance(models.get("models"), list)
        ):
            return True
    return False


def find_free_port(
    host: str,
    start_port: int,
    *,
    exclude: set[int] | None = None,
    max_scan: int = 50,
) -> int:
    """Find the first free TCP port starting at *start_port* not in *exclude*."""
    skip = exclude or set()
    base = max(1024, min(65000, int(start_port)))
    for cand in range(base, min(65535, base + max_scan + 1)):
        if cand in skip:
            continue
        if is_port_free(host, cand):
            return cand
    raise OSError(f"No se encontró ningún puerto libre entre {base} y {base + max_scan}.")


def set_config_server_endpoint(
    config_file: Path,
    *,
    host: str | None = None,
    port: int | None = None,
    upstream_port: int | None = None,
    web_proxy: bool | None = None,
) -> dict[str, Any]:
    """Persist [server]/[web] host, port, upstream_port, web_proxy, and api_root atomically."""
    raw = _load_toml_file(config_file)
    server_sec = dict(_toml_section(raw, "server"))
    web_sec = dict(_toml_section(raw, "web"))
    eff_host = (
        host.strip() if host and host.strip() else str(server_sec.get("host") or DEFAULT_HOST)
    )
    old_port = int(server_sec.get("port") or DEFAULT_PORT)
    eff_port = int(port) if port is not None else old_port
    if not (1 <= eff_port <= 65535):
        raise ValueError("El puerto debe estar entre 1 y 65535.")
    if upstream_port is not None:
        eff_up = int(upstream_port)
    else:
        raw_up = web_sec.get("upstream_port") or server_sec.get("web_upstream_port")
        if raw_up is None or (port is not None and eff_port != old_port):
            eff_up = eff_port + 1 if eff_port < 65535 else eff_port - 1
        else:
            eff_up = int(raw_up)
    if not (1 <= eff_up <= 65535) or eff_up == eff_port:
        eff_up = eff_port + 1 if eff_port < 65535 else eff_port - 1
    api_host = "127.0.0.1" if eff_host in _WILDCARD_BIND_HOSTS else eff_host
    api_root = f"http://{api_host}:{eff_port}"

    if web_proxy is not None:
        eff_web_proxy = bool(web_proxy)
        web_sec["proxy"] = eff_web_proxy
    elif eff_host.lower() not in _LOCAL_ONLY_BIND_HOSTS:
        # Exposing on LAN/Tailscale must serve llmctl Web UI + API proxy, not raw llama-server chat
        eff_web_proxy = True
        web_sec["proxy"] = True
    else:
        eff_web_proxy = bool(web_sec.get("proxy", False))

    web_sec["upstream_port"] = eff_up

    server_sec["host"] = eff_host
    server_sec["port"] = eff_port
    server_sec["web_upstream_port"] = eff_up
    server_sec["api_url"] = api_root
    server_sec.pop("api_root", None)
    raw["server"] = server_sec
    raw["web"] = web_sec
    _save_toml_file(config_file, raw)
    return {
        "host": eff_host,
        "port": eff_port,
        "web_upstream_port": eff_up,
        "web_proxy": eff_web_proxy,
        "api_root": api_root,
    }


def ensure_available_server_ports(config: AppConfig) -> tuple[bool, int, int]:
    """If configured ports are occupied by another app, switch automatically to free ports."""
    new_port = config.port
    new_up = config.web_upstream_port
    changed = False

    if not is_port_free(config.host, new_port) and not is_llmctl_listening_on(new_port):
        new_port = find_free_port(config.host, new_port + 1, exclude={new_up})
        changed = True

    if config.web_proxy and (
        changed
        or new_up == new_port
        or (not is_port_free("127.0.0.1", new_up) and not is_llmctl_listening_on(new_up))
    ):
        new_up = find_free_port("127.0.0.1", new_port + 1, exclude={new_port})
        changed = True

    if changed:
        saved = set_config_server_endpoint(
            config.config_file,
            host=config.host,
            port=new_port,
            upstream_port=new_up,
            web_proxy=config.web_proxy,
        )
        config.port = int(saved["port"])
        config.web_upstream_port = int(saved["web_upstream_port"])
        config.api_root = str(saved["api_root"])
    return changed, config.port, config.web_upstream_port


def hash_web_password(password: str, *, iterations: int = 200_000) -> str:
    """Hash a Web UI login password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    clean = password.strip()
    if len(clean) < 4:
        raise ValueError("La contraseña debe tener al menos 4 caracteres.")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", clean.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def verify_web_password(password: str, stored_hash: str) -> bool:
    """Verify *password* against a PBKDF2-HMAC-SHA256 hash in constant time."""
    parts = stored_hash.strip().split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iters = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except ValueError:
        return False
    if iters < 10_000 or not salt or not expected:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.strip().encode("utf-8"), salt, iters)
    return hmac.compare_digest(candidate, expected)


def set_config_homelab(
    config_file: Path,
    *,
    enabled: bool,
    bind_host: str = "0.0.0.0",  # noqa: S104
    server_address: str = "",
    require_login: bool = False,
    password: str | None = None,
    allow_remote_stdio_mcp: bool = False,
    ssh_enabled: bool = False,
    ssh_target: str = "",
    ssh_port: int = 22,
    enable_web_proxy: bool = True,
) -> dict[str, Any]:
    """Persist [homelab] settings (and optional PBKDF2 login hash) in config.toml (0600)."""
    raw = _load_toml_file(config_file)
    hl = dict(_toml_section(raw, "homelab"))
    hl["enabled"] = bool(enabled)
    hl["bind_host"] = bind_host.strip() or ("0.0.0.0" if enabled else DEFAULT_HOST)  # noqa: S104
    hl["server_address"] = server_address.strip()
    hl["require_login"] = bool(require_login)
    hl["allow_remote_stdio_mcp"] = bool(allow_remote_stdio_mcp)
    hl["ssh_enabled"] = bool(ssh_enabled)
    hl["ssh_target"] = ssh_target.strip()
    hl["ssh_port"] = max(1, min(65535, int(ssh_port)))
    if password is not None and password.strip():
        hl["password_hash"] = hash_web_password(password)
    elif not require_login:
        hl.pop("password_hash", None)
    raw["homelab"] = hl
    if enabled and enable_web_proxy:
        web_sec = dict(_toml_section(raw, "web"))
        web_sec["proxy"] = True
        raw["web"] = web_sec
    _save_toml_file(config_file, raw)
    return hl


def set_config_web_proxy(
    config_file: Path,
    *,
    enabled: bool,
    upstream_port: int | None = None,
) -> None:
    """Persist [web].proxy and optional [web].upstream_port in config.toml."""
    raw = _load_toml_file(config_file)
    web_sec = dict(_toml_section(raw, "web"))
    web_sec["proxy"] = bool(enabled)
    if upstream_port is not None:
        web_sec["upstream_port"] = int(upstream_port)
    raw["web"] = web_sec
    _save_toml_file(config_file, raw)


def set_config_models_max(config_file: Path, models_max: int) -> int:
    """Persist [server].models_max (1..8) in config.toml and return the saved value."""
    val = int(models_max)
    if val < 1 or val > 8:
        raise ValueError("models_max debe estar entre 1 y 8.")
    raw = _load_toml_file(config_file)
    srv_sec = dict(_toml_section(raw, "server"))
    srv_sec["models_max"] = val
    raw["server"] = srv_sec
    _save_toml_file(config_file, raw)
    return val


def set_config_caveman(config_file: Path, level: str) -> str:
    """Persist [ui].caveman ('off'|'lite'|'full'|'ultra') in config.toml."""
    from llmctl.caveman import normalize_caveman_level

    clean = normalize_caveman_level(level)
    raw = _load_toml_file(config_file)
    ui_sec = dict(_toml_section(raw, "ui"))
    ui_sec["caveman"] = clean
    raw["ui"] = ui_sec
    _save_toml_file(config_file, raw)
    return clean


def load_config(
    *,
    config_path: str | Path | None = None,
    ini_override: str | Path | None = None,
    api_url_override: str | None = None,
    api_key_override: str | None = None,
    backend_override: str | None = None,
    profile_override: str | None = None,
    lang_override: str | None = None,
    no_color: bool = False,
    sys_platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> AppConfig:
    """Load merged configuration: CLI > env > active profile > config.toml > OS defaults."""
    plat = _platform(sys_platform)
    environ = _env_map(env)
    user_home = _home_dir(home)

    cfg_env = environ.get("LLMCTL_CONFIG", "").strip()
    if config_path is not None:
        cfg_file = Path(config_path).expanduser()
    elif cfg_env:
        cfg_file = Path(cfg_env).expanduser()
    else:
        cfg_file = (
            platform_config_dir("llmctl", sys_platform=plat, env=environ, home=user_home)
            / "config.toml"
        )

    raw = _load_toml_file(cfg_file)
    server_sec = _toml_section(raw, "server")
    paths_sec = _toml_section(raw, "paths")
    ui_sec = _toml_section(raw, "ui")
    profiles_sec = _toml_section(raw, "profiles")
    search_sec = _toml_section(raw, "search")
    web_sec = _toml_section(raw, "web")
    homelab_sec = _toml_section(raw, "homelab")
    scheduler_sec = _toml_section(raw, "scheduler")

    active_profile = str(
        profile_override
        if profile_override is not None
        else (environ.get("LLMCTL_PROFILE") or profiles_sec.get("active") or "")
    ).strip()
    if active_profile == "default":
        active_profile = ""
    profile_sec = _toml_section(profiles_sec, active_profile) if active_profile else {}

    host = str(
        environ.get("LLMCTL_HOST")
        or profile_sec.get("host")
        or server_sec.get("host")
        or DEFAULT_HOST
    ).strip()

    port_raw = (
        environ.get("LLMCTL_PORT")
        or profile_sec.get("port")
        or server_sec.get("port")
        or DEFAULT_PORT
    )
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        port = DEFAULT_PORT

    models_max_raw = (
        environ.get("LLMCTL_MODELS_MAX")
        or profile_sec.get("models_max")
        or server_sec.get("models_max")
        or DEFAULT_MODELS_MAX
    )
    try:
        models_max = max(1, int(models_max_raw))
    except (TypeError, ValueError):
        models_max = DEFAULT_MODELS_MAX

    raw_extra = profile_sec.get("extra_args") or server_sec.get("extra_args", [])
    extra_args = [str(item) for item in raw_extra] if isinstance(raw_extra, list) else []

    backend = (
        str(
            backend_override
            or environ.get("LLMCTL_BACKEND")
            or profile_sec.get("backend")
            or server_sec.get("backend")
            or "auto"
        )
        .strip()
        .lower()
    )

    raw_api_url = (
        api_url_override
        or environ.get("LLMCTL_API_URL")
        or environ.get("LLM_API_URL")
        or str(profile_sec.get("api_url") or "")
        or str(server_sec.get("api_url") or server_sec.get("api_root") or "")
    ).strip()
    client_host = "127.0.0.1" if host in _WILDCARD_BIND_HOSTS else host
    api_root = (
        normalize_api_root(raw_api_url)
        if raw_api_url
        else normalize_api_root(f"http://{client_host}:{port}")
    )

    raw_api_key = (
        api_key_override
        or environ.get("LLMCTL_API_KEY")
        or str(profile_sec.get("api_key") or "")
        or str(server_sec.get("api_key") or "")
    ).strip()
    api_key = raw_api_key or None

    if ini_override is not None:
        models_ini = Path(ini_override).expanduser()
    else:
        ini_env = (environ.get("LLMCTL_INI_PATH") or environ.get("LLM_INI_PATH") or "").strip()
        ini_cfg = str(profile_sec.get("models_ini") or paths_sec.get("models_ini") or "").strip()
        if ini_env:
            models_ini = Path(ini_env).expanduser()
        elif ini_cfg:
            models_ini = Path(ini_cfg).expanduser()
        else:
            models_ini = default_models_ini(sys_platform=plat, env=environ, home=user_home)

    hf_cache_cfg = str(paths_sec.get("hf_cache") or "").strip()
    if environ.get("HF_HUB_CACHE") or environ.get("HF_HOME"):
        hf_cache = default_hf_cache(env=environ, home=user_home)
    elif hf_cache_cfg:
        hf_cache = Path(hf_cache_cfg).expanduser()
    else:
        hf_cache = default_hf_cache(env=environ, home=user_home)

    skills_cfg = str(paths_sec.get("skills_dir") or "").strip()
    skills_env = environ.get("LLMCTL_SKILLS_DIR", "").strip()
    if skills_env:
        skills_dir = Path(skills_env).expanduser()
    elif skills_cfg:
        skills_dir = Path(skills_cfg).expanduser()
    else:
        skills_dir = default_skills_dir(sys_platform=plat, env=environ, home=user_home)

    state_dir = platform_state_dir("llmctl", sys_platform=plat, env=environ, home=user_home)
    log_dir = platform_log_dir("llmctl", sys_platform=plat, env=environ, home=user_home)

    configured_bin = str(profile_sec.get("binary") or server_sec.get("binary") or "").strip()
    server_binary = find_llama_server(
        configured_bin, sys_platform=plat, env=environ, home=user_home
    )

    editor = str(ui_sec.get("editor") or "").strip()
    color_setting = "never" if no_color else str(ui_sec.get("color") or "auto").strip().lower()
    from llmctl.caveman import normalize_caveman_level
    from llmctl.i18n import resolve_lang

    lang_setting = resolve_lang(
        cli_lang=lang_override,
        config_lang=str(ui_sec.get("lang") or "").strip(),
        env=environ,
    )
    caveman_setting = normalize_caveman_level(
        environ.get("LLMCTL_CAVEMAN") or ui_sec.get("caveman")
    )

    search_provider = (
        str(
            environ.get("LLMCTL_SEARCH_PROVIDER")
            or search_sec.get("provider")
            or DEFAULT_SEARCH_PROVIDER
        )
        .strip()
        .lower()
    )
    searxng_url = str(
        environ.get("LLMCTL_SEARXNG_URL")
        or environ.get("SEARXNG_URL")
        or search_sec.get("searxng_url")
        or ""
    ).strip()
    provider_env_key = ""
    if search_provider == "brave":
        provider_env_key = environ.get("BRAVE_API_KEY", "").strip()
    elif search_provider == "tavily":
        provider_env_key = environ.get("TAVILY_API_KEY", "").strip()
    raw_search_key = (
        environ.get("LLMCTL_SEARCH_API_KEY")
        or provider_env_key
        or str(search_sec.get("api_key") or "")
    ).strip()
    search_api_key = raw_search_key or None

    research_depth = (
        str(
            environ.get("LLMCTL_RESEARCH_DEPTH")
            or search_sec.get("research_depth")
            or DEFAULT_RESEARCH_DEPTH
        )
        .strip()
        .lower()
    )
    if research_depth not in {"quick", "standard", "deep"}:
        research_depth = DEFAULT_RESEARCH_DEPTH
    research_rigor = parse_rigor_level(
        environ.get("LLMCTL_RESEARCH_RIGOR") or search_sec.get("research_rigor"),
        default=DEFAULT_RESEARCH_RIGOR,
    )

    homelab_enabled = bool(homelab_sec.get("enabled", False))
    web_proxy_env = environ.get("LLMCTL_WEB_PROXY", "").strip().lower()
    if web_proxy_env in {"1", "true", "yes", "on"}:
        web_proxy = True
    elif web_proxy_env in {"0", "false", "no", "off"}:
        web_proxy = False
    elif "proxy" in web_sec:
        web_proxy = bool(web_sec["proxy"])
    else:
        # Network-exposed servers default to llmctl Web UI + proxy (opt-out via [web].proxy=false)
        web_proxy = homelab_enabled or (host.lower() not in _LOCAL_ONLY_BIND_HOSTS)

    web_up_raw = (
        environ.get("LLMCTL_WEB_UPSTREAM_PORT")
        or web_sec.get("upstream_port")
        or server_sec.get("web_upstream_port")
        or (port + 1 if port < 65535 else DEFAULT_WEB_UPSTREAM_PORT)
    )
    try:
        web_upstream_port = int(web_up_raw)
    except (TypeError, ValueError):
        web_upstream_port = DEFAULT_WEB_UPSTREAM_PORT
    if web_upstream_port == port:
        web_upstream_port = port + 1 if port < 65535 else DEFAULT_WEB_UPSTREAM_PORT

    homelab_bind_host = (
        str(homelab_sec.get("bind_host") or ("0.0.0.0" if homelab_enabled else host)).strip()  # noqa: S104
        or DEFAULT_HOST
    )
    homelab_address = str(homelab_sec.get("server_address") or "").strip()
    homelab_require_login = bool(homelab_sec.get("require_login", False))
    homelab_password_hash = str(homelab_sec.get("password_hash") or "").strip()
    homelab_allow_remote_stdio_mcp = bool(homelab_sec.get("allow_remote_stdio_mcp", False))
    homelab_ssh_enabled = bool(homelab_sec.get("ssh_enabled", False))
    homelab_ssh_target = str(homelab_sec.get("ssh_target") or "").strip()
    try:
        homelab_ssh_port = max(1, min(65535, int(homelab_sec.get("ssh_port", 22))))
    except (TypeError, ValueError):
        homelab_ssh_port = 22

    sched_timeout_raw = (
        environ.get("LLMCTL_SCHEDULER_TIMEOUT")
        or scheduler_sec.get("timeout")
        or scheduler_sec.get("timeout_s")
        or DEFAULT_SCHEDULER_TIMEOUT
    )
    try:
        scheduler_timeout = max(10, min(7200, int(sched_timeout_raw)))
    except (TypeError, ValueError):
        scheduler_timeout = DEFAULT_SCHEDULER_TIMEOUT

    sched_top_k_env = environ.get("LLMCTL_SCHEDULER_MCP_TOP_K", "").strip()
    sched_top_k_raw = (
        sched_top_k_env
        if sched_top_k_env
        else scheduler_sec.get("mcp_top_k", DEFAULT_SCHEDULER_MCP_TOP_K)
    )
    try:
        scheduler_mcp_top_k = max(0, min(20, int(sched_top_k_raw)))
    except (TypeError, ValueError):
        scheduler_mcp_top_k = DEFAULT_SCHEDULER_MCP_TOP_K

    return AppConfig(
        config_file=cfg_file,
        models_ini=models_ini,
        hf_cache=hf_cache,
        skills_dir=skills_dir,
        state_dir=state_dir,
        log_dir=log_dir,
        host=host,
        port=port,
        models_max=models_max,
        extra_args=extra_args,
        backend=backend,
        api_root=api_root,
        api_key=api_key,
        profile=active_profile,
        server_binary=server_binary,
        editor=editor,
        color=color_setting,
        lang=lang_setting,
        caveman=caveman_setting,
        hf_token=resolve_hf_token(env=environ, home=user_home),
        search_provider=search_provider,
        searxng_url=searxng_url,
        search_api_key=search_api_key,
        research_depth=research_depth,
        research_rigor=research_rigor,
        web_proxy=web_proxy,
        web_upstream_port=web_upstream_port,
        homelab_enabled=homelab_enabled,
        homelab_bind_host=homelab_bind_host,
        homelab_address=homelab_address,
        homelab_require_login=homelab_require_login,
        homelab_password_hash=homelab_password_hash,
        homelab_allow_remote_stdio_mcp=homelab_allow_remote_stdio_mcp,
        homelab_ssh_enabled=homelab_ssh_enabled,
        homelab_ssh_target=homelab_ssh_target,
        homelab_ssh_port=homelab_ssh_port,
        scheduler_timeout=scheduler_timeout,
        scheduler_mcp_top_k=scheduler_mcp_top_k,
        sys_platform=plat,
    )
