"""CLI handlers aligning Web UI features with terminal workflows (memory/project/mcp/schedule)."""

from __future__ import annotations

import argparse
import contextlib
import shlex
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from llmctl.attachments import AttachmentError, load_attachment_from_path
from llmctl.config import AppConfig
from llmctl.history import (
    create_project,
    delete_project,
    get_project,
    list_projects,
    list_web_conversations,
    update_project,
)
from llmctl.i18n import tr
from llmctl.mcp_client import (
    McpDuplicateError,
    McpServerConfig,
    add_mcp_paths,
    delete_mcp_server,
    list_popular_mcp_catalog,
    load_mcp_servers,
    save_mcp_server,
    slugify_mcp_name,
    test_and_discover_mcp,
    toggle_mcp_server,
)
from llmctl.node_sync import transfer_node_data_to_central
from llmctl.nodes import (
    DEFAULT_BRIDGE_LOCAL_PORT,
    DEFAULT_BRIDGE_REMOTE_PORT,
    InferenceNode,
    NodeDuplicateError,
    NodeLinkConfig,
    build_central_connect_info,
    build_node_bridge_command,
    clear_node_link,
    collect_hybrid_models,
    delete_node,
    diagnose_remote_forward_failure,
    find_active_local_bridge,
    find_node,
    get_local_bridge_status,
    is_remote_forward_failure,
    load_node_link,
    load_nodes,
    probe_central_server,
    register_node_with_central,
    save_node,
    save_node_link,
    test_and_refresh_node,
    toggle_node,
    update_node,
)
from llmctl.notifications import (
    load_notification_settings,
    save_notification_settings,
    send_discord_notification,
    send_telegram_notification,
)
from llmctl.scheduler import (
    build_schedule_expr,
    clear_scheduled_runs,
    create_scheduled_task,
    delete_scheduled_task,
    execute_global_scheduled_task,
    execute_scheduled_task,
    get_scheduled_task,
    list_scheduled_runs,
    list_scheduled_tasks,
    rename_node_slug_in_schedules,
    toggle_scheduled_task,
    update_scheduled_task,
)
from llmctl.slash_commands import (
    delete_custom_slash_command,
    load_custom_slash_commands,
    save_custom_slash_command,
)
from llmctl.ssh_sessions import close_ssh_connection
from llmctl.ui import Console
from llmctl.updater import (
    check_latest_release,
    propagate_update_to_nodes,
    uninstall_local_llmctl,
    update_local_llmctl,
)
from llmctl.user_context import (
    add_user_fact,
    clear_user_memory,
    delete_user_fact,
    load_user_memory,
    set_user_memory_enabled,
)


def resolve_project_ref(config: AppConfig, ref: str) -> Any:
    """Resolve a project by exact id or case-insensitive name."""
    target = ref.strip()
    if not target:
        return None
    by_id = get_project(config, target)
    if by_id is not None:
        return by_id
    low = target.lower()
    for p in list_projects(config):
        if p.name.strip().lower() == low:
            return p
    return None


def _resolve_mcp_ref(config: AppConfig, ref: str) -> McpServerConfig | None:
    target = ref.strip()
    if not target:
        return None
    low = target.lower()
    for srv in load_mcp_servers(config):
        if srv.id == target or srv.name.strip().lower() == low or slugify_mcp_name(srv.name) == low:
            return srv
    return None


