"""Modular Central Server overview, operational alerts, and backup helpers for `web_ui.py`."""

from __future__ import annotations

import contextlib
from typing import Any

from llmctl import __version__
from llmctl.config import AppConfig
from llmctl.node_sync import collect_central_nodes_overview
from llmctl.nodes import (
    is_heartbeat_fresh,
    load_node_link,
    load_nodes,
)
from llmctl.notifications import load_notification_settings
from llmctl.privacy import get_data_inventory
from llmctl.scheduler import ScheduledTask, list_scheduled_tasks
from llmctl.users import any_user_has_password, config_for_user, list_users
from llmctl.web_models import list_managed_presets


def collect_central_alerts(
    base_config: AppConfig,
    *,
    all_nodes: list[dict[str, Any]],
    global_tasks: list[ScheduledTask],
    user_tasks: list[tuple[str, str, ScheduledTask]],
    gpu_info: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build actionable operational alerts for the Central Server Console."""
    alerts: list[dict[str, Any]] = []

    # 1. Offline child nodes
    offline_nodes = [
        n
        for n in all_nodes
        if n.get("enabled", True) and n.get("last_status") not in {"online", "connected"}
    ]
    if offline_nodes:
        slugs = ", ".join(f"@{n.get('slug') or n.get('name')}" for n in offline_nodes[:4])
        extra = f" (+{len(offline_nodes) - 4})" if len(offline_nodes) > 4 else ""
        alerts.append(
            {
                "id": "nodes_offline",
                "level": "warn",
                "title": f"{len(offline_nodes)} nodo(s) sin conexión",
                "detail": f"Sin respuesta en {slugs}{extra}. Revisa red o túnel SSH.",
                "view": "nodes",
            }
        )

    # 2. Failed global tasks
    failed_global = [t for t in global_tasks if t.last_status == "error"]
    if failed_global:
        names = ", ".join(t.title for t in failed_global[:3])
        alerts.append(
            {
                "id": "global_tasks_error",
                "level": "err",
                "title": f"{len(failed_global)} tarea(s) global(es) con error",
                "detail": f"Última ejecución fallida: {names}.",
                "view": "scheduled",
            }
        )

    # 3. Failed user tasks
    failed_user = [(uid, disp, t) for uid, disp, t in user_tasks if t.last_status == "error"]
    if failed_user:
        sample = ", ".join(f"{t.title} ({disp})" for _u, disp, t in failed_user[:3])
        alerts.append(
            {
                "id": "user_tasks_error",
                "level": "warn",
                "title": f"{len(failed_user)} tarea(s) de usuario con error",
                "detail": f"Revisa el historial: {sample}.",
                "view": "scheduled",
            }
        )

    # 4. High GPU VRAM pressure
    vram_pct = gpu_info.get("vram_pct")
    if isinstance(vram_pct, (int, float)) and vram_pct >= 90:
        alerts.append(
            {
                "id": "vram_high",
                "level": "warn",
                "title": f"VRAM al {round(float(vram_pct))}%",
                "detail": "Considera descargar modelos inactivos o reducir modelos en paralelo.",
                "view": "models",
            }
        )

    # 5. Homelab exposed without any password protection
    if (
        base_config.homelab_enabled
        and not (base_config.homelab_require_login and base_config.homelab_password_hash)
        and not any_user_has_password(base_config)
    ):
        alerts.append(
            {
                "id": "homelab_no_auth",
                "level": "warn",
                "title": "Servidor Homelab sin contraseña activa",
                "detail": (
                    "Activa contraseñas por usuario en Cuenta y usuarios o login Homelab "
                    "para proteger los datos en red."
                ),
                "view": "account",
            }
        )

    return alerts


def build_central_overview_payload(
    base_config: AppConfig,
    *,
    active_uid: str,
    is_central: bool,
    gpu_info: dict[str, Any],
) -> dict[str, Any]:
    """Assemble the consolidated JSON payload for `GET /api/central/overview`."""
    users_list = list_users(base_config)
    cur_link = load_node_link(base_config)
    global_tasks = list_scheduled_tasks(base_config, is_global=True) if is_central else []
    all_nodes_overview = collect_central_nodes_overview(base_config) if is_central else []

    user_rows: list[dict[str, Any]] = []
    all_user_tasks: list[tuple[str, str, ScheduledTask]] = []
    tot_convs = 0
    tot_projs = 0
    tot_mems = 0
    tot_user_scheds = 0
    tot_user_scheds_active = 0
    tot_mcps = 0
    tot_storage = 0

    for usr in users_list:
        u_cfg = config_for_user(base_config, usr.id)
        u_inv: dict[str, Any] = {}
        with contextlib.suppress(Exception):
            u_inv = get_data_inventory(u_cfg)
        u_counts = dict(u_inv.get("counts", {}))
        u_bytes = int(u_inv.get("total_bytes") or 0)
        u_scheds = list_scheduled_tasks(u_cfg)
        u_disp = usr.display_name or usr.username
        all_user_tasks.extend((usr.id, u_disp, t) for t in u_scheds)
        u_sched_active = sum(1 for t in u_scheds if t.enabled)
        u_nodes = load_nodes(u_cfg)
        u_online_nodes = sum(
            1 for n in u_nodes if n.last_status == "online" or is_heartbeat_fresh(n.last_seen_at)
        )
        u_notif = load_notification_settings(u_cfg)
        c_convs = int(u_counts.get("conversations_total") or u_counts.get("conversations") or 0)
        c_projs = int(u_counts.get("projects") or 0)
        c_mems = int(u_counts.get("memory_facts") or 0)
        c_mcps = int(u_counts.get("mcp_servers") or u_counts.get("mcps") or 0)
        tot_convs += c_convs
        tot_projs += c_projs
        tot_mems += c_mems
        tot_user_scheds += len(u_scheds)
        tot_user_scheds_active += u_sched_active
        tot_mcps += c_mcps
        tot_storage += u_bytes
        user_rows.append(
            {
                "id": usr.id,
                "username": usr.username,
                "display_name": usr.display_name,
                "role": usr.role,
                "has_password": bool(usr.password_hash),
                "node_tokens_count": len(usr.node_tokens),
                "stats": {
                    "conversations": c_convs,
                    "projects": c_projs,
                    "memory_facts": c_mems,
                    "schedules": len(u_scheds),
                    "active_schedules": u_sched_active,
                    "mcps": c_mcps,
                    "nodes": len(u_nodes),
                    "online_nodes": u_online_nodes,
                    "storage_bytes": u_bytes,
                },
                "notifications": {
                    "browser_push_enabled": bool(u_notif.browser_push_enabled),
                    "telegram_enabled": bool(u_notif.telegram_enabled),
                    "telegram_assistant_enabled": bool(u_notif.telegram_assistant_enabled),
                    "discord_enabled": bool(u_notif.discord_enabled),
                },
            }
        )

    managed_models: list[dict[str, Any]] = []
    with contextlib.suppress(Exception):
        managed_models = list_managed_presets(base_config, check_router=True)
    loaded_models = sum(1 for m in managed_models if m.get("loaded"))
    online_nodes_total = sum(
        1 for n in all_nodes_overview if n.get("last_status") in {"online", "connected"}
    )
    global_active = sum(1 for t in global_tasks if t.enabled)

    alerts = (
        collect_central_alerts(
            base_config,
            all_nodes=all_nodes_overview,
            global_tasks=global_tasks,
            user_tasks=all_user_tasks,
            gpu_info=gpu_info,
        )
        if is_central
        else []
    )
    if any_user_has_password(base_config):
        auth_mode = "per_user"
    elif base_config.homelab_require_login and base_config.homelab_password_hash:
        auth_mode = "homelab"
    else:
        auth_mode = "open"

    return {
        "device_role": "central" if is_central else "node",
        "server_version": __version__,
        "active_user_id": active_uid,
        "auth_mode": auth_mode,
        "node_link": cur_link.to_dict() if cur_link is not None else None,
        "alerts": alerts,
        "users": user_rows,
        "schedules": {
            "global_total": len(global_tasks),
            "global_active": global_active,
            "user_total": tot_user_scheds,
            "user_active": tot_user_scheds_active,
            "total": len(global_tasks) + tot_user_scheds,
        },
        "models": {
            "total": len(managed_models),
            "loaded": loaded_models,
            "models_max": base_config.models_max,
            "gpu": gpu_info,
        },
        "nodes": {
            "total": len(all_nodes_overview),
            "online": online_nodes_total,
            "overview": all_nodes_overview,
        },
        "totals": {
            "users": len(user_rows),
            "conversations": tot_convs,
            "projects": tot_projs,
            "memory_facts": tot_mems,
            "schedules": len(global_tasks) + tot_user_scheds,
            "global_schedules": len(global_tasks),
            "mcps": tot_mcps,
            "nodes": len(all_nodes_overview),
            "online_nodes": online_nodes_total,
            "storage_bytes": tot_storage,
        },
    }
