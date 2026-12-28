"""Scalable multi-user isolation and per-user node information-sharing policies.

Each user on a centralized llmctl server has strictly isolated local data (conversations,
projects, memory, scheduled tasks, MCPs, slash commands, RAG index, and node registry).
The primary ``default`` admin user maps directly to the base ``AppConfig`` paths for
100% backwards compatibility; every additional user gets an isolated workspace under
``<state_dir>/users/<user_id>/`` so user data can never mix.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import uuid
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmctl.config import (
    AppConfig,
    hash_web_password,
    verify_web_password,
)

DEFAULT_USER_ID = "default"
_SAFE_USER_RE = re.compile(r"[^a-z0-9_-]+")
VALID_SHARING_MODES: frozenset[str] = frozenset({"none", "all", "selected"})
VALID_SHARED_SCOPES: tuple[str, ...] = (
    "memory",
    "projects",
    "skills",
    "rag",
    "conversations",
)


def slugify_user_id(raw: str) -> str:
    """Normalize a username into a safe filesystem-isolated identifier."""
    cleaned = _SAFE_USER_RE.sub("-", raw.strip().lower()).strip("-_")
    return cleaned[:40] or "user"


@dataclass
class SharedSpace:
    """A user-defined shared dataset/folder shared across specific hybrid nodes."""

    id: str
    name: str
    location: str
    scopes: list[str] = field(default_factory=lambda: ["memory", "projects"])
    node_ids: list[str] = field(default_factory=list)  # empty = all allowed nodes
    description: str = ""
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> SharedSpace:
        scopes = [
            str(s).strip().lower()
            for s in (raw.get("scopes") or [])
            if str(s).strip().lower() in VALID_SHARED_SCOPES or str(s).strip().lower() == "files"
        ]
        node_ids = [str(n).strip() for n in (raw.get("node_ids") or []) if str(n).strip()]
        return cls(
            id=str(raw.get("id") or f"sp_{uuid.uuid4().hex[:8]}"),
            name=str(raw.get("name") or "Espacio compartido").strip()[:80],
            location=str(raw.get("location") or "").strip(),
            scopes=scopes or ["files"],
            node_ids=node_ids,
            description=str(raw.get("description") or "").strip()[:240],
            created_at=str(raw.get("created_at") or ""),
        )


@dataclass
class NodeSharingPolicy:
    """Per-user policy declaring whether, what, where, and with which nodes data is shared."""

    mode: str = "none"  # "none" | "all" | "selected"
    shared_scopes: list[str] = field(default_factory=lambda: ["memory", "projects", "skills"])
    shared_root: str = ""
    target_node_ids: list[str] = field(default_factory=list)
    spaces: list[SharedSpace] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode if self.mode in VALID_SHARING_MODES else "none",
            "shared_scopes": list(self.shared_scopes),
            "shared_root": self.shared_root,
            "target_node_ids": list(self.target_node_ids),
            "spaces": [s.to_dict() for s in self.spaces],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> NodeSharingPolicy:
        if not isinstance(raw, dict):
            return cls()
        mode = str(raw.get("mode") or "none").strip().lower()
        if mode not in VALID_SHARING_MODES:
            mode = "none"
        scopes = [
            str(s).strip().lower()
            for s in (raw.get("shared_scopes") or [])
            if str(s).strip().lower() in VALID_SHARED_SCOPES
        ]
        target_nodes = [
            str(n).strip() for n in (raw.get("target_node_ids") or []) if str(n).strip()
        ]
        spaces = [
            SharedSpace.from_dict(item)
            for item in (raw.get("spaces") or [])
            if isinstance(item, dict)
        ]
        return cls(
            mode=mode,
            shared_scopes=scopes
            if raw.get("shared_scopes") is not None
            else ["memory", "projects"],
            shared_root=str(raw.get("shared_root") or "").strip(),
            target_node_ids=target_nodes,
            spaces=spaces,
        )


@dataclass
class NodeTokenRecord:
    """Revocable per-node bearer token bound strictly to one user (stored as SHA-256 hash)."""

    id: str
    label: str
    token_hash: str
    prefix: str
    created_at: str = ""
    last_used_at: str = ""

    def to_storage_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "label": self.label,
            "token_hash": self.token_hash,
            "prefix": self.prefix,
            "created_at": self.created_at,
            "last_used_at": self.last_used_at,
        }

    def to_public_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "label": self.label,
            "prefix": self.prefix,
            "created_at": self.created_at,
            "last_used_at": self.last_used_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> NodeTokenRecord:
        return cls(
            id=str(raw.get("id") or f"nt_{uuid.uuid4().hex[:8]}"),
            label=str(raw.get("label") or "Nodo").strip()[:80],
            token_hash=str(raw.get("token_hash") or "").strip(),
            prefix=str(raw.get("prefix") or "").strip()[:24],
            created_at=str(raw.get("created_at") or ""),
            last_used_at=str(raw.get("last_used_at") or ""),
        )


@dataclass
class UserAccount:
    """An isolated user account on a centralized llmctl server."""

    id: str
    username: str
    display_name: str
    role: str = "member"  # "admin" | "member" | "node"
    created_at: str = ""
    node_sharing: NodeSharingPolicy = field(default_factory=NodeSharingPolicy)
    password_hash: str = ""
    node_tokens: list[NodeTokenRecord] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Public API representation (never exposes password or token hashes)."""
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name,
            "role": self.role,
            "created_at": self.created_at,
            "node_sharing": self.node_sharing.to_dict(),
            "has_password": bool(self.password_hash),
            "node_tokens": [t.to_public_dict() for t in self.node_tokens],
        }

    def to_storage_dict(self) -> dict[str, Any]:
        """Disk persistence representation saved under owner-only `0600` permissions."""
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name,
            "role": self.role,
            "created_at": self.created_at,
            "node_sharing": self.node_sharing.to_dict(),
            "password_hash": self.password_hash,
            "node_tokens": [t.to_storage_dict() for t in self.node_tokens],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> UserAccount:
        uid = slugify_user_id(str(raw.get("id") or raw.get("username") or DEFAULT_USER_ID))
        role = str(raw.get("role") or ("admin" if uid == DEFAULT_USER_ID else "member")).strip()
        if role not in {"admin", "member", "node"}:
            role = "member"
        uname = str(raw.get("username") or uid).strip()
        dname = str(raw.get("display_name") or uname).strip()
        raw_tokens = raw.get("node_tokens")
        tokens = [
            NodeTokenRecord.from_dict(item)
            for item in (raw_tokens if isinstance(raw_tokens, list) else [])
            if isinstance(item, dict) and str(item.get("token_hash") or "").strip()
        ]
        return cls(
            id=uid,
            username=uname,
            display_name=dname,
            role=role,
            created_at=str(raw.get("created_at") or ""),
            node_sharing=NodeSharingPolicy.from_dict(raw.get("node_sharing")),
            password_hash=str(raw.get("password_hash") or "").strip(),
            node_tokens=tokens,
        )