def _read_instructions_file(file_path: str) -> str:
    path = Path(file_path).expanduser()
    if not path.is_file():
        raise ValueError(tr("Archivo no encontrado: {p}", "File not found: {p}", p=path))
    lower = path.name.lower()
    plain_exts = (".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".csv", ".ini", ".toml")
    if lower.endswith(plain_exts):
        return path.read_text(encoding="utf-8", errors="replace").strip()
    try:
        atts = load_attachment_from_path(path)
    except AttachmentError as exc:
        raise ValueError(str(exc)) from exc
    return "\n\n".join(a.text.strip() for a in atts if a.text.strip())


def _parse_kv_pairs(items: list[str] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in items or []:
        if "=" in raw:
            k, v = raw.split("=", 1)
            k = k.strip()
            if k:
                out[k] = v.strip()
    return out


# ── Memory & /learn ──────────────────────────────────────────────────────────


def run_learn_cmd(
    config: AppConfig,
    console: Console,
    *,
    text: str,
    category: str = "contexto",
) -> int:
    """Shortcut `llmctl learn "<fact>"` to save a fact into user_memory.json."""
    fact = add_user_fact(config, text, category=category)
    if fact is None:
        if console.json_mode:
            console.emit_json({"ok": False, "duplicate_or_empty": True})
        else:
            console.warn(
                tr(
                    "Recuerdo vacío o ya existente en tu memoria personal.",
                    "Fact is empty or already exists in your user memory.",
                )
            )
        return 0
    if console.json_mode:
        console.emit_json({"ok": True, "fact": fact.to_dict()})
    else:
        console.ok(
            tr(
                "Guardado en tu memoria personal ([{cat}]): {txt}",
                "Saved to your user memory ([{cat}]): {txt}",
                cat=fact.category,
                txt=fact.text,
            )
        )
    return 0


def run_memory_cmd(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl memory [ls|add|rm|clear|on|off]`."""
    action = getattr(args, "memory_cmd", None) or "ls"

    if action in {"ls", "list"}:
        store = load_user_memory(config)
        if console.json_mode:
            console.emit_json(store.to_dict())
            return 0
        state_lbl = tr("activo", "enabled") if store.enabled else tr("pausado", "paused")
        console.header(tr("Memoria del usuario ({st})", "User memory ({st})", st=state_lbl))
        if not store.facts:
            console.info(
                tr(
                    'No hay recuerdos guardados. Añade uno con: llmctl learn "<dato>"',
                    'No memory facts stored yet. Add one with: llmctl learn "<fact>"',
                )
            )
            return 0
        rows = [[f.id, f.category, f.text] for f in store.facts]
        console.print_table(["ID", tr("CATEGORÍA", "CATEGORY"), tr("RECUERDO", "FACT")], rows)
        return 0

    if action == "add":
        joined = " ".join(args.text).strip()
        return run_learn_cmd(config, console, text=joined, category=args.category)

    if action == "rm":
        removed = delete_user_fact(config, args.fact_id)
        if console.json_mode:
            console.emit_json({"ok": removed, "deleted": removed, "id": args.fact_id})
            return 0 if removed else 1
        if removed:
            console.ok(tr("Recuerdo eliminado.", "Memory fact deleted."))
            return 0
        console.error(tr("No se encontró ese ID de recuerdo.", "Memory fact ID not found."))
        return 1

    if action == "clear":
        if (
            not console.assume_yes
            and not console.json_mode
            and not console.confirm(
                tr("¿Vaciar toda la memoria del usuario?", "Clear all user memory facts?"),
                default=False,
            )
        ):
            return 0
        cleared = clear_user_memory(config)
        if console.json_mode:
            console.emit_json({"ok": True, "cleared": cleared})
        else:
            console.ok(
                tr(
                    "Memoria vaciada ({n} recuerdos eliminados).",
                    "User memory cleared ({n} facts removed).",
                    n=cleared,
                )
            )
        return 0

    if action in {"on", "off"}:
        enabled = action == "on"
        store = set_user_memory_enabled(config, enabled)
        if console.json_mode:
            console.emit_json({"ok": True, "enabled": store.enabled})
        else:
            console.ok(
                tr(
                    "Aprendizaje automático activado.",
                    "Automatic memory learning enabled.",
                )
                if enabled
                else tr(
                    "Aprendizaje automático pausado.",
                    "Automatic memory learning paused.",
                )
            )
        return 0

    return 1


# ── Projects ─────────────────────────────────────────────────────────────────


def run_project_cmd(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl project [ls|create|show|edit|rm]`."""
    action = getattr(args, "project_cmd", None) or "ls"

    if action in {"ls", "list"}:
        projects = list_projects(config)
        if console.json_mode:
            console.emit_json({"projects": [p.to_dict() for p in projects]})
            return 0
        console.header(tr("Proyectos aislados", "Isolated projects"))
        if not projects:
            console.info(
                tr(
                    'No hay proyectos aún. Crea uno con: llmctl project create "Nombre"',
                    'No projects yet. Create one with: llmctl project create "Name"',
                )
            )
            return 0
        rows = [
            [p.id, p.name, str(p.conversation_count), (p.description or "-")[:50]] for p in projects
        ]
        console.print_table(
            ["ID", tr("NOMBRE", "NAME"), "CHATS", tr("DESCRIPCIÓN", "DESCRIPTION")], rows
        )
        return 0

    if action == "create":
        instructions = str(args.instructions or "").strip()
        if args.instructions_file:
            try:
                file_txt = _read_instructions_file(args.instructions_file)
            except ValueError as exc:
                console.error(str(exc))
                return 1
            instructions = f"{instructions}\n\n{file_txt}".strip() if instructions else file_txt
        try:
            proj = create_project(
                config,
                name=args.name,
                description=args.description or "",
                instructions=instructions,
                color=args.color or "#6ea8fe",
            )
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "project": proj.to_dict()})
        else:
            console.ok(
                tr(
                    'Proyecto «{name}» creado (id: {pid}). Usa: llmctl chat --project "{name}"',
                    "Project '{name}' created (id: {pid}). Use: llmctl chat --project \"{name}\"",
                    name=proj.name,
                    pid=proj.id,
                )
            )
        return 0

    if action == "show":
        proj = resolve_project_ref(config, args.project_ref)
        if proj is None:
            console.error(tr("Proyecto no encontrado.", "Project not found."))
            return 1
        convs = list_web_conversations(config, limit=50, project_id=proj.id)
        if console.json_mode:
            console.emit_json(
                {
                    "project": proj.to_dict(),
                    "conversations": [c.to_dict(include_messages=False) for c in convs],
                }
            )
            return 0
        console.header(f"{proj.name} ({proj.id})")
        console.info(f"Color: {proj.color} · Chats: {len(convs)}")
        if proj.description:
            console.info(f"Descripción: {proj.description}")
        if proj.instructions:
            console.info(f"Instrucciones:\n{proj.instructions}")
        if convs:
            rows = [[c.id, c.title[:48], c.model, str(len(c.messages))] for c in convs]
            console.print_table(["ID", tr("TÍTULO", "TITLE"), "MODEL", "MSGS"], rows)
        return 0

    if action == "edit":
        proj = resolve_project_ref(config, args.project_ref)
        if proj is None:
            console.error(tr("Proyecto no encontrado.", "Project not found."))
            return 1
        inst_val = args.instructions
        if args.instructions_file:
            try:
                file_txt = _read_instructions_file(args.instructions_file)
            except ValueError as exc:
                console.error(str(exc))
                return 1
            inst_val = f"{inst_val}\n\n{file_txt}".strip() if inst_val else file_txt
        updated = update_project(
            config,
            proj.id,
            name=args.name,
            description=args.description,
            instructions=inst_val,
            color=args.color,
        )
        if updated is None:
            console.error(tr("No se pudo actualizar el proyecto.", "Could not update project."))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "project": updated.to_dict()})
        else:
            console.ok(tr("Proyecto «{n}» actualizado.", "Project '{n}' updated.", n=updated.name))
        return 0

    if action == "rm":
        proj = resolve_project_ref(config, args.project_ref)
        if proj is None:
            console.error(tr("Proyecto no encontrado.", "Project not found."))
            return 1
        if (
            not console.assume_yes
            and not console.json_mode
            and not console.confirm(
                tr(
                    "¿Eliminar el proyecto «{n}» y todas sus conversaciones?",
                    "Delete project '{n}' and all its conversations?",
                    n=proj.name,
                ),
                default=False,
            )
        ):
            return 0
        deleted = delete_project(config, proj.id)
        if console.json_mode:
            console.emit_json({"ok": deleted, "deleted": deleted, "id": proj.id})
        else:
            console.ok(tr("Proyecto eliminado de BBDD y contextos.", "Project deleted from DB."))
        return 0 if deleted else 1

    return 1


# ── MCP Connectors ───────────────────────────────────────────────────────────


def run_mcp_cmd(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl mcp [ls|catalog|add|connect|on|off|rm]`."""
    action = getattr(args, "mcp_cmd", None) or "ls"

    if action in {"ls", "list"}:
        servers = load_mcp_servers(config)
        if console.json_mode:
            console.emit_json({"servers": [s.to_public_dict() for s in servers]})
            return 0
        console.header(tr("Conectores MCP configurados", "Configured MCP connectors"))
        if not servers:
            console.info(
                tr(
                    "No hay conectores MCP. Mira el catálogo con: llmctl mcp catalog",
                    "No MCP connectors configured. Browse catalog with: llmctl mcp catalog",
                )
            )
            return 0
        rows = [
            [
                s.id,
                s.name,
                f"/{slugify_mcp_name(s.name)}",
                s.transport.upper(),
                s.last_status,
                str(len(s.cached_tools)),
            ]
            for s in servers
        ]
        console.print_table(
            ["ID", tr("NOMBRE", "NAME"), "SLASH", "TIPO", tr("ESTADO", "STATUS"), "TOOLS"], rows
        )
        return 0

    if action == "catalog":
        cat = list_popular_mcp_catalog()
        if console.json_mode:
            console.emit_json({"catalog": cat})
            return 0
        console.header(
            tr("Catálogo de MCPs personales y Homelab", "Personal & Homelab MCP catalog")
        )
        rows = [
            [
                str(c["name"]),
                str(c["category"]),
                str(c["transport"]).upper(),
                "OK" if c["runtime_available"] else "FALTA",
                str(c["description"])[:60],
            ]
            for c in cat
        ]
        console.print_table(
            [tr("NOMBRE", "NAME"), tr("CATEGORÍA", "CATEGORY"), "TIPO", "RUNTIME", "INFO"], rows
        )
        return 0

    if action == "add":
        transport = "http" if args.url else "stdio"
        raw_args = shlex.split(args.mcp_args) if args.mcp_args else []
        cmd_bin = (args.mcp_command or "").strip()
        ssh_target = str(getattr(args, "ssh_target", "") or "").strip()
        ssh_port = int(getattr(args, "ssh_port", 22) or 22)
        if ssh_target:
            if transport == "http":
                console.error(
                    tr(
                        "--ssh solo aplica a conectores MCP Stdio (--command). "
                        "Para HTTP remoto usa --url directamente o 'llmctl tunnel'.",
                        "--ssh only applies to Stdio MCP connectors (--command). "
                        "For remote HTTP MCPs use --url directly or 'llmctl tunnel'.",
                    )
                )
                return 1
            if not cmd_bin:
                console.error(
                    tr(
                        "Con --ssh debes indicar el comando remoto con --command (ej: uvx).",
                        "With --ssh you must pass the remote command via --command (e.g. uvx).",
                    )
                )
                return 1
            remote_cmd = shlex.join([cmd_bin, *raw_args])
            ssh_args: list[str] = []
            if ssh_port != 22:
                ssh_args.extend(["-p", str(ssh_port)])
            ssh_args.extend([ssh_target, remote_cmd])
            cmd_bin = "ssh"
            raw_args = ssh_args
        srv = McpServerConfig(
            id=f"mcp_{uuid.uuid4().hex[:8]}",
            name=args.name.strip(),
            transport=transport,
            command=cmd_bin,
            args=raw_args,
            url=(args.url or "").strip(),
            env=_parse_kv_pairs(args.env),
            headers=_parse_kv_pairs(args.header),
            enabled=True,
        )
        try:
            saved = save_mcp_server(config, srv)
        except (ValueError, McpDuplicateError) as exc:
            console.error(str(exc))
            return 1
        if not args.no_connect:
            saved = test_and_discover_mcp(config, saved.id)
        if console.json_mode:
            console.emit_json({"ok": True, "server": saved.to_public_dict()})
            return 0
        if saved.last_status == "connected":
            console.ok(
                tr(
                    "MCP «{n}» conectado ({k} herramientas). Invócalo con /{slug}",
                    "MCP '{n}' connected ({k} tools). Invoke with /{slug}",
                    n=saved.name,
                    k=len(saved.cached_tools),
                    slug=slugify_mcp_name(saved.name),
                )
            )
        elif saved.last_error:
            console.warn(
                f"MCP «{saved.name}» guardado, pero falló la conexión:\n{saved.last_error}"
            )
        else:
            console.ok(tr("MCP «{n}» guardado.", "MCP '{n}' saved.", n=saved.name))
        return 0

    if action in {"connect", "test"}:
        srv = _resolve_mcp_ref(config, args.mcp_ref)
        if srv is None:
            console.error(tr("Conector MCP no encontrado.", "MCP connector not found."))
            return 1
        updated = test_and_discover_mcp(config, srv.id)
        if console.json_mode:
            console.emit_json(
                {"ok": updated.last_status == "connected", "server": updated.to_public_dict()}
            )
            return 0 if updated.last_status == "connected" else 1
        if updated.last_status == "connected":
            console.ok(
                tr(
                    "MCP «{n}» conectado ({k} herramientas).",
                    "MCP '{n}' connected ({k} tools).",
                    n=updated.name,
                    k=len(updated.cached_tools),
                )
            )
            return 0
        console.error(updated.last_error or tr("No se pudo conectar.", "Connection failed."))
        return 1

    if action in {"on", "off"}:
        srv = _resolve_mcp_ref(config, args.mcp_ref)
        if srv is None:
            console.error(tr("Conector MCP no encontrado.", "MCP connector not found."))
            return 1
        toggled = toggle_mcp_server(config, srv.id, action == "on")
        if console.json_mode:
            console.emit_json(
                {"ok": toggled is not None, "server": toggled.to_public_dict() if toggled else None}
            )
        else:
            console.ok(
                tr("MCP «{n}» activado.", "MCP '{n}' enabled.", n=srv.name)
                if action == "on"
                else tr("MCP «{n}» desactivado.", "MCP '{n}' disabled.", n=srv.name)
            )
        return 0

    if action == "add-path":
        srv = _resolve_mcp_ref(config, args.mcp_ref)
        if srv is None:
            console.error(tr("Conector MCP no encontrado.", "MCP connector not found."))
            return 1
        try:
            updated = add_mcp_paths(config, srv.id, args.paths)
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if updated is None:
            console.error(tr("Conector MCP no encontrado.", "MCP connector not found."))
            return 1
        if not args.no_connect:
            updated = test_and_discover_mcp(config, updated.id)
        if console.json_mode:
            console.emit_json({"ok": True, "server": updated.to_public_dict()})
        else:
            console.ok(
                tr(
                    "Rutas añadidas a MCP «{n}».",
                    "Paths added to MCP '{n}'.",
                    n=updated.name,
                )
            )
        return 0

    if action == "rm":
        srv = _resolve_mcp_ref(config, args.mcp_ref)
        if srv is None:
            console.error(tr("Conector MCP no encontrado.", "MCP connector not found."))
            return 1
        removed = delete_mcp_server(config, srv.id)
        if console.json_mode:
            console.emit_json({"ok": removed, "deleted": removed, "id": srv.id})
        else:
            console.ok(tr("MCP «{n}» eliminado.", "MCP '{n}' deleted.", n=srv.name))
        return 0 if removed else 1

    return 1


# ── Scheduled Tasks ──────────────────────────────────────────────────────────


def run_schedule_cmd(
    config: AppConfig,
    console: Console,
    args: argparse.Namespace,
    *,
    base_config: AppConfig | None = None,
) -> int:
    """Handler for `llmctl schedule [ls|add|run|runs|clear-runs|on|off|rm]`."""
    from llmctl.users import config_for_user, get_active_cli_user_id, resolve_active_user_id

    action = getattr(args, "schedule_cmd", None) or "ls"
    eff_base = base_config or config
    is_global = bool(getattr(args, "global_scope", False))

    if action in {"ls", "list"}:
        user_tasks = list_scheduled_tasks(config)
        global_tasks = list_scheduled_tasks(eff_base, is_global=True)
        tasks = global_tasks if is_global else [*global_tasks, *user_tasks]
        if console.json_mode:
            console.emit_json(
                {
                    "tasks": [t.to_dict() for t in user_tasks],
                    "global_tasks": [t.to_dict() for t in global_tasks],
                }
            )
            return 0
        console.header(tr("Tareas programadas", "Scheduled tasks"))
        if not tasks:
            console.info(
                tr(
                    "No hay tareas programadas. Crea una con: llmctl schedule add --title ...",
                    "No scheduled tasks yet. Create one with: llmctl schedule add --title ...",
                )
            )
            return 0
        rows = [
            [
                str(t.id),
                t.title[:32],
                "GLOBAL (todos)" if t.scope == "global" else (t.target_user or "usuario"),
                t.schedule_label,
                "ON" if t.enabled else "OFF",
                t.last_status or "idle",
                t.model or "-",
            ]
            for t in tasks
        ]
        console.print_table(
            [
                "ID",
                tr("TÍTULO", "TITLE"),
                tr("ALCANCE", "SCOPE"),
                tr("HORARIO", "SCHEDULE"),
                "ON",
                "LAST",
                "MODEL",
            ],
            rows,
        )
        return 0

    if action == "add":
        req_user = str(getattr(args, "target_user", "") or "").strip()
        if is_global:
            store_cfg = eff_base
            eff_scope = "global"
            eff_uid = ""
        elif req_user:
            eff_uid = resolve_active_user_id(eff_base, req_user)
            store_cfg = config_for_user(eff_base, eff_uid)
            eff_scope = "user"
        else:
            store_cfg = config
            eff_uid = get_active_cli_user_id(eff_base)
            eff_scope = "user"
        try:
            expr, label = build_schedule_expr(
                args.preset,
                time_hhmm=args.time,
                weekday=args.weekday,
                custom_cron=args.cron or "",
            )
            task = create_scheduled_task(
                store_cfg,
                title=args.title,
                prompt=args.prompt,
                schedule_expr=expr,
                schedule_label=label,
                mode="chat",
                model=args.model or "",
                max_runs=int(getattr(args, "max_runs", 50) or 50),
                offline_policy=str(getattr(args, "offline_policy", "fallback") or "fallback"),
                fallback_model=str(getattr(args, "fallback_model", "") or ""),
                timeout_s=int(getattr(args, "timeout", 0) or 0),
                scope=eff_scope,
                target_user=eff_uid,
                is_global=is_global,
            )
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "task": task.to_dict()})
        else:
            scope_lbl = (
                tr("todos los nodos (global)", "all nodes (global)")
                if is_global
                else f"usuario {eff_uid}"
            )
            console.ok(
                tr(
                    "Tarea #{id} «{t}» guardada ({lbl} · {sc}).",
                    "Task #{id} '{t}' saved ({lbl} · {sc}).",
                    id=task.id,
                    t=task.title,
                    lbl=task.schedule_label,
                    sc=scope_lbl,
                )
            )
        return 0

    if action == "edit":
        existing = get_scheduled_task(config, args.task_id)
        if existing is None:
            console.error(tr("Tarea no encontrada.", "Task not found."))
            return 1
        try:
            sched_expr: str | None = None
            sched_label: str | None = None
            has_sched_change = any(
                getattr(args, attr, None) is not None
                for attr in ("preset", "time", "weekday", "cron", "run_date")
            )
            if has_sched_change:
                sched_expr, sched_label = build_schedule_expr(
                    str(getattr(args, "preset", None) or "daily"),
                    time_hhmm=str(getattr(args, "time", None) or "09:00"),
                    weekday=int(
                        getattr(args, "weekday", 1)
                        if getattr(args, "weekday", None) is not None
                        else 1
                    ),
                    custom_cron=str(getattr(args, "cron", None) or ""),
                    run_date=str(getattr(args, "run_date", None) or ""),
                )
            updated = update_scheduled_task(
                config,
                args.task_id,
                title=getattr(args, "title", None),
                prompt=getattr(args, "prompt", None),
                schedule_expr=sched_expr,
                schedule_label=sched_label,
                model=getattr(args, "model", None),
                max_runs=getattr(args, "max_runs", None),
                offline_policy=getattr(args, "offline_policy", None),
                fallback_model=getattr(args, "fallback_model", None),
                timeout_s=getattr(args, "timeout", None),
            )
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if updated is None:
            console.error(tr("Tarea no encontrada.", "Task not found."))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "task": updated.to_dict()})
        else:
            console.ok(
                tr(
                    "Tarea #{id} «{t}» actualizada ({lbl}).",
                    "Task #{id} '{t}' updated ({lbl}).",
                    id=updated.id,
                    t=updated.title,
                    lbl=updated.schedule_label,
                )
            )
        return 0

    if action == "run":
        try:
            if is_global:
                run = execute_global_scheduled_task(
                    eff_base, args.task_id, notify=not args.no_notify
                )
            else:
                run = execute_scheduled_task(config, args.task_id, notify=not args.no_notify)
        except KeyError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"ok": run.status == "ok", "run": run.to_dict()})
            return 0 if run.status == "ok" else 1
        console.header(f"Ejecución tarea #{args.task_id} ({run.status}, {run.elapsed_s}s)")
        console.line(run.output_md)
        return 0 if run.status == "ok" else 1

    if action == "runs":
        task = get_scheduled_task(config, args.task_id)
        if task is None:
            console.error(tr("Tarea no encontrada.", "Task not found."))
            return 1
        runs = list_scheduled_runs(config, args.task_id, limit=args.limit)
        if console.json_mode:
            console.emit_json({"task": task.to_dict(), "runs": [r.to_dict() for r in runs]})
            return 0
        console.header(f"Historial: {task.title}")
        if not runs:
            console.info(tr("Aún no hay ejecuciones registradas.", "No runs recorded yet."))
            return 0
        rows = [
            [
                str(r.id),
                r.ran_at,
                r.status,
                f"{r.elapsed_s}s",
                " ".join(r.output_md.split())[:60],
            ]
            for r in runs
        ]
        console.print_table(["ID", "FECHA", "ESTADO", "TIEMPO", "SALIDA"], rows)
        return 0

    if action == "clear-runs":
        deleted = clear_scheduled_runs(config, args.task_id)
        if console.json_mode:
            console.emit_json({"ok": True, "deleted_count": deleted})
        else:
            console.ok(
                tr(
                    "Historial borrado ({n} ejecuciones).",
                    "Run history cleared ({n} runs).",
                    n=deleted,
                )
            )
        return 0

    if action in {"on", "off"}:
        toggled = toggle_scheduled_task(config, args.task_id, action == "on")
        if toggled is None:
            console.error(tr("Tarea no encontrada.", "Task not found."))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "task": toggled.to_dict()})
        else:
            console.ok(
                tr("Tarea #{id} activada.", "Task #{id} enabled.", id=toggled.id)
                if action == "on"
                else tr("Tarea #{id} pausada.", "Task #{id} paused.", id=toggled.id)
            )
        return 0

    if action == "rm":
        removed = delete_scheduled_task(config, args.task_id)
        if console.json_mode:
            console.emit_json({"ok": removed, "deleted": removed, "id": args.task_id})
        elif removed:
            console.ok(tr("Tarea eliminada junto con su historial.", "Task and runs deleted."))
        else:
            console.error(tr("Tarea no encontrada.", "Task not found."))
        return 0 if removed else 1

    return 1


