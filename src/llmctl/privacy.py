"""Full user data sovereignty: inventory, portable ZIP export/import, and physical purge."""

from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmctl import __version__
from llmctl.config import AppConfig
from llmctl.history import (
    clear_history,
    clear_projects,
    clear_research_reports,
    clear_web_conversations,
    count_research_reports,
    count_web_conversations,
    create_project,
    history_db_path,
    list_projects,
    list_research_reports,
    list_web_conversations,
    query_bench_history,
    query_chat_history,
    save_web_conversation,
    vacuum_history_db,
)
from llmctl.mcp_client import (
    McpDuplicateError,
    McpServerConfig,
    clear_mcp_servers,
    load_mcp_servers,
    mcp_config_path,
    save_mcp_server,
)
from llmctl.notifications import load_notification_settings, notifications_config_path
from llmctl.rag import clear_rag_index, rag_db_path
from llmctl.scheduler import (
    clear_all_schedules,
    create_scheduled_task,
    list_scheduled_runs,
    list_scheduled_tasks,
    schedules_db_path,
)
from llmctl.slash_commands import (
    load_custom_slash_commands,
    save_custom_slash_command,
    slash_commands_path,
)
from llmctl.user_context import (
    add_user_fact,
    clear_user_memory,
    load_user_memory,
    user_memory_path,
)

MAX_IMPORT_ZIP_BYTES = 50 * 1024 * 1024
VALID_PURGE_SCOPES = frozenset(
    {
        "conversations",
        "projects",
        "research",
        "memory",
        "schedules",
        "mcps",
        "notifications",
        "all",
    }
)


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


def _count_sql_table(db_path: Path, table: str) -> int:
    if not db_path.is_file():
        return 0
    if table not in {
        "chat_history",
        "bench_history",
        "research_history",
        "web_conversations",
        "projects",
        "scheduled_tasks",
        "scheduled_runs",
    }:
        return 0
    try:
        with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
            row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()  # noqa: S608
            return int(row[0]) if row else 0
    except (sqlite3.Error, OSError):
        return 0


def get_data_inventory(config: AppConfig) -> dict[str, Any]:
    """Return exact local file paths, sizes in bytes, and record counts for all user data."""
    hist_db = history_db_path(config)
    rag_db = rag_db_path(config)
    sched_db = schedules_db_path(config)
    mem_file = user_memory_path(config)
    mcp_file = mcp_config_path(config)
    notif_file = notifications_config_path(config)
    slash_file = slash_commands_path(config)

    general_convs = count_web_conversations(config, project_id="")
    total_convs = count_web_conversations(config, project_id=None)
    project_convs = max(0, total_convs - general_convs)
    projects = list_projects(config)
    reports = count_research_reports(config)
    cli_chats = _count_sql_table(hist_db, "chat_history")
    benchmarks = _count_sql_table(hist_db, "bench_history")
    sched_tasks = _count_sql_table(sched_db, "scheduled_tasks")
    sched_runs = _count_sql_table(sched_db, "scheduled_runs")
    memory_store = load_user_memory(config)
    mcp_servers = load_mcp_servers(config)
    notif_cfg = load_notification_settings(config)
    slash_cmds = load_custom_slash_commands(config)

    files = [
        {
            "id": "history_db",
            "label": "Historial, conversaciones y proyectos (SQLite)",
            "path": str(hist_db),
            "exists": hist_db.is_file(),
            "size_bytes": _file_size(hist_db),
        },
        {
            "id": "rag_db",
            "label": "Índice RAG híbrido local (SQLite FTS5 / Embeddings)",
            "path": str(rag_db),
            "exists": rag_db.is_file(),
            "size_bytes": _file_size(rag_db),
        },
        {
            "id": "schedules_db",
            "label": "Tareas programadas y ejecuciones (SQLite)",
            "path": str(sched_db),
            "exists": sched_db.is_file(),
            "size_bytes": _file_size(sched_db),
        },
        {
            "id": "user_memory",
            "label": "Memoria aprendida del usuario (JSON 0600)",
            "path": str(mem_file),
            "exists": mem_file.is_file(),
            "size_bytes": _file_size(mem_file),
        },
        {
            "id": "mcp_servers",
            "label": "Conectores MCP (JSON 0600)",
            "path": str(mcp_file),
            "exists": mcp_file.is_file(),
            "size_bytes": _file_size(mcp_file),
        },
        {
            "id": "notifications",
            "label": "Avisos Telegram / Discord / Push (JSON 0600)",
            "path": str(notif_file),
            "exists": notif_file.is_file(),
            "size_bytes": _file_size(notif_file),
        },
        {
            "id": "slash_commands",
            "label": "Comandos / personalizados (JSON 0600)",
            "path": str(slash_file),
            "exists": slash_file.is_file(),
            "size_bytes": _file_size(slash_file),
        },
    ]

    total_bytes = sum(int(f["size_bytes"]) for f in files)
    return {
        "local_only": True,
        "telemetry": False,
        "total_bytes": total_bytes,
        "counts": {
            "conversations_general": general_convs,
            "conversations_projects": project_convs,
            "conversations_total": total_convs,
            "projects": len(projects),
            "research_reports": reports,
            "cli_chats": cli_chats,
            "benchmarks": benchmarks,
            "scheduled_tasks": sched_tasks,
            "scheduled_runs": sched_runs,
            "memory_facts": len(memory_store.facts),
            "memory_enabled": memory_store.enabled,
            "mcp_servers": len(mcp_servers),
            "slash_commands": len(slash_cmds),
            "notifications_configured": bool(
                notif_cfg.telegram_enabled or notif_cfg.discord_enabled
            ),
        },
        "files": files,
    }