def users_store_path(base_config: AppConfig) -> Path:
    """Return path to the central multi-user registry (`users.json`)."""
    return base_config.config_file.parent / "users.json"


def _default_user(base_config: AppConfig | None = None) -> UserAccount:
    if base_config is not None:
        from llmctl.nodes import load_node_link

        link = load_node_link(base_config)
        if link is not None and link.enabled:
            return UserAccount(
                id=DEFAULT_USER_ID,
                username=link.slug,
                display_name=f"Nodo secundario (@{link.slug})",
                role="node",
                created_at=link.linked_at or datetime.now(UTC).isoformat(timespec="seconds"),
            )
    return UserAccount(
        id=DEFAULT_USER_ID,
        username="principal",
        display_name="Usuario principal",
        role="admin",
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def _read_users_payload(base_config: AppConfig) -> dict[str, Any]:
    path = users_store_path(base_config)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def list_users(base_config: AppConfig) -> list[UserAccount]:
    """Return all registered users (reflecting secondary-node role when linked as a node)."""
    from llmctl.nodes import load_node_link

    raw = _read_users_payload(base_config)
    items = raw.get("users", [])
    users: list[UserAccount] = []
    if isinstance(items, list):
        users.extend(UserAccount.from_dict(item) for item in items if isinstance(item, dict))
    link = load_node_link(base_config)
    is_secondary_node = link is not None and link.enabled
    if not any(u.id == DEFAULT_USER_ID for u in users):
        users.insert(0, _default_user(base_config))
    elif is_secondary_node and link is not None:
        for u in users:
            if u.id == DEFAULT_USER_ID:
                u.role = "node"
                u.username = link.slug
                u.display_name = f"Nodo secundario (@{link.slug})"
                break
    return users


def _save_users(
    base_config: AppConfig,
    users: list[UserAccount],
    *,
    active_user_id: str | None = None,
) -> None:
    path = users_store_path(base_config)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = _read_users_payload(base_config)
    eff_active = (
        active_user_id
        if active_user_id is not None
        else str(existing.get("active_user_id") or DEFAULT_USER_ID)
    )
    if not any(u.id == eff_active for u in users):
        eff_active = DEFAULT_USER_ID
    from llmctl.fs_atomic import atomic_write_text

    atomic_write_text(
        path,
        json.dumps(
            {"active_user_id": eff_active, "users": [u.to_storage_dict() for u in users]},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        mode=0o600,
    )


def get_active_cli_user_id(base_config: AppConfig) -> str:
    """Return the persisted active user ID for CLI / headless workflows."""
    raw = _read_users_payload(base_config)
    return resolve_active_user_id(base_config, str(raw.get("active_user_id") or DEFAULT_USER_ID))


def set_active_cli_user_id(base_config: AppConfig, user_ref: str) -> UserAccount:
    """Persist the active user for CLI / headless workflows."""
    target = get_user(base_config, user_ref)
    if target is None:
        raise ValueError(f"Usuario «{user_ref}» no encontrado.")
    users = list_users(base_config)
    _save_users(base_config, users, active_user_id=target.id)
    return target


def get_user(base_config: AppConfig, user_id: str) -> UserAccount | None:
    """Look up a user by ID or username."""
    needle = (user_id or "").strip().lower()
    if not needle:
        needle = DEFAULT_USER_ID
    for u in list_users(base_config):
        if u.id == needle or u.username.lower() == needle:
            return u
    return None


def resolve_active_user_id(base_config: AppConfig, requested_id: str | None) -> str:
    """Validate *requested_id* against registered users, falling back safely to `default`."""
    clean = (requested_id or "").strip().lower()
    if not clean or clean == DEFAULT_USER_ID:
        return DEFAULT_USER_ID
    found = get_user(base_config, clean)
    return found.id if found is not None else DEFAULT_USER_ID


def create_user(
    base_config: AppConfig,
    *,
    username: str,
    display_name: str = "",
    role: str = "member",
) -> UserAccount:
    """Create a new isolated user account with its own private data directory."""
    clean_uname = username.strip()
    if not clean_uname:
        raise ValueError("El nombre de usuario es obligatorio.")
    uid = slugify_user_id(clean_uname)
    if uid == DEFAULT_USER_ID:
        raise ValueError("El identificador 'default' está reservado para el usuario principal.")
    users = list_users(base_config)
    if any(u.id == uid or u.username.lower() == clean_uname.lower() for u in users):
        raise ValueError(f"Ya existe un usuario llamado «{clean_uname}».")
    eff_role = role if role in {"admin", "member"} else "member"
    acc = UserAccount(
        id=uid,
        username=clean_uname,
        display_name=(display_name.strip() or clean_uname),
        role=eff_role,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    users.append(acc)
    _save_users(base_config, users)
    # Materialize isolated workspace directory immediately
    scoped = config_for_user(base_config, acc.id)
    scoped.state_dir.mkdir(parents=True, exist_ok=True)
    scoped.config_file.parent.mkdir(parents=True, exist_ok=True)
    return acc


def rename_user(
    base_config: AppConfig,
    user_id: str,
    *,
    display_name: str,
    username: str | None = None,
) -> UserAccount:
    """Rename a user's visible display name (and optionally their @username alias)."""
    uid = resolve_active_user_id(base_config, user_id)
    clean_display = display_name.strip()[:60]
    if not clean_display:
        raise ValueError("El nombre visible del usuario no puede estar vacío.")
    users = list_users(base_config)
    target = next((u for u in users if u.id == uid), None)
    if target is None:
        raise ValueError("Usuario no encontrado.")
    if username is not None:
        clean_uname = slugify_user_id(username)
        if not clean_uname:
            raise ValueError("El alias de usuario no puede estar vacío.")
        if any(
            u.id != target.id and (u.username.lower() == clean_uname.lower() or u.id == clean_uname)
            for u in users
        ):
            raise ValueError(f"Ya existe otro usuario con el alias «@{clean_uname}».")
        target.username = clean_uname
    target.display_name = clean_display
    _save_users(base_config, users)
    return target


def delete_user(base_config: AppConfig, user_id: str, *, purge_data: bool = False) -> bool:
    """Remove a non-default user account (optionally purging its isolated data directory)."""
    uid = slugify_user_id(user_id)
    if uid == DEFAULT_USER_ID:
        raise ValueError("No se puede eliminar el usuario principal.")
    users = list_users(base_config)
    kept = [u for u in users if u.id != uid]
    if len(kept) == len(users):
        return False
    _save_users(base_config, kept)
    if purge_data:
        import shutil

        user_root = base_config.state_dir / "users" / uid
        if user_root.is_dir():
            shutil.rmtree(user_root, ignore_errors=True)
    return True


def _allowed_shared_bases(base_config: AppConfig) -> tuple[str, ...]:
    """Return canonical untainted root directories where user shared spaces may be created."""
    candidates = [
        base_config.state_dir,
        Path.home(),
        Path(tempfile.gettempdir()),
    ]
    roots: list[str] = []
    for base in candidates:
        resolved = os.path.normpath(os.path.realpath(str(base)))
        if resolved and resolved not in roots:
            roots.append(resolved)
    return tuple(roots)


def _mkdir_if_contained(raw_path: str, allowed_roots: tuple[str, ...]) -> str | None:
    """Create directory only if its normalized canonical path is strictly under *allowed_roots*."""
    norm = os.path.normpath(os.path.realpath(os.path.expanduser(raw_path)))
    for root in allowed_roots:
        if norm == root:
            return root
        prefix = root if root.endswith(os.sep) else root + os.sep
        if norm.startswith(prefix):
            with contextlib.suppress(OSError):
                os.makedirs(norm, exist_ok=True)
            return norm
    return None


def _ensure_safe_shared_dir(
    base_config: AppConfig,
    uid: str,
    raw_location: str,
    *,
    default_subname: str = "",
    strict_containment: bool = False,
    restrict_to_user_vault: bool = False,
) -> str:
    """Validate and materialize a shared folder strictly under untainted allowed base roots."""
    if restrict_to_user_vault:
        user_cfg = config_for_user(base_config, uid)
        user_vault = os.path.normpath(os.path.realpath(str(user_cfg.state_dir)))
        allowed: tuple[str, ...] = (user_vault,)
    else:
        allowed = _allowed_shared_bases(base_config)
    clean = raw_location.strip()
    if not clean:
        base_state = os.path.normpath(os.path.realpath(str(base_config.state_dir)))
        safe_uid = slugify_user_id(uid)
        sub = slugify_user_id(default_subname or "space")
        rel_parts = (
            ("shared", sub) if safe_uid == DEFAULT_USER_ID else ("users", safe_uid, "shared", sub)
        )
        candidate = os.path.normpath(os.path.join(base_state, *rel_parts))
        prefix = base_state if base_state.endswith(os.sep) else base_state + os.sep
        if not candidate.startswith(prefix):
            raise ValueError("Ubicación compartida inválida.")
        with contextlib.suppress(OSError):
            os.makedirs(candidate, exist_ok=True)
        return candidate

    if "\x00" in clean or ".." in Path(clean).parts:
        raise ValueError("La ruta compartida no puede contener segmentos '..' ni caracteres nulos.")
    contained = _mkdir_if_contained(clean, allowed)
    if contained is None:
        if strict_containment or restrict_to_user_vault:
            raise ValueError("La ruta compartida está fuera de los directorios autorizados.")
        return clean
    return contained


def update_user_sharing_policy(
    base_config: AppConfig,
    user_id: str,
    *,
    mode: str | None = None,
    shared_scopes: list[str] | None = None,
    shared_root: str | None = None,
    target_node_ids: list[str] | None = None,
    strict_containment: bool = False,
    restrict_to_user_vault: bool = False,
) -> UserAccount:
    """Persist a user's node information-sharing policy."""
    uid = resolve_active_user_id(base_config, user_id)
    users = list_users(base_config)
    target: UserAccount | None = None
    for u in users:
        if u.id == uid:
            target = u
            break
    if target is None:
        raise ValueError("Usuario no encontrado.")
    pol = target.node_sharing
    if mode is not None:
        clean_mode = mode.strip().lower()
        if clean_mode not in VALID_SHARING_MODES:
            raise ValueError("Modo de compartición inválido (usa none, all o selected).")
        pol.mode = clean_mode
    if shared_scopes is not None:
        pol.shared_scopes = [
            str(s).strip().lower()
            for s in shared_scopes
            if str(s).strip().lower() in VALID_SHARED_SCOPES
        ]
    if shared_root is not None:
        clean_root = shared_root.strip()
        if clean_root:
            pol.shared_root = _ensure_safe_shared_dir(
                base_config,
                uid,
                clean_root,
                strict_containment=strict_containment,
                restrict_to_user_vault=restrict_to_user_vault,
            )
        else:
            pol.shared_root = ""
    if target_node_ids is not None:
        pol.target_node_ids = [str(n).strip() for n in target_node_ids if str(n).strip()]
    _save_users(base_config, users)
    return target


def add_user_shared_space(
    base_config: AppConfig,
    user_id: str,
    *,
    name: str,
    location: str,
    scopes: list[str] | None = None,
    node_ids: list[str] | None = None,
    description: str = "",
    strict_containment: bool = False,
    restrict_to_user_vault: bool = False,
) -> SharedSpace:
    """Create a custom shared information space and assign which nodes can share it."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("El nombre del espacio compartido es obligatorio.")
    uid = resolve_active_user_id(base_config, user_id)
    users = list_users(base_config)
    target = next((u for u in users if u.id == uid), None)
    if target is None:
        raise ValueError("Usuario no encontrado.")
    eff_loc = _ensure_safe_shared_dir(
        base_config,
        uid,
        location,
        default_subname=clean_name,
        strict_containment=strict_containment,
        restrict_to_user_vault=restrict_to_user_vault,
    )
    space = SharedSpace(
        id=f"sp_{uuid.uuid4().hex[:8]}",
        name=clean_name[:80],
        location=eff_loc,
        scopes=[
            str(s).strip().lower()
            for s in (scopes or ["files", "projects"])
            if str(s).strip().lower() in (*VALID_SHARED_SCOPES, "files")
        ]
        or ["files"],
        node_ids=[str(n).strip() for n in (node_ids or []) if str(n).strip()],
        description=description.strip()[:240],
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    target.node_sharing.spaces.append(space)
    if target.node_sharing.mode == "none":
        target.node_sharing.mode = "selected" if space.node_ids else "all"
    _save_users(base_config, users)
    return space


def delete_user_shared_space(base_config: AppConfig, user_id: str, space_id: str) -> bool:
    """Remove a custom shared information space from a user's node sharing policy."""
    uid = resolve_active_user_id(base_config, user_id)
    users = list_users(base_config)
    target = next((u for u in users if u.id == uid), None)
    if target is None:
        return False
    before = len(target.node_sharing.spaces)
    target.node_sharing.spaces = [s for s in target.node_sharing.spaces if s.id != space_id]
    if len(target.node_sharing.spaces) == before:
        return False
    _save_users(base_config, users)
    return True


def list_user_shared_spaces_for_config(config: AppConfig) -> list[SharedSpace]:
    """Return configured custom `SharedSpace` entries for a user-scoped `AppConfig`."""
    state_dir = config.state_dir
    if state_dir.name == "state" and state_dir.parent.parent.name == "users":
        uid = state_dir.parent.name
        base_cfg_dir = config.models_ini.parent
        base_cfg = replace(
            config,
            config_file=base_cfg_dir / config.config_file.name,
            state_dir=state_dir.parent.parent.parent,
        )
    elif state_dir.parent.name == "users":
        uid = state_dir.name
        base_cfg_dir = config.models_ini.parent
        base_cfg = replace(
            config,
            config_file=base_cfg_dir / config.config_file.name,
            state_dir=state_dir.parent.parent,
        )
    else:
        uid = DEFAULT_USER_ID
        base_cfg = config
    usr = get_user(base_cfg, uid)
    if usr is None:
        return []
    return list(usr.node_sharing.spaces)


def user_shared_space_roots(base_config: AppConfig, user_id: str | None) -> list[Path]:
    """Return existing filesystem roots from the user's shared root and custom shared spaces."""
    uid = resolve_active_user_id(base_config, user_id)
    usr = get_user(base_config, uid)
    if usr is None:
        return []
    roots: list[Path] = []
    seen: set[str] = set()
    candidates = [usr.node_sharing.shared_root, *(sp.location for sp in usr.node_sharing.spaces)]
    for raw in candidates:
        clean = (raw or "").strip()
        if not clean:
            continue
        p = Path(clean).expanduser()
        key = str(p)
        if key not in seen and p.exists():
            seen.add(key)
            roots.append(p)
    return roots


def _hash_node_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def set_user_password(base_config: AppConfig, user_id: str, password: str) -> UserAccount:
    """Set or clear a per-user password (PBKDF2-SHA256) in `users.json`."""
    uid = resolve_active_user_id(base_config, user_id)
    users = list_users(base_config)
    target = next((u for u in users if u.id == uid), None)
    if target is None:
        raise ValueError("Usuario no encontrado.")
    clean_pw = password.strip()
    if clean_pw and len(clean_pw) < 4:
        raise ValueError("La contraseña debe tener al menos 4 caracteres.")
    target.password_hash = hash_web_password(clean_pw) if clean_pw else ""
    _save_users(base_config, users)
    return target


def any_user_has_password(base_config: AppConfig) -> bool:
    """Return True if at least one registered user has a per-user password configured."""
    return any(bool(u.password_hash) for u in list_users(base_config))


def authenticate_user_credentials(
    base_config: AppConfig,
    username: str,
    password: str,
) -> UserAccount | None:
    """Verify per-user credentials (falling back to global Homelab hash for `default`)."""
    clean_pw = password or ""
    if not clean_pw:
        return None
    clean_user = (username or "").strip()
    target = (
        get_user(base_config, clean_user) if clean_user else get_user(base_config, DEFAULT_USER_ID)
    )
    if target is None:
        return None
    if target.password_hash:
        return target if verify_web_password(clean_pw, target.password_hash) else None
    if target.id == DEFAULT_USER_ID and base_config.homelab_password_hash:
        return target if verify_web_password(clean_pw, base_config.homelab_password_hash) else None
    return None


def create_user_node_token(
    base_config: AppConfig,
    user_id: str,
    *,
    label: str = "Nodo",
) -> tuple[dict[str, str], str]:
    """Generate a revocable bearer token scoped strictly to *user_id* (returns `(meta, raw)`)."""
    uid = resolve_active_user_id(base_config, user_id)
    users = list_users(base_config)
    target = next((u for u in users if u.id == uid), None)
    if target is None:
        raise ValueError("Usuario no encontrado.")
    clean_label = (label or "").strip()[:80] or "Nodo"
    raw_token = f"llmctl_nt_{secrets.token_urlsafe(24)}"
    rec = NodeTokenRecord(
        id=f"nt_{uuid.uuid4().hex[:8]}",
        label=clean_label,
        token_hash=_hash_node_token(raw_token),
        prefix=raw_token[:16],
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    target.node_tokens.append(rec)
    _save_users(base_config, users)
    return rec.to_public_dict(), raw_token


def revoke_user_node_token(base_config: AppConfig, user_id: str, token_id: str) -> bool:
    """Revoke a per-node token belonging to *user_id*."""
    uid = resolve_active_user_id(base_config, user_id)
    users = list_users(base_config)
    target = next((u for u in users if u.id == uid), None)
    if target is None:
        return False
    before = len(target.node_tokens)
    target.node_tokens = [t for t in target.node_tokens if t.id != token_id]
    if len(target.node_tokens) == before:
        return False
    _save_users(base_config, users)
    return True


def authenticate_node_token(base_config: AppConfig, raw_token: str) -> str | None:
    """Validate a revocable per-node bearer token and return its bound `user_id` or `None`."""
    clean = (raw_token or "").strip()
    if not clean or not clean.startswith("llmctl_nt_"):
        return None
    cand_hash = _hash_node_token(clean)
    users = list_users(base_config)
    for usr in users:
        for tok in usr.node_tokens:
            if tok.token_hash and hmac.compare_digest(cand_hash, tok.token_hash):
                tok.last_used_at = datetime.now(UTC).isoformat(timespec="seconds")
                with contextlib.suppress(OSError):
                    _save_users(base_config, users)
                return usr.id
    return None


def config_for_user(base_config: AppConfig, user_id: str | None) -> AppConfig:
    """Return an isolated `AppConfig` scoped to *user_id* (zero cross-user data mixing).

    Shared read-only engine settings (`models_ini`, `api_root`, `server_binary`, `port`) stay
    anchored to the central server, while all personal data (`state_dir`, `config_file` parent
    for JSON stores, `skills_dir`, `log_dir`) is strictly isolated per user.
    """
    uid = resolve_active_user_id(base_config, user_id)
    if uid == DEFAULT_USER_ID:
        return base_config
    user_root = base_config.state_dir / "users" / uid
    user_cfg_dir = user_root / "config"
    user_state_dir = user_root / "state"
    return dataclasses.replace(
        base_config,
        config_file=user_cfg_dir / "config.toml",
        state_dir=user_state_dir,
        skills_dir=user_cfg_dir / "skills",
        log_dir=user_root / "logs",
    )


def _clean_str_list(items: Any, *, max_items: int = 100) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    if not isinstance(items, list):
        return out
    for raw in items:
        val = str(raw).strip()
        low = val.lower()
        if val and low not in seen:
            seen.add(low)
            out.append(val)
            if len(out) >= max_items:
                break
    return out


@dataclass
class Team:
    """Reusable enterprise group of users with optional model/node access permissions."""

    id: str
    name: str
    description: str = ""
    member_ids: list[str] = field(default_factory=list)
    allowed_models: list[str] = field(default_factory=list)
    allowed_nodes: list[str] = field(default_factory=list)
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Team:
        members: list[str] = []
        seen: set[str] = set()
        for m in raw.get("member_ids") or []:
            uid = str(m).strip()
            if uid and uid not in seen:
                seen.add(uid)
                members.append(uid)
        return cls(
            id=str(raw.get("id") or f"team_{uuid.uuid4().hex[:8]}").strip(),
            name=str(raw.get("name") or "").strip()[:80],
            description=str(raw.get("description") or "").strip()[:240],
            member_ids=members,
            allowed_models=_clean_str_list(raw.get("allowed_models")),
            allowed_nodes=_clean_str_list(raw.get("allowed_nodes")),
            created_at=str(raw.get("created_at") or ""),
        )


def teams_path(base_config: AppConfig) -> Path:
    """Return central `<state_dir>/teams.json` path (unwrapping per-user configs)."""
    root = base_config.state_dir
    if root.name == "state" and root.parent.parent.name == "users":
        root = root.parent.parent.parent
    return root / "teams.json"


def list_teams(base_config: AppConfig) -> list[Team]:
    """Load all enterprise teams from `teams.json`."""
    path = teams_path(base_config)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = raw.get("teams") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    out: list[Team] = []
    for item in items:
        if isinstance(item, dict):
            team = Team.from_dict(item)
            if team.id and team.name:
                out.append(team)
    return out


def _save_teams(base_config: AppConfig, teams: list[Team]) -> None:
    path = teams_path(base_config)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {"teams": [t.to_dict() for t in teams]},
        indent=2,
        ensure_ascii=False,
    )
    fd, tmp_name = tempfile.mkstemp(prefix=".teams.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload + "\n")
        os.replace(tmp_name, path)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def get_team(base_config: AppConfig, team_id: str) -> Team | None:
    clean = (team_id or "").strip()
    if not clean:
        return None
    return next((t for t in list_teams(base_config) if t.id == clean), None)


def create_team(
    base_config: AppConfig,
    *,
    name: str,
    member_ids: list[str] | None = None,
    description: str = "",
    allowed_models: list[str] | None = None,
    allowed_nodes: list[str] | None = None,
) -> Team:
    """Create a reusable enterprise team validated against existing users."""
    clean_name = (name or "").strip()[:80]
    if not clean_name:
        raise ValueError("El nombre del equipo es obligatorio.")
    teams = list_teams(base_config)
    if any(t.name.lower() == clean_name.lower() for t in teams):
        raise ValueError(f"Ya existe un equipo llamado '{clean_name}'.")
    valid_uids = {u.id for u in list_users(base_config)}
    clean_members: list[str] = []
    for raw_uid in member_ids or []:
        uid = str(raw_uid).strip()
        if uid in valid_uids and uid not in clean_members:
            clean_members.append(uid)
    team = Team(
        id=f"team_{slugify_user_id(clean_name)[:20]}_{uuid.uuid4().hex[:6]}",
        name=clean_name,
        description=(description or "").strip()[:240],
        member_ids=clean_members,
        allowed_models=_clean_str_list(allowed_models or []),
        allowed_nodes=_clean_str_list(allowed_nodes or []),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    teams.append(team)
    _save_teams(base_config, teams)
    return team


def update_team(
    base_config: AppConfig,
    team_id: str,
    *,
    name: str | None = None,
    member_ids: list[str] | None = None,
    description: str | None = None,
    allowed_models: list[str] | None = None,
    allowed_nodes: list[str] | None = None,
) -> Team | None:
    """Update an existing enterprise team's name, description, members, or permissions."""
    teams = list_teams(base_config)
    target = next((t for t in teams if t.id == team_id), None)
    if target is None:
        return None
    if name is not None:
        clean_name = name.strip()[:80]
        if not clean_name:
            raise ValueError("El nombre del equipo no puede estar vacío.")
        if any(t.id != team_id and t.name.lower() == clean_name.lower() for t in teams):
            raise ValueError(f"Ya existe un equipo llamado '{clean_name}'.")
        target.name = clean_name
    if description is not None:
        target.description = description.strip()[:240]
    if member_ids is not None:
        valid_uids = {u.id for u in list_users(base_config)}
        clean_members: list[str] = []
        for raw_uid in member_ids:
            uid = str(raw_uid).strip()
            if uid in valid_uids and uid not in clean_members:
                clean_members.append(uid)
        target.member_ids = clean_members
    if allowed_models is not None:
        target.allowed_models = _clean_str_list(allowed_models)
    if allowed_nodes is not None:
        target.allowed_nodes = _clean_str_list(allowed_nodes)
    _save_teams(base_config, teams)
    return target


def list_user_teams(base_config: AppConfig, user_id: str) -> list[Team]:
    """Return all teams that contain *user_id* as a member."""
    uid = (user_id or "").strip()
    if not uid:
        return []
    return [t for t in list_teams(base_config) if uid in t.member_ids]


def resolve_effective_team_permissions(
    base_config: AppConfig, user_id: str
) -> tuple[set[str] | None, set[str] | None]:
    """Return `(allowed_models, allowed_nodes)` for *user_id* (`None` = unrestricted).

    Admins are always unrestricted. For standard users belonging to one or more teams,
    permissions are additive across teams (if any team is unrestricted, that dimension is
    unrestricted; otherwise the union of allowed entries across their teams applies).
    """
    user = get_user(base_config, user_id)
    if user is None or user.role == "admin":
        return None, None
    user_teams = list_user_teams(base_config, user.id)
    if not user_teams:
        return None, None

    if any(not t.allowed_models for t in user_teams):
        models_set: set[str] | None = None
    else:
        models_set = {m.lower() for t in user_teams for m in t.allowed_models}

    if any(not t.allowed_nodes for t in user_teams):
        nodes_set: set[str] | None = None
    else:
        nodes_set = {n.lower() for t in user_teams for n in t.allowed_nodes}

    return models_set, nodes_set


def is_model_allowed_for_user(
    base_config: AppConfig,
    user_id: str,
    model_alias: str,
    *,
    node_slug: str = "",
) -> bool:
    """Return True if *user_id* is allowed by their team permissions to use *model_alias*."""
    allowed_models, allowed_nodes = resolve_effective_team_permissions(base_config, user_id)
    if allowed_models is None and allowed_nodes is None:
        return True

    raw = (model_alias or "").strip()
    base_alias = raw
    eff_node = (node_slug or "").strip().lower()
    if "@" in raw:
        parts = raw.rsplit("@", 1)
        base_alias = parts[0].strip()
        if not eff_node:
            eff_node = parts[1].strip().lower()
    eff_node = eff_node or "central"

    if allowed_nodes is not None and eff_node not in allowed_nodes:
        return False
    return (
        allowed_models is None
        or raw.lower() in allowed_models
        or base_alias.lower() in allowed_models
    )


def filter_models_for_user(
    base_config: AppConfig, user_id: str, models: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Filter UI model dictionaries according to the user's effective team permissions."""
    allowed_models, allowed_nodes = resolve_effective_team_permissions(base_config, user_id)
    if allowed_models is None and allowed_nodes is None:
        return models
    out: list[dict[str, Any]] = []
    for m in models:
        alias = str(m.get("alias") or m.get("id") or "")
        nslug = str(m.get("node_slug") or m.get("node_name") or "")
        if is_model_allowed_for_user(base_config, user_id, alias, node_slug=nslug):
            out.append(m)
    return out


def filter_nodes_for_user(
    base_config: AppConfig, user_id: str, nodes: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Filter UI node summary dictionaries according to the user's effective team permissions."""
    _allowed_models, allowed_nodes = resolve_effective_team_permissions(base_config, user_id)
    if allowed_nodes is None:
        return nodes
    return [
        n
        for n in nodes
        if str(n.get("slug") or "").lower() in allowed_nodes
        or str(n.get("id") or "").lower() in allowed_nodes
        or str(n.get("name") or "").lower() in allowed_nodes
    ]


def config_for_team(base_config: AppConfig, team_id: str) -> AppConfig:
    """Return an isolated `AppConfig` scoped to a specific enterprise team's shared storage."""
    team = get_team(base_config, team_id)
    if team is None:
        raise ValueError(f"Equipo no encontrado: '{team_id}'.")
    team_root = teams_path(base_config).parent / "teams" / team.id
    team_cfg_dir = team_root / "config"
    team_state_dir = team_root / "state"
    return dataclasses.replace(
        base_config,
        config_file=team_cfg_dir / "config.toml",
        state_dir=team_state_dir,
        skills_dir=team_cfg_dir / "skills",
        log_dir=team_root / "logs",
    )


def list_effective_skills_for_user(
    base_config: AppConfig,
    user_id: str,
    user_config: AppConfig,
) -> list[dict[str, Any]]:
    """Return personal skills merged with shared skills from all teams *user_id* belongs to.

    Personal skills take precedence over team skills on name collision.
    """
    from llmctl.skills import list_skills

    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    for sk in list_skills(user_config.skills_dir):
        key = sk.name.lower()
        if key not in seen:
            seen.add(key)
            out.append(
                {
                    "name": sk.name,
                    "description": sk.description,
                    "path": str(sk.path),
                    "team_id": "",
                    "team_name": "",
                }
            )

    for tm in list_user_teams(base_config, user_id):
        tcfg = config_for_team(base_config, tm.id)
        for sk in list_skills(tcfg.skills_dir):
            key = sk.name.lower()
            if key not in seen:
                seen.add(key)
                out.append(
                    {
                        "name": sk.name,
                        "description": sk.description,
                        "path": str(sk.path),
                        "team_id": tm.id,
                        "team_name": tm.name,
                    }
                )
    return out


def expand_effective_skill_slash_command(
    base_config: AppConfig,
    user_id: str,
    user_config: AppConfig,
    user_text: str,
) -> tuple[Any, str, str]:
    """Expand a `/skill` slash command checking personal skills first, then team-shared skills."""
    from llmctl.skills import expand_skill_slash_command

    matched, sys_block, prompt = expand_skill_slash_command(user_config.skills_dir, user_text)
    if matched is not None:
        return matched, sys_block, prompt

    for tm in list_user_teams(base_config, user_id):
        tcfg = config_for_team(base_config, tm.id)
        matched, sys_block, prompt = expand_skill_slash_command(tcfg.skills_dir, user_text)
        if matched is not None:
            return matched, sys_block, prompt
    return None, "", user_text


def load_effective_mcps_for_user(
    base_config: AppConfig,
    user_id: str,
    user_config: AppConfig,
    *,
    loader: Any = None,
) -> list[tuple[Any, str, str]]:
    """Return `[(McpServerConfig, team_id, team_name), ...]` merging personal + team MCPs."""
    if loader is None:
        from llmctl.mcp_client import load_mcp_servers as _default_loader

        loader = _default_loader

    out: list[tuple[Any, str, str]] = []
    seen_slugs: set[str] = set()

    for srv in loader(user_config):
        slug = (srv.id or srv.name).lower()
        if slug not in seen_slugs:
            seen_slugs.add(slug)
            out.append((srv, "", ""))

    for tm in list_user_teams(base_config, user_id):
        tcfg = config_for_team(base_config, tm.id)
        for srv in loader(tcfg):
            slug = (srv.id or srv.name).lower()
            if slug not in seen_slugs:
                seen_slugs.add(slug)
                out.append((srv, tm.id, tm.name))
    return out


def can_user_access_team(base_config: AppConfig, user_id: str, team_id: str) -> Team:
    """Validate that *team_id* exists and *user_id* is a member (or admin)."""
    team = get_team(base_config, team_id)
    if team is None:
        raise ValueError(f"Equipo no encontrado: '{team_id}'.")
    user = get_user(base_config, user_id)
    if user is not None and user.role == "admin":
        return team
    if user_id not in team.member_ids:
        raise PermissionError(f"No tienes permiso para acceder al equipo '{team.name}'.")
    return team


def list_effective_projects_for_user(
    base_config: AppConfig,
    user_id: str,
    user_config: AppConfig,
) -> list[dict[str, Any]]:
    """Return personal projects merged with shared projects from all teams *user_id* belongs to."""
    from llmctl.history import list_projects

    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for proj in list_projects(user_config):
        seen_ids.add(proj.id)
        out.append({**proj.to_dict(), "team_id": "", "team_name": ""})

    for tm in list_user_teams(base_config, user_id):
        tcfg = config_for_team(base_config, tm.id)
        for proj in list_projects(tcfg):
            if proj.id not in seen_ids:
                seen_ids.add(proj.id)
                out.append({**proj.to_dict(), "team_id": tm.id, "team_name": tm.name})

    out.sort(key=lambda p: str(p.get("updated_at") or p.get("created_at") or ""), reverse=True)
    return out


def resolve_project_storage_config(
    base_config: AppConfig,
    user_id: str,
    user_config: AppConfig,
    project_id: str,
    *,
    team_id: str = "",
) -> tuple[AppConfig, str, str]:
    """Resolve `(AppConfig, team_id, team_name)` for a personal or team-shared project."""
    from llmctl.history import get_project

    clean_tid = (team_id or "").strip()
    if clean_tid:
        tm = can_user_access_team(base_config, user_id, clean_tid)
        return config_for_team(base_config, tm.id), tm.id, tm.name

    pid = (project_id or "").strip()
    if not pid:
        return user_config, "", ""

    if get_project(user_config, pid) is not None:
        return user_config, "", ""

    user = get_user(base_config, user_id)
    candidate_teams = (
        list_teams(base_config)
        if (user is not None and user.role == "admin")
        else list_user_teams(base_config, user_id)
    )
    for tm in candidate_teams:
        tcfg = config_for_team(base_config, tm.id)
        if get_project(tcfg, pid) is not None:
            return tcfg, tm.id, tm.name

    return user_config, "", ""


def delete_team(base_config: AppConfig, team_id: str) -> bool:
    """Delete an enterprise team by id."""
    teams = list_teams(base_config)
    kept = [t for t in teams if t.id != team_id]
    if len(kept) == len(teams):
        return False
    _save_teams(base_config, kept)
    return True


def resolve_recipient_user_ids(
    base_config: AppConfig,
    target_users: list[str] | None = None,
    target_teams: list[str] | None = None,
) -> list[str]:
    """Expand direct user IDs + team IDs into a deduplicated list of valid user IDs."""
    valid_uids = {u.id for u in list_users(base_config)}
    teams_by_id = {t.id: t for t in list_teams(base_config)}
    resolved: list[str] = []
    seen: set[str] = set()

    def _add(uid: str) -> None:
        clean = str(uid).strip()
        if clean and clean in valid_uids and clean not in seen:
            seen.add(clean)
            resolved.append(clean)

    for uid in target_users or []:
        _add(uid)
    for tid in target_teams or []:
        team = teams_by_id.get(str(tid).strip())
        if team is not None:
            for member_uid in team.member_ids:
                _add(member_uid)
    return resolved