# ── Notifications ────────────────────────────────────────────────────────────


def run_notify_cmd(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl notify [show|set|test]`."""
    action = getattr(args, "notify_cmd", None) or "show"

    if action == "show":
        ns = load_notification_settings(config)
        pub = ns.to_public_dict()
        if console.json_mode:
            console.emit_json({"notifications": pub})
            return 0
        console.header(tr("Configuración de avisos", "Notification settings"))
        tg_token_lbl = "OK" if pub["telegram_has_token"] else "NO"
        tg_detail = f"chat_id={pub['telegram_chat_id'] or '-'} · token={tg_token_lbl}"
        rows = [
            ["Browser Push", "ON" if pub["browser_push_enabled"] else "OFF", "-"],
            [
                "Telegram",
                "ON" if pub["telegram_enabled"] else "OFF",
                tg_detail,
            ],
            [
                "Discord",
                "ON" if pub["discord_enabled"] else "OFF",
                f"webhook={'OK' if pub['discord_has_webhook'] else 'NO'}",
            ],
        ]
        console.print_table([tr("CANAL", "CHANNEL"), tr("ESTADO", "STATUS"), "DETALLE"], rows)
        return 0

    if action == "set":
        payload: dict[str, Any] = {}
        if args.telegram_on is not None:
            payload["telegram_enabled"] = args.telegram_on
        if args.telegram_token is not None:
            payload["telegram_bot_token"] = args.telegram_token
        if args.telegram_chat_id is not None:
            payload["telegram_chat_id"] = args.telegram_chat_id
        if args.discord_on is not None:
            payload["discord_enabled"] = args.discord_on
        if args.discord_webhook is not None:
            payload["discord_webhook_url"] = args.discord_webhook
        try:
            updated = save_notification_settings(config, payload)
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "notifications": updated.to_public_dict()})
        else:
            console.ok(tr("Configuración de avisos guardada.", "Notification settings saved."))
        return 0

    if action == "test":
        ns = load_notification_settings(config)
        channel = args.channel
        if channel == "telegram":
            ok, detail = send_telegram_notification(
                ns.telegram_bot_token,
                ns.telegram_chat_id,
                title="llmctl · Prueba CLI",
                body="Bot de Telegram conectado correctamente desde el terminal.",
            )
        else:
            ok, detail = send_discord_notification(
                ns.discord_webhook_url,
                title="llmctl · Prueba CLI",
                body="Webhook de Discord conectado correctamente desde el terminal.",
            )
        if console.json_mode:
            console.emit_json({"ok": ok, "channel": channel, "detail": detail})
        elif ok:
            console.ok(detail)
        else:
            console.error(detail)
        return 0 if ok else 1

    return 1


# ── Hybrid Inference Nodes ───────────────────────────────────────────────────


def run_node_cmd(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl node [ls|add|test|on|off|rm|bridge]`."""
    from llmctl.users import config_for_user, get_active_cli_user_id

    action = getattr(args, "node_cmd", None) or "ls"
    # Device-level actions stay on base `config`; per-user node registry actions respect active user
    if action not in {
        "status",
        "central",
        "info",
        "whoami",
        "link",
        "unlink",
        "transfer",
        "invite",
        "bridge",
    }:
        uid = get_active_cli_user_id(config)
        if uid != "default":
            config = config_for_user(config, uid)

    if action in {"status", "central", "info", "whoami"}:
        link = load_node_link(config)
        if link is None or not link.enabled:
            if console.json_mode:
                console.emit_json({"role": "central", "linked": False, "node_link": None})
                return 0
            console.header(tr("Rol de este dispositivo", "Device role"))
            console.info(
                tr(
                    "Este equipo actúa como Servidor central / independiente "
                    "(no está vinculado a ningún servidor central).",
                    "This device acts as a Central / standalone server "
                    "(not linked to any central server).",
                )
            )
            return 0
        c_status = probe_central_server(link)
        if console.json_mode:
            console.emit_json(
                {
                    "role": "node",
                    "linked": True,
                    "node_link": link.to_dict(),
                    "central_status": c_status,
                }
            )
            return 0 if c_status.get("online") else 1
        console.header(tr("Conexión al servidor central", "Central server connection"))
        console.line(f"  Rol:              Nodo secundario (@{link.slug})")
        console.line(f"  Servidor central: {link.central_url}")
        if link.central_ssh:
            console.line(f"  SSH central:      {link.central_ssh} (puerto {link.ssh_port})")
            bst = get_local_bridge_status(link)
            if bst.get("active"):
                b_txt = (
                    f"Activo (PID {bst['pid']} · "
                    f"127.0.0.1:{link.local_port} -> :{link.remote_port})"
                )
            elif link.auto_bridge:
                err_part = f" ({bst['error']})" if bst.get("error") else ""
                b_txt = f"Desconectado · auto-reconexión ON{err_part}"
            else:
                b_txt = "Desconectado · auto-reconexión OFF"
            console.line(f"  Túnel SSH:        {b_txt}")
        console.line(f"  Usuario central:  {link.central_user}")
        console.line(f"  Puente puertos:   127.0.0.1:{link.local_port} -> :{link.remote_port}")
        if c_status.get("online"):
            reg = (
                "registrado en el central"
                if c_status.get("registered_on_central") is True
                else "aún no registrado en el central"
            )
            console.ok(f"Estado: Online ({reg})")
            return 0
        err_txt = str(c_status.get("error") or "sin respuesta")
        console.warn(f"Estado: Offline ({err_txt})")
        if c_status.get("suggested_url"):
            console.hint(f"URL sugerida: llmctl node link {c_status['suggested_url']}")
        return 1

    if action in {"ls", "list"}:
        nodes = load_nodes(config)
        cur_link = load_node_link(config)
        _, summaries = collect_hybrid_models(config, timeout=1.5)
        if not summaries:
            summaries = [n.to_public_dict() for n in nodes]
        if console.json_mode:
            console.emit_json(
                {
                    "nodes": summaries,
                    "node_link": cur_link.to_dict() if cur_link is not None else None,
                }
            )
            return 0
        console.header(tr("Nodos híbridos de inferencia", "Hybrid inference nodes"))
        if cur_link is not None and cur_link.enabled:
            console.info(
                tr(
                    "Este equipo es un Nodo secundario (@{s}) conectado al servidor central: {u} "
                    "(comprueba estado con 'llmctl node status').",
                    "This device is a Secondary node (@{s}) connected to central server: {u} "
                    "(check live status with 'llmctl node status').",
                    s=cur_link.slug,
                    u=cur_link.central_url,
                )
            )
        if not summaries:
            console.info(
                tr(
                    "No hay nodos híbridos registrados. Añade uno con:\n"
                    "  llmctl node add mi-nodo http://127.0.0.1:18081",
                    "No hybrid inference nodes registered. Add one with:\n"
                    "  llmctl node add laptop http://127.0.0.1:18081",
                )
            )
            return 0
        rows = [
            [
                str(n["id"]),
                str(n["name"]),
                f"@{n['slug']}",
                str(n["api_url"]),
                str(n["last_status"]) if n["enabled"] else "off",
                str(n["model_count"]),
            ]
            for n in summaries
        ]
        console.print_table(
            ["ID", tr("NOMBRE", "NAME"), "SUFIJO", "URL", tr("ESTADO", "STATUS"), "MODELOS"],
            rows,
        )
        return 0

    if action == "add":
        node = InferenceNode(
            id=f"node_{uuid.uuid4().hex[:8]}",
            name=args.name.strip(),
            api_url=args.url.strip(),
            api_key=(args.node_api_key or "").strip(),
            ssh_target=str(getattr(args, "node_ssh_target", "") or "").strip(),
            ssh_port=int(getattr(args, "node_ssh_port", 22) or 22),
            enabled=True,
        )
        try:
            saved = save_node(config, node)
        except NodeDuplicateError as exc:
            console.error(str(exc))
            console.hint(
                tr(
                    "Para modificarlo usa: llmctl node edit {n} --url ...",
                    "To modify it run: llmctl node edit {n} --url ...",
                    n=node.slug,
                )
            )
            return 1
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if not args.no_test:
            saved = test_and_refresh_node(config, saved.id)
        if console.json_mode:
            console.emit_json({"ok": True, "node": saved.to_public_dict()})
            return 0
        if saved.last_status == "online":
            console.ok(
                tr(
                    "Nodo «{n}» conectado ({k} modelos). En el chat elige alias@{slug}.",
                    "Node '{n}' connected ({k} models). Select alias@{slug} in chat.",
                    n=saved.name,
                    k=len(saved.cached_models),
                    slug=saved.slug,
                )
            )
        elif saved.last_error:
            console.warn(
                tr(
                    "Nodo «{n}» guardado, pero ahora mismo no responde ({err}). "
                    "Aparecerá automáticamente cuando el equipo esté online.",
                    "Node '{n}' saved, currently unreachable ({err}). "
                    "Its models will appear automatically once online.",
                    n=saved.name,
                    err=saved.last_error,
                )
            )
        else:
            console.ok(tr("Nodo «{n}» guardado.", "Node '{n}' saved.", n=saved.name))
        return 0

    if action == "edit":
        try:
            saved, old_slug, new_slug = update_node(
                config,
                args.node_ref,
                name=args.name,
                api_url=args.url,
                api_key=args.node_api_key,
                clear_api_key=bool(getattr(args, "clear_key", False)),
                ssh_target=args.node_ssh_target,
                ssh_port=args.node_ssh_port,
            )
            migrated = (
                rename_node_slug_in_schedules(config, old_slug, new_slug)
                if old_slug != new_slug
                else 0
            )
        except (KeyError, ValueError, NodeDuplicateError) as exc:
            console.error(str(exc))
            return 1
        if not getattr(args, "no_test", False):
            saved = test_and_refresh_node(config, saved.id)
        if console.json_mode:
            console.emit_json(
                {
                    "ok": True,
                    "node": saved.to_public_dict(),
                    "old_slug": old_slug,
                    "new_slug": new_slug,
                    "migrated_schedules": migrated,
                }
            )
            return 0
        console.ok(
            tr(
                "Nodo «{n}» actualizado (@{slug}{mig}).",
                "Node '{n}' updated (@{slug}{mig}).",
                n=saved.name,
                slug=saved.slug,
                mig=f", {migrated} tareas actualizadas" if migrated else "",
            )
        )
        return 0

    if action in {"test", "connect"}:
        target = find_node(config, args.node_ref)
        if target is None:
            console.error(tr("Nodo no encontrado.", "Node not found."))
            return 1
        updated = test_and_refresh_node(config, target.id)
        ok = updated.last_status == "online"
        if console.json_mode:
            console.emit_json({"ok": ok, "node": updated.to_public_dict()})
            return 0 if ok else 1
        if ok:
            console.ok(
                tr(
                    "Nodo «{n}» online ({k} modelos): {models}",
                    "Node '{n}' online ({k} models): {models}",
                    n=updated.name,
                    k=len(updated.cached_models),
                    models=", ".join(updated.cached_models[:8]) or "-",
                )
            )
            return 0
        console.error(updated.last_error or tr("El nodo no respondió.", "Node did not respond."))
        return 1

    if action in {"on", "off"}:
        toggled = toggle_node(config, args.node_ref, action == "on")
        if toggled is None:
            console.error(tr("Nodo no encontrado.", "Node not found."))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "node": toggled.to_public_dict()})
        else:
            console.ok(
                tr("Nodo «{n}» activado.", "Node '{n}' enabled.", n=toggled.name)
                if action == "on"
                else tr("Nodo «{n}» desactivado.", "Node '{n}' disabled.", n=toggled.name)
            )
        return 0

    if action == "rm":
        removed = delete_node(config, args.node_ref)
        if console.json_mode:
            console.emit_json({"ok": removed, "deleted": removed})
            return 0 if removed else 1
        if removed:
            console.ok(tr("Nodo eliminado.", "Node deleted."))
            return 0
        console.error(tr("Nodo no encontrado.", "Node not found."))
        return 1

    if action == "link":
        import socket

        node_name = str(getattr(args, "name", "") or "").strip() or socket.gethostname() or "nodo"
        central_url = str(args.central_url or "").strip()
        try:
            saved_link = save_node_link(
                config,
                NodeLinkConfig(
                    node_name=node_name,
                    central_url=central_url,
                    enabled=True,
                    central_ssh=str(getattr(args, "central_ssh", "") or "").strip(),
                    ssh_port=int(getattr(args, "ssh_port", 22) or 22),
                    central_user=str(getattr(args, "central_user", "default") or "default").strip()
                    or "default",
                ),
            )
        except ValueError as exc:
            console.error(str(exc))
            return 1
        reg_res = register_node_with_central(config, saved_link)
        status = probe_central_server(saved_link)
        if console.json_mode:
            console.emit_json(
                {
                    "ok": True,
                    "node_link": saved_link.to_dict(),
                    "central_status": status,
                    "registration": reg_res,
                }
            )
            return 0
        if status["online"]:
            console.ok(
                tr(
                    "Este equipo quedó vinculado como nodo «{n}» (@{s}) → {u} (Conectado).",
                    "This device is now linked as node '{n}' (@{s}) -> {u} (Connected).",
                    n=saved_link.node_name,
                    s=saved_link.slug,
                    u=saved_link.central_url,
                )
            )
        else:
            console.warn(
                tr(
                    "Vínculo guardado como nodo «{n}» → {u}, pero ahora mismo no responde ({e}).",
                    "Node link saved as '{n}' -> {u}, currently unreachable ({e}).",
                    n=saved_link.node_name,
                    u=saved_link.central_url,
                    e=status.get("error") or "offline",
                )
            )
        return 0

    if action == "unlink":
        removed = clear_node_link(config)
        if console.json_mode:
            console.emit_json({"ok": True, "unlinked": removed})
            return 0
        if removed:
            console.ok(
                tr("Equipo desvinculado del servidor central.", "Unlinked from central server.")
            )
        else:
            console.info(tr("Este equipo no estaba vinculado como nodo.", "Not linked as a node."))
        return 0

    if action == "transfer-data":
        try:
            res = transfer_node_data_to_central(
                config,
                central_url=str(getattr(args, "central_url", "") or ""),
                central_password=str(getattr(args, "central_password", "") or ""),
                include_secrets=True,
                purge_local=bool(getattr(args, "purge_local", False)),
            )
        except (ValueError, RuntimeError) as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json(res)
            return 0
        imp = res.get("imported") or {}
        console.ok(
            tr(
                "Datos transferidos a {u}: {c} chats, {p} proyectos, {m} recuerdos, "
                "{s} tareas, {cmd} comandos /, {mcp} MCPs{purged}.",
                "Data transferred to {u}: {c} chats, {p} projects, {m} memories, "
                "{s} schedules, {cmd} / commands, {mcp} MCPs{purged}.",
                u=res["central_url"],
                c=imp.get("conversations", 0),
                p=imp.get("projects", 0),
                m=imp.get("memory_facts", 0),
                s=imp.get("schedules", 0),
                cmd=imp.get("slash_commands", 0),
                mcp=imp.get("mcp_servers", 0),
                purged=" (copias locales limpiadas)" if res.get("purged_local") else "",
            )
        )
        return 0

    if action in {"invite", "connect-info", "pair"}:
        raw_inv_rport = getattr(args, "remote_port", None)
        info = build_central_connect_info(
            config,
            node_name=str(getattr(args, "node_name", "") or "").strip(),
            remote_port=int(raw_inv_rport) if raw_inv_rport is not None else None,
        )
        if console.json_mode:
            console.emit_json(info)
            return 0
        console.header(
            tr(
                "Dirección de conexión de este servidor central",
                "Connection address for this central server",
            )
        )
        if info["loopback_only"]:
            console.warn(
                tr(
                    "Este servidor escucha solo en loopback ({h}:{p}). Otros equipos no "
                    "podrán abrir su Web UI directamente hasta exponerlo en red con:\n"
                    "  {cmd}",
                    "This server listens on loopback only ({h}:{p}). Other devices cannot "
                    "reach its Web UI directly until you expose it with:\n"
                    "  {cmd}",
                    h=info["host"],
                    p=info["port"],
                    cmd=info["expose_command"],
                )
            )
        elif not info.get("web_proxy_enabled", True):
            console.warn(
                tr(
                    "El proxy de Web UI de llmctl está desactivado en este servidor: "
                    "el puerto :{p} sirve llama-server directo ('llama chat') en lugar de "
                    "la Web UI de llmctl. Actívalo con:\n"
                    "  {cmd}",
                    "llmctl Web UI proxy is disabled on this server: port :{p} serves raw "
                    "llama-server ('llama chat') instead of llmctl Web UI. Enable it with:\n"
                    "  {cmd}",
                    p=info["port"],
                    cmd=info["web_proxy_command"],
                )
            )
        if info["urls"]:
            rows = [[u["label"], u["url"]] for u in info["urls"]]
            console.print_table([tr("ORIGEN", "SOURCE"), tr("URL WEB UI", "WEB UI URL")], rows)
        console.info(
            tr(
                "URL recomendada para pegar en el nodo: {u}",
                "Recommended URL to paste on the node: {u}",
                u=info["recommended_url"],
            )
        )
        console.info(
            tr(
                "1) En tu portátil / nodo (puente SSH en segundo plano + vínculo):\n"
                "   {bridge}\n"
                "   O solo vincular sin puente SSH:\n"
                "   {link}\n"
                "2) En este servidor (una sola vez, para registrar el nodo):\n"
                "   {reg}",
                "1) On your laptop / node (background SSH bridge + link):\n"
                "   {bridge}\n"
                "   Or link without SSH bridge:\n"
                "   {link}\n"
                "2) On this server (once, to register the node):\n"
                "   {reg}",
                bridge=info["bridge_command"],
                link=info["link_command"],
                reg=info["register_command"],
            )
        )
        return 0

    if action == "bridge":
        ssh_bin = shutil.which("ssh")
        if not ssh_bin:
            console.error(
                tr("No se encontró el binario 'ssh' en PATH.", "'ssh' binary not found in PATH.")
            )
            return 1
        eff_target = (args.target or config.homelab_ssh_target or "").strip()
        if not eff_target:
            console.error(
                tr(
                    "Indica destino SSH (ej: llmctl node bridge usuario@servidor).",
                    "Provide an SSH target (e.g. llmctl node bridge user@server).",
                )
            )
            return 1
        lport = int(args.local_port or DEFAULT_BRIDGE_LOCAL_PORT)
        raw_rport = getattr(args, "remote_port", None)
        explicit_rport = raw_rport is not None
        rport = int(raw_rport) if explicit_rport else DEFAULT_BRIDGE_REMOTE_PORT
        sport = int(args.ssh_port or config.homelab_ssh_port or 22)
        bg_mode = not bool(getattr(args, "foreground", False))
        replace_bridge = bool(getattr(args, "replace_bridge", False))
        # Auto-persist local node_link.json so Web UI & CLI know this device is a linked node
        import socket

        existing_link = load_node_link(config)
        bridge_name = (
            str(getattr(args, "bridge_node_name", "") or "").strip()
            or (existing_link.node_name if existing_link is not None else "")
            or socket.gethostname()
            or "nodo"
        )
        ssh_host = eff_target.rsplit("@", 1)[-1].split(":", 1)[0]
        bridge_central = (
            str(getattr(args, "bridge_central_url", "") or "").strip()
            or (existing_link.central_url if existing_link is not None else "")
            or f"http://{ssh_host}:8080"
        )

        def _persist_bridge_link(final_rport: int) -> None:
            with contextlib.suppress(ValueError, OSError):
                saved_b = save_node_link(
                    config,
                    NodeLinkConfig(
                        node_name=bridge_name,
                        central_url=bridge_central,
                        enabled=True,
                        central_ssh=eff_target,
                        ssh_port=sport,
                        local_port=lport,
                        remote_port=final_rport,
                        central_user=(
                            existing_link.central_user if existing_link is not None else "default"
                        ),
                        auto_sync=(existing_link.auto_sync if existing_link is not None else True),
                        sync_interval_s=(
                            existing_link.sync_interval_s if existing_link is not None else 30
                        ),
                        central_api_key=(
                            existing_link.central_api_key if existing_link is not None else ""
                        ),
                        auto_bridge=True,
                        last_bridge_status="active",
                        last_bridge_error="",
                    ),
                )
                with contextlib.suppress(Exception):
                    register_node_with_central(config, saved_b, timeout=2.5)

        posix_bg = bg_mode and sys.platform != "win32"

        def _make_argv(target_rport: int) -> list[str]:
            return build_node_bridge_command(
                eff_target,
                local_port=lport,
                remote_port=target_rport,
                ssh_port=sport,
                ssh_bin=ssh_bin,
                background=posix_bg,
            )

        argv = _make_argv(rport)
        if console.json_mode:
            _persist_bridge_link(rport)
            console.emit_json(
                {
                    "ok": True,
                    "target": eff_target,
                    "local_port": lport,
                    "remote_port": rport,
                    "ssh_port": sport,
                    "background": bg_mode,
                    "node_name": bridge_name,
                    "central_url": bridge_central,
                    "command": argv,
                }
            )
            return 0

        existing_bridge = find_active_local_bridge(eff_target, remote_port=rport)
        if existing_bridge is not None:
            if replace_bridge:
                closed = close_ssh_connection(existing_bridge.pid)
                if closed.get("ok"):
                    console.info(
                        tr(
                            "Puente SSH previo cerrado (PID {pid}). Abriendo uno nuevo...",
                            "Closed previous SSH bridge (PID {pid}). Opening a new one...",
                            pid=existing_bridge.pid,
                        )
                    )
                else:
                    console.warn(
                        str(closed.get("error") or "")
                        or tr(
                            "No se pudo cerrar el puente SSH previo (PID {pid}).",
                            "Could not close previous SSH bridge (PID {pid}).",
                            pid=existing_bridge.pid,
                        )
                    )
            else:
                _persist_bridge_link(rport)
                console.ok(
                    tr(
                        "Ya hay un puente SSH activo desde este equipo hacia {t} "
                        "(PID {pid}, puerto remoto :{rp}).",
                        "An SSH bridge from this device to {t} is already active "
                        "(PID {pid}, remote port :{rp}).",
                        t=eff_target,
                        pid=existing_bridge.pid,
                        rp=rport,
                    )
                )
                console.info(
                    tr(
                        "Ver conexiones: llmctl ssh  ·  Reemplazar: repite el comando con "
                        "--replace\n"
                        "En el servidor registra este equipo (una sola vez) con:\n"
                        "  llmctl node add {name} http://127.0.0.1:{rp}",
                        "Inspect connections: llmctl ssh  ·  Replace: re-run with --replace\n"
                        "Register this device once on the server with:\n"
                        "  llmctl node add {name} http://127.0.0.1:{rp}",
                        name=bridge_name,
                        rp=rport,
                    )
                )
                return 0

        def _report_remote_forward_failure(
            failed_rport: int, err_text: str, diag: dict[str, Any]
        ) -> None:
            if err_text:
                console.warn(err_text)
            reason = str(diag.get("reason") or "unknown")
            if reason == "forwarding_disabled":
                console.error(
                    tr(
                        "El servidor SSH remoto rechaza el reenvío inverso (-R) porque "
                        "AllowTcpForwarding está desactivado en /etc/ssh/sshd_config.\n"
                        "Actívalo en el servidor central con:\n"
                        "  AllowTcpForwarding yes\n"
                        "y recarga sshd (ej: sudo systemctl reload sshd).",
                        "The remote SSH server rejected reverse forwarding (-R) because "
                        "AllowTcpForwarding is disabled in /etc/ssh/sshd_config.\n"
                        "Enable it on the central server with:\n"
                        "  AllowTcpForwarding yes\n"
                        "and reload sshd (e.g. sudo systemctl reload sshd).",
                    )
                )
                return
            next_rp = int(diag.get("suggested_port") or (failed_rport + 1))
            if next_rp > 65535:
                next_rp = DEFAULT_BRIDGE_REMOTE_PORT + 1
            console.error(
                tr(
                    "El servidor remoto rechazó abrir el puerto de escucha 127.0.0.1:{rp}.\n"
                    "Causas habituales y solución rápida:\n"
                    "  1) Puerto {rp} ya ocupado en el servidor (túnel SSH huérfano u otro nodo):\n"
                    "     En el servidor revisa 'ss -tlnp | grep :{rp}' o 'llmctl ssh' "
                    "y cierra túneles viejos.\n"
                    "  2) O usa otro puerto remoto libre directamente:\n"
                    "     llmctl node bridge {t} --remote-port {nrp} --name {name}\n"
                    "     (y en el servidor: llmctl node add {name} http://127.0.0.1:{nrp})\n"
                    "  3) Si el puerto está libre, comprueba 'AllowTcpForwarding yes' en "
                    "/etc/ssh/sshd_config del servidor.",
                    "The remote server refused to bind listen port 127.0.0.1:{rp}.\n"
                    "Common causes and quick fixes:\n"
                    "  1) Port {rp} is already bound on the server "
                    "(stale SSH tunnel or another node):\n"
                    "     On the server check 'ss -tlnp | grep :{rp}' or 'llmctl ssh' "
                    "and close stale tunnels.\n"
                    "  2) Or pick another free remote port directly:\n"
                    "     llmctl node bridge {t} --remote-port {nrp} --name {name}\n"
                    "     (and on the server: llmctl node add {name} http://127.0.0.1:{nrp})\n"
                    "  3) If the port is free, verify 'AllowTcpForwarding yes' in the "
                    "server's /etc/ssh/sshd_config.",
                    rp=failed_rport,
                    nrp=next_rp,
                    t=eff_target,
                    name=bridge_name,
                )
            )

        if bg_mode:
            console.info(
                tr(
                    "Iniciando puente híbrido SSH en segundo plano hacia {t} "
                    "(local 127.0.0.1:{lp} -> servidor :{rp})...",
                    "Starting background hybrid SSH bridge to {t} "
                    "(local 127.0.0.1:{lp} -> server :{rp})...",
                    t=eff_target,
                    lp=lport,
                    rp=rport,
                )
            )
            if sys.platform == "win32":
                _persist_bridge_link(rport)
                flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                    subprocess, "CREATE_NEW_PROCESS_GROUP", 0
                )
                child = subprocess.Popen(
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                )
                console.ok(
                    tr(
                        "Puente SSH lanzado en segundo plano (PID {pid}). Ya puedes cerrar "
                        "esta terminal.",
                        "SSH bridge started in background (PID {pid}). You can close this "
                        "terminal.",
                        pid=child.pid,
                    )
                )
                rc_br = 0
            else:
                proc = subprocess.run(argv, check=False, stderr=subprocess.PIPE, text=True)
                rc_br = int(proc.returncode)
                err_text = str(getattr(proc, "stderr", "") or "").strip()
                if rc_br != 0 and is_remote_forward_failure(err_text):
                    diag = diagnose_remote_forward_failure(
                        eff_target, remote_port=rport, ssh_port=sport, ssh_bin=ssh_bin
                    )
                    suggested_port = diag.get("suggested_port")
                    if (
                        diag.get("reason") == "port_in_use"
                        and not explicit_rport
                        and isinstance(suggested_port, int)
                        and suggested_port != rport
                    ):
                        console.warn(
                            tr(
                                "El puerto remoto :{old} ya está ocupado en el servidor; "
                                "reintentando automáticamente en :{new}...",
                                "Remote port :{old} is already in use on the server; "
                                "retrying automatically on :{new}...",
                                old=rport,
                                new=suggested_port,
                            )
                        )
                        rport = suggested_port
                        argv = _make_argv(rport)
                        proc2 = subprocess.run(argv, check=False, stderr=subprocess.PIPE, text=True)
                        rc_br = int(proc2.returncode)
                        err_text = str(getattr(proc2, "stderr", "") or "").strip()
                    if rc_br != 0:
                        _report_remote_forward_failure(rport, err_text, diag)
                        return rc_br
                if rc_br == 0:
                    _persist_bridge_link(rport)
                    console.ok(
                        tr(
                            "Puente SSH activo en segundo plano (local 127.0.0.1:{lp} -> "
                            "servidor :{rp}). Ya puedes cerrar esta terminal.",
                            "SSH bridge active in background (local 127.0.0.1:{lp} -> "
                            "server :{rp}). You can close this terminal.",
                            lp=lport,
                            rp=rport,
                        )
                    )
                else:
                    if err_text:
                        console.warn(err_text)
                    console.error(
                        tr(
                            "No se pudo abrir el puente SSH (código {c}). Prueba con "
                            "'--foreground' para ver el detalle completo.",
                            "Failed to open SSH bridge (exit code {c}). Retry with "
                            "'--foreground' to inspect output.",
                            c=rc_br,
                        )
                    )
                    return rc_br
            console.info(
                tr(
                    "Ver conexiones: llmctl ssh  ·  Cerrar puente: llmctl ssh close\n"
                    "En el servidor registra este equipo (una sola vez) con:\n"
                    "  llmctl node add {name} http://127.0.0.1:{rp}",
                    "Inspect connections: llmctl ssh  ·  Close bridge: llmctl ssh close\n"
                    "Register this device once on the server with:\n"
                    "  llmctl node add {name} http://127.0.0.1:{rp}",
                    name=bridge_name,
                    rp=rport,
                )
            )
            return rc_br

        _persist_bridge_link(rport)
        console.info(
            tr(
                "Abriendo puente híbrido SSH en primer plano hacia {t} "
                "(local 127.0.0.1:{lp} -> servidor :{rp}).\n"
                "En el servidor registra este equipo una sola vez con:\n"
                "  llmctl node add {name} http://127.0.0.1:{rp}\n"
                "Pulsa Ctrl+C para desconectar.",
                "Opening foreground hybrid SSH bridge to {t} "
                "(local 127.0.0.1:{lp} -> server :{rp}).\n"
                "Register this machine once on the server with:\n"
                "  llmctl node add {name} http://127.0.0.1:{rp}\n"
                "Press Ctrl+C to stop.",
                t=eff_target,
                lp=lport,
                rp=rport,
                name=bridge_name,
            )
        )
        try:
            proc = subprocess.run(argv, check=False, stderr=subprocess.PIPE, text=True)
        except KeyboardInterrupt:
            return 0
        rc_br = int(proc.returncode)
        err_text = str(getattr(proc, "stderr", "") or "").strip()
        if rc_br != 0 and is_remote_forward_failure(err_text):
            diag = diagnose_remote_forward_failure(
                eff_target, remote_port=rport, ssh_port=sport, ssh_bin=ssh_bin
            )
            suggested_port = diag.get("suggested_port")
            if (
                diag.get("reason") == "port_in_use"
                and not explicit_rport
                and isinstance(suggested_port, int)
                and suggested_port != rport
            ):
                console.warn(
                    tr(
                        "El puerto remoto :{old} ya está ocupado en el servidor; "
                        "reintentando automáticamente en :{new}...\n"
                        "En el servidor registra este equipo con:\n"
                        "  llmctl node add {name} http://127.0.0.1:{new}",
                        "Remote port :{old} is already in use on the server; "
                        "retrying automatically on :{new}...\n"
                        "Register this machine on the server with:\n"
                        "  llmctl node add {name} http://127.0.0.1:{new}",
                        old=rport,
                        new=suggested_port,
                        name=bridge_name,
                    )
                )
                rport = suggested_port
                _persist_bridge_link(rport)
                argv = _make_argv(rport)
                try:
                    proc2 = subprocess.run(argv, check=False, stderr=subprocess.PIPE, text=True)
                except KeyboardInterrupt:
                    return 0
                rc_br = int(proc2.returncode)
                err_text = str(getattr(proc2, "stderr", "") or "").strip()
            if rc_br != 0:
                _report_remote_forward_failure(rport, err_text, diag)
                return rc_br
            return 0
        if rc_br != 0 and err_text:
            console.warn(err_text)
        return rc_br

    return 1


# ── Local Hybrid RAG ─────────────────────────────────────────────────────────


def run_rag_cmd(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl rag [stats|reindex|search]`."""
    from llmctl.rag import get_rag_stats, search_rag
    from llmctl.rag_indexer import reindex_workspace_rag

    action = getattr(args, "rag_cmd", None) or "stats"

    if action == "stats":
        stats = get_rag_stats(config)
        if console.json_mode:
            console.emit_json(stats)
            return 0
        console.header(tr("Índice RAG híbrido local", "Local hybrid RAG index"))
        console.info(
            f"Modo: {stats['mode']} · Chunks: {stats['chunks_total']} · "
            f"Embeddings: {stats['embeddings_total']} · "
            f"Modelo embed: {stats['embed_model'] or 'ninguno (solo FTS5 BM25)'}"
        )
        console.info(f"Archivo: {stats['db_path']}")
        return 0

    if action == "reindex":
        res = reindex_workspace_rag(config, compute_embeddings=bool(args.embed))
        if console.json_mode:
            console.emit_json({"ok": True, **res})
        else:
            console.ok(
                tr(
                    "RAG reconstruido ({tot} chunks: {p} proyectos, {c} chats, {m} memoria).",
                    "RAG index rebuilt ({tot} chunks: {p} projects, {c} chats, {m} memory).",
                    tot=res["total_chunks"],
                    p=res["project_chunks"],
                    c=res["conversation_chunks"],
                    m=res["memory_chunks"],
                )
            )
        return 0

    if action == "search":
        q = " ".join(args.query).strip()
        pid: str | None = None
        if args.rag_project:
            proj = resolve_project_ref(config, args.rag_project)
            if proj is None:
                console.error(tr("Proyecto no encontrado.", "Project not found."))
                return 1
            pid = proj.id
        hits = search_rag(
            config,
            q,
            project_id=pid,
            top_k=int(args.limit or 6),
            use_embeddings=not args.no_embed,
        )
        if console.json_mode:
            console.emit_json({"query": q, "hits": [h.to_dict() for h in hits]})
            return 0
        console.header(tr("Resultados RAG ({n})", "RAG results ({n})", n=len(hits)))
        if not hits:
            console.info(tr("Sin coincidencias.", "No matches found."))
            return 0
        rows = [
            [h.method, h.source_type, h.title[:28], f"{h.score:.4f}", h.content[:60]] for h in hits
        ]
        console.print_table(["MODO", "ORIGEN", "TÍTULO", "SCORE", "EXTRACTO"], rows)
        return 0

    return 1


# ── Custom Slash Commands (/comando) ─────────────────────────────────────────


def run_slash_cmd(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl slash [ls|add|rm]`."""
    action = getattr(args, "slash_cmd", None) or "ls"

    if action in {"ls", "list"}:
        cmds = load_custom_slash_commands(config)
        if console.json_mode:
            console.emit_json({"commands": [c.to_dict() for c in cmds]})
            return 0
        console.header(tr("Comandos / personalizados", "Custom / slash commands"))
        if not cmds:
            console.info(
                tr(
                    "No hay comandos / personalizados. Crea uno con: "
                    "llmctl slash add <nombre> --prompt '...'",
                    "No custom / commands yet. Create one with: "
                    "llmctl slash add <name> --prompt '...'",
                )
            )
            return 0
        rows = [[f"/{c.name}", c.description[:44] or "-", c.prompt_template[:52]] for c in cmds]
        console.print_table(["COMANDO", tr("DESCRIPCIÓN", "DESCRIPTION"), "PLANTILLA"], rows)
        return 0

    if action == "add":
        try:
            saved = save_custom_slash_command(
                config,
                name=args.name,
                description=args.description or "",
                prompt_template=args.prompt,
            )
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "command": saved.to_dict()})
        else:
            console.ok(tr("Comando /{n} guardado.", "Command /{n} saved.", n=saved.name))
        return 0

    if action == "rm":
        removed = delete_custom_slash_command(config, args.name)
        if console.json_mode:
            console.emit_json({"ok": removed, "deleted": removed})
            return 0 if removed else 1
        if removed:
            console.ok(tr("Comando eliminado.", "Command deleted."))
            return 0
        console.error(tr("Comando no encontrado.", "Command not found."))
        return 1

    return 1


# ── Self-Updater & Hybrid Node Propagation ───────────────────────────────────


def run_update_cmd(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl update [--check] [--nodes] [--node <ref>] [--restart]`."""
    check_only = bool(getattr(args, "check", False))
    include_nodes = bool(getattr(args, "nodes", False))
    single_node = str(getattr(args, "node", "") or "").strip() or None
    restart = bool(getattr(args, "restart", False))

    check = check_latest_release()
    if check_only:
        if console.json_mode:
            console.emit_json(check.to_dict())
            return 0
        console.header(tr("Actualización de llmctl", "llmctl Update"))
        if check.error and not check.latest_version:
            console.error(check.error)
            return 1
        if check.update_available:
            console.warn(
                tr(
                    "Nueva versión disponible: v{lat} (actual: v{cur}). "
                    "Ejecuta `llmctl update` para actualizar.",
                    "New version available: v{lat} (current: v{cur}). "
                    "Run `llmctl update` to upgrade.",
                    lat=check.latest_version,
                    cur=check.current_version,
                )
            )
        else:
            console.ok(
                tr(
                    "llmctl está actualizado (v{cur}).",
                    "llmctl is up to date (v{cur}).",
                    cur=check.current_version,
                )
            )
        return 0

    local_res = None
    if single_node is None:
        local_res = update_local_llmctl(restart=restart)
        if not console.json_mode:
            if local_res.ok:
                console.ok(
                    tr(
                        "Local actualizado ({m}): v{old} → v{new}{rst}.",
                        "Local upgraded ({m}): v{old} -> v{new}{rst}.",
                        m=local_res.method,
                        old=local_res.previous_version,
                        new=local_res.new_version,
                        rst=" (servicio reiniciado)" if local_res.restarted else "",
                    )
                )
            else:
                console.error(local_res.error or local_res.output or "Error actualizando local.")

    node_results = []
    if include_nodes or single_node is not None:
        from llmctl.users import config_for_user, get_active_cli_user_id

        uid = get_active_cli_user_id(config)
        is_default = uid == "default"
        target_cfg = config if is_default else config_for_user(config, uid)
        target_ver = (
            local_res.new_version
            if (local_res is not None and local_res.ok and local_res.new_version)
            else ""
        )
        try:
            node_results = propagate_update_to_nodes(
                target_cfg,
                node_ref=single_node,
                restart=True,
                all_users=is_default,
                target_version=target_ver,
            )
        except KeyError as exc:
            console.error(str(exc))
            return 1
        if not console.json_mode:
            if not node_results:
                console.info(tr("No hay nodos híbridos activos.", "No enabled hybrid nodes."))
            else:
                rows = [[r.node_name, f"@{r.slug}", r.status, r.detail[:140]] for r in node_results]
                console.print_table(
                    [tr("NODO", "NODE"), "SUFIJO", tr("ESTADO", "STATUS"), "DETALLE"], rows
                )

    ok_all = (local_res is None or local_res.ok) and all(
        r.ok or r.status in {"no_ssh", "queued"} for r in node_results
    )
    if console.json_mode:
        console.emit_json(
            {
                "ok": ok_all,
                "check": check.to_dict(),
                "local": local_res.to_dict() if local_res is not None else None,
                "nodes": [r.to_dict() for r in node_results],
            }
        )
    return 0 if ok_all else 1


def run_uninstall_cmd(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl uninstall [--purge-data] [-y|--yes]`."""
    purge_data = bool(getattr(args, "purge_data", False))
    assume_yes = bool(getattr(args, "assume_yes", False))
    if not assume_yes and not console.json_mode:
        warn_msg = (
            tr(
                "Esto detendrá servicios, desinstalará llmctl Y BORRARÁ toda tu configuración, "
                "chats, memoria y llama-server. ¿Continuar? [s/N]: ",
                "This will stop services, uninstall llmctl AND DELETE all config, chats, "
                "memory, and llama-server. Continue? [y/N]: ",
            )
            if purge_data
            else tr(
                "Esto detendrá los servicios y desinstalará llmctl (conservando config.toml, "
                "models.ini y tus chats). ¿Continuar? [s/N]: ",
                "This will stop services and uninstall llmctl (keeping config.toml, "
                "models.ini, and chats). Continue? [y/N]: ",
            )
        )
        try:
            ans = input(warn_msg).strip().lower()
        except EOFError:
            ans = ""
        if ans not in {"s", "si", "sí", "y", "yes"}:
            console.info(tr("Desinstalación cancelada.", "Uninstall cancelled."))
            return 0

    res = uninstall_local_llmctl(config, purge_data=purge_data)
    if console.json_mode:
        console.emit_json(res)
        return 0
    console.ok(tr("llmctl desinstalado correctamente.", "llmctl uninstalled cleanly."))
    if res["preserved_paths"]:
        console.info(
            tr(
                "Datos conservados: {p}",
                "Preserved data: {p}",
                p=", ".join(res["preserved_paths"]),
            )
        )
    elif purge_data:
        console.info(
            tr(
                "Configuración y datos locales eliminados.",
                "Local configuration and data purged.",
            )
        )
    return 0


# ── SSH connections inspector & closer (`llmctl ssh`) ────────────────────────

_SSH_KIND_LABELS: dict[str, tuple[str, str]] = {
    "bridge": ("puente (-R)", "bridge (-R)"),
    "tunnel": ("túnel (-L/-D)", "tunnel (-L/-D)"),
    "client": ("cliente SSH", "SSH client"),
    "incoming": ("sesión entrante", "incoming SSH"),
}


def run_ssh_cmd(_config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl ssh [ls|close]`."""
    from llmctl.ssh_sessions import (
        close_ssh_connection,
        list_ssh_connections,
        match_ssh_connections,
    )
    from llmctl.ui import SelectOption

    action = getattr(args, "ssh_cmd", None) or "ls"
    tunnels_only = bool(getattr(args, "tunnels_only", False))
    include_incoming = not bool(getattr(args, "no_incoming", False))

    if action in {"ls", "list", "ps", "status"}:
        conns = list_ssh_connections(
            include_incoming=include_incoming,
            tunnels_only=tunnels_only,
        )
        if console.json_mode:
            console.emit_json(
                {
                    "ok": True,
                    "count": len(conns),
                    "connections": [c.to_dict() for c in conns],
                }
            )
            return 0
        console.header(tr("Conexiones SSH activas", "Active SSH connections"))
        if not conns:
            console.info(
                tr(
                    "No hay conexiones ni túneles SSH abiertos ahora mismo.",
                    "No open SSH connections or tunnels right now.",
                )
            )
            return 0
        rows: list[list[str]] = []
        for c in conns:
            es_lbl, en_lbl = _SSH_KIND_LABELS.get(c.kind, (c.kind, c.kind))
            kind_txt = tr(es_lbl, en_lbl)
            if c.is_current_session:
                kind_txt += tr(" (actual)", " (current)")
            detail = ", ".join(c.forwards) if c.forwards else "-"
            rows.append([str(c.pid), kind_txt, c.user, c.target, detail, c.elapsed])
        console.print_table(
            [
                "PID",
                tr("TIPO", "TYPE"),
                tr("USUARIO", "USER"),
                tr("DESTINO", "TARGET"),
                tr("TÚNEL / DETALLE", "TUNNEL / DETAIL"),
                tr("TIEMPO", "ELAPSED"),
            ],
            rows,
        )
        console.info(
            tr(
                "Para cerrar una conexión: llmctl ssh close <PID|destino>  "
                "(o llmctl ssh close --all --tunnels)",
                "To close a connection: llmctl ssh close <PID|target>  "
                "(or llmctl ssh close --all --tunnels)",
            )
        )
        return 0

    if action in {"close", "kill", "stop", "rm"}:
        force = bool(getattr(args, "force", False))
        close_all = bool(getattr(args, "close_all", False))
        refs = list(getattr(args, "refs", None) or [])
        conns = list_ssh_connections(
            include_incoming=include_incoming,
            tunnels_only=tunnels_only,
        )
        if not conns:
            if console.json_mode:
                console.emit_json({"ok": True, "closed": [], "failed": []})
            else:
                console.info(
                    tr(
                        "No hay conexiones SSH abiertas que cerrar.",
                        "No open SSH connections to close.",
                    )
                )
            return 0

        targets = []
        unmatched: list[str] = []
        if close_all:
            targets = [c for c in conns if force or not c.is_current_session]
            if not targets:
                msg = tr(
                    "Solo está abierta tu sesión SSH actual "
                    "(protegida; usa --force para cerrarla).",
                    "Only your current SSH session is open (protected; pass --force to close it).",
                )
                if console.json_mode:
                    console.emit_json({"ok": False, "error": msg, "closed": [], "failed": []})
                else:
                    console.warn(msg)
                return 1
        elif refs:
            targets, unmatched = match_ssh_connections(refs, conns)
        elif not console.json_mode and sys.stdin.isatty() and console.stdout.isatty():
            selectable = [c for c in conns if force or not c.is_current_session]
            if not selectable:
                console.warn(
                    tr(
                        "Solo está abierta tu sesión SSH actual (protegida; usa --force).",
                        "Only your current SSH session is open (protected; use --force).",
                    )
                )
                return 1
            opts = [
                SelectOption(
                    label=f"PID {c.pid} · {c.kind} · {c.target}",
                    value=str(c.pid),
                    description=", ".join(c.forwards) if c.forwards else c.elapsed,
                )
                for c in selectable
            ]
            picked = console.select(
                tr("Elige la conexión SSH que quieres cerrar", "Select SSH connection to close"),
                opts,
                default_index=0,
            )
            if not picked:
                console.info(tr("Cancelado.", "Cancelled."))
                return 0
            targets, _ = match_ssh_connections([picked], conns)
        else:
            console.error(
                tr(
                    "Indica uno o más PIDs/destinos, o usa --all (ej: llmctl ssh close 12345).",
                    "Provide one or more PIDs/targets, or use --all (e.g. llmctl ssh close 12345).",
                )
            )
            return 1

        if unmatched and not console.json_mode:
            console.warn(
                tr(
                    "Sin coincidencia para: {u}",
                    "No matching SSH connection for: {u}",
                    u=", ".join(unmatched),
                )
            )
        if not targets:
            if console.json_mode:
                console.emit_json({"ok": False, "unmatched": unmatched, "closed": [], "failed": []})
            else:
                console.error(
                    tr(
                        "No se encontró ninguna conexión SSH coincidente.",
                        "No matching SSH connection found.",
                    )
                )
            return 1

        if (
            (close_all or len(targets) > 1)
            and not console.assume_yes
            and not console.json_mode
            and sys.stdin.isatty()
        ):
            summary = ", ".join(f"PID {c.pid} ({c.target})" for c in targets[:5])
            if len(targets) > 5:
                summary += f" (+{len(targets) - 5})"
            if not console.confirm(
                tr(
                    "¿Cerrar {n} conexión(es) SSH: {s}?",
                    "Close {n} SSH connection(s): {s}?",
                    n=len(targets),
                    s=summary,
                ),
                default=False,
            ):
                console.info(tr("Cancelado.", "Cancelled."))
                return 0

        closed: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        for conn in targets:
            res = close_ssh_connection(conn.pid, force=force, connections=conns)
            if res.get("ok"):
                closed.append(res)
                if not console.json_mode:
                    console.ok(
                        tr(
                            "Conexión SSH cerrada: PID {pid} ({t}).",
                            "SSH connection closed: PID {pid} ({t}).",
                            pid=conn.pid,
                            t=conn.target,
                        )
                    )
            else:
                failed.append(res)
                if not console.json_mode:
                    console.error(str(res.get("error") or f"No se pudo cerrar PID {conn.pid}."))

        ok_all = len(failed) == 0 and len(unmatched) == 0
        if console.json_mode:
            console.emit_json(
                {
                    "ok": ok_all,
                    "closed": closed,
                    "failed": failed,
                    "unmatched": unmatched,
                }
            )
        return 0 if ok_all else 1

    console.error(f"Subcomando ssh desconocido: {action}")
    return 1


# ── Multi-User Management (CLI / headless central servers) ───────────────────


def run_user_cmd(config: AppConfig, console: Console, args: argparse.Namespace) -> int:
    """Handler for `llmctl user [ls|add|rm|use|sharing|space]`."""
    from llmctl.users import (
        add_user_shared_space,
        config_for_user,
        create_user,
        delete_user,
        delete_user_shared_space,
        get_active_cli_user_id,
        get_user,
        list_users,
        rename_user,
        set_active_cli_user_id,
        update_user_sharing_policy,
    )

    action = getattr(args, "user_cmd", None) or "ls"

    if action in {"ls", "list", "whoami"}:
        users = list_users(config)
        active_uid = get_active_cli_user_id(config)
        cur_link = load_node_link(config)
        device_role = "node" if (cur_link is not None and cur_link.enabled) else "central"
        if console.json_mode:
            console.emit_json(
                {
                    "device_role": device_role,
                    "active_user_id": active_uid,
                    "node_link": cur_link.to_dict() if cur_link is not None else None,
                    "users": [u.to_dict() for u in users],
                }
            )
            return 0
        console.header(tr("Usuarios (aislamiento por espacio)", "Users (isolated workspaces)"))
        if device_role == "node" and cur_link is not None:
            console.info(
                tr(
                    "Rol de este equipo: Nodo secundario (@{slug}) -> servidor central {url} "
                    "(usuario central: {cu}).",
                    "Device role: Secondary node (@{slug}) -> central server {url} "
                    "(central user: {cu}).",
                    slug=cur_link.slug,
                    url=cur_link.central_url,
                    cu=cur_link.central_user,
                )
            )
        else:
            console.info(
                tr(
                    "Rol de este equipo: Servidor central / independiente (usuario activo: {uid}).",
                    "Device role: Central / standalone server (active user: {uid}).",
                    uid=active_uid,
                )
            )
        rows = []
        for u in users:
            scoped = config_for_user(config, u.id)
            mark = "*" if u.id == active_uid else ""
            role_lbl = (
                "nodo secundario"
                if u.role == "node"
                else ("admin" if u.role == "admin" else "miembro")
            )
            rows.append(
                [
                    f"{mark}{u.id}",
                    u.username,
                    u.display_name,
                    role_lbl,
                    u.node_sharing.mode,
                    str(scoped.state_dir),
                ]
            )
        console.print_table(
            ["ID", "USUARIO", "NOMBRE", "ROL", "NODOS", "DATOS AISLADOS"],
            rows,
        )
        return 0

    if action == "add":
        try:
            acc = create_user(
                config,
                username=str(args.username or ""),
                display_name=str(getattr(args, "display_name", "") or ""),
                role=str(getattr(args, "role", "member") or "member"),
            )
        except ValueError as exc:
            console.error(str(exc))
            return 1
        scoped = config_for_user(config, acc.id)
        if console.json_mode:
            console.emit_json(
                {"ok": True, "user": acc.to_dict(), "state_dir": str(scoped.state_dir)}
            )
        else:
            console.ok(
                tr(
                    "Usuario «{u}» ({id}) creado con espacio aislado en {dir}.",
                    "User '{u}' ({id}) created with isolated workspace at {dir}.",
                    u=acc.display_name,
                    id=acc.id,
                    dir=scoped.state_dir,
                )
            )
        return 0

    if action in {"use", "switch"}:
        try:
            acc = set_active_cli_user_id(config, str(args.user_ref or ""))
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "active_user_id": acc.id, "user": acc.to_dict()})
        else:
            console.ok(
                tr(
                    "Usuario activo cambiado a «{name}» ({id}).",
                    "Active user switched to '{name}' ({id}).",
                    name=acc.display_name,
                    id=acc.id,
                )
            )
        return 0

    if action in {"rename", "edit"}:
        try:
            acc = rename_user(
                config,
                str(args.user_ref or ""),
                display_name=str(getattr(args, "display_name", "") or ""),
                username=getattr(args, "username", None),
            )
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "user": acc.to_dict()})
        else:
            console.ok(
                tr(
                    "Usuario «{id}» renombrado a «{name}» (@{u}).",
                    "User '{id}' renamed to '{name}' (@{u}).",
                    id=acc.id,
                    name=acc.display_name,
                    u=acc.username,
                )
            )
        return 0

    if action in {"rm", "delete", "remove"}:
        purge = bool(getattr(args, "purge", False))
        try:
            removed = delete_user(config, str(args.user_ref or ""), purge_data=purge)
        except ValueError as exc:
            console.error(str(exc))
            return 1
        if not removed:
            console.error(tr("Usuario no encontrado.", "User not found."))
            return 1
        if console.json_mode:
            console.emit_json({"ok": True, "deleted": True, "purged": purge})
        else:
            console.ok(
                tr(
                    "Usuario «{u}» eliminado{p}.",
                    "User '{u}' removed{p}.",
                    u=args.user_ref,
                    p=" (datos borrados)" if purge else "",
                )
            )
        return 0

    if action == "sharing":
        target_ref = str(getattr(args, "user_ref", "") or "").strip() or get_active_cli_user_id(
            config
        )
        u = get_user(config, target_ref)
        if u is None:
            console.error(tr("Usuario no encontrado.", "User not found."))
            return 1
        raw_mode = getattr(args, "mode", None)
        raw_scopes = getattr(args, "scopes", None)
        raw_root = getattr(args, "shared_root", None)
        raw_nodes = getattr(args, "target_nodes", None)
        if any(v is not None for v in (raw_mode, raw_scopes, raw_root, raw_nodes)):
            scopes_list = (
                [s.strip() for s in str(raw_scopes).split(",") if s.strip()]
                if raw_scopes is not None
                else None
            )
            nodes_list = (
                [n.strip() for n in str(raw_nodes).split(",") if n.strip()]
                if raw_nodes is not None
                else None
            )
            try:
                u = update_user_sharing_policy(
                    config,
                    u.id,
                    mode=raw_mode,
                    shared_scopes=scopes_list,
                    shared_root=raw_root,
                    target_node_ids=nodes_list,
                )
            except ValueError as exc:
                console.error(str(exc))
                return 1
        pol = u.node_sharing
        if console.json_mode:
            console.emit_json({"ok": True, "user_id": u.id, "node_sharing": pol.to_dict()})
            return 0
        console.header(
            tr(
                "Compartición entre nodos de «{u}»",
                "Node sharing policy for '{u}'",
                u=u.display_name,
            )
        )
        console.info(f"Modo:      {pol.mode}")
        console.info(f"Alcances:  {', '.join(pol.shared_scopes) or '-'}")
        console.info(f"Ubicación: {pol.shared_root or '(espacio local del usuario)'}")
        if pol.mode == "selected":
            console.info(f"Nodos:     {', '.join(pol.target_node_ids) or '(ninguno)'}")
        if pol.spaces:
            rows = [
                [sp.id, sp.name, sp.location, ", ".join(sp.node_ids) or "todos"]
                for sp in pol.spaces
            ]
            console.print_table(["ID", "ESPACIO", "UBICACIÓN", "NODOS"], rows)
        return 0

    if action == "space":
        sp_act = getattr(args, "space_cmd", None) or "ls"
        target_ref = str(getattr(args, "user_ref", "") or "").strip() or get_active_cli_user_id(
            config
        )
        u = get_user(config, target_ref)
        if u is None:
            console.error(tr("Usuario no encontrado.", "User not found."))
            return 1
        if sp_act in {"ls", "list"}:
            spaces = u.node_sharing.spaces
            if console.json_mode:
                console.emit_json({"user_id": u.id, "spaces": [s.to_dict() for s in spaces]})
                return 0
            console.header(f"Espacios compartidos ({u.display_name})")
            if not spaces:
                console.info(tr("Sin espacios compartidos.", "No shared spaces yet."))
                return 0
            rows = [
                [sp.id, sp.name, sp.location, ", ".join(sp.node_ids) or "todos", sp.description]
                for sp in spaces
            ]
            console.print_table(["ID", "NOMBRE", "UBICACIÓN", "NODOS", "DESCRIPCIÓN"], rows)
            return 0
        if sp_act == "add":
            raw_nodes = str(getattr(args, "space_nodes", "") or "")
            nodes_list = [n.strip() for n in raw_nodes.split(",") if n.strip()] if raw_nodes else []
            try:
                sp = add_user_shared_space(
                    config,
                    u.id,
                    name=str(args.space_name or ""),
                    location=str(getattr(args, "space_location", "") or ""),
                    node_ids=nodes_list,
                    description=str(getattr(args, "space_desc", "") or ""),
                )
            except ValueError as exc:
                console.error(str(exc))
                return 1
            if console.json_mode:
                console.emit_json({"ok": True, "space": sp.to_dict()})
            else:
                console.ok(f"Espacio compartido «{sp.name}» ({sp.id}) creado en {sp.location}.")
            return 0
        if sp_act in {"rm", "delete"}:
            removed = delete_user_shared_space(config, u.id, str(args.space_id or ""))
            if not removed:
                console.error(tr("Espacio compartido no encontrado.", "Shared space not found."))
                return 1
            if console.json_mode:
                console.emit_json({"ok": True, "deleted": True})
            else:
                console.ok(f"Espacio compartido {args.space_id} eliminado.")
            return 0

    console.error(f"Subcomando user desconocido: {action}")
    return 1
