"""Lightweight zero-dependency internationalization (`en` / `es`) for llmctl."""

from __future__ import annotations

import contextlib
import contextvars
import locale
import os
from collections.abc import Generator, Mapping
from typing import Any

SUPPORTED_LANGS = ("en", "es")

_ACTIVE_LANG: str = "en"
_CTX_LANG: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "llmctl_active_lang", default=None
)


def normalize_lang(raw: str | None) -> str | None:
    """Normalize a locale/language string to 'en' or 'es', or None if unset/'auto'."""
    if not raw:
        return None
    val = raw.strip().lower()
    if not val or val in {"auto", "c", "posix"}:
        return None
    if val.startswith("es") or val in {"spanish", "español", "espanol"}:
        return "es"
    if val.startswith("en") or val == "english":
        return "en"
    return None


def detect_system_lang(env: Mapping[str, str] | None = None) -> str:
    """Detect preferred UI language from environment or OS locale (defaults to 'en')."""
    environ = os.environ if env is None else env
    for key in ("LLMCTL_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        parsed = normalize_lang(environ.get(key))
        if parsed is not None:
            return parsed
    if env is None:
        try:
            sys_loc = locale.getlocale()[0]
        except Exception:
            sys_loc = None
        parsed = normalize_lang(sys_loc)
        if parsed is not None:
            return parsed
    return "en"


def resolve_lang(
    *,
    cli_lang: str | None = None,
    config_lang: str | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    """Resolve UI language: --lang > LLMCTL_LANG > config.toml [ui].lang > OS locale > 'en'."""
    environ = os.environ if env is None else env
    for candidate in (cli_lang, environ.get("LLMCTL_LANG"), config_lang):
        parsed = normalize_lang(candidate)
        if parsed is not None:
            return parsed
    return detect_system_lang(env=environ)


def set_lang(lang: str) -> str:
    """Set the process-default UI language ('en' or 'es') and return the normalized value."""
    global _ACTIVE_LANG
    resolved = normalize_lang(lang) or detect_system_lang()
    _ACTIVE_LANG = resolved
    return resolved


@contextlib.contextmanager
def language_scope(lang: str) -> Generator[str, None, None]:
    """Temporarily override the active UI language for the current thread/context only."""
    resolved = normalize_lang(lang) or get_lang()
    token = _CTX_LANG.set(resolved)
    try:
        yield resolved
    finally:
        _CTX_LANG.reset(token)


def get_lang() -> str:
    """Return the currently active UI language ('en' or 'es')."""
    ctx_val = _CTX_LANG.get()
    return ctx_val if ctx_val is not None else _ACTIVE_LANG


def is_spanish() -> bool:
    """Return True when the active UI language is Spanish."""
    return get_lang() == "es"


def tr(es: str, en: str, /, **kwargs: Any) -> str:
    """Return the localized string for the active language, optionally formatted."""
    template = es if get_lang() == "es" else en
    return template.format(**kwargs) if kwargs else template
