"""Node-to-central data transfer, bidirectional sync, and central node overview.

Extracted from `nodes.py` so `nodes.py` stays a low-level registry/probe module without
depending on `privacy.py` or `users.py`, keeping the module import graph strictly acyclic.
"""

from __future__ import annotations

import base64
import contextlib
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from typing import Any

from llmctl.config import AppConfig
from llmctl.http_client import default_headers, validate_http_url
from llmctl.i18n import tr
from llmctl.nodes import (
    NodeLinkConfig,
    _format_central_http_error,
    compute_entity_fingerprints,
    compute_state_fingerprint,
    diff_entity_fingerprints,
    load_node_link,
    load_nodes,
    register_node_with_central,
    save_node_link,
)
from llmctl.privacy import export_user_data_zip, import_user_data_zip, purge_user_data
from llmctl.users import config_for_user, list_users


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

    local_entity_fps = compute_entity_fingerprints(config)
    local_fp = compute_state_fingerprint(config)
    central_fp = str(reg.get("central_fingerprint") or "")
    raw_central_efps = reg.get("central_entity_fingerprints")
    central_entity_fps: dict[str, str] = (
        {str(k): str(v) for k, v in raw_central_efps.items()}
        if isinstance(raw_central_efps, dict)
        else {}
    )
    changed_entities = diff_entity_fingerprints(local_entity_fps, central_entity_fps or None)
    # Narrow automatic sync scopes to only changed entities when tombstones did not change
    effective_scopes = sync_scopes
    if not force and central_entity_fps and "tombstones" not in changed_entities:
        _entity_to_scopes: dict[str, tuple[str, ...]] = {
            "history": ("projects", "conversations"),
            "memory": ("memory",),
            "slash_commands": ("commands",),
            "mcps": ("mcps",),
            "schedules": ("schedules",),
        }
        inferred: list[str] = []
        for ent in changed_entities:
            for sc in _entity_to_scopes.get(ent, ()):
                if sc not in inferred:
                    inferred.append(sc)
        if inferred:
            if sync_scopes is not None:
                narrowed = [s for s in sync_scopes if s in inferred]
                effective_scopes = narrowed or sync_scopes
            else:
                effective_scopes = inferred
    pushed = False
    pulled = False
    imported_central: dict[str, Any] = {}
    imported_local: dict[str, Any] = {}
    sync_err = ""

    # Push local changes to central when local state changed or forced
    if force or not last_local_fp or local_fp != last_local_fp:
        try:
            raw_zip = export_user_data_zip(config, include_secrets=False, scopes=effective_scopes)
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
            if effective_scopes:
                pull_params["scopes"] = ",".join(effective_scopes)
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
        "changed_entities": changed_entities,
        "synced_at": now_iso,
        "error": sync_err,
        "update_requested": bool(reg.get("update_requested")),
        "target_version": str(reg.get("target_version") or ""),
    }


def collect_central_nodes_overview(base_config: AppConfig) -> list[dict[str, Any]]:
    """Return a privacy-safe overview of all child nodes across all users on a central server."""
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
