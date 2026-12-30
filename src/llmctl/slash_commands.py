"""Persistent user-defined `/` slash commands created via chat, Telegram, or Web UI."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig

_CMD_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_NON_SLUG_RE = re.compile(r"[^a-z0-9_-]+")

RESERVED_SLASH_COMMANDS = frozenset(
    {
        "learn",
        "start",
        "help",
        "ayuda",
        "status",
        "estado",
        "models",
        "modelos",
        "load",
        "cargar",
        "unload",
        "liberar",
        "tasks",
        "tareas",
        "mcps",
        "nueva",
        "nuevo",
        "reset",
        "clear",
        "ping",
        "caveman",
        "ultracave",
    }
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def slash_commands_path(config: AppConfig) -> Path:
    """Return the JSON storage path for custom `/` slash commands."""
    return config.config_file.parent / "slash_commands.json"


def normalize_command_name(raw: str) -> str:
    """Normalize a user command name into a clean lowercase slug without leading `/`."""
    cleaned = raw.strip().lstrip("/").lower()
    # Fold accented Latin characters (e.g. "resúmen" -> "resumen", "código" -> "codigo")
    normalized = unicodedata.normalize("NFKD", cleaned)
    ascii_str = normalized.encode("ascii", "ignore").decode("ascii")
    slug = _NON_SLUG_RE.sub("-", ascii_str).strip("-_")
    if not slug or not _CMD_SLUG_RE.match(slug):
        raise ValueError(
            "Nombre de comando inválido: usa letras, números, '-' o '_' (máximo 32 caracteres)."
        )
    if slug in RESERVED_SLASH_COMMANDS:
        raise ValueError(f"El comando '/{slug}' está reservado por llmctl. Elige otro nombre.")
    return slug


@dataclass
class CustomSlashCommand:
    """One user-defined reusable `/` prompt command."""

    name: str
    description: str
    prompt_template: str
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["cmd"] = f"/{self.name}"
        return data

    def expand(self, user_input: str = "") -> str:
        """Render *prompt_template* with optional trailing *user_input*."""
        clean_in = user_input.strip()
        tpl = self.prompt_template.strip()
        if "{{input}}" in tpl:
            return tpl.replace("{{input}}", clean_in).strip()
        if "{input}" in tpl:
            return tpl.replace("{input}", clean_in).strip()
        if clean_in:
            return f"{tpl}\n\nEntrada del usuario:\n{clean_in}"
        return tpl

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CustomSlashCommand | None:
        raw_name = str(data.get("name") or "").strip().lstrip("/").lower()
        if not raw_name or not _CMD_SLUG_RE.match(raw_name):
            return None
        tpl = str(data.get("prompt_template") or "").strip()
        if not tpl:
            return None
        desc = str(data.get("description") or "").strip() or f"Comando personalizado /{raw_name}"
        return cls(
            name=raw_name,
            description=desc[:140],
            prompt_template=tpl[:8000],
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
        )


def load_custom_slash_commands(config: AppConfig) -> list[CustomSlashCommand]:
    """Read all custom `/` slash commands sorted alphabetically by name."""
    path = slash_commands_path(config)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = raw.get("commands", []) if isinstance(raw, dict) else []
    out: list[CustomSlashCommand] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                cmd = CustomSlashCommand.from_dict(item)
                if cmd is not None:
                    out.append(cmd)
    out.sort(key=lambda c: c.name)
    return out


def _save_all_slash_commands(config: AppConfig, commands: list[CustomSlashCommand]) -> None:
    path = slash_commands_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "commands": [
            {
                "name": c.name,
                "description": c.description,
                "prompt_template": c.prompt_template,
                "created_at": c.created_at,
                "updated_at": c.updated_at,
            }
            for c in sorted(commands, key=lambda x: x.name)
        ]
    }
    from llmctl.fs_atomic import atomic_write_text

    atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n", mode=0o600)


def save_custom_slash_command(
    config: AppConfig,
    *,
    name: str,
    description: str,
    prompt_template: str,
) -> CustomSlashCommand:
    """Create or update a custom `/` slash command in `slash_commands.json`."""
    slug = normalize_command_name(name)
    tpl = prompt_template.strip()
    if not tpl:
        raise ValueError("La plantilla o instrucción del comando no puede estar vacía.")
    desc = description.strip()[:140] or f"Comando personalizado /{slug}"
    now = _utc_now()
    existing = load_custom_slash_commands(config)
    created_at = now
    kept: list[CustomSlashCommand] = []
    for item in existing:
        if item.name == slug:
            created_at = item.created_at or now
        else:
            kept.append(item)
    saved = CustomSlashCommand(
        name=slug,
        description=desc,
        prompt_template=tpl[:8000],
        created_at=created_at,
        updated_at=now,
    )
    kept.append(saved)
    _save_all_slash_commands(config, kept)
    return saved


def delete_custom_slash_command(config: AppConfig, name: str) -> bool:
    """Delete a custom `/` slash command by name. Returns True if it existed."""
    try:
        raw = normalize_command_name(name)
    except ValueError:
        raw = name.strip().lstrip("/").lower()
    if not raw:
        return False
    existing = load_custom_slash_commands(config)
    remaining = [c for c in existing if c.name != raw]
    if len(remaining) == len(existing):
        return False
    _save_all_slash_commands(config, remaining)
    return True


def expand_custom_slash_command(
    config: AppConfig, text: str
) -> tuple[CustomSlashCommand | None, str]:
    """If *text* starts with a saved custom `/<name>`, return `(cmd, expanded_prompt)`."""
    clean = text.strip()
    if not clean.startswith("/"):
        return None, text
    parts = clean.split(maxsplit=1)
    token = parts[0][1:].lower().split("@", 1)[0]
    rest = parts[1].strip() if len(parts) > 1 else ""
    if not token:
        return None, text
    for cmd in load_custom_slash_commands(config):
        if cmd.name == token:
            return cmd, cmd.expand(rest)
    return None, text
