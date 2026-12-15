"""Zero-dependency persistent user memory (`user_memory.json`) that learns from chats."""

from __future__ import annotations

import contextlib
import json
import os
import threading
import uuid
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig, _restrict_file_permissions
from llmctl.http_client import HttpError, request_json

MAX_MEMORY_FACTS = 60
VALID_MEMORY_CATEGORIES = frozenset({"perfil", "preferencia", "tecnologia", "proyecto", "contexto"})
_MEMORY_LOCK = threading.Lock()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class MemoryFact:
    """One durable user preference or personal context fact learned from chat."""

    id: str
    text: str
    category: str = "contexto"
    source_conv_id: str = ""
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MemoryFact:
        cat = str(data.get("category") or "contexto").strip().lower()
        if cat not in VALID_MEMORY_CATEGORIES:
            cat = "contexto"
        now = _utc_now()
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:10]).strip(),
            text=str(data.get("text") or "").strip(),
            category=cat,
            source_conv_id=str(data.get("source_conv_id") or "").strip(),
            created_at=str(data.get("created_at") or now),
            updated_at=str(data.get("updated_at") or now),
        )


@dataclass
class UserMemoryStore:
    """Persistent user context container saved with owner-only `0600` permissions."""

    enabled: bool = True
    facts: list[MemoryFact] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "facts": [f.to_dict() for f in self.facts],
        }


def user_memory_path(config: AppConfig) -> Path:
    return config.config_file.parent / "user_memory.json"


def load_user_memory(config: AppConfig) -> UserMemoryStore:
    """Load persisted user memory from `<config_dir>/user_memory.json`."""
    path = user_memory_path(config)
    if not path.is_file():
        return UserMemoryStore()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return UserMemoryStore()
    if not isinstance(raw, dict):
        return UserMemoryStore()
    enabled = bool(raw.get("enabled", True))
    raw_facts = raw.get("facts")
    facts: list[MemoryFact] = []
    if isinstance(raw_facts, list):
        for item in raw_facts:
            if isinstance(item, dict):
                fact = MemoryFact.from_dict(item)
                if fact.text:
                    facts.append(fact)
    return UserMemoryStore(enabled=enabled, facts=facts)


