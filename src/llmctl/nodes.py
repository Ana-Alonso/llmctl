"""Hybrid inference node registry, health probing, model routing, and SSH reverse bridge."""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import getpass
import hashlib
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig, is_port_free
from llmctl.http_client import default_headers, validate_http_url
from llmctl.i18n import tr
from llmctl.ssh_sessions import SshConnection, classify_ssh_command, list_ssh_connections

_SAFE_NODE_RE = re.compile(r"[^A-Za-z0-9_-]+")
DEFAULT_BRIDGE_LOCAL_PORT = 8081
DEFAULT_BRIDGE_REMOTE_PORT = 18081


class NodeDuplicateError(ValueError):
    """Raised when attempting to register a hybrid inference node with a duplicate name."""


def slugify_node_name(name: str) -> str:
    """Return a clean lowercase identifier suitable for `alias@node` routing."""
    cleaned = _SAFE_NODE_RE.sub("-", name.strip().lower()).strip("-")
    return cleaned or "node"


@dataclass
class InferenceNode:
    """Persisted configuration for a remote/local hybrid LLM inference node."""

    id: str
    name: str
    api_url: str
    api_key: str = ""
    enabled: bool = True
    ssh_target: str = ""
    ssh_port: int = 22
    last_status: str = "idle"
    last_error: str = ""
    cached_models: list[str] = field(default_factory=list)
    parent_node_id: str = ""
    owner_user_id: str = "default"
    can_host_subnodes: bool = True
    shared_scopes: list[str] = field(default_factory=list)
    last_seen_at: str = ""
    auto_registered: bool = False
    node_version: str = ""
    last_sync_at: str = ""
    sync_status: str = "idle"
    last_sync_error: str = ""
    pending_update_version: str = ""

    @property
    def slug(self) -> str:
        return slugify_node_name(self.name)

    def to_storage_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_public_dict(self) -> dict[str, object]:
        """Return a UI/CLI-safe view that never exposes raw API keys."""
        return {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "api_url": self.api_url,
            "has_api_key": bool(self.api_key),
            "enabled": self.enabled,
            "ssh_target": self.ssh_target,
            "ssh_port": self.ssh_port,
            "last_status": self.last_status,
            "last_error": self.last_error,
            "models": list(self.cached_models),
            "model_count": len(self.cached_models),
            "parent_node_id": self.parent_node_id,
            "owner_user_id": self.owner_user_id,
            "can_host_subnodes": self.can_host_subnodes,
            "shared_scopes": list(self.shared_scopes),
            "last_seen_at": self.last_seen_at,
            "auto_registered": self.auto_registered,
            "node_version": self.node_version,
            "last_sync_at": self.last_sync_at,
            "sync_status": self.sync_status,
            "last_sync_error": self.last_sync_error,
            "pending_update_version": self.pending_update_version,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> InferenceNode:
        raw_models = data.get("cached_models")
        models = (
            [str(m).strip() for m in raw_models if str(m).strip()]
            if isinstance(raw_models, list)
            else []
        )
        raw_scopes = data.get("shared_scopes")
        scopes = (
            [str(s).strip().lower() for s in raw_scopes if str(s).strip()]
            if isinstance(raw_scopes, list)
            else []
        )
        try:
            ssh_port = int(data.get("ssh_port") or 22)
        except (TypeError, ValueError):
            ssh_port = 22
        return cls(
            id=str(data.get("id") or f"node_{uuid.uuid4().hex[:8]}"),
            name=str(data.get("name") or "Nodo").strip(),
            api_url=str(data.get("api_url") or "").strip().rstrip("/"),
            api_key=str(data.get("api_key") or "").strip(),
            enabled=bool(data.get("enabled", True)),
            ssh_target=str(data.get("ssh_target") or "").strip(),
            ssh_port=max(1, min(65535, ssh_port)),
            last_status=str(data.get("last_status") or "idle"),
            last_error=str(data.get("last_error") or ""),
            cached_models=models,
            parent_node_id=str(data.get("parent_node_id") or "").strip(),
            owner_user_id=str(data.get("owner_user_id") or "default").strip() or "default",
            can_host_subnodes=bool(data.get("can_host_subnodes", True)),
            shared_scopes=scopes,
            last_seen_at=str(data.get("last_seen_at") or "").strip(),
            auto_registered=bool(data.get("auto_registered", False)),
            node_version=str(data.get("node_version") or "").strip(),
            last_sync_at=str(data.get("last_sync_at") or "").strip(),
            sync_status=str(data.get("sync_status") or "idle").strip() or "idle",
            last_sync_error=str(data.get("last_sync_error") or "").strip(),
            pending_update_version=str(data.get("pending_update_version") or "").strip(),
        )


def nodes_config_path(config: AppConfig) -> Path:
    return config.config_file.parent / "nodes.json"


def load_nodes(config: AppConfig) -> list[InferenceNode]:
    """Read all registered hybrid inference nodes from `<config_dir>/nodes.json`."""
    path = nodes_config_path(config)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = raw.get("nodes", []) if isinstance(raw, dict) else []
    return [InferenceNode.from_dict(it) for it in items if isinstance(it, dict)]


def _save_all_nodes(config: AppConfig, nodes: Sequence[InferenceNode]) -> None:
    from llmctl.fs_atomic import atomic_write_text

    path = nodes_config_path(config)
    payload = {"nodes": [n.to_storage_dict() for n in nodes]}
    atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n", mode=0o600)


def find_node(config: AppConfig, node_ref: str) -> InferenceNode | None:
    """Resolve a node by ID, exact name (case-insensitive), or slug."""
    needle = node_ref.strip().lower()
    if not needle:
        return None
    for node in load_nodes(config):
        if node.id.lower() == needle or node.name.strip().lower() == needle or node.slug == needle:
            return node
    return None


def save_node(
    config: AppConfig,
    node: InferenceNode,
    *,
    allow_empty_key: bool = False,
) -> InferenceNode:
    """Insert or update a hybrid inference node atomically."""
    if not node.name.strip():
        raise ValueError(tr("El nombre del nodo es obligatorio.", "Node name is required."))
    clean_url = validate_http_url(node.api_url).rstrip("/")
    node.api_url = clean_url
    node.name = node.name.strip()

    nodes = load_nodes(config)
    new_slug = node.slug
    if node.parent_node_id:
        parent = next((n for n in nodes if n.id == node.parent_node_id), None)
        if parent is not None and not parent.can_host_subnodes:
            raise ValueError(
                tr(
                    "El nodo padre «{name}» no permite alojar sub-nodos.",
                    "Parent node '{name}' does not allow hosting sub-nodes.",
                    name=parent.name,
                )
            )
    for existing in nodes:
        if existing.id != node.id and (
            existing.name.strip().lower() == node.name.lower() or existing.slug == new_slug
        ):
            raise NodeDuplicateError(
                tr(
                    "Ya existe un nodo llamado «{name}».",
                    "An inference node named '{name}' already exists.",
                    name=existing.name,
                )
            )

    updated = False
    for idx, existing in enumerate(nodes):
        if existing.id == node.id:
            if not allow_empty_key and not node.api_key and existing.api_key:
                node.api_key = existing.api_key
            nodes[idx] = node
            updated = True
            break
    if not updated:
        nodes.append(node)
    _save_all_nodes(config, nodes)
    return node


def delete_node(config: AppConfig, node_ref: str) -> bool:
    """Delete a registered hybrid node by ID, name, or slug."""
    target = find_node(config, node_ref)
    if target is None:
        return False
    nodes = [n for n in load_nodes(config) if n.id != target.id]
    _save_all_nodes(config, nodes)
    return True


def toggle_node(config: AppConfig, node_ref: str, enabled: bool) -> InferenceNode | None:
    """Enable or disable a registered hybrid node."""
    target = find_node(config, node_ref)
    if target is None:
        return None
    nodes = load_nodes(config)
    for node in nodes:
        if node.id == target.id:
            node.enabled = bool(enabled)
            _save_all_nodes(config, nodes)
            return node
    return None


def update_node(
    config: AppConfig,
    node_ref: str,
    *,
    name: str | None = None,
    api_url: str | None = None,
    api_key: str | None = None,
    clear_api_key: bool = False,
    ssh_target: str | None = None,
    ssh_port: int | None = None,
    parent_node_id: str | None = None,
    can_host_subnodes: bool | None = None,
    shared_scopes: list[str] | None = None,
) -> tuple[InferenceNode, str, str]:
    """Update a registered node and return `(node, old_slug, new_slug)`."""
    target = find_node(config, node_ref)
    if target is None:
        raise KeyError(tr("Nodo '{ref}' no encontrado.", "Node '{ref}' not found.", ref=node_ref))

    old_slug = target.slug
    next_parent = target.parent_node_id
    if parent_node_id is not None:
        clean_parent = parent_node_id.strip()
        if clean_parent == target.id:
            raise ValueError(
                tr("Un nodo no puede ser padre de sí mismo.", "A node cannot be its own parent.")
            )
        next_parent = clean_parent

    next_scopes = (
        [str(s).strip().lower() for s in shared_scopes if str(s).strip()]
        if shared_scopes is not None
        else list(target.shared_scopes)
    )

    updated = InferenceNode(
        id=target.id,
        name=name.strip() if name is not None and name.strip() else target.name,
        api_url=api_url.strip() if api_url is not None and api_url.strip() else target.api_url,
        api_key="" if clear_api_key else (api_key.strip() if api_key else target.api_key),
        enabled=target.enabled,
        ssh_target=ssh_target.strip() if ssh_target is not None else target.ssh_target,
        ssh_port=(max(1, min(65535, int(ssh_port))) if ssh_port is not None else target.ssh_port),
        last_status=target.last_status,
        last_error=target.last_error,
        cached_models=list(target.cached_models),
        parent_node_id=next_parent,
        owner_user_id=target.owner_user_id,
        can_host_subnodes=(
            bool(can_host_subnodes) if can_host_subnodes is not None else target.can_host_subnodes
        ),
        shared_scopes=next_scopes,
        last_seen_at=target.last_seen_at,
        auto_registered=target.auto_registered,
        node_version=target.node_version,
        last_sync_at=target.last_sync_at,
        sync_status=target.sync_status,
        last_sync_error=target.last_sync_error,
    )
    saved = save_node(config, updated, allow_empty_key=clear_api_key)
    return saved, old_slug, saved.slug


def build_node_hierarchy(nodes: Sequence[InferenceNode]) -> list[dict[str, Any]]:
    """Build a cycle-safe recursive tree of ``Central -> Nodes -> Sub-nodes``.

    Nodes whose ``parent_node_id`` is empty or points to an unknown node are attached at
    the root level (directly under the central server).
    """
    by_id: dict[str, InferenceNode] = {n.id: n for n in nodes}
    children_map: dict[str, list[InferenceNode]] = {}
    roots: list[InferenceNode] = []

    for node in nodes:
        pid = node.parent_node_id.strip()
        if pid and pid in by_id and pid != node.id:
            children_map.setdefault(pid, []).append(node)
        else:
            roots.append(node)

    def _serialize(node: InferenceNode, visited: set[str], depth: int) -> dict[str, Any]:
        if node.id in visited or depth > 16:
            return {**node.to_public_dict(), "depth": depth, "children": []}
        next_visited = visited | {node.id}
        kids = [
            _serialize(child, next_visited, depth + 1) for child in children_map.get(node.id, [])
        ]
        parent = by_id.get(node.parent_node_id)
        return {
            **node.to_public_dict(),
            "depth": depth,
            "parent_name": parent.name if parent is not None else "",
            "children": kids,
        }

    # Handle any isolated cycle (A -> B -> A) by promoting unvisited nodes to roots
    tree = [_serialize(root, set(), 0) for root in roots]
    visited_ids: set[str] = set()

    def _collect(items: list[dict[str, Any]]) -> None:
        for item in items:
            visited_ids.add(str(item.get("id", "")))
            _collect(item.get("children", []))

    _collect(tree)
    tree.extend(_serialize(node, set(), 0) for node in nodes if node.id not in visited_ids)
    return tree


def _extract_model_ids(payload: Any) -> list[str]:
    """Extract model IDs from OpenAI `/v1/models` or llama-server `/models` payloads."""
    items = payload.get("data", []) if isinstance(payload, dict) else []
    if not isinstance(items, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or item.get("name") or "").strip()
        if mid and mid not in seen:
            seen.add(mid)
            out.append(mid)
    return out


def probe_node_models(
    node: InferenceNode,
    *,
    timeout: float = 1.5,
) -> tuple[bool, list[str], str]:
    """Query `<node.api_url>/v1/models` with a short timeout; never raises."""
    try:
        base = validate_http_url(node.api_url).rstrip("/")
    except ValueError as exc:
        return False, [], str(exc)

    url = f"{base}/v1/models"
    req = urllib.request.Request(
        url,
        headers=default_headers(token=node.api_key or None),
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw) if raw.strip() else {}
            return True, _extract_model_ids(data), ""
    except urllib.error.HTTPError as exc:
        return False, [], f"HTTP {exc.code}: {exc.reason}"
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return False, [], str(exc)


def is_heartbeat_fresh(last_seen_at: str, *, max_age_s: float = 180.0) -> bool:
    """Return True if *last_seen_at* is an ISO-8601 UTC timestamp within *max_age_s* seconds."""
    raw = (last_seen_at or "").strip()
    if not raw:
        return False
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        age = (datetime.now(UTC) - dt).total_seconds()
        return -60.0 <= age <= max_age_s
    except ValueError:
        return False


def _connected_no_tunnel_message(node: InferenceNode) -> str:
    """Explain why a node is connected via heartbeat but unreachable for remote inference."""
    return (
        f"El nodo @{node.slug} está conectado (heartbeat activo), pero el servidor central no "
        f"alcanza {node.api_url} para ejecutar modelos. Abre el puente SSH "
        f"(`llmctl node bridge <usuario>@<central>`) o edita su URL a la IP LAN/Tailscale del nodo."
    )


def resolve_reachable_child_api_url(
    advertised_url: str,
    *,
    client_ip: str = "",
    local_port: int = 8081,
    web_port: int = 8080,
    api_key: str = "",
) -> str:
    """If a child advertises a loopback URL and tunnel is down, try its direct LAN/Tailscale IP."""
    clean_adv = validate_http_url(advertised_url).rstrip("/")
    parsed = urllib.parse.urlparse(clean_adv)
    host = (parsed.hostname or "").strip().lower()
    if host not in {"127.0.0.1", "localhost", "::1"}:
        return clean_adv
    # 1. If the reverse SSH tunnel on loopback is active, keep it.
    adv_probe = InferenceNode(id="adv", name="adv", api_url=clean_adv, api_key=api_key)
    ok_adv, _m_adv, _e_adv = probe_node_models(adv_probe, timeout=0.8)
    if ok_adv:
        return clean_adv
    # 2. Otherwise try reaching the child directly via its incoming network IP (LAN / Tailscale).
    rip = (client_ip or "").strip()
    if not rip or rip in {"127.0.0.1", "::1", "localhost"}:
        return clean_adv
    ip_host = f"[{rip}]" if ":" in rip and not rip.startswith("[") else rip
    candidate_ports: list[int] = []
    for p in (web_port, local_port):
        if isinstance(p, int) and 1 <= p <= 65535 and p not in candidate_ports:
            candidate_ports.append(p)
    for port in candidate_ports:
        cand_url = f"http://{ip_host}:{port}"
        cand_probe = InferenceNode(id="cand", name="cand", api_url=cand_url, api_key=api_key)
        ok_c, _m_c, _e_c = probe_node_models(cand_probe, timeout=0.9)
        if ok_c:
            return cand_url
    return clean_adv


def test_and_refresh_node(
    config: AppConfig,
    node_ref: str,
    *,
    timeout: float = 3.0,
) -> InferenceNode:
    """Probe a registered node, persist its live status/models, and return it."""
    target = find_node(config, node_ref)
    if target is None:
        raise KeyError(tr("Nodo '{ref}' no encontrado.", "Node '{ref}' not found.", ref=node_ref))

    nodes = load_nodes(config)
    for node in nodes:
        if node.id == target.id:
            ok, models, err = probe_node_models(node, timeout=timeout)
            if ok:
                node.last_status = "online"
                node.last_error = ""
                node.cached_models = models
            elif is_heartbeat_fresh(node.last_seen_at):
                node.last_status = "connected"
                node.last_error = _connected_no_tunnel_message(node)
            else:
                node.last_status = "offline"
                node.last_error = err
            _save_all_nodes(config, nodes)
            return node
    raise KeyError(tr("Nodo '{ref}' no encontrado.", "Node '{ref}' not found.", ref=node_ref))


def central_virtual_node(
    config: AppConfig,
    *,
    existing_nodes: Sequence[InferenceNode] | None = None,
) -> InferenceNode | None:
    """Return a virtual `central` InferenceNode when this device is linked to a central server."""
    link = load_node_link(config)
    if link is None or not link.enabled or not link.central_url.strip():
        return None
    clean_url = link.central_url.strip().rstrip("/")
    nodes = list(existing_nodes) if existing_nodes is not None else load_nodes(config)
    for node in nodes:
        if node.slug == "central" or node.api_url.rstrip("/").lower() == clean_url.lower():
            return None
    return InferenceNode(
        id="central",
        name="central",
        api_url=clean_url,
        enabled=True,
        ssh_target=link.central_ssh,
        ssh_port=link.ssh_port,
    )


def collect_hybrid_models(
    config: AppConfig,
    *,
    timeout: float = 1.5,
    include_central: bool = True,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Probe enabled hybrid nodes (and linked central server) in parallel."""
    nodes = load_nodes(config)
    central_node = central_virtual_node(config, existing_nodes=nodes) if include_central else None
    if not nodes and central_node is None:
        return [], []

    enabled_nodes = [n for n in nodes if n.enabled]
    probe_targets = [*enabled_nodes, *([central_node] if central_node is not None else [])]
    probe_results: dict[str, tuple[bool, list[str], str]] = {}

    if probe_targets:
        max_workers = min(4, len(probe_targets))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = {pool.submit(probe_node_models, n, timeout=timeout): n.id for n in probe_targets}
            for fut, nid in futs.items():
                try:
                    probe_results[nid] = fut.result()
                except Exception as exc:  # pragma: no cover - defensive
                    probe_results[nid] = (False, [], str(exc))

    model_entries: list[dict[str, object]] = []
    node_summaries: list[dict[str, object]] = []

    for node in nodes:
        pub = node.to_public_dict()
        if node.id in probe_results:
            ok, live_models, err = probe_results[node.id]
            if ok:
                pub["last_status"] = "online"
                pub["last_error"] = ""
            elif is_heartbeat_fresh(node.last_seen_at):
                pub["last_status"] = "connected"
                pub["last_error"] = _connected_no_tunnel_message(node)
            else:
                pub["last_status"] = "offline"
                pub["last_error"] = err
            pub["models"] = live_models if ok else list(node.cached_models)
            pub["model_count"] = len(live_models) if ok else len(node.cached_models)
            if ok:
                model_entries.extend(
                    {
                        "alias": f"{mid}@{node.slug}",
                        "display_name": f"{mid} @ {node.name}",
                        "remote_model": mid,
                        "node_id": node.id,
                        "node_name": node.name,
                        "node_slug": node.slug,
                        "is_hybrid_node": True,
                        "ready": True,
                        "source": f"node:{node.name}",
                        "quant": "hybrid",
                        "size_gb": None,
                        "ctx_size": None,
                        "capabilities": ["text"],
                        "router_status": "loaded",
                    }
                    for mid in live_models
                    if "@" not in mid
                )
        node_summaries.append(pub)

    if central_node is not None and central_node.id in probe_results:
        ok_c, central_models, _err_c = probe_results[central_node.id]
        if ok_c:
            model_entries.extend(
                {
                    "alias": f"{mid}@central",
                    "display_name": f"{mid} @ central",
                    "remote_model": mid,
                    "node_id": central_node.id,
                    "node_name": "central",
                    "node_slug": "central",
                    "is_hybrid_node": True,
                    "is_central_server": True,
                    "ready": True,
                    "source": "central",
                    "quant": "central",
                    "size_gb": None,
                    "ctx_size": None,
                    "capabilities": ["text"],
                    "router_status": "loaded",
                }
                for mid in central_models
                if "@" not in mid
            )

    return model_entries, node_summaries


def parse_model_node_ref(
    model_ref: str,
    nodes: Sequence[InferenceNode],
    *,
    only_enabled: bool = True,
) -> tuple[InferenceNode | None, str]:
    """Split `alias@node` into `(InferenceNode, real_alias)` if the suffix matches a node."""
    clean = model_ref.strip()
    if "@" not in clean:
        return None, clean
    raw_alias, raw_node = clean.rsplit("@", 1)
    needle = raw_node.strip().lower()
    if not raw_alias.strip() or not needle:
        return None, clean
    for node in nodes:
        if only_enabled and not node.enabled:
            continue
        if node.slug == needle or node.name.strip().lower() == needle or node.id.lower() == needle:
            return node, raw_alias.strip()
    return None, clean


def resolve_inference_target(
    base_config: AppConfig,
    model_ref: str,
) -> tuple[AppConfig, str, InferenceNode | None]:
    """Return `(effective_config, real_model_alias, matched_node)` for hybrid routing.

    All persistence (history, projects, memory, MCPs) stays on *base_config*, while LLM HTTP
    endpoints (`api_root`, `api_key`) are routed to *matched_node* when `alias@node` is used.
    """
    nodes = load_nodes(base_config)
    node, real_alias = parse_model_node_ref(model_ref, nodes, only_enabled=True)
    if node is None:
        central_node = central_virtual_node(base_config, existing_nodes=nodes)
        if central_node is not None:
            node, real_alias = parse_model_node_ref(model_ref, [central_node], only_enabled=True)
    if node is None:
        return base_config, model_ref.strip(), None
    return config_for_node(base_config, node), real_alias, node


def config_for_node(base_config: AppConfig, node: InferenceNode) -> AppConfig:
    """Create a shallow copy of *base_config* whose LLM HTTP calls target *node*."""
    return dataclasses.replace(
        base_config,
        api_root=node.api_url.rstrip("/"),
        api_key=node.api_key or None,
        backend="remote",
    )


_SAFE_SSH_TARGET_RE = re.compile(r"^(?:[A-Za-z0-9._-]+@)?[A-Za-z0-9._:\[\]-]+$")


def validate_ssh_target(ssh_target: str) -> str:
    """Validate an SSH `[user@]host` destination, blocking option injection (`-...`)."""
    clean = ssh_target.strip()
    if (
        not clean
        or clean.startswith("-")
        or any(ch in clean for ch in (" ", "\t", "\r", "\n", "\x00"))
        or not _SAFE_SSH_TARGET_RE.match(clean)
    ):
        raise ValueError(tr("Destino SSH inválido.", "Invalid SSH destination."))
    host_part = clean.split("@", 1)[1] if "@" in clean else clean
    if not host_part or host_part.startswith("-"):
        raise ValueError(tr("Destino SSH inválido.", "Invalid SSH destination."))
    return clean


def build_node_bridge_command(
    ssh_target: str,
    *,
    local_port: int = DEFAULT_BRIDGE_LOCAL_PORT,
    remote_port: int = DEFAULT_BRIDGE_REMOTE_PORT,
    ssh_port: int = 22,
    ssh_bin: str | None = None,
    background: bool = False,
    batch_mode: bool = False,
) -> list[str]:
    """Build the `ssh -N -R` reverse-tunnel command that exposes local llama-server to a homelab.

    When *background* is True (POSIX), adds `-f` so OpenSSH detaches cleanly into the background.
    When *batch_mode* is True, disables interactive prompts so background daemons never hang.
    """
    clean_target = validate_ssh_target(ssh_target)
    binary = ssh_bin or shutil.which("ssh") or "ssh"
    cmd = [binary]
    if background:
        cmd.append("-f")
    cmd.extend(["-N", "-o", "ExitOnForwardFailure=yes"])
    if batch_mode:
        cmd.extend(
            [
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=8",
                "-o",
                "StrictHostKeyChecking=accept-new",
            ]
        )
    cmd.extend(
        [
            "-o",
            "ServerAliveInterval=20",
            "-o",
            "ServerAliveCountMax=3",
            "-R",
            f"127.0.0.1:{int(remote_port)}:127.0.0.1:{int(local_port)}",
            "-p",
            str(int(ssh_port)),
            "--",
            clean_target,
        ]
    )
    return cmd


def _detect_lan_ip() -> str:
    """Return the primary non-loopback LAN IPv4 address without sending network traffic."""
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 80))
        ip = str(s.getsockname()[0] or "").strip()
        if ip and not ip.startswith("127."):
            return ip
    return ""


def _detect_tailscale_info(port: int) -> dict[str, Any]:
    """Inspect local Tailscale status (IP, MagicDNS, HTTPS serve) if `tailscale` CLI is present."""
    info: dict[str, Any] = {
        "installed": False,
        "running": False,
        "ip": "",
        "dns_name": "",
        "https_serve_url": "",
    }
    ts_bin = shutil.which("tailscale")
    if not ts_bin:
        return info
    info["installed"] = True
    try:
        res = subprocess.run(
            [ts_bin, "status", "--json"],
            capture_output=True,
            text=True,
            check=False,
            timeout=2.5,
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            if isinstance(data, dict):
                backend_state = str(data.get("BackendState") or "")
                self_node = data.get("Self")
                if backend_state == "Running" and isinstance(self_node, dict):
                    info["running"] = True
                    ips = self_node.get("TailscaleIPs") or []
                    if isinstance(ips, list):
                        for cand in ips:
                            s_ip = str(cand or "").strip()
                            if "." in s_ip:
                                info["ip"] = s_ip
                                break
                    dns = str(self_node.get("DNSName") or "").strip().rstrip(".")
                    if dns:
                        info["dns_name"] = dns
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return info

    # Check if `tailscale serve` proxies this port over HTTPS (:443)
    if info["running"] and info["dns_name"]:
        with contextlib.suppress(OSError, subprocess.SubprocessError, json.JSONDecodeError):
            srv = subprocess.run(
                [ts_bin, "serve", "status", "--json"],
                capture_output=True,
                text=True,
                check=False,
                timeout=2.0,
            )
            if srv.returncode == 0 and srv.stdout.strip():
                sdata = json.loads(srv.stdout)
                if isinstance(sdata, dict):
                    web_cfg = sdata.get("Web") or {}
                    if isinstance(web_cfg, dict):
                        target_port_str = f":{int(port)}"
                        for host_port, spec in web_cfg.items():
                            if not isinstance(spec, dict):
                                continue
                            handlers = spec.get("Handlers") or {}
                            if not isinstance(handlers, dict):
                                continue
                            for h in handlers.values():
                                proxy = str((h or {}).get("Proxy") or "")
                                if target_port_str in proxy:
                                    host_only = str(host_port).split(":", 1)[0].rstrip(".")
                                    port_part = (
                                        str(host_port).split(":", 1)[1]
                                        if ":" in host_port
                                        else "443"
                                    )
                                    if port_part == "443":
                                        info["https_serve_url"] = f"https://{host_only}"
                                    else:
                                        info["https_serve_url"] = f"https://{host_only}:{port_part}"
                                    break
    return info


def is_remote_forward_failure(stderr_text: str) -> bool:
    """Return True when OpenSSH stderr reports a remote port-forwarding bind failure."""
    low = (stderr_text or "").lower()
    return "remote port forwarding failed" in low


def _extract_loopback_port(api_url: str) -> int | None:
    try:
        parsed = urllib.parse.urlparse(api_url)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host in {"127.0.0.1", "localhost", "::1"} and parsed.port is not None:
        return int(parsed.port)
    return None


def pick_available_bridge_remote_port(
    config: AppConfig,
    *,
    node_name: str = "",
    preferred_port: int = DEFAULT_BRIDGE_REMOTE_PORT,
    max_scan: int = 32,
) -> int:
    """Choose a free loopback bridge port on this central server without colliding with nodes."""
    start_port = max(1, min(65535, int(preferred_port or DEFAULT_BRIDGE_REMOTE_PORT)))
    target_slug = slugify_node_name(node_name) if node_name.strip() else ""
    reserved_by_others: set[int] = set()
    own_port: int | None = None

    for node in load_nodes(config):
        nport = _extract_loopback_port(node.api_url)
        if nport is None:
            continue
        if target_slug and node.slug == target_slug:
            own_port = nport
        else:
            reserved_by_others.add(nport)

    if own_port is not None and is_port_free("127.0.0.1", own_port):
        return own_port

    for offset in range(max(1, max_scan)):
        cand = start_port + offset
        if cand > 65535:
            break
        if cand in reserved_by_others:
            continue
        if is_port_free("127.0.0.1", cand):
            return cand

    return start_port


def _list_proc_ssh_bridges() -> list[SshConnection] | None:
    """Scan `/proc/<pid>/cmdline` on Linux for active local SSH bridges without spawning `ps`."""
    proc_root = Path("/proc")
    if not sys.platform.startswith("linux") or not proc_root.is_dir():
        return None
    conns: list[SshConnection] = []
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return None
    for entry in entries:
        name = entry.name
        if not name.isdigit():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        tokens = [tok.decode("utf-8", errors="replace") for tok in raw.split(b"\x00") if tok]
        if not tokens:
            continue
        cmd = " ".join(tokens)
        classified = classify_ssh_command(cmd)
        if classified is None:
            continue
        kind, forwards, target = classified
        if kind != "bridge":
            continue
        conns.append(
            SshConnection(
                pid=int(name),
                ppid=0,
                user="-",
                kind=kind,
                target=target,
                forwards=forwards,
                elapsed="-",
                command=cmd,
                is_current_session=False,
            )
        )
    return conns


def find_active_local_bridge(
    ssh_target: str,
    *,
    remote_port: int,
) -> SshConnection | None:
    """Return an active local `ssh -R` bridge matching *ssh_target* and *remote_port*, if any."""
    clean_target = ssh_target.strip().lower()
    port_needle = f":{int(remote_port)}:"
    alt_needle = f" {int(remote_port)}:"
    proc_bridges = _list_proc_ssh_bridges()
    candidates = (
        proc_bridges
        if proc_bridges is not None
        else list_ssh_connections(include_incoming=False, tunnels_only=True)
    )
    for conn in candidates:
        if conn.kind != "bridge":
            continue
        conn_target = conn.target.split(" (", 1)[0].strip().lower()
        if clean_target and conn_target != clean_target:
            continue
        for fwd in conn.forwards:
            if port_needle in fwd or alt_needle in fwd:
                return conn
    return None


def diagnose_remote_forward_failure(
    ssh_target: str,
    *,
    remote_port: int,
    ssh_port: int = 22,
    ssh_bin: str | None = None,
) -> dict[str, Any]:
    """Run a non-interactive `BatchMode=yes` SSH probe to diagnose why `-R <port>` failed.

    Never prompts for passwords: if key auth is unavailable, returns ``reason="unknown"`` quickly.
    """
    binary = ssh_bin or shutil.which("ssh") or "ssh"
    rport = max(1, min(65535, int(remote_port)))
    probe_py = (
        "import glob, os, shutil, socket, subprocess, sys\n"
        "p = int(sys.argv[1])\n"
        'fw = ""\n'
        'sshd_bin = shutil.which("sshd") or (\n'
        '    "/usr/sbin/sshd" if os.path.exists("/usr/sbin/sshd") else ""\n'
        ")\n"
        "if sshd_bin:\n"
        '    r = subprocess.run([sshd_bin, "-T"], capture_output=True, text=True)\n'
        "    if r.returncode == 0:\n"
        "        for ln in r.stdout.splitlines():\n"
        "            parts = ln.strip().split()\n"
        '            if len(parts) >= 2 and parts[0].lower() == "allowtcpforwarding":\n'
        "                fw = parts[1].lower()\n"
        "                break\n"
        "if not fw:\n"
        '    cfgs = ["/etc/ssh/sshd_config"]\n'
        '    cfgs += sorted(glob.glob("/etc/ssh/sshd_config.d/*.conf"))\n'
        "    for cfg_p in cfgs:\n"
        "        try:\n"
        '            for ln in open(cfg_p, encoding="utf-8", errors="replace"):\n'
        '                s = ln.split("#", 1)[0].strip().split()\n'
        '                if len(s) >= 2 and s[0].lower() == "allowtcpforwarding":\n'
        "                    fw = s[1].lower()\n"
        "                    break\n"
        "        except OSError:\n"
        "            pass\n"
        "        if fw:\n"
        "            break\n"
        'if fw in ("no", "local"):\n'
        '    print("FORWARDING_DISABLED")\n'
        "    sys.exit(0)\n"
        "def free(x):\n"
        "    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
        "    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
        "    try:\n"
        '        s.bind(("127.0.0.1", x))\n'
        "        return True\n"
        "    except OSError:\n"
        "        return False\n"
        "    finally:\n"
        "        s.close()\n"
        "if free(p):\n"
        '    print("PORT_FREE")\n'
        "else:\n"
        "    nxt = next((c for c in range(p + 1, min(p + 25, 65535)) if free(c)), 0)\n"
        '    print(f"PORT_IN_USE {nxt}")\n'
    )
    try:
        clean_target = validate_ssh_target(ssh_target)
    except ValueError:
        return {"reason": "unknown", "batch_ok": False, "detail": "", "suggested_port": None}
    probe_script = f"python3 -c '{probe_py}' {rport}"
    cmd = [
        binary,
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=4",
        "-p",
        str(int(ssh_port)),
        "--",
        clean_target,
        probe_script,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=7)
    except (OSError, subprocess.SubprocessError):
        return {"reason": "unknown", "batch_ok": False, "detail": "", "suggested_port": None}

    if res.returncode != 0:
        return {"reason": "unknown", "batch_ok": False, "detail": "", "suggested_port": None}

    out = (res.stdout or "").strip()
    if "FORWARDING_DISABLED" in out:
        return {
            "reason": "forwarding_disabled",
            "batch_ok": True,
            "detail": "sshd_config disables remote TCP forwarding (AllowTcpForwarding).",
            "suggested_port": None,
        }
    for line in out.splitlines():
        parts = line.strip().split()
        if parts and parts[0] == "PORT_IN_USE":
            suggested: int | None = None
            if len(parts) >= 2 and parts[1].isdigit():
                cand = int(parts[1])
                if 1 <= cand <= 65535:
                    suggested = cand
            return {
                "reason": "port_in_use",
                "batch_ok": True,
                "detail": f"Port {rport} is already bound on the remote server.",
                "suggested_port": suggested,
            }
        if parts and parts[0] == "PORT_FREE":
            return {
                "reason": "forwarding_disabled",
                "batch_ok": True,
                "detail": f"Port {rport} is free, so sshd is rejecting remote forwarding.",
                "suggested_port": None,
            }
    return {"reason": "unknown", "batch_ok": True, "detail": out[:120], "suggested_port": None}


def build_central_connect_info(
    config: AppConfig,
    *,
    node_name: str = "",
    remote_port: int | None = None,
) -> dict[str, Any]:
    """Compute ready-to-use URLs and CLI commands for linking a hybrid node to THIS server."""
    port = int(config.port)
    ssh_port = int(config.homelab_ssh_port or 22)
    user = ""
    with contextlib.suppress(Exception):
        user = getpass.getuser().strip()
    user = user or "usuario"

    ts = _detect_tailscale_info(port)
    lan_ip = _detect_lan_ip()
    configured_addr = str(config.homelab_address or "").strip()

    urls: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    def _add_url(label: str, url: str, kind: str) -> None:
        clean = url.strip().rstrip("/")
        if clean and clean not in seen_urls:
            seen_urls.add(clean)
            urls.append({"label": label, "url": clean, "kind": kind})

    if ts["https_serve_url"]:
        _add_url("Tailscale HTTPS (serve)", ts["https_serve_url"], "tailscale-https")
    if configured_addr:
        if configured_addr.startswith(("http://", "https://")):
            _add_url("Dirección homelab configurada", configured_addr, "configured")
        else:
            _add_url(
                "Dirección homelab configurada",
                f"http://{configured_addr}:{port}",
                "configured",
            )
    if ts["ip"]:
        _add_url("Tailscale IP", f"http://{ts['ip']}:{port}", "tailscale-ip")
    if ts["dns_name"]:
        _add_url("Tailscale MagicDNS (HTTP)", f"http://{ts['dns_name']}:{port}", "tailscale-dns")
    if lan_ip and lan_ip != ts["ip"]:
        _add_url("Red local (LAN)", f"http://{lan_ip}:{port}", "lan")

    recommended_url = urls[0]["url"] if urls else f"http://<ip-servidor>:{port}"
    ssh_host = ts["ip"] or lan_ip or configured_addr or "<ip-servidor>"
    if ssh_host.startswith(("http://", "https://")):
        ssh_host = urllib.parse.urlparse(ssh_host).hostname or "<ip-servidor>"
    recommended_ssh = str(config.homelab_ssh_target or "").strip() or f"{user}@{ssh_host}"

    eff_name = slugify_node_name(node_name) if node_name.strip() else "mi-nodo"
    if remote_port is None:
        rport = pick_available_bridge_remote_port(
            config, node_name=eff_name, preferred_port=DEFAULT_BRIDGE_REMOTE_PORT
        )
    else:
        rport = max(1, min(65535, int(remote_port)))

    bridge_parts = [
        "llmctl",
        "node",
        "bridge",
        recommended_ssh,
        "--central-url",
        recommended_url,
        "--name",
        eff_name,
    ]
    if rport != DEFAULT_BRIDGE_REMOTE_PORT:
        bridge_parts.extend(["--remote-port", str(rport)])
    if ssh_port != 22:
        bridge_parts.extend(["--ssh-port", str(ssh_port)])

    link_parts = [
        "llmctl",
        "node",
        "link",
        recommended_url,
        "--name",
        eff_name,
        "--ssh",
        recommended_ssh,
    ]
    if ssh_port != 22:
        link_parts.extend(["--ssh-port", str(ssh_port)])

    loopback_only = (
        config.host.strip() in {"127.0.0.1", "localhost", "::1"} and not ts["https_serve_url"]
    )
    web_proxy_enabled = bool(config.web_proxy)
    expose_host = "0.0.0.0" if loopback_only else config.host.strip()  # noqa: S104

    return {
        "ok": True,
        "host": config.host,
        "port": port,
        "ssh_user": user,
        "ssh_port": ssh_port,
        "loopback_only": loopback_only,
        "web_proxy_enabled": web_proxy_enabled,
        "tailscale": ts,
        "lan_ip": lan_ip,
        "urls": urls,
        "recommended_url": recommended_url,
        "recommended_ssh": recommended_ssh,
        "node_name": eff_name,
        "remote_port": rport,
        "bridge_command": " ".join(bridge_parts),
        "link_command": " ".join(link_parts),
        "register_command": f"llmctl node add {eff_name} http://127.0.0.1:{rport}",
        "expose_command": f"llmctl config --host 0.0.0.0 --port {port}",
        "web_proxy_command": f"llmctl config --host {expose_host} --port {port} --web-proxy",
    }


# ── Node-side link to a Central Server & 1-click Data Transfer ───────────────


@dataclass
class NodeLinkConfig:
    """Stored on a secondary device to declare that THIS device is a hybrid node of a central."""

    node_name: str
    central_url: str
    enabled: bool = True
    central_ssh: str = ""
    ssh_port: int = 22
    local_port: int = DEFAULT_BRIDGE_LOCAL_PORT
    remote_port: int = DEFAULT_BRIDGE_REMOTE_PORT
    linked_at: str = ""
    central_user: str = "default"
    auto_sync: bool = True
    sync_interval_s: int = 30
    last_heartbeat_at: str = ""
    last_sync_at: str = ""
    last_sync_status: str = "idle"
    last_sync_error: str = ""
    node_api_url: str = ""
    central_api_key: str = ""
    auto_bridge: bool = True
    last_bridge_status: str = ""
    last_bridge_error: str = ""

    @property
    def slug(self) -> str:
        return slugify_node_name(self.node_name)

    def to_storage_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["slug"] = self.slug
        return data

    def to_dict(self) -> dict[str, Any]:
        """Return UI/JSON-safe dict that never exposes raw `central_api_key`."""
        data = asdict(self)
        data["slug"] = self.slug
        data["has_central_api_key"] = bool(self.central_api_key.strip())
        data.pop("central_api_key", None)
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> NodeLinkConfig:
        try:
            sync_int = int(raw.get("sync_interval_s") or 30)
        except (TypeError, ValueError):
            sync_int = 30
        return cls(
            node_name=str(raw.get("node_name") or "").strip(),
            central_url=str(raw.get("central_url") or "").strip().rstrip("/"),
            enabled=bool(raw.get("enabled", True)),
            central_ssh=str(raw.get("central_ssh") or "").strip(),
            ssh_port=max(1, min(65535, int(raw.get("ssh_port") or 22))),
            local_port=max(1, min(65535, int(raw.get("local_port") or DEFAULT_BRIDGE_LOCAL_PORT))),
            remote_port=max(
                1, min(65535, int(raw.get("remote_port") or DEFAULT_BRIDGE_REMOTE_PORT))
            ),
            linked_at=str(raw.get("linked_at") or "").strip(),
            central_user=str(raw.get("central_user") or "default").strip() or "default",
            auto_sync=bool(raw.get("auto_sync", True)),
            sync_interval_s=max(10, min(3600, sync_int)),
            last_heartbeat_at=str(raw.get("last_heartbeat_at") or "").strip(),
            last_sync_at=str(raw.get("last_sync_at") or "").strip(),
            last_sync_status=str(raw.get("last_sync_status") or "idle").strip() or "idle",
            last_sync_error=str(raw.get("last_sync_error") or "").strip(),
            node_api_url=str(raw.get("node_api_url") or "").strip().rstrip("/"),
            central_api_key=str(raw.get("central_api_key") or "").strip(),
            auto_bridge=bool(raw.get("auto_bridge", True)),
            last_bridge_status=str(raw.get("last_bridge_status") or "").strip(),
            last_bridge_error=str(raw.get("last_bridge_error") or "").strip(),
        )


def node_link_path(config: AppConfig) -> Path:
    """Return path to `node_link.json` storing this device's link to a central server."""
    return config.config_file.parent / "node_link.json"


def load_node_link(config: AppConfig) -> NodeLinkConfig | None:
    """Load this device's central-server node link, or return None if standalone/central."""
    path = node_link_path(config)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    link = NodeLinkConfig.from_dict(raw)
    if not link.enabled or not link.central_url or not link.node_name:
        return None
    return link


def save_node_link(
    config: AppConfig,
    link: NodeLinkConfig,
    *,
    clear_central_api_key: bool = False,
) -> NodeLinkConfig:
    """Validate and atomically persist this device's link to a central server."""
    clean_name = link.node_name.strip()
    if not clean_name:
        raise ValueError(tr("El nombre del nodo es obligatorio.", "Node name is required."))
    clean_url = validate_http_url(link.central_url).rstrip("/")
    prev = load_node_link(config)
    eff_key = (
        ""
        if clear_central_api_key
        else (link.central_api_key.strip() or (prev.central_api_key if prev is not None else ""))
    )
    clean_ssh = validate_ssh_target(link.central_ssh) if link.central_ssh.strip() else ""
    saved = NodeLinkConfig(
        node_name=clean_name,
        central_url=clean_url,
        enabled=bool(link.enabled),
        central_ssh=clean_ssh,
        ssh_port=max(1, min(65535, int(link.ssh_port or 22))),
        local_port=max(1, min(65535, int(link.local_port or DEFAULT_BRIDGE_LOCAL_PORT))),
        remote_port=max(1, min(65535, int(link.remote_port or DEFAULT_BRIDGE_REMOTE_PORT))),
        linked_at=link.linked_at or datetime.now(UTC).isoformat(timespec="seconds"),
        central_user=link.central_user.strip() or "default",
        auto_sync=bool(link.auto_sync),
        sync_interval_s=max(10, min(3600, int(link.sync_interval_s or 30))),
        last_heartbeat_at=link.last_heartbeat_at.strip(),
        last_sync_at=link.last_sync_at.strip(),
        last_sync_status=link.last_sync_status.strip() or "idle",
        last_sync_error=link.last_sync_error.strip(),
        node_api_url=link.node_api_url.strip().rstrip("/"),
        central_api_key=eff_key,
        auto_bridge=bool(link.auto_bridge),
        last_bridge_status=link.last_bridge_status.strip(),
        last_bridge_error=link.last_bridge_error.strip(),
    )
    from llmctl.fs_atomic import atomic_write_text

    path = node_link_path(config)
    atomic_write_text(
        path,
        json.dumps(saved.to_storage_dict(), indent=2, ensure_ascii=False) + "\n",
        mode=0o600,
    )
    return saved


def clear_node_link(config: AppConfig) -> bool:
    """Remove this device's node-link file so it behaves as standalone/central again."""
    path = node_link_path(config)
    if not path.is_file():
        return False
    path.unlink(missing_ok=True)
    return True


def get_local_bridge_status(link: NodeLinkConfig | None) -> dict[str, Any]:
    """Return live status of this node's saved persistent SSH reverse bridge."""
    if link is None or not link.enabled or not link.central_ssh.strip():
        return {
            "configured": False,
            "auto_bridge": False,
            "active": False,
            "pid": None,
            "target": "",
            "local_port": DEFAULT_BRIDGE_LOCAL_PORT,
            "remote_port": DEFAULT_BRIDGE_REMOTE_PORT,
            "status": "unconfigured",
            "error": "",
        }
    active_conn = find_active_local_bridge(link.central_ssh, remote_port=link.remote_port)
    is_active = active_conn is not None
    status = "active" if is_active else (link.last_bridge_status or "disconnected")
    return {
        "configured": True,
        "auto_bridge": bool(link.auto_bridge),
        "active": is_active,
        "pid": active_conn.pid if active_conn is not None else None,
        "target": link.central_ssh,
        "ssh_port": link.ssh_port,
        "local_port": link.local_port,
        "remote_port": link.remote_port,
        "status": status,
        "error": "" if is_active else link.last_bridge_error,
    }


def _save_bridge_state(
    config: AppConfig,
    link: NodeLinkConfig,
    *,
    status: str,
    error: str = "",
    remote_port: int | None = None,
) -> NodeLinkConfig:
    changed = (
        link.last_bridge_status != status
        or link.last_bridge_error != error
        or (remote_port is not None and link.remote_port != remote_port)
    )
    if not changed:
        return link
    link.last_bridge_status = status
    link.last_bridge_error = error
    if remote_port is not None:
        link.remote_port = remote_port
    with contextlib.suppress(OSError, ValueError):
        return save_node_link(config, link)
    return link


def ensure_persistent_ssh_bridge(
    config: AppConfig,
    link: NodeLinkConfig | None = None,
    *,
    force: bool = False,
    ssh_bin: str | None = None,
) -> dict[str, Any]:
    """Ensure this node's persisted SSH reverse bridge is alive, auto-reconnecting if needed.

    Uses non-interactive `BatchMode=yes` so background daemons survive reboots, sleep/wake,
    and network switches automatically without ever hanging on a password prompt.
    """
    eff_link = link or load_node_link(config)
    if eff_link is None or not eff_link.enabled or not eff_link.central_ssh.strip():
        return {"ok": True, "active": False, "skipped": True, "reason": "no_central_ssh"}
    if not eff_link.auto_bridge and not force:
        return {"ok": True, "active": False, "skipped": True, "reason": "auto_bridge_disabled"}

    existing = find_active_local_bridge(eff_link.central_ssh, remote_port=eff_link.remote_port)
    if existing is not None:
        _save_bridge_state(config, eff_link, status="active", error="")
        return {
            "ok": True,
            "active": True,
            "already_running": True,
            "pid": existing.pid,
            "remote_port": eff_link.remote_port,
            "target": eff_link.central_ssh,
        }

    binary = ssh_bin or shutil.which("ssh")
    if not binary:
        err_msg = "No se encontró el binario 'ssh' en PATH para reconectar el túnel."
        _save_bridge_state(config, eff_link, status="error", error=err_msg)
        return {"ok": False, "active": False, "error": err_msg}

    def _spawn_once(target_rport: int) -> tuple[bool, str]:
        posix_bg = sys.platform != "win32"
        cmd = build_node_bridge_command(
            eff_link.central_ssh,
            local_port=eff_link.local_port,
            remote_port=target_rport,
            ssh_port=eff_link.ssh_port,
            ssh_bin=binary,
            background=posix_bg,
            batch_mode=True,
        )
        if posix_bg:
            try:
                proc = subprocess.run(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=14,
                )
            except subprocess.TimeoutExpired:
                return False, "Tiempo de espera agotado al abrir el túnel SSH."
            except OSError as exc:
                return False, str(exc)
            if proc.returncode == 0:
                return True, ""
            return False, (proc.stderr or proc.stdout or f"ssh exit {proc.returncode}").strip()

        # Windows: launch detached background process without console window
        flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        # stderr goes to a temp file (not a pipe) so a long-lived ssh.exe never blocks on a
        # full, unread pipe buffer once we stop waiting for it.
        try:
            with tempfile.TemporaryFile() as err_f:
                proc_w = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=err_f,
                    creationflags=flags,
                )
                try:
                    proc_w.wait(timeout=2.5)
                except subprocess.TimeoutExpired:
                    # Still running after 2.5s -> tunnel established cleanly
                    return True, ""
                err_f.seek(0)
                err_s = err_f.read().decode("utf-8", errors="replace").strip()
                return False, err_s or f"ssh exit {proc_w.returncode}"
        except OSError as exc:
            return False, str(exc)

    rport = eff_link.remote_port
    ok_spawn, err_txt = _spawn_once(rport)
    if not ok_spawn and ("forwarding failed" in err_txt.lower() or "listen" in err_txt.lower()):
        diag = diagnose_remote_forward_failure(
            eff_link.central_ssh,
            remote_port=rport,
            ssh_port=eff_link.ssh_port,
            ssh_bin=binary,
        )
        alt_port = int(diag.get("suggested_port") or diag.get("next_free_port") or 0)
        if diag.get("reason") == "port_in_use" and alt_port > 0 and alt_port != rport:
            ok_alt, err_alt = _spawn_once(alt_port)
            if ok_alt:
                rport = alt_port
                ok_spawn = True
                err_txt = ""
            else:
                err_txt = err_alt

    if ok_spawn:
        eff_link = _save_bridge_state(
            config, eff_link, status="active", error="", remote_port=rport
        )
        live = find_active_local_bridge(eff_link.central_ssh, remote_port=rport)
        return {
            "ok": True,
            "active": True,
            "reconnected": True,
            "pid": live.pid if live is not None else None,
            "remote_port": rport,
            "target": eff_link.central_ssh,
        }

    low_err = err_txt.lower()
    if any(
        tok in low_err
        for tok in ("permission denied", "publickey", "passphrase", "host key verification")
    ):
        friendly = (
            f"Configura clave SSH sin contraseña (`ssh-copy-id {eff_link.central_ssh}`) "
            "para que el túnel se reconecte automáticamente al encender el equipo."
        )
        _save_bridge_state(config, eff_link, status="auth_required", error=friendly)
        return {"ok": False, "active": False, "auth_required": True, "error": friendly}

    clean_err = err_txt.splitlines()[-1][:200] if err_txt else "No se pudo abrir el túnel SSH."
    _save_bridge_state(config, eff_link, status="error", error=clean_err)
    return {"ok": False, "active": False, "error": clean_err}


def probe_central_server(link: NodeLinkConfig, *, timeout: float = 2.5) -> dict[str, Any]:
    """Check whether the linked central server is reachable and whether this node is registered."""
    base = link.central_url.rstrip("/")
    auth_required = False
    online = False
    central_version = ""
    registered_on_central: bool | None = None
    last_err = ""

    # 1. Check /api/auth/status (always accessible even when Homelab login is enabled)
    try:
        req = urllib.request.Request(
            f"{base}/api/auth/status", headers=default_headers(), method="GET"
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                online = True
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(data, dict):
                    auth_required = bool(data.get("auth_required", False))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        last_err = str(exc)

    suggested_url = ""
    raw_llama_server = False
    if not online:
        low_err = last_err.lower()
        parsed_u = urllib.parse.urlparse(base)
        if parsed_u.scheme == "https" and (
            "wrong_version_number" in low_err
            or "ssl" in low_err
            or "tls" in low_err
            or (parsed_u.port is not None and parsed_u.port != 443)
        ):
            http_alt = f"http://{parsed_u.netloc}"
            suggested_url = http_alt
            last_err = (
                f"Error TLS/HTTPS en {base}: llmctl sirve HTTP plano en el puerto "
                f"{parsed_u.port or 8080}. Prueba con {http_alt} "
                f"(o https://{parsed_u.hostname} sin puerto si usas 'tailscale serve')."
            )
        elif "connection refused" in low_err or "111" in low_err:
            last_err = (
                f"Conexión rechazada en {base}. Comprueba que el servidor central esté "
                "arrancado y escuchando en red (ejecuta 'llmctl config --host 0.0.0.0' "
                "o 'llmctl node invite' en el servidor central)."
            )
        elif "404" in low_err or "json" in low_err or "expecting value" in low_err:
            # Check if raw llama-server ('llama chat') is answering instead of llmctl Web UI proxy
            for probe_path in ("/props", "/health"):
                try:
                    req_p = urllib.request.Request(
                        f"{base}{probe_path}", headers=default_headers(), method="GET"
                    )
                    with urllib.request.urlopen(req_p, timeout=min(timeout, 1.5)) as resp_p:
                        if 200 <= resp_p.status < 300:
                            raw_body = resp_p.read().decode("utf-8", errors="replace").strip()
                            if raw_body.startswith("{"):
                                pdata = json.loads(raw_body)
                                if isinstance(pdata, dict) and (
                                    "default_generation_settings" in pdata
                                    or "build_info" in pdata
                                    or "total_slots" in pdata
                                    or "status" in pdata
                                ):
                                    raw_llama_server = True
                                    break
                except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
                    continue
            if raw_llama_server:
                eff_p = parsed_u.port or (443 if parsed_u.scheme == "https" else 8080)
                last_err = (
                    f"En {base} está respondiendo llama-server directo ('llama chat') "
                    "y no la Web UI de llmctl. En el servidor central activa el proxy Web UI "
                    f"con: llmctl config --host 0.0.0.0 --port {eff_p} --web-proxy"
                )

    # 2. If reachable & no auth wall, check /api/nodes to see if our slug is registered there
    if online and not auth_required:
        try:
            req_n = urllib.request.Request(
                f"{base}/api/nodes", headers=default_headers(), method="GET"
            )
            with urllib.request.urlopen(req_n, timeout=timeout) as resp:
                if 200 <= resp.status < 300:
                    ndata = json.loads(resp.read().decode("utf-8", errors="replace"))
                    items = ndata.get("nodes", []) if isinstance(ndata, dict) else []
                    if isinstance(items, list):
                        registered_on_central = any(
                            isinstance(it, dict)
                            and (
                                str(it.get("slug") or "").lower() == link.slug
                                or str(it.get("name") or "").strip().lower()
                                == link.node_name.strip().lower()
                            )
                            for it in items
                        )
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            pass

    if online and not auth_required:
        try:
            req_c = urllib.request.Request(
                f"{base}/api/config", headers=default_headers(), method="GET"
            )
            with urllib.request.urlopen(req_c, timeout=timeout) as resp:
                if 200 <= resp.status < 300:
                    cdata = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if isinstance(cdata, dict):
                        central_version = str(cdata.get("version") or "")
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            pass

    return {
        "online": online,
        "auth_required": auth_required,
        "registered_on_central": registered_on_central,
        "central_version": central_version,
        "suggested_url": suggested_url,
        "raw_llama_server": raw_llama_server,
        "error": "" if online else (last_err or "Servidor central inalcanzable."),
    }


def transfer_node_data_to_central(
    config: AppConfig,
    *,
    central_url: str = "",
    central_password: str = "",
    central_api_key: str = "",
    central_user: str = "",
    include_secrets: bool = True,
    purge_local: bool = False,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Package all local DBs/JSONs from this node and upload them into the central server."""
    from llmctl.privacy import export_user_data_zip, purge_user_data

    link = load_node_link(config)
    raw_target = central_url.strip() or (link.central_url if link is not None else "")
    if not raw_target:
        raise ValueError(
            tr(
                "Indica la URL del servidor central o vincula primero este nodo.",
                "Provide the central server URL or link this node first.",
            )
        )
    target_base = validate_http_url(raw_target).rstrip("/")
    eff_api_key = central_api_key.strip() or (link.central_api_key if link is not None else "")
    eff_user = central_user.strip() or (link.central_user if link is not None else "")

    # Optional login on central server if password was provided
    cookie_header = ""
    if central_password.strip():
        login_body = json.dumps({"password": central_password.strip()}).encode("utf-8")
        login_req = urllib.request.Request(
            f"{target_base}/api/auth/login",
            data=login_body,
            headers={**default_headers(), "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(login_req, timeout=15.0) as lresp:
                raw_cookie = lresp.headers.get("Set-Cookie") or ""
                if raw_cookie:
                    cookie_header = raw_cookie.split(";", 1)[0].strip()
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Error autenticando en el servidor central ({err.code}): {detail[:200]}"
            ) from err
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(f"No se pudo conectar con el servidor central: {exc}") from exc

    raw_zip = export_user_data_zip(config, include_secrets=include_secrets)
    payload_dict: dict[str, Any] = {
        "content_b64": base64.b64encode(raw_zip).decode("ascii"),
    }
    if eff_user:
        payload_dict["central_user"] = eff_user
    import_body = json.dumps(payload_dict).encode("utf-8")
    headers = {
        **default_headers(),
        "Content-Type": "application/json",
        "Content-Length": str(len(import_body)),
    }
    if cookie_header:
        headers["Cookie"] = cookie_header
    if eff_api_key:
        headers["Authorization"] = f"Bearer {eff_api_key}"
    if eff_user:
        headers["X-LLMCTL-User"] = eff_user

    req = urllib.request.Request(
        f"{target_base}/api/privacy/import",
        data=import_body,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        if err.code == 401:
            raise RuntimeError(
                "El servidor central requiere contraseña de acceso (introduce la contraseña del "
                "servidor central para transferir los datos)."
            ) from err
        raise RuntimeError(
            f"El servidor central rechazó la transferencia ({err.code}): {detail[:200]}"
        ) from err
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Error transfiriendo datos al servidor central: {exc}") from exc

    if not isinstance(payload, dict) or not payload.get("ok"):
        raise RuntimeError(str(payload.get("error") if isinstance(payload, dict) else payload))

    purged = False
    if purge_local:
        purge_user_data(config, ["all"])
        purged = True

    return {
        "ok": True,
        "central_url": target_base,
        "zip_bytes": len(raw_zip),
        "imported": payload.get("imported", {}),
        "purged_local": purged,
    }


def compute_entity_fingerprints(config: AppConfig) -> dict[str, str]:
    """Return per-entity state fingerprints (`entity -> hex12`) for incremental node sync.

    Includes SQLite `-wal` sidecars so uncommitted WAL writes are detected immediately.
    """
    cfg_dir = config.config_file.parent
    st_dir = config.state_dir
    groups: dict[str, tuple[Path, ...]] = {
        "history": (st_dir / "history.db", st_dir / "history.db-wal"),
        "memory": (cfg_dir / "user_memory.json",),
        "tombstones": (st_dir / "tombstones.json",),
        "slash_commands": (cfg_dir / "slash_commands.json",),
        "mcps": (cfg_dir / "mcps.json",),
        "schedules": (cfg_dir / "schedules.db", cfg_dir / "schedules.db-wal"),
    }
    out: dict[str, str] = {}
    for entity, paths in groups.items():
        eh = hashlib.sha256()
        for p in paths:
            try:
                st = p.stat()
                eh.update(f"{p.name}:{st.st_mtime_ns}:{st.st_size}|".encode())
            except OSError:
                eh.update(f"{p.name}:0:0|".encode())
        out[entity] = eh.hexdigest()[:12]
    return out


def diff_entity_fingerprints(
    local_fps: dict[str, str], remote_fps: dict[str, str] | None
) -> list[str]:
    """Return sorted entity names whose fingerprint differs between local and remote."""
    if not remote_fps:
        return sorted(local_fps)
    return [
        entity
        for entity in sorted(set(local_fps) | set(remote_fps))
        if local_fps.get(entity) != remote_fps.get(entity)
    ]


def compute_state_fingerprint(config: AppConfig) -> str:
    """Return a fast fingerprint of local user state files to detect changes for auto-sync."""
    per_entity = compute_entity_fingerprints(config)
    h = hashlib.sha256()
    for entity in sorted(per_entity):
        h.update(f"{entity}:{per_entity[entity]}|".encode())
    return h.hexdigest()[:16]


def upsert_child_node_heartbeat(
    config: AppConfig,
    *,
    node_name: str,
    api_url: str,
    models: Sequence[str] = (),
    owner_user_id: str = "default",
    ssh_target: str = "",
    ssh_port: int = 22,
    parent_node_id: str = "",
    node_version: str = "",
    shared_scopes: Sequence[str] | None = None,
    sync_status: str | None = None,
    last_sync_at: str | None = None,
) -> InferenceNode:
    """Register or refresh an auto-discovered child node on a central server."""
    clean_name = node_name.strip()
    if not clean_name:
        raise ValueError(tr("El nombre del nodo es obligatorio.", "Node name is required."))
    clean_url = validate_http_url(api_url).rstrip("/")
    now_iso = datetime.now(UTC).isoformat(timespec="seconds")
    clean_models = [str(m).strip() for m in models if str(m).strip()]

    existing = find_node(config, clean_name) or find_node(config, slugify_node_name(clean_name))

    def _semver_tuple(raw_v: str) -> tuple[int, ...]:
        parts: list[int] = []
        for tok in raw_v.strip().lstrip("vV").split("."):
            m_num = re.match(r"^(\d+)", tok)
            if m_num:
                parts.append(int(m_num.group(1)))
        return tuple(parts)

    if existing is not None:
        eff_ver = node_version.strip() or existing.node_version
        pending_ver = existing.pending_update_version.strip()
        if pending_ver and eff_ver and _semver_tuple(eff_ver) >= _semver_tuple(pending_ver):
            pending_ver = ""
        node = InferenceNode(
            id=existing.id,
            name=clean_name,
            api_url=clean_url,
            api_key=existing.api_key,
            enabled=existing.enabled,
            ssh_target=ssh_target.strip() or existing.ssh_target,
            ssh_port=max(1, min(65535, int(ssh_port or existing.ssh_port or 22))),
            last_status="online",
            last_error="",
            cached_models=clean_models if clean_models else list(existing.cached_models),
            parent_node_id=parent_node_id.strip() or existing.parent_node_id,
            owner_user_id=existing.owner_user_id or owner_user_id or "default",
            can_host_subnodes=existing.can_host_subnodes,
            shared_scopes=(
                [str(s).strip().lower() for s in shared_scopes if str(s).strip()]
                if shared_scopes is not None
                else list(existing.shared_scopes)
            ),
            last_seen_at=now_iso,
            auto_registered=True,
            node_version=eff_ver,
            last_sync_at=last_sync_at if last_sync_at is not None else existing.last_sync_at,
            sync_status=sync_status if sync_status is not None else existing.sync_status,
            last_sync_error="",
            pending_update_version=pending_ver,
        )
    else:
        node = InferenceNode(
            id=f"node_{slugify_node_name(clean_name)[:16]}_{uuid.uuid4().hex[:6]}",
            name=clean_name,
            api_url=clean_url,
            enabled=True,
            ssh_target=ssh_target.strip(),
            ssh_port=max(1, min(65535, int(ssh_port or 22))),
            last_status="online",
            last_error="",
            cached_models=clean_models,
            parent_node_id=parent_node_id.strip(),
            owner_user_id=owner_user_id.strip() or "default",
            can_host_subnodes=True,
            shared_scopes=(
                [str(s).strip().lower() for s in shared_scopes if str(s).strip()]
                if shared_scopes is not None
                else []
            ),
            last_seen_at=now_iso,
            auto_registered=True,
            node_version=node_version.strip(),
            last_sync_at=last_sync_at or "",
            sync_status=sync_status or "idle",
            last_sync_error="",
        )
    return save_node(config, node)


def _infer_local_advertised_api_url(config: AppConfig, link: NodeLinkConfig) -> str:
    """Compute the best API URL for the central server to reach this child node."""
    if link.node_api_url:
        return link.node_api_url.rstrip("/")
    if link.central_ssh.strip():
        return f"http://127.0.0.1:{link.remote_port}"
    ts_info = _detect_tailscale_info(link.local_port)
    ts_ip = str(ts_info.get("ip") or "").strip()
    if ts_ip:
        return f"http://{ts_ip}:{link.local_port}"
    lan_ip = _detect_lan_ip()
    if lan_ip:
        return f"http://{lan_ip}:{link.local_port}"
    return (config.api_root or f"http://127.0.0.1:{link.local_port}").rstrip("/")


def _collect_local_node_models(config: AppConfig) -> list[str]:
    """Gather this device's available local model aliases (live router -> models.ini)."""
    from llmctl.presets import list_presets

    if config.api_root:
        local_probe = InferenceNode(
            id="local", name="local", api_url=config.api_root, api_key=config.api_key or ""
        )
        ok, models, _err = probe_node_models(local_probe, timeout=1.5)
        if ok and models:
            return models
    if config.models_ini.is_file():
        with contextlib.suppress(OSError):
            return [p.name for p in list_presets(config.models_ini) if p.name]
    return []


def _format_central_http_error(code: int, raw_body: str, central_url: str) -> str:
    """Turn raw HTTP error payloads from a central server into actionable Spanish diagnostics."""
    if code == 404:
        return (
            f"El servidor central ({central_url}) usa una versión anterior de llmctl sin "
            "sincronización automática. Actualízalo con `llmctl update` (v0.38.0+) y reinícialo."
        )
    if code == 401:
        return (
            "El servidor central exige autenticación Homelab. Configura la API Key del central "
            "en «Editar vínculo»."
        )
    detail = raw_body.strip()
    if detail.startswith("{"):
        with contextlib.suppress(json.JSONDecodeError, TypeError):
            parsed = json.loads(detail)
            if isinstance(parsed, dict) and parsed.get("error"):
                detail = str(parsed["error"]).strip()
    return detail[:200] if detail else f"HTTP {code}"


def register_node_with_central(
    config: AppConfig,
    link: NodeLinkConfig | None = None,
    *,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Announce/heartbeat this child node to its central server so it appears automatically."""
    from llmctl import __version__

    eff_link = link or load_node_link(config)
    if eff_link is None or not eff_link.enabled:
        return {"ok": False, "error": "Este dispositivo no está vinculado como nodo."}

    base = eff_link.central_url.rstrip("/")
    local_models = _collect_local_node_models(config)
    adv_url = _infer_local_advertised_api_url(config, eff_link)
    body = json.dumps(
        {
            "node_name": eff_link.node_name,
            "api_url": adv_url,
            "local_port": eff_link.local_port,
            "web_port": int(getattr(config, "web_port", 8080) or 8080),
            "models": local_models,
            "central_user": eff_link.central_user or "default",
            "node_version": __version__,
            "ssh_port": eff_link.ssh_port,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    headers = {
        **default_headers(token=eff_link.central_api_key or None),
        "Content-Type": "application/json",
        "X-LLMCTL-User": eff_link.central_user or "default",
    }
    req = urllib.request.Request(
        f"{base}/api/nodes/register",
        data=body,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as err:
        raw_body = err.read().decode("utf-8", errors="replace")[:400]
        return {
            "ok": False,
            "status_code": err.code,
            "error": _format_central_http_error(err.code, raw_body, base),
        }
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": str(exc)}

    now_iso = datetime.now(UTC).isoformat(timespec="seconds")
    eff_link.last_heartbeat_at = now_iso
    with contextlib.suppress(OSError, ValueError):
        save_node_link(config, eff_link)
    return {
        "ok": bool(isinstance(payload, dict) and payload.get("ok", True)),
        "node": payload.get("node") if isinstance(payload, dict) else None,
        "central_fingerprint": str(payload.get("central_fingerprint") or "")
        if isinstance(payload, dict)
        else "",
        "central_models": payload.get("central_models", []) if isinstance(payload, dict) else [],
        "node_sharing": payload.get("node_sharing", {}) if isinstance(payload, dict) else {},
        "update_requested": bool(payload.get("update_requested"))
        if isinstance(payload, dict)
        else False,
        "target_version": str(payload.get("target_version") or "")
        if isinstance(payload, dict)
        else "",
        "heartbeat_at": now_iso,
    }


def sync_node_with_central(
    config: AppConfig,
    link: NodeLinkConfig | None = None,
    *,
    force: bool = False,
    last_local_fp: str = "",
    last_central_fp: str = "",
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Run one automatic bidirectional sync cycle between a child node and its central server.

    1. Heartbeats/registers this child node on the central server so it always appears online.
    2. If local state changed (or `force=True`), pushes an incremental non-destructive bundle
       scoped strictly to `link.central_user` into `{central_url}/api/nodes/sync/bundle`.
    3. If central state changed (or `force=True`), pulls the user's central bundle back into
       this node so conversations, projects, memory, and commands stay aligned automatically.
    """
    from llmctl.privacy import export_user_data_zip, import_user_data_zip

    eff_link = link or load_node_link(config)
    if eff_link is None or not eff_link.enabled:
        return {"ok": False, "error": "Este dispositivo no está vinculado como nodo."}

    reg = register_node_with_central(config, eff_link, timeout=min(timeout, 12.0))
    if not reg.get("ok"):
        eff_link.last_sync_status = "error"
        eff_link.last_sync_error = str(reg.get("error") or "Servidor central inalcanzable")
        with contextlib.suppress(OSError, ValueError):
            save_node_link(config, eff_link)
        return {
            "ok": False,
            "registered": False,
            "error": eff_link.last_sync_error,
        }

    base = eff_link.central_url.rstrip("/")
    headers_base = {
        **default_headers(token=eff_link.central_api_key or None),
        "X-LLMCTL-User": eff_link.central_user or "default",
    }
    # Respect the user's configured node_sharing policy on automatic syncs
    raw_pol = reg.get("node_sharing")
    sharing_pol: dict[str, Any] = raw_pol if isinstance(raw_pol, dict) else {}
    sharing_mode = str(sharing_pol.get("mode") or "none").strip().lower()
    raw_node_obj = reg.get("node")
    reg_node_obj: dict[str, Any] = raw_node_obj if isinstance(raw_node_obj, dict) else {}
    reg_node_id = str(reg_node_obj.get("id") or "").strip()
    if not force and sharing_mode == "selected":
        allowed_ids = {str(x).strip() for x in (sharing_pol.get("target_node_ids") or []) if x}
        if allowed_ids and reg_node_id and reg_node_id not in allowed_ids:
            now_iso = datetime.now(UTC).isoformat(timespec="seconds")
            eff_link.last_sync_at = now_iso
            eff_link.last_sync_status = "synced"
            eff_link.last_sync_error = ""
            with contextlib.suppress(OSError, ValueError):
                save_node_link(config, eff_link)
            return {
                "ok": True,
                "registered": True,
                "pushed": False,
                "pulled": False,
                "skipped_by_policy": True,
                "synced_at": now_iso,
                "error": "",
                "update_requested": bool(reg.get("update_requested")),
                "target_version": str(reg.get("target_version") or ""),
            }
    sync_scopes: list[str] | None = None
    if not force and sharing_mode in {"all", "selected"}:
        raw_sc = sharing_pol.get("shared_scopes")
        if isinstance(raw_sc, list) and raw_sc:
            sync_scopes = [str(s).strip().lower() for s in raw_sc if str(s).strip()]

    local_fp = compute_state_fingerprint(config)
    central_fp = str(reg.get("central_fingerprint") or "")
    pushed = False
    pulled = False
    imported_central: dict[str, Any] = {}
    imported_local: dict[str, Any] = {}
    sync_err = ""

    # Push local changes to central when local state changed or forced
    if force or not last_local_fp or local_fp != last_local_fp:
        try:
            raw_zip = export_user_data_zip(config, include_secrets=False, scopes=sync_scopes)
            payload_bytes = json.dumps(
                {
                    "node_name": eff_link.node_name,
                    "central_user": eff_link.central_user or "default",
                    "content_b64": base64.b64encode(raw_zip).decode("ascii"),
                }
            ).encode("utf-8")
            req_push = urllib.request.Request(
                f"{base}/api/nodes/sync/bundle",
                data=payload_bytes,
                headers={**headers_base, "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_push, timeout=timeout) as resp:
                pdata = json.loads(resp.read().decode("utf-8", errors="replace"))
            if isinstance(pdata, dict) and pdata.get("ok"):
                pushed = True
                imported_central = pdata.get("imported") or {}
                central_fp = str(pdata.get("central_fingerprint") or central_fp)
        except urllib.error.HTTPError as err:
            raw_body = err.read().decode("utf-8", errors="replace")[:400]
            sync_err = _format_central_http_error(err.code, raw_body, base)
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            sync_err = f"Push sync: {exc}"

    # Pull central changes down to this node when central fingerprint differs or forced
    if not sync_err and (force or (central_fp and central_fp != last_central_fp)):
        try:
            pull_url = f"{base}/api/nodes/sync/bundle"
            pull_params: dict[str, str] = {}
            if eff_link.central_user and eff_link.central_user.strip():
                pull_params["central_user"] = eff_link.central_user.strip()
            if eff_link.node_name and eff_link.node_name.strip():
                pull_params["node"] = eff_link.node_name.strip()
            if sync_scopes:
                pull_params["scopes"] = ",".join(sync_scopes)
            if pull_params:
                pull_url += "?" + urllib.parse.urlencode(pull_params)
            req_pull = urllib.request.Request(
                pull_url,
                headers=headers_base,
                method="GET",
            )
            with urllib.request.urlopen(req_pull, timeout=timeout) as resp:
                gdata = json.loads(resp.read().decode("utf-8", errors="replace"))
            b64_zip = str(gdata.get("content_b64") or "") if isinstance(gdata, dict) else ""
            if b64_zip:
                imported_local = import_user_data_zip(
                    config, base64.b64decode(b64_zip), apply_tombstones=True
                )
                pulled = True
                local_fp = compute_state_fingerprint(config)
                central_fp = str(gdata.get("central_fingerprint") or central_fp)
        except urllib.error.HTTPError as err:
            raw_body = err.read().decode("utf-8", errors="replace")[:400]
            sync_err = _format_central_http_error(err.code, raw_body, base)
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            sync_err = f"Pull sync: {exc}"

    now_iso = datetime.now(UTC).isoformat(timespec="seconds")
    eff_link.last_sync_at = now_iso
    eff_link.last_sync_status = "error" if sync_err else "synced"
    eff_link.last_sync_error = sync_err
    with contextlib.suppress(OSError, ValueError):
        save_node_link(config, eff_link)

    return {
        "ok": not bool(sync_err),
        "registered": True,
        "pushed": pushed,
        "pulled": pulled,
        "imported_on_central": imported_central,
        "imported_on_node": imported_local,
        "local_fingerprint": local_fp,
        "central_fingerprint": central_fp,
        "synced_at": now_iso,
        "error": sync_err,
        "update_requested": bool(reg.get("update_requested")),
        "target_version": str(reg.get("target_version") or ""),
    }


def collect_central_nodes_overview(base_config: AppConfig) -> list[dict[str, Any]]:
    """Return a privacy-safe overview of all child nodes across all users on a central server."""
    from llmctl.users import config_for_user, list_users

    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for usr in list_users(base_config):
        ucfg = config_for_user(base_config, usr.id)
        for node in load_nodes(ucfg):
            if node.id in seen_ids:
                continue
            seen_ids.add(node.id)
            pub = node.to_public_dict()
            pub["owner_user_id"] = usr.id
            pub["owner_display_name"] = usr.display_name or usr.username
            rows.append(pub)
    return rows
