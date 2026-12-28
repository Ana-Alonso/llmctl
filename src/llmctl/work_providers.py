"""Isolated cloud & local model providers exclusively for `llmctl work` agent mode.

This module is strictly scoped to `llmctl work` (Cline / Orca AI-style coding agent mode).
Standard `llmctl web` and `llmctl chat` remain 100% local/private and never import or read
external provider credentials from this module.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import uuid
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.http_client import HttpError, request_json, stream_sse_json, validate_http_url
from llmctl.presets import atomic_write_text

SUPPORTED_WORK_PROVIDER_KINDS: tuple[str, ...] = ("local", "anthropic", "gemini", "openai")

DEFAULT_PROVIDER_BASE_URLS: dict[str, str] = {
    "local": "",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "openai": "https://api.openai.com/v1",
}

DEFAULT_PROVIDER_ENV_VARS: dict[str, tuple[str, ...]] = {
    "local": (),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openai": ("OPENAI_API_KEY",),
}

RECOMMENDED_PROVIDER_MODELS: dict[str, tuple[str, ...]] = {
    "local": (),
    "anthropic": (
        "claude-sonnet-4-5",
        "claude-opus-4-1",
        "claude-3-7-sonnet-latest",
        "claude-3-5-haiku-latest",
    ),
    "gemini": (
        "gemini-2.5-pro",
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
    ),
    "openai": (
        "gpt-5-codex",
        "codex-mini-latest",
        "gpt-4.1",
        "o4-mini",
        "o3",
    ),
}

_ANTHROPIC_VERSION = "2023-06-01"
_PROFILE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,47}$")


class WorkProviderError(Exception):
    """Raised when a work-mode provider configuration or request is invalid."""


@dataclass(slots=True)
class WorkProviderProfile:
    """Single model provider profile available exclusively inside `llmctl work`."""

    name: str
    kind: str  # "local" | "anthropic" | "gemini" | "openai"
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    api_key_env: str = ""
    enabled: bool = True
    extra_headers: dict[str, str] = field(default_factory=dict)

    def effective_base_url(self, config: AppConfig | None = None) -> str:
        raw = self.base_url.strip().rstrip("/")
        if raw:
            return raw
        if self.kind == "local" and config is not None:
            return config.api_root.rstrip("/")
        return DEFAULT_PROVIDER_BASE_URLS.get(self.kind, "")

    def resolve_api_key(self) -> str:
        if self.api_key.strip():
            return self.api_key.strip()
        if self.api_key_env.strip():
            val = os.environ.get(self.api_key_env.strip(), "").strip()
            if val:
                return val
        for env_name in DEFAULT_PROVIDER_ENV_VARS.get(self.kind, ()):
            val = os.environ.get(env_name, "").strip()
            if val:
                return val
        return ""

    def has_credentials(self) -> bool:
        if self.kind == "local":
            return True
        return bool(self.resolve_api_key())

    def masked_api_key(self) -> str:
        if self.kind == "local":
            return ""
        if self.api_key.strip():
            raw = self.api_key.strip()
            if len(raw) <= 8:
                return "***"
            return f"{raw[:4]}...{raw[-4:]}"
        if self.api_key_env.strip():
            return f"env:{self.api_key_env.strip()}"
        for env_name in DEFAULT_PROVIDER_ENV_VARS.get(self.kind, ()):
            if os.environ.get(env_name, "").strip():
                return f"env:{env_name}"
        return ""

    def to_public_dict(self, config: AppConfig | None = None) -> dict[str, Any]:
        """Return a UI/API-safe dictionary that NEVER exposes raw API keys."""
        return {
            "name": self.name,
            "kind": self.kind,
            "model": self.model,
            "base_url": self.effective_base_url(config),
            "api_key_masked": self.masked_api_key(),
            "api_key_env": self.api_key_env,
            "has_credentials": self.has_credentials(),
            "enabled": self.enabled,
            "recommended_models": list(RECOMMENDED_PROVIDER_MODELS.get(self.kind, ())),
        }

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "model": self.model,
            "base_url": self.base_url,
            "api_key": self.api_key,
            "api_key_env": self.api_key_env,
            "enabled": self.enabled,
            "extra_headers": dict(self.extra_headers),
        }


@dataclass(slots=True)
class WorkProvidersConfig:
    """Persisted work-mode provider registry."""

    active_profile: str = "local"
    profiles: dict[str, WorkProviderProfile] = field(default_factory=dict)

    def get_active(self) -> WorkProviderProfile:
        if self.active_profile in self.profiles:
            return self.profiles[self.active_profile]
        if "local" in self.profiles:
            return self.profiles["local"]
        return WorkProviderProfile(name="local", kind="local")


@dataclass(slots=True)
class WorkStreamEvent:
    """Provider-agnostic streaming event yielded to the `llmctl work` agent loop."""

    kind: str  # "token" | "thinking" | "tool_call" | "usage" | "done"
    text: str = ""
    tool_call: dict[str, Any] | None = None
    usage: dict[str, int] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_profile_name(raw: str) -> str:
    slug = (raw or "").strip().lower()
    if not _PROFILE_NAME_RE.match(slug):
        raise WorkProviderError(
            "Nombre de perfil inválido. Usa 1-48 caracteres en minúscula (a-z, 0-9, '.', '_', '-')."
        )
    return slug


def work_providers_path(config: AppConfig) -> Path:
    """Return the isolated work-mode providers file path (separate from standard config)."""
    return config.config_file.parent / "work_providers.json"


def _default_profiles() -> dict[str, WorkProviderProfile]:
    return {
        "local": WorkProviderProfile(name="local", kind="local", model="", enabled=True),
    }


def load_work_providers(config: AppConfig) -> WorkProvidersConfig:
    """Load `work_providers.json` (always ensuring the built-in `local` profile exists)."""
    path = work_providers_path(config)
    profiles = _default_profiles()
    active = "local"
    if path.is_file():
        with contextlib.suppress(OSError, json.JSONDecodeError, ValueError):
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw_active = str(raw.get("active_profile") or "local").strip().lower()
                raw_profiles = raw.get("profiles")
                if isinstance(raw_profiles, dict):
                    for key, item in raw_profiles.items():
                        if not isinstance(item, dict):
                            continue
                        kind = str(item.get("kind") or "").strip().lower()
                        if kind not in SUPPORTED_WORK_PROVIDER_KINDS:
                            continue
                        name = str(item.get("name") or key).strip().lower()
                        if not _PROFILE_NAME_RE.match(name):
                            continue
                        raw_headers = item.get("extra_headers")
                        headers: dict[str, str] = {}
                        if isinstance(raw_headers, dict):
                            headers = {
                                str(hk): str(hv)
                                for hk, hv in raw_headers.items()
                                if str(hk).strip()
                            }
                        profiles[name] = WorkProviderProfile(
                            name=name,
                            kind=kind,
                            model=str(item.get("model") or "").strip(),
                            base_url=str(item.get("base_url") or "").strip(),
                            api_key=str(item.get("api_key") or "").strip(),
                            api_key_env=str(item.get("api_key_env") or "").strip(),
                            enabled=bool(item.get("enabled", True)),
                            extra_headers=headers,
                        )
                if raw_active in profiles:
                    active = raw_active
    return WorkProvidersConfig(active_profile=active, profiles=profiles)


def save_work_providers(config: AppConfig, data: WorkProvidersConfig) -> Path:
    """Persist `work_providers.json` atomically with strict 0600 permissions."""
    path = work_providers_path(config)
    payload = {
        "active_profile": data.active_profile if data.active_profile in data.profiles else "local",
        "profiles": {
            name: prof.to_storage_dict()
            for name, prof in sorted(data.profiles.items(), key=lambda kv: kv[0])
        },
    }
    atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    with contextlib.suppress(OSError):
        path.chmod(0o600)
    return path


def upsert_work_provider(
    config: AppConfig,
    *,
    name: str,
    kind: str,
    model: str = "",
    base_url: str = "",
    api_key: str | None = None,
    api_key_env: str = "",
    enabled: bool = True,
    activate: bool = False,
) -> WorkProvidersConfig:
    """Create or update a work-mode provider profile."""
    slug = normalize_profile_name(name)
    norm_kind = (kind or "").strip().lower()
    if norm_kind not in SUPPORTED_WORK_PROVIDER_KINDS:
        opts = ", ".join(SUPPORTED_WORK_PROVIDER_KINDS)
        raise WorkProviderError(f"Proveedor no soportado: {kind!r}. Válidos: {opts}.")
    clean_url = base_url.strip().rstrip("/")
    if clean_url:
        try:
            validate_http_url(clean_url)
        except ValueError as exc:
            raise WorkProviderError(str(exc)) from exc

    data = load_work_providers(config)
    existing = data.profiles.get(slug)
    final_key = (
        existing.api_key if (api_key is None and existing is not None) else (api_key or "").strip()
    )
    final_model = model.strip() or (
        existing.model
        if existing is not None and existing.kind == norm_kind
        else (RECOMMENDED_PROVIDER_MODELS.get(norm_kind) or ("",))[0]
    )
    data.profiles[slug] = WorkProviderProfile(
        name=slug,
        kind=norm_kind,
        model=final_model,
        base_url=clean_url or (existing.base_url if existing and not base_url else ""),
        api_key=final_key,
        api_key_env=api_key_env.strip() or (existing.api_key_env if existing else ""),
        enabled=enabled,
        extra_headers=dict(existing.extra_headers) if existing else {},
    )
    if activate:
        data.active_profile = slug
    save_work_providers(config, data)
    return data


def remove_work_provider(config: AppConfig, name: str) -> bool:
    """Delete a custom work-mode provider profile (built-in `local` cannot be removed)."""
    slug = (name or "").strip().lower()
    if slug == "local":
        raise WorkProviderError("El perfil 'local' integrado no se puede eliminar.")
    data = load_work_providers(config)
    if slug not in data.profiles:
        return False
    del data.profiles[slug]
    if data.active_profile == slug:
        data.active_profile = "local"
    save_work_providers(config, data)
    return True


def set_active_work_provider(config: AppConfig, name: str) -> WorkProvidersConfig:
    """Switch the active work-mode provider profile."""
    slug = (name or "").strip().lower()
    data = load_work_providers(config)
    if slug not in data.profiles:
        raise WorkProviderError(f"Perfil de proveedor no encontrado: {slug!r}.")
    data.active_profile = slug
    save_work_providers(config, data)
    return data


# ---------------------------------------------------------------------------
# Protocol translators (OpenAI-compatible, Anthropic Messages, Gemini v1beta)
# ---------------------------------------------------------------------------


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                txt = str(item.get("text") or "")
                if txt:
                    parts.append(txt)
        return "\n".join(parts)
    return str(content or "")


def _parse_json_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        with contextlib.suppress(json.JSONDecodeError):
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
    return {}


def build_anthropic_payload(
    model: str,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    stream: bool = True,
) -> dict[str, Any]:
    """Translate OpenAI-style chat messages + tools into Anthropic `/v1/messages` JSON."""
    sys_parts: list[str] = []
    anth_msgs: list[dict[str, Any]] = []

    for msg in messages:
        role = str(msg.get("role") or "")
        if role == "system":
            txt = _message_text(msg.get("content")).strip()
            if txt:
                sys_parts.append(txt)
            continue

        if role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": str(msg.get("tool_call_id") or f"tool_{uuid.uuid4().hex[:8]}"),
                "content": _message_text(msg.get("content")),
            }
            if (
                anth_msgs
                and anth_msgs[-1]["role"] == "user"
                and isinstance(anth_msgs[-1]["content"], list)
            ):
                anth_msgs[-1]["content"].append(block)
            else:
                anth_msgs.append({"role": "user", "content": [block]})
            continue

        if role == "assistant":
            blocks: list[dict[str, Any]] = []
            txt = _message_text(msg.get("content")).strip()
            if txt:
                blocks.append({"type": "text", "text": txt})
            raw_tcs = msg.get("tool_calls")
            if isinstance(raw_tcs, list):
                for tc in raw_tcs:
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                    fn_name = str(fn.get("name") or "").strip()
                    if not fn_name:
                        continue
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": str(tc.get("id") or f"toolu_{uuid.uuid4().hex[:10]}"),
                            "name": fn_name,
                            "input": _parse_json_args(fn.get("arguments")),
                        }
                    )
            if blocks:
                anth_msgs.append({"role": "assistant", "content": blocks})
            continue

        # Default user message
        txt = _message_text(msg.get("content"))
        if anth_msgs and anth_msgs[-1]["role"] == "user":
            prev = anth_msgs[-1]["content"]
            if isinstance(prev, list):
                prev.append({"type": "text", "text": txt})
            else:
                anth_msgs[-1]["content"] = f"{prev}\n\n{txt}"
        else:
            anth_msgs.append({"role": "user", "content": txt})

    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens or 8192,
        "messages": anth_msgs or [{"role": "user", "content": "Hello"}],
        "stream": stream,
    }
    if sys_parts:
        payload["system"] = "\n\n".join(sys_parts)
    if temperature is not None:
        payload["temperature"] = temperature
    if tools:
        anth_tools: list[dict[str, Any]] = []
        for t in tools:
            fn = t.get("function") if isinstance(t, dict) else None
            if not isinstance(fn, dict):
                continue
            name = str(fn.get("name") or "").strip()
            if not name:
                continue
            anth_tools.append(
                {
                    "name": name,
                    "description": str(fn.get("description") or ""),
                    "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
                }
            )
        if anth_tools:
            payload["tools"] = anth_tools
    return payload


def build_gemini_payload(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Translate OpenAI-style chat messages + tools into Gemini `generateContent` JSON."""
    sys_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    call_id_to_name: dict[str, str] = {}

    for msg in messages:
        role = str(msg.get("role") or "")
        if role == "system":
            txt = _message_text(msg.get("content")).strip()
            if txt:
                sys_parts.append(txt)
            continue

        if role == "assistant":
            parts: list[dict[str, Any]] = []
            txt = _message_text(msg.get("content")).strip()
            if txt:
                parts.append({"text": txt})
            raw_tcs = msg.get("tool_calls")
            if isinstance(raw_tcs, list):
                for tc in raw_tcs:
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                    fn_name = str(fn.get("name") or "").strip()
                    if not fn_name:
                        continue
                    tc_id = str(tc.get("id") or "")
                    if tc_id:
                        call_id_to_name[tc_id] = fn_name
                    parts.append(
                        {
                            "functionCall": {
                                "name": fn_name,
                                "args": _parse_json_args(fn.get("arguments")),
                            }
                        }
                    )
            if parts:
                contents.append({"role": "model", "parts": parts})
            continue

        if role == "tool":
            tc_id = str(msg.get("tool_call_id") or "")
            fn_name = str(msg.get("name") or call_id_to_name.get(tc_id) or "tool")
            part = {
                "functionResponse": {
                    "name": fn_name,
                    "response": {"result": _message_text(msg.get("content"))},
                }
            }
            if contents and contents[-1]["role"] == "user":
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": "user", "parts": [part]})
            continue

        # Default user message
        txt = _message_text(msg.get("content"))
        if contents and contents[-1]["role"] == "user":
            contents[-1]["parts"].append({"text": txt})
        else:
            contents.append({"role": "user", "parts": [{"text": txt}]})

    payload: dict[str, Any] = {
        "contents": contents or [{"role": "user", "parts": [{"text": "Hello"}]}],
    }
    if sys_parts:
        payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(sys_parts)}]}
    gen_cfg: dict[str, Any] = {}
    if temperature is not None:
        gen_cfg["temperature"] = temperature
    if max_tokens is not None:
        gen_cfg["maxOutputTokens"] = max_tokens
    if gen_cfg:
        payload["generationConfig"] = gen_cfg
    if tools:
        decls: list[dict[str, Any]] = []
        for t in tools:
            fn = t.get("function") if isinstance(t, dict) else None
            if not isinstance(fn, dict):
                continue
            name = str(fn.get("name") or "").strip()
            if not name:
                continue
            decl: dict[str, Any] = {
                "name": name,
                "description": str(fn.get("description") or ""),
            }
            params = fn.get("parameters")
            if isinstance(params, dict):
                decl["parameters"] = params
            decls.append(decl)
        if decls:
            payload["tools"] = [{"functionDeclarations": decls}]
    return payload


