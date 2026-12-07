"""Hybrid inference node registry, health probing, model routing, and SSH reverse bridge."""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import getpass
import json
import os
import re
import shutil
import socket
import subprocess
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

from llmctl.config import AppConfig, _restrict_file_permissions
from llmctl.http_client import default_headers, validate_http_url
from llmctl.i18n import tr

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
    path = nodes_config_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    payload = {"nodes": [n.to_storage_dict() for n in nodes]}
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _restrict_file_permissions(tmp)
    os.replace(tmp, path)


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
        can_host_subnodes=target.can_host_subnodes,
        shared_scopes=next_scopes,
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
            node.last_status = "online" if ok else "offline"
            node.last_error = "" if ok else err
            if ok:
                node.cached_models = models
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
            pub["last_status"] = "online" if ok else "offline"
            pub["last_error"] = "" if ok else err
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


def build_node_bridge_command(
    ssh_target: str,
    *,
    local_port: int = DEFAULT_BRIDGE_LOCAL_PORT,
    remote_port: int = DEFAULT_BRIDGE_REMOTE_PORT,
    ssh_port: int = 22,
    ssh_bin: str | None = None,
    background: bool = False,
) -> list[str]:
    """Build the `ssh -N -R` reverse-tunnel command that exposes local llama-server to a homelab.

    When *background* is True (POSIX), adds `-f` so OpenSSH handles interactive authentication
    first and then detaches cleanly into the background.
    """
    binary = ssh_bin or shutil.which("ssh") or "ssh"
    cmd = [binary]
    if background:
        cmd.append("-f")
    cmd.extend(
        [
            "-N",
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            "ServerAliveInterval=30",
            "-o",
            "ServerAliveCountMax=3",
            "-R",
            f"127.0.0.1:{int(remote_port)}:127.0.0.1:{int(local_port)}",
            "-p",
            str(int(ssh_port)),
            ssh_target.strip(),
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


def build_central_connect_info(
    config: AppConfig,
    *,
    node_name: str = "",
    remote_port: int = DEFAULT_BRIDGE_REMOTE_PORT,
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

    @property
    def slug(self) -> str:
        return slugify_node_name(self.node_name)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["slug"] = self.slug
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> NodeLinkConfig:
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


def save_node_link(config: AppConfig, link: NodeLinkConfig) -> NodeLinkConfig:
    """Validate and atomically persist this device's link to a central server."""
    clean_name = link.node_name.strip()
    if not clean_name:
        raise ValueError(tr("El nombre del nodo es obligatorio.", "Node name is required."))
    clean_url = validate_http_url(link.central_url).rstrip("/")
    saved = NodeLinkConfig(
        node_name=clean_name,
        central_url=clean_url,
        enabled=bool(link.enabled),
        central_ssh=link.central_ssh.strip(),
        ssh_port=max(1, min(65535, int(link.ssh_port or 22))),
        local_port=max(1, min(65535, int(link.local_port or DEFAULT_BRIDGE_LOCAL_PORT))),
        remote_port=max(1, min(65535, int(link.remote_port or DEFAULT_BRIDGE_REMOTE_PORT))),
        linked_at=link.linked_at or datetime.now(UTC).isoformat(timespec="seconds"),
        central_user=link.central_user.strip() or "default",
    )
    path = node_link_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(saved.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    _restrict_file_permissions(tmp)
    os.replace(tmp, path)
    _restrict_file_permissions(path)
    return saved


def clear_node_link(config: AppConfig) -> bool:
    """Remove this device's node-link file so it behaves as standalone/central again."""
    path = node_link_path(config)
    if not path.is_file():
        return False
    path.unlink(missing_ok=True)
    return True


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
    import_body = json.dumps({"content_b64": base64.b64encode(raw_zip).decode("ascii")}).encode(
        "utf-8"
    )
    headers = {
        **default_headers(),
        "Content-Type": "application/json",
        "Content-Length": str(len(import_body)),
    }
    if cookie_header:
        headers["Cookie"] = cookie_header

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