def save_user_memory(config: AppConfig, store: UserMemoryStore) -> UserMemoryStore:
    """Atomically write user memory to disk with owner-only `0600` permissions."""
    path = user_memory_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(store.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    _restrict_file_permissions(tmp)
    os.replace(tmp, path)
    return store


def set_user_memory_enabled(config: AppConfig, enabled: bool) -> UserMemoryStore:
    with _MEMORY_LOCK:
        store = load_user_memory(config)
        store.enabled = bool(enabled)
        return save_user_memory(config, store)


def _normalize_fact_key(text: str) -> str:
    return " ".join(text.strip().lower().split())


def add_user_fact(
    config: AppConfig,
    text: str,
    *,
    category: str = "contexto",
    source_conv_id: str = "",
) -> MemoryFact | None:
    """Persist one deduplicated user memory fact (returns None if empty or already known)."""
    clean_text = " ".join(text.strip().split())[:240]
    if len(clean_text) < 4:
        return None
    clean_cat = category.strip().lower()
    if clean_cat not in VALID_MEMORY_CATEGORIES:
        clean_cat = "contexto"
    new_key = _normalize_fact_key(clean_text)

    with _MEMORY_LOCK:
        store = load_user_memory(config)
        for existing in store.facts:
            ex_key = _normalize_fact_key(existing.text)
            if ex_key == new_key or new_key in ex_key or ex_key in new_key:
                return None
        now = _utc_now()
        fact = MemoryFact(
            id=uuid.uuid4().hex[:10],
            text=clean_text,
            category=clean_cat,
            source_conv_id=source_conv_id.strip(),
            created_at=now,
            updated_at=now,
        )
        store.facts.insert(0, fact)
        if len(store.facts) > MAX_MEMORY_FACTS:
            store.facts = store.facts[:MAX_MEMORY_FACTS]
        save_user_memory(config, store)
    with contextlib.suppress(Exception):
        from llmctl.rag import index_document

        index_document(
            config,
            project_id="",
            source_type="memory",
            source_id=fact.id,
            title=f"Memoria · {fact.category}",
            text=f"[{fact.category}] {fact.text}",
        )
    return fact


def delete_user_fact(config: AppConfig, fact_id: str) -> bool:
    """Delete a single user memory fact by id (and remove its RAG chunk)."""
    target = fact_id.strip()
    if not target:
        return False
    removed_text = ""
    with _MEMORY_LOCK:
        store = load_user_memory(config)
        before = len(store.facts)
        for f in store.facts:
            if f.id == target:
                removed_text = f.text
                break
        store.facts = [f for f in store.facts if f.id != target]
        if len(store.facts) == before:
            return False
        save_user_memory(config, store)
    if removed_text:
        with contextlib.suppress(Exception):
            from llmctl.privacy import record_tombstone

            record_tombstone(config, "memory_facts", removed_text)
    with contextlib.suppress(Exception):
        from llmctl.rag import delete_source_chunks

        delete_source_chunks(config, source_type="memory", source_id=target)
    return True


def delete_user_facts_by_conv_ids(config: AppConfig, conv_ids: Iterable[str]) -> int:
    """Cascade-delete any user memory facts learned from the given conversation IDs."""
    targets = {cid.strip() for cid in conv_ids if cid and cid.strip()}
    if not targets:
        return 0
    removed_ids: list[str] = []
    with _MEMORY_LOCK:
        store = load_user_memory(config)
        kept: list[MemoryFact] = []
        for f in store.facts:
            if f.source_conv_id in targets:
                removed_ids.append(f.id)
            else:
                kept.append(f)
        if removed_ids:
            store.facts = kept
            save_user_memory(config, store)
    if removed_ids:
        with contextlib.suppress(Exception):
            from llmctl.rag import delete_source_chunks

            for fid in removed_ids:
                delete_source_chunks(config, source_type="memory", source_id=fid)
    return len(removed_ids)


def clear_user_memory(config: AppConfig) -> int:
    """Remove all learned user memory facts while keeping the enabled toggle."""
    removed_ids: list[str] = []
    with _MEMORY_LOCK:
        store = load_user_memory(config)
        removed_ids = [f.id for f in store.facts]
        store.facts = []
        save_user_memory(config, store)
    if removed_ids:
        with contextlib.suppress(Exception):
            from llmctl.rag import delete_source_chunks

            for fid in removed_ids:
                delete_source_chunks(config, source_type="memory", source_id=fid)
    return len(removed_ids)


def parse_learn_command(text: str) -> tuple[bool, str, str]:
    """Parse `/learn [[category]] <fact>` or bare `/learn` from chat input.

    Returns `(is_learn_command, category, fact_text)`.
    """
    stripped = text.strip()
    low = stripped.lower()
    if low == "/learn":
        return True, "contexto", ""
    if not low.startswith("/learn "):
        return False, "", text

    body = stripped[len("/learn") :].strip()
    category = "contexto"
    if body.startswith("[") and "]" in body:
        close_idx = body.find("]")
        cand = body[1:close_idx].strip().lower()
        if cand in VALID_MEMORY_CATEGORIES:
            category = cand
            body = body[close_idx + 1 :].strip()
    return True, category, body


def build_user_context_prompt(
    config: AppConfig,
    *,
    query: str = "",
    max_facts: int = 30,
    max_tokens: int | None = None,
) -> str:
    """Build a compact system-prompt block from persisted user memory (RAG-filtered when large)."""
    store = load_user_memory(config)
    if not store.enabled or not store.facts:
        return ""
    header = (
        "Contexto persistente conocido sobre el usuario (úsalo de forma natural cuando sea "
        "relevante, sin repetirlo innecesariamente):"
    )
    selected = store.facts[:max_facts]
    if query.strip() and len(store.facts) > 12:
        with contextlib.suppress(Exception):
            from llmctl.rag import search_rag

            hits = search_rag(
                config,
                query,
                project_id="",
                source_types=("memory",),
                top_k=min(10, max_facts),
            )
            if hits:
                by_id = {f.id: f for f in store.facts}
                rag_selected = [by_id[h.source_id] for h in hits if h.source_id in by_id]
                if rag_selected:
                    selected = rag_selected

    max_chars = int(max_tokens * 3.2) if (max_tokens and max_tokens > 0) else 3200
    lines = [header]
    used = len(header)
    for fact in selected:
        line = f"- [{fact.category}] {fact.text}"
        if used + len(line) + 1 > max_chars:
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines) if len(lines) > 1 else ""