def _stream_openai_compatible(
    url: str,
    *,
    model: str,
    api_key: str,
    extra_headers: dict[str, str],
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    temperature: float | None,
    max_tokens: int | None,
    timeout: float,
    cancel_check: Callable[[], bool] | None,
) -> Iterator[WorkStreamEvent]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
    }
    if tools:
        payload["tools"] = tools
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    pending_tools: dict[int, dict[str, Any]] = {}
    usage_seen: dict[str, int] | None = None

    for chunk in stream_sse_json(
        url,
        payload=payload,
        token=api_key or None,
        headers=extra_headers or None,
        timeout=timeout,
        cancel_check=cancel_check,
    ):
        raw_usage = chunk.get("usage")
        if isinstance(raw_usage, dict):
            usage_seen = {
                "prompt_tokens": int(raw_usage.get("prompt_tokens") or 0),
                "completion_tokens": int(raw_usage.get("completion_tokens") or 0),
            }
        choices = chunk.get("choices")
        if not isinstance(choices, list) or not choices:
            continue
        choice0 = choices[0] if isinstance(choices[0], dict) else {}
        delta = choice0.get("delta") or choice0.get("message")
        if not isinstance(delta, dict):
            continue

        reasoning = delta.get("reasoning_content")
        if isinstance(reasoning, str) and reasoning:
            yield WorkStreamEvent(kind="thinking", text=reasoning)

        content = delta.get("content")
        if isinstance(content, str) and content:
            yield WorkStreamEvent(kind="token", text=content)

        raw_tcs = delta.get("tool_calls")
        if isinstance(raw_tcs, list):
            for idx_pos, tc in enumerate(raw_tcs):
                if not isinstance(tc, dict):
                    continue
                idx = int(tc.get("index", idx_pos))
                slot = pending_tools.setdefault(
                    idx,
                    {
                        "id": f"call_{uuid.uuid4().hex[:10]}",
                        "type": "function",
                        "function": {"name": "", "arguments": ""},
                    },
                )
                if tc.get("id"):
                    slot["id"] = str(tc["id"])
                fn = tc.get("function")
                if isinstance(fn, dict):
                    if fn.get("name"):
                        slot["function"]["name"] += str(fn["name"])
                    if fn.get("arguments"):
                        slot["function"]["arguments"] += str(fn["arguments"])

    for idx in sorted(pending_tools):
        tc_obj = pending_tools[idx]
        if tc_obj["function"]["name"]:
            yield WorkStreamEvent(kind="tool_call", tool_call=tc_obj)
    if usage_seen is not None:
        yield WorkStreamEvent(kind="usage", usage=usage_seen)
    yield WorkStreamEvent(kind="done")