def export_user_data_zip(config: AppConfig, *, include_secrets: bool = False) -> bytes:
    """Export all local user data as a portable UTF-8 JSON bundle inside a ZIP archive."""
    inventory = get_data_inventory(config)
    projects = [p.to_dict() for p in list_projects(config)]
    conversations = [
        c.to_dict(include_messages=True)
        for c in list_web_conversations(config, limit=10_000, project_id=None)
    ]
    cli_chats = [c.to_dict() for c in query_chat_history(config, limit=10_000)]
    benchmarks = [b.to_dict() for b in query_bench_history(config, limit=5_000)]
    reports = [r.to_dict(include_report=True) for r in list_research_reports(config, limit=5_000)]
    memory_data = load_user_memory(config).to_dict()

    tasks = list_scheduled_tasks(config)
    schedules_payload = []
    for t in tasks:
        runs = [r.to_dict() for r in list_scheduled_runs(config, t.id, limit=500)]
        schedules_payload.append({**t.to_dict(), "runs": runs})

    mcps_payload = [
        s.to_storage_dict() if include_secrets else s.to_public_dict()
        for s in load_mcp_servers(config)
    ]
    slash_payload = [c.to_dict() for c in load_custom_slash_commands(config)]

    manifest = {
        "format": "llmctl-user-export-v1",
        "llmctl_version": __version__,
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "secrets_redacted": not include_secrets,
        "counts": inventory["counts"],
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        entries: dict[str, object] = {
            "manifest.json": manifest,
            "projects.json": projects,
            "conversations.json": conversations,
            "cli_chats.json": cli_chats,
            "research_reports.json": reports,
            "benchmarks.json": benchmarks,
            "user_memory.json": memory_data,
            "schedules.json": schedules_payload,
            "mcp_servers.json": mcps_payload,
            "slash_commands.json": slash_payload,
        }
        for name, data in entries.items():
            zf.writestr(name, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return buf.getvalue()


def import_user_data_zip(config: AppConfig, raw_zip: bytes) -> dict[str, int]:
    """Restore projects, conversations, user memory, and schedules from an exported ZIP."""
    if len(raw_zip) > MAX_IMPORT_ZIP_BYTES:
        raise ValueError("El archivo de copia de seguridad supera el límite de 50 MiB.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_zip), mode="r")
    except zipfile.BadZipFile as exc:
        raise ValueError("Archivo ZIP inválido o corrupto.") from exc

    imported = {
        "projects": 0,
        "conversations": 0,
        "memory_facts": 0,
        "schedules": 0,
        "slash_commands": 0,
        "mcp_servers": 0,
    }
    total_uncompressed = 0
    with zf:
        for info in zf.infolist():
            total_uncompressed += max(0, int(info.file_size))
            if total_uncompressed > MAX_IMPORT_ZIP_BYTES * 2:
                raise ValueError("Contenido descomprimido demasiado grande (posible zip-bomb).")

        def _read_json(name: str) -> Any:
            if name not in zf.namelist():
                return None
            try:
                return json.loads(zf.read(name).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None

        # 1. Projects (keep mapping of old project id -> new or existing id)
        existing_projs = {p.name.strip().lower(): p.id for p in list_projects(config)}
        proj_id_map: dict[str, str] = {}
        raw_projs = _read_json("projects.json")
        if isinstance(raw_projs, list):
            for p in raw_projs:
                if not isinstance(p, dict):
                    continue
                pname = str(p.get("name") or "").strip()
                if not pname:
                    continue
                old_id = str(p.get("id") or "").strip()
                key = pname.lower()
                if key in existing_projs:
                    if old_id:
                        proj_id_map[old_id] = existing_projs[key]
                    continue
                created = create_project(
                    config,
                    name=pname,
                    description=str(p.get("description") or ""),
                    instructions=str(p.get("instructions") or ""),
                    color=str(p.get("color") or "#6ea8fe"),
                )
                if created is not None:
                    imported["projects"] += 1
                    existing_projs[key] = created.id
                    if old_id:
                        proj_id_map[old_id] = created.id

        # 2. Conversations
        raw_convs = _read_json("conversations.json")
        if isinstance(raw_convs, list):
            for c in raw_convs:
                if not isinstance(c, dict):
                    continue
                msgs = c.get("messages")
                if not isinstance(msgs, list) or not msgs:
                    continue
                raw_pid = str(c.get("project_id") or "").strip()
                mapped_pid = proj_id_map.get(raw_pid, "") if raw_pid else ""
                saved = save_web_conversation(
                    config,
                    conv_id=str(c.get("id") or "") or None,
                    title=str(c.get("title") or "Conversación importada"),
                    model=str(c.get("model") or ""),
                    messages=msgs,
                    project_id=mapped_pid,
                )
                if saved is not None:
                    imported["conversations"] += 1

        # 3. User Memory
        raw_mem = _read_json("user_memory.json")
        if isinstance(raw_mem, dict) and isinstance(raw_mem.get("facts"), list):
            for f in raw_mem["facts"]:
                if not isinstance(f, dict):
                    continue
                added = add_user_fact(
                    config,
                    str(f.get("text") or ""),
                    category=str(f.get("category") or "contexto"),
                    source_conv_id=str(f.get("source_conv_id") or ""),
                )
                if added is not None:
                    imported["memory_facts"] += 1

        # 4. Scheduled Tasks
        raw_scheds = _read_json("schedules.json")
        if isinstance(raw_scheds, list):
            existing_titles = {t.title.strip().lower() for t in list_scheduled_tasks(config)}
            for s in raw_scheds:
                if not isinstance(s, dict):
                    continue
                title = str(s.get("title") or "").strip()
                prompt = str(s.get("prompt") or "").strip()
                expr = str(s.get("schedule_expr") or "").strip()
                if not title or not prompt or not expr or title.lower() in existing_titles:
                    continue
                try:
                    create_scheduled_task(
                        config,
                        title=title,
                        prompt=prompt,
                        schedule_expr=expr,
                        schedule_label=str(s.get("schedule_label") or expr),
                        mode=str(s.get("mode") or "chat"),
                        model=str(s.get("model") or ""),
                        rigor_level=int(s.get("rigor_level") or 3),
                        depth=str(s.get("depth") or "standard"),
                        offline_policy=str(s.get("offline_policy") or "fallback"),
                        fallback_model=str(s.get("fallback_model") or ""),
                    )
                    existing_titles.add(title.lower())
                    imported["schedules"] += 1
                except ValueError:
                    continue

        # 5. Custom Slash Commands
        raw_cmds = _read_json("slash_commands.json")
        if isinstance(raw_cmds, list):
            existing_cmds = {c.name.lower() for c in load_custom_slash_commands(config)}
            for sc in raw_cmds:
                if not isinstance(sc, dict):
                    continue
                cname = str(sc.get("name") or "").strip().lstrip("/").lower()
                tpl = str(sc.get("prompt_template") or "").strip()
                if not cname or not tpl or cname in existing_cmds:
                    continue
                try:
                    save_custom_slash_command(
                        config,
                        name=cname,
                        description=str(sc.get("description") or ""),
                        prompt_template=tpl,
                    )
                    existing_cmds.add(cname)
                    imported["slash_commands"] += 1
                except ValueError:
                    continue

        # 6. MCP Servers (merge non-destructively, skip existing names/slugs)
        raw_mcps = _read_json("mcp_servers.json")
        if isinstance(raw_mcps, list):
            existing_mcp_names = {m.name.strip().lower() for m in load_mcp_servers(config)}
            for m in raw_mcps:
                if not isinstance(m, dict):
                    continue
                mname = str(m.get("name") or "").strip()
                if not mname or mname.lower() in existing_mcp_names:
                    continue
                try:
                    srv = McpServerConfig.from_dict(m)
                    save_mcp_server(config, srv)
                    existing_mcp_names.add(mname.lower())
                    imported["mcp_servers"] += 1
                except (ValueError, McpDuplicateError):
                    continue

    return imported


def purge_user_data(config: AppConfig, scopes: Sequence[str]) -> dict[str, Any]:
    """Physically delete the requested user data scopes from disk and SQLite (with VACUUM)."""
    norm = {s.strip().lower() for s in scopes if s and s.strip()}
    invalid = norm - VALID_PURGE_SCOPES
    if invalid:
        raise ValueError(f"Categorías de borrado inválidas: {', '.join(sorted(invalid))}")
    if not norm:
        raise ValueError("Indica al menos una categoría a borrar.")

    results: dict[str, Any] = {}
    if "all" in norm:
        mem_del = clear_user_memory(config)
        mem_path = user_memory_path(config)
        if mem_path.is_file():
            mem_path.unlink(missing_ok=True)
        tasks_del, runs_del = clear_all_schedules(config)
        sched_path = schedules_db_path(config)
        if sched_path.is_file():
            sched_path.unlink(missing_ok=True)
        mcps_del = clear_mcp_servers(config)
        notif_path = notifications_config_path(config)
        notif_removed = False
        if notif_path.is_file():
            notif_path.unlink(missing_ok=True)
            notif_removed = True
        slash_path = slash_commands_path(config)
        if slash_path.is_file():
            slash_path.unlink(missing_ok=True)
        hist_removed = clear_history(config)
        clear_rag_index(config)
        rag_path = rag_db_path(config)
        if rag_path.is_file():
            rag_path.unlink(missing_ok=True)
        from llmctl.web_sessions import clear_persistent_sessions

        clear_persistent_sessions(config)
        return {
            "scope": "all",
            "history_db_removed": hist_removed,
            "memory_facts_deleted": mem_del,
            "scheduled_tasks_deleted": tasks_del,
            "scheduled_runs_deleted": runs_del,
            "mcp_servers_deleted": mcps_del,
            "notifications_removed": notif_removed,
        }

    if "conversations" in norm:
        results["conversations_deleted"] = clear_web_conversations(config, only_general=False)
    if "projects" in norm:
        p_del, c_del = clear_projects(config)
        results["projects_deleted"] = p_del
        results["project_conversations_deleted"] = c_del
    if "research" in norm:
        results["research_reports_deleted"] = clear_research_reports(config)
    if "memory" in norm:
        results["memory_facts_deleted"] = clear_user_memory(config)
    if "schedules" in norm:
        t_del, r_del = clear_all_schedules(config)
        results["scheduled_tasks_deleted"] = t_del
        results["scheduled_runs_deleted"] = r_del
    if "mcps" in norm:
        results["mcp_servers_deleted"] = clear_mcp_servers(config)
    if "notifications" in norm:
        notif_path = notifications_config_path(config)
        if notif_path.is_file():
            notif_path.unlink(missing_ok=True)
            results["notifications_removed"] = True
        else:
            results["notifications_removed"] = False

    vacuum_history_db(config)
    return results
