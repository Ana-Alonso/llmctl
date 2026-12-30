"""Native Caveman ultra-concise response mode (`off`, `lite`, `full`, `ultra`).

Reduces output token waste by stripping conversational filler, pleasantries, and hedging
while preserving code blocks, commands, file paths, JSON, and error strings verbatim.
Configurable via `config.toml` (`[ui] caveman`), `/caveman` slash command, and Web/Work UI.
"""

from __future__ import annotations

from typing import Any

VALID_CAVEMAN_LEVELS: tuple[str, ...] = ("off", "lite", "full", "ultra")
DEFAULT_CAVEMAN_LEVEL = "off"

_CAVEMAN_ALIASES: dict[str, str] = {
    "off": "off",
    "none": "off",
    "normal": "off",
    "0": "off",
    "false": "off",
    "desactivado": "off",
    "lite": "lite",
    "light": "lite",
    "1": "lite",
    "suave": "lite",
    "full": "full",
    "on": "full",
    "true": "full",
    "2": "full",
    "default": "full",
    "activo": "full",
    "ultra": "ultra",
    "ultracave": "ultra",
    "max": "ultra",
    "3": "ultra",
    "extremo": "ultra",
}

_CAVEMAN_PROMPTS: dict[str, str] = {
    "lite": (
        "[Modo Caveman: LITE]\n"
        "Responde de forma muy concisa y directa: elimina saludos, disculpas, relleno y "
        "repeticiones. Usa frases cortas o viñetas breves. Mantén EXACTOS e intactos el código, "
        "comandos, rutas de archivo, JSON y mensajes de error."
    ),
    "full": (
        "[Modo Caveman: FULL]\n"
        "Máxima densidad informativa, cero relleno conversacional. Sin saludos, sin cierres, "
        "sin rodeos ni parafrasear la pregunta. Estilo telegráfico (hechos, pasos y causa→solución "
        "en pocas palabras). NUNCA abrevies ni alteres bloques de código, comandos CLI, rutas, "
        "símbolos, JSON ni errores literales."
    ),
    "ultra": (
        "[Modo Caveman: ULTRA]\n"
        "Compresión extrema estilo telegráfico: solo sustantivos, verbos clave, flechas (→) y "
        "viñetas mínimas. Elimina artículos y conectores prescindibles en prosa. "
        "EXCEPCIÓN ESTRICTA: bloques de código, comandos, rutas, nombres de variables, JSON y "
        "mensajes de error deben quedar 100% íntegros y literales."
    ),
}


def normalize_caveman_level(
    raw: str | bool | int | None,
    *,
    default: str = DEFAULT_CAVEMAN_LEVEL,
) -> str:
    """Normalize any user/config value into one of `off`, `lite`, `full`, `ultra`."""
    if raw is None:
        return default
    if isinstance(raw, bool):
        return "full" if raw else "off"
    key = str(raw).strip().lower()
    if not key:
        return default
    return _CAVEMAN_ALIASES.get(key, default)


def caveman_system_prompt(level: str) -> str:
    """Return the system-prompt instruction block for *level*, or empty string if `off`."""
    clean = normalize_caveman_level(level)
    return _CAVEMAN_PROMPTS.get(clean, "")


def apply_caveman_to_messages(
    messages: list[dict[str, Any]],
    level: str,
) -> list[dict[str, Any]]:
    """Return a copy of *messages* with the Caveman system instruction injected if active."""
    block = caveman_system_prompt(level)
    if not block:
        return list(messages)
    out = [dict(m) for m in messages]
    if out and str(out[0].get("role") or "") == "system":
        existing = str(out[0].get("content") or "").strip()
        if "[Modo Caveman:" not in existing:
            out[0]["content"] = f"{existing}\n\n{block}" if existing else block
    else:
        out.insert(0, {"role": "system", "content": block})
    return out


def parse_caveman_slash_command(text: str) -> tuple[bool, str | None, str]:
    """Parse `/caveman [level]` or `/ultracave` commands.

    Returns `(matched, new_level_or_none, reply_text)`:
    - If matched with no arg (e.g. `/caveman`), toggles between `full` and `off` (caller decides
      using `new_level_or_none == "__toggle__"`).
    - If matched with a valid arg, returns `(True, normalized_level, "")`.
    - If matched with an invalid arg, returns `(True, None, error_help_text)`.
    """
    stripped = (text or "").strip()
    if not stripped.startswith("/"):
        return False, None, ""
    parts = stripped.split()
    cmd = parts[0].lower()
    if cmd == "/ultracave":
        return True, "ultra", ""
    if cmd != "/caveman":
        return False, None, ""
    if len(parts) == 1:
        return True, "__toggle__", ""
    arg = parts[1].strip().lower()
    if arg in _CAVEMAN_ALIASES:
        return True, _CAVEMAN_ALIASES[arg], ""
    return (
        True,
        None,
        "Uso: `/caveman [off|lite|full|ultra]` (sin argumento alterna `full`/`off`).",
    )