def _stream_anthropic(
    base_url: str,
    *,
    model: str,
    api_key: str,
    extra_headers: dict[str, str],
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    temperature: float | None,
    max_tokens: int | None,
    timeout: float,
    cancel_check: Callable[[], bool] | None,
) -> Iterator[WorkStreamEvent]:
    url = f"{base_url.rstrip('/')}/v1/messages"
    payload = build_anthropic_payload(
        model,
        messages,
        tools=tools,
        temperature=temperature,
        max_tokens=max_tokens,
        stream=True,
    )
    headers = {
        "x-api-key": api_key,
        "anthropic-version": _ANTHROPIC_VERSION,
        **extra_headers,
    }

    active_tools: dict[int, dict[str, Any]] = {}
    prompt_tokens = 0
    completion_tokens = 0

    for chunk in stream_sse_json(
        url,
        payload=payload,
        headers=headers,
        timeout=timeout,
        cancel_check=cancel_check,
    ):
        ev_type = str(chunk.get("type") or "")
        if ev_type == "message_start":
            msg_obj = chunk.get("message")
            if isinstance(msg_obj, dict) and isinstance(msg_obj.get("usage"), dict):
                prompt_tokens = int(msg_obj["usage"].get("input_tokens") or 0)
        elif ev_type == "content_block_start":
            idx = int(chunk.get("index") or 0)
            block = chunk.get("content_block")
            if isinstance(block, dict) and block.get("type") == "tool_use":
                active_tools[idx] = {
                    "id": str(block.get("id") or f"toolu_{uuid.uuid4().hex[:10]}"),
                    "type": "function",
                    "function": {
                        "name": str(block.get("name") or ""),
                        "arguments": "",
                    },
                }
        elif ev_type == "content_block_delta":
            idx = int(chunk.get("index") or 0)
            delta = chunk.get("delta")
            if not isinstance(delta, dict):
                continue
            d_type = str(delta.get("type") or "")
            if d_type == "text_delta":
                txt = str(delta.get("text") or "")
                if txt:
                    yield WorkStreamEvent(kind="token", text=txt)
            elif d_type == "thinking_delta":
                th = str(delta.get("thinking") or "")
                if th:
                    yield WorkStreamEvent(kind="thinking", text=th)
            elif d_type == "input_json_delta" and idx in active_tools:
                active_tools[idx]["function"]["arguments"] += str(delta.get("partial_json") or "")
        elif ev_type == "content_block_stop":
            idx = int(chunk.get("index") or 0)
            tc_done = active_tools.pop(idx, None)
            if tc_done is not None and tc_done["function"]["name"]:
                if not tc_done["function"]["arguments"].strip():
                    tc_done["function"]["arguments"] = "{}"
                yield WorkStreamEvent(kind="tool_call", tool_call=tc_done)
        elif ev_type == "message_delta":
            u_obj = chunk.get("usage")
            if isinstance(u_obj, dict):
                completion_tokens = int(u_obj.get("output_tokens") or completion_tokens)

    # Flush any unclosed tool block
    for idx in sorted(active_tools):
        tc_done = active_tools[idx]
        if tc_done["function"]["name"]:
            if not tc_done["function"]["arguments"].strip():
                tc_done["function"]["arguments"] = "{}"
            yield WorkStreamEvent(kind="tool_call", tool_call=tc_done)

    if prompt_tokens or completion_tokens:
        yield WorkStreamEvent(
            kind="usage",
            usage={"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        )
    yield WorkStreamEvent(kind="done")


def _stream_gemini(
    base_url: str,
    *,
    model: str,
    api_key: str,
    extra_headers: dict[str, str],
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    temperature: float | None,
    max_tokens: int | None,
    timeout: float,
    cancel_check: Callable[[], bool] | None,
) -> Iterator[WorkStreamEvent]:
    clean_model = model.removeprefix("models/")
    url = f"{base_url.rstrip('/')}/models/{clean_model}:streamGenerateContent?alt=sse"
    payload = build_gemini_payload(
        messages,
        tools=tools,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    headers = {"x-goog-api-key": api_key, **extra_headers}
    usage_seen: dict[str, int] | None = None

    for chunk in stream_sse_json(
        url,
        payload=payload,
        headers=headers,
        timeout=timeout,
        cancel_check=cancel_check,
    ):
        u_meta = chunk.get("usageMetadata")
        if isinstance(u_meta, dict):
            usage_seen = {
                "prompt_tokens": int(u_meta.get("promptTokenCount") or 0),
                "completion_tokens": int(u_meta.get("candidatesTokenCount") or 0),
            }
        candidates = chunk.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            continue
        cand0 = candidates[0] if isinstance(candidates[0], dict) else {}
        content = cand0.get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        if not isinstance(parts, list):
            continue
        for part in parts:
            if not isinstance(part, dict):
                continue
            if "text" in part and isinstance(part["text"], str) and part["text"]:
                if part.get("thought"):
                    yield WorkStreamEvent(kind="thinking", text=part["text"])
                else:
                    yield WorkStreamEvent(kind="token", text=part["text"])
            elif isinstance(part.get("functionCall"), dict):
                fc = part["functionCall"]
                fn_name = str(fc.get("name") or "").strip()
                if fn_name:
                    args_obj = fc.get("args") if isinstance(fc.get("args"), dict) else {}
                    yield WorkStreamEvent(
                        kind="tool_call",
                        tool_call={
                            "id": f"call_{uuid.uuid4().hex[:10]}",
                            "type": "function",
                            "function": {
                                "name": fn_name,
                                "arguments": json.dumps(args_obj, ensure_ascii=False),
                            },
                        },
                    )

    if usage_seen is not None:
        yield WorkStreamEvent(kind="usage", usage=usage_seen)
    yield WorkStreamEvent(kind="done")


def stream_work_completion(
    config: AppConfig,
    profile: WorkProviderProfile,
    messages: list[dict[str, Any]],
    *,
    model_override: str = "",
    tools: list[dict[str, Any]] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: float = 180.0,
    cancel_check: Callable[[], bool] | None = None,
) -> Iterator[WorkStreamEvent]:
    """Stream normalized completion events from the selected work-mode provider."""
    model = model_override.strip() or profile.model.strip()
    if not model and profile.kind != "local":
        defaults = RECOMMENDED_PROVIDER_MODELS.get(profile.kind, ())
        model = defaults[0] if defaults else ""
    if not model:
        raise WorkProviderError(
            f"No hay modelo configurado para el proveedor '{profile.name}'. "
            "Indica un modelo con `--model` o en `llmctl work providers add`."
        )

    base_url = profile.effective_base_url(config)
    if profile.kind == "local":
        url = f"{base_url.rstrip('/')}/v1/chat/completions"
        yield from _stream_openai_compatible(
            url,
            model=model,
            api_key=config.api_key or "",
            extra_headers=profile.extra_headers,
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            cancel_check=cancel_check,
        )
        return

    api_key = profile.resolve_api_key()
    if not api_key:
        env_hint = " / ".join(DEFAULT_PROVIDER_ENV_VARS.get(profile.kind, ()))
        raise WorkProviderError(
            f"Falta API key para el proveedor '{profile.name}' ({profile.kind}). "
            f"Configúrala con `llmctl work providers add {profile.name} --kind {profile.kind} "
            f"--api-key ...` o exporta `{env_hint}`."
        )

    if profile.kind == "openai":
        url = f"{base_url.rstrip('/')}/chat/completions"
        yield from _stream_openai_compatible(
            url,
            model=model,
            api_key=api_key,
            extra_headers=profile.extra_headers,
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            cancel_check=cancel_check,
        )
        return

    if profile.kind == "anthropic":
        yield from _stream_anthropic(
            base_url,
            model=model,
            api_key=api_key,
            extra_headers=profile.extra_headers,
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            cancel_check=cancel_check,
        )
        return

    if profile.kind == "gemini":
        yield from _stream_gemini(
            base_url,
            model=model,
            api_key=api_key,
            extra_headers=profile.extra_headers,
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            cancel_check=cancel_check,
        )
        return

    raise WorkProviderError(f"Tipo de proveedor no soportado: {profile.kind!r}")


def test_work_provider(
    config: AppConfig,
    profile: WorkProviderProfile,
    *,
    timeout: float = 10.0,
) -> tuple[bool, str]:
    """Verify connectivity and credentials for a work-mode provider profile."""
    base_url = profile.effective_base_url(config).rstrip("/")
    try:
        if profile.kind == "local":
            data = request_json(
                f"{base_url}/v1/models",
                token=config.api_key or None,
                timeout=timeout,
            )
            models = data.get("data") if isinstance(data, dict) else []
            count = len(models) if isinstance(models, list) else 0
            return True, f"Local llama-server accesible ({count} modelo(s) en {base_url})."

        api_key = profile.resolve_api_key()
        if not api_key:
            return False, f"Falta API key para '{profile.name}' ({profile.kind})."

        if profile.kind == "openai":
            data = request_json(
                f"{base_url}/models",
                token=api_key,
                headers=profile.extra_headers or None,
                timeout=timeout,
            )
            models = data.get("data") if isinstance(data, dict) else []
            count = len(models) if isinstance(models, list) else 0
            return True, f"OpenAI/Codex API accesible ({count} modelos listados)."

        if profile.kind == "anthropic":
            data = request_json(
                f"{base_url}/v1/models",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": _ANTHROPIC_VERSION,
                    **profile.extra_headers,
                },
                timeout=timeout,
            )
            models = data.get("data") if isinstance(data, dict) else []
            count = len(models) if isinstance(models, list) else 0
            return True, f"Anthropic API accesible ({count} modelos listados)."

        if profile.kind == "gemini":
            data = request_json(
                f"{base_url}/models",
                headers={"x-goog-api-key": api_key, **profile.extra_headers},
                timeout=timeout,
            )
            models = data.get("models") if isinstance(data, dict) else []
            count = len(models) if isinstance(models, list) else 0
            return True, f"Gemini API accesible ({count} modelos listados)."

        return False, f"Proveedor desconocido: {profile.kind}"
    except (HttpError, ValueError, OSError) as exc:
        return False, str(exc)


def run_work_providers_cmd(config: AppConfig, console: Any, args: Any) -> int:
    """Handle `llmctl work providers <list|add|use|rm|test>` CLI commands."""
    action = str(getattr(args, "work_providers_cmd", None) or "list").strip().lower()

    if action in {"list", "ls"}:
        data = load_work_providers(config)
        items = [
            {
                **prof.to_public_dict(config),
                "active": name == data.active_profile,
            }
            for name, prof in sorted(data.profiles.items(), key=lambda kv: kv[0])
        ]
        if console.json_mode:
            console.emit_json(
                {
                    "ok": True,
                    "active_profile": data.active_profile,
                    "storage_path": str(work_providers_path(config)),
                    "providers": items,
                }
            )
            return 0
        rows = [
            [
                f"* {it['name']}" if it["active"] else it["name"],
                it["kind"],
                it["model"] or "-",
                it["api_key_masked"] or ("local" if it["kind"] == "local" else "(sin clave)"),
                it["base_url"] or "-",
            ]
            for it in items
        ]
        console.header("Proveedores de `llmctl work` (aislados del modo local estándar)")
        console.print_table(["PERFIL", "TIPO", "MODELO", "CREDENCIALES", "ENDPOINT"], rows)
        return 0

    if action == "add":
        name = str(getattr(args, "name", "") or "").strip()
        kind = str(getattr(args, "kind", "") or "").strip().lower()
        model = str(getattr(args, "model", "") or "").strip()
        base_url = str(getattr(args, "base_url", "") or "").strip()
        api_key = getattr(args, "provider_api_key", None)
        api_key_env = str(getattr(args, "api_key_env", "") or "").strip()
        activate = bool(getattr(args, "use", False))
        try:
            data = upsert_work_provider(
                config,
                name=name,
                kind=kind,
                model=model,
                base_url=base_url,
                api_key=api_key,
                api_key_env=api_key_env,
                activate=activate,
            )
        except WorkProviderError as exc:
            console.error(str(exc))
            return 1
        saved = data.profiles[normalize_profile_name(name)]
        if console.json_mode:
            console.emit_json(
                {
                    "ok": True,
                    "active_profile": data.active_profile,
                    "provider": saved.to_public_dict(config),
                }
            )
            return 0
        console.ok(
            f"Perfil '{saved.name}' ({saved.kind}, modelo={saved.model or '-'}) guardado en "
            f"{work_providers_path(config)} (0600)."
        )
        if activate:
            console.info(f"Perfil activo de `llmctl work`: {data.active_profile}")
        return 0

    if action == "use":
        name = str(getattr(args, "name", "") or "").strip()
        try:
            data = set_active_work_provider(config, name)
        except WorkProviderError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "active_profile": data.active_profile})
            return 0
        console.ok(f"Perfil activo de `llmctl work` cambiado a '{data.active_profile}'.")
        return 0

    if action in {"rm", "remove", "delete"}:
        name = str(getattr(args, "name", "") or "").strip()
        try:
            removed = remove_work_provider(config, name)
        except WorkProviderError as exc:
            console.error(str(exc))
            return 1
        if not removed:
            console.error(f"Perfil de proveedor no encontrado: '{name}'.")
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "removed": name.lower()})
            return 0
        console.ok(f"Perfil '{name.lower()}' eliminado.")
        return 0

    if action == "test":
        data = load_work_providers(config)
        target_name = str(getattr(args, "name", "") or "").strip().lower() or data.active_profile
        prof = data.profiles.get(target_name)
        if prof is None:
            console.error(f"Perfil de proveedor no encontrado: '{target_name}'.")
            return 1
        ok, msg = test_work_provider(config, prof)
        if console.json_mode:
            console.emit_json({"ok": ok, "profile": prof.name, "kind": prof.kind, "message": msg})
            return 0 if ok else 1
        if ok:
            console.ok(f"[{prof.name}] {msg}")
            return 0
        console.error(f"[{prof.name}] {msg}")
        return 1

    console.error(f"Acción desconocida de `llmctl work providers`: {action}")
    return 1