def _strip_think_and_extract_json(raw: str) -> dict[str, Any] | None:
    """Remove optional `<think>...</think>` blocks and extract the outermost JSON object."""
    text = raw.strip()
    while True:
        start = text.find("<think>")
        if start == -1:
            break
        end = text.find("</think>", start + 7)
        if end == -1:
            text = text[:start]
            break
        text = text[:start] + text[end + 8 :]
    text = text.strip()
    first = text.find("{")
    last = text.rfind("}")
    if first == -1 or last == -1 or last <= first:
        return None
    try:
        parsed = json.loads(text[first : last + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def learn_from_exchange(
    config: AppConfig,
    *,
    model: str,
    user_message: str,
    assistant_message: str = "",
    conv_id: str = "",
    timeout: float = 20.0,
) -> list[MemoryFact]:
    """Ask the local model to extract durable user facts from a non-temporary chat turn."""
    store = load_user_memory(config)
    if not store.enabled:
        return []
    clean_user = user_message.strip()
    if len(clean_user) < 8 or not model.strip():
        return []

    existing_preview = "\n".join(f"- {f.text}" for f in store.facts[:20]) or "(ninguno)"
    extraction_system = (
        "Extrae SOLO hechos duraderos y útiles que el usuario haya revelado explícitamente "
        "sobre sí mismo (ubicación/ciudad, profesión/rol, idioma o estilo preferido, sistema "
        "operativo, hardware, stack tecnológico, intereses o proyectos recurrentes).\n"
        "REGLAS ESTRICTAS:\n"
        "- NO guardes preguntas puntuales, saludos, tareas efímeras ni conocimiento general.\n"
        "- NO guardes contraseñas, tokens, claves API ni datos bancarios.\n"
        "- NO repitas hechos que ya estén en la lista existente.\n"
        "- Si el mensaje del usuario no aporta ningún hecho duradero nuevo, devuelve "
        '{"facts": []}.\n'
        'Responde ÚNICAMENTE con JSON válido: {"facts": [{"text": "...", "category": '
        '"perfil|preferencia|tecnologia|proyecto|contexto"}]}'
    )
    user_payload = (
        f"Hechos ya conocidos:\n{existing_preview}\n\nMensaje del usuario:\n{clean_user[:1500]}\n"
    )
    if assistant_message.strip():
        user_payload += f"\nRespuesta (solo contexto):\n{assistant_message.strip()[:500]}\n"

    try:
        resp = request_json(
            config.chat_completions_url,
            method="POST",
            payload={
                "model": model.strip(),
                "messages": [
                    {"role": "system", "content": extraction_system},
                    {"role": "user", "content": user_payload},
                ],
                "temperature": 0.1,
                "max_tokens": 220,
                "stream": False,
            },
            token=config.api_key,
            timeout=timeout,
        )
    except (HttpError, OSError, ValueError):
        return []

    choices = resp.get("choices") if isinstance(resp, dict) else None
    if not isinstance(choices, list) or not choices:
        return []
    msg = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = str(msg.get("content") or "") if isinstance(msg, dict) else ""
    parsed = _strip_think_and_extract_json(content)
    if not parsed or not isinstance(parsed.get("facts"), list):
        return []

    added: list[MemoryFact] = []
    for entry in parsed["facts"][:3]:
        if isinstance(entry, str):
            text, cat = entry, "contexto"
        elif isinstance(entry, dict):
            text = str(entry.get("text") or "")
            cat = str(entry.get("category") or "contexto")
        else:
            continue
        fact = add_user_fact(config, text, category=cat, source_conv_id=conv_id)
        if fact is not None:
            added.append(fact)
    return added
