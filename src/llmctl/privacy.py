"""Full user data sovereignty: inventory, portable ZIP export/import, and physical purge."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sqlite3
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmctl import __version__
from llmctl.config import AppConfig
from llmctl.history import (
    add_project_file,
    clear_history,
    clear_projects,
    clear_research_reports,
    clear_web_conversations,
    count_research_reports,
    count_web_conversations,
    create_project,
    delete_project,
    delete_web_conversation,
    history_db_path,
    list_project_files,
    list_projects,
    list_research_reports,
    list_web_conversations,
    query_bench_history,
    query_chat_history,
    record_research_report,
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
    delete_scheduled_task,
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
    delete_user_fact,
    load_user_memory,
    user_memory_path,
)

TOMBSTONE_CATEGORIES: tuple[str, ...] = (
    "conversations",
    "projects",
    "memory_facts",
    "schedules",
)


def tombstones_path(config: AppConfig) -> Path:
    """Return path to per-user sync deletion tombstones (`tombstones.json`)."""
    return config.state_dir / "tombstones.json"


def synced_central_global_schedules_path(config: AppConfig) -> Path:
    """Return path where secondary nodes cache read-only central global tasks."""
    return config.state_dir / "central_global_schedules.json"


def load_tombstones(config: AppConfig) -> dict[str, dict[str, str]]:
    """Load recorded deletion tombstones (`category -> {key: iso_timestamp}`)."""
    out: dict[str, dict[str, str]] = {cat: {} for cat in TOMBSTONE_CATEGORIES}
    path = tombstones_path(config)
    if not path.is_file():
        return out
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return out
    if not isinstance(raw, dict):
        return out
    for cat in TOMBSTONE_CATEGORIES:
        bucket = raw.get(cat)
        if isinstance(bucket, dict):
            out[cat] = {
                str(k).strip(): str(v).strip()
                for k, v in bucket.items()
                if str(k).strip() and str(v).strip()
            }
    return out


def _save_tombstones(config: AppConfig, data: dict[str, dict[str, str]]) -> None:
    path = tombstones_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    trimmed: dict[str, dict[str, str]] = {}
    for cat in TOMBSTONE_CATEGORIES:
        items = sorted(data.get(cat, {}).items(), key=lambda kv: kv[1], reverse=True)[:2000]
        trimmed[cat] = dict(items)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(trimmed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def record_tombstone(config: AppConfig, category: str, key: str) -> None:
    """Record a deleted item key so bidirectional central <-> node sync never resurrects it."""
    clean_cat = category.strip().lower()
    clean_key = key.strip()
    if clean_cat not in TOMBSTONE_CATEGORIES or not clean_key:
        return
    if clean_cat in {"memory_facts", "schedules"}:
        clean_key = clean_key.lower()
    data = load_tombstones(config)
    data[clean_cat][clean_key] = datetime.now(UTC).isoformat(timespec="seconds")
    with contextlib.suppress(OSError):
        _save_tombstones(config, data)


def merge_tombstones(
    config: AppConfig, incoming: dict[str, Any] | None
) -> dict[str, dict[str, str]]:
    """Merge incoming sync tombstones with local tombstones and persist the union."""
    merged = load_tombstones(config)
    changed = False
    if isinstance(incoming, dict):
        for cat in TOMBSTONE_CATEGORIES:
            inc_bucket = incoming.get(cat)
            if not isinstance(inc_bucket, dict):
                continue
            for raw_k, raw_ts in inc_bucket.items():
                k = str(raw_k).strip()
                ts = str(raw_ts).strip()
                if not k or not ts:
                    continue
                if cat in {"memory_facts", "schedules"}:
                    k = k.lower()
                cur_ts = merged[cat].get(k, "")
                if ts > cur_ts:
                    merged[cat][k] = ts
                    changed = True
    if changed:
        with contextlib.suppress(OSError):
            _save_tombstones(config, merged)
    return merged


def load_synced_central_global_schedules(config: AppConfig) -> list[dict[str, Any]]:
    """Load read-only central global tasks cached on a linked secondary node."""
    path = synced_central_global_schedules_path(config)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
    except (OSError, json.JSONDecodeError):
        return []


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


def export_user_data_zip(
    config: AppConfig,
    *,
    include_secrets: bool = False,
    scopes: Sequence[str] | None = None,
    sync_node_ref: str = "",
    central_global_schedules: Sequence[dict[str, Any]] | None = None,
) -> bytes:
    """Export local user data (full or filtered by *scopes*) as a portable UTF-8 JSON ZIP."""
    scope_set = {str(s).strip().lower() for s in scopes if str(s).strip()} if scopes else None
    all_scopes = scope_set is None

    inventory = get_data_inventory(config)
    proj_objs = list_projects(config) if (all_scopes or "projects" in scope_set) else []
    projects = [p.to_dict() for p in proj_objs]
    project_files: list[dict[str, object]] = []
    if all_scopes or "projects" in scope_set:
        for p in proj_objs:
            project_files.extend(
                pf.to_dict(include_content=True)
                for pf in list_project_files(config, p.id, include_content=True)
            )

    conversations = (
        [
            c.to_dict(include_messages=True)
            for c in list_web_conversations(config, limit=10_000, project_id=None)
        ]
        if (all_scopes or "conversations" in scope_set)
        else []
    )
    cli_chats = (
        [c.to_dict() for c in query_chat_history(config, limit=10_000)] if all_scopes else []
    )
    benchmarks = (
        [b.to_dict() for b in query_bench_history(config, limit=5_000)] if all_scopes else []
    )
    reports = (
        [r.to_dict(include_report=True) for r in list_research_reports(config, limit=5_000)]
        if all_scopes
        else []
    )
    memory_data = (
        load_user_memory(config).to_dict()
        if (all_scopes or "memory" in scope_set)
        else {"enabled": True, "facts": []}
    )

    schedules_payload = []
    if all_scopes:
        for t in list_scheduled_tasks(config):
            runs = [r.to_dict() for r in list_scheduled_runs(config, t.id, limit=500)]
            schedules_payload.append({**t.to_dict(), "runs": runs})

    mcps_payload = (
        [
            s.to_storage_dict() if include_secrets else s.to_public_dict()
            for s in load_mcp_servers(config)
        ]
        if all_scopes
        else []
    )
    slash_payload = (
        [c.to_dict() for c in load_custom_slash_commands(config)]
        if (all_scopes or "skills" in scope_set)
        else []
    )
    skills_payload: list[dict[str, str]] = []
    if all_scopes or "skills" in scope_set:
        from llmctl.skills import list_skills

        for sk in list_skills(config.skills_dir):
            with contextlib.suppress(OSError):
                skills_payload.append(
                    {
                        "name": sk.name,
                        "content": sk.path.read_text(encoding="utf-8", errors="replace"),
                    }
                )

    rag_config_payload: dict[str, object] = {}
    if all_scopes or "rag" in scope_set:
        with contextlib.suppress(Exception):
            from llmctl.rag import load_rag_config

            rag_config_payload = load_rag_config(config)

    shared_space_files_payload: list[dict[str, str]] = []
    if all_scopes or "projects" in scope_set or "rag" in scope_set:
        from llmctl.rag import _SHARED_SPACE_MAX_FILE_BYTES, _SHARED_SPACE_TEXT_EXTS
        from llmctl.users import list_user_shared_spaces_for_config

        target_node = sync_node_ref.strip().lower()
        budget_bytes = 2 * 1024 * 1024
        used_bytes = 0
        for sp in list_user_shared_spaces_for_config(config):
            if target_node and sp.node_ids:
                allowed_nodes = {n.strip().lower() for n in sp.node_ids if n.strip()}
                if target_node not in allowed_nodes:
                    continue
            loc = (sp.location or "").strip()
            if not loc:
                continue
            sp_root = Path(loc).expanduser()
            if not sp_root.is_dir():
                continue
            real_sp_root = os.path.normpath(os.path.realpath(str(sp_root)))
            sp_prefix = real_sp_root + os.sep
            for fp in sorted(sp_root.rglob("*")):
                if used_bytes >= budget_bytes:
                    break
                if not fp.is_file() or fp.suffix.lower() not in _SHARED_SPACE_TEXT_EXTS:
                    continue
                real_fp = os.path.normpath(os.path.realpath(str(fp)))
                if not real_fp.startswith(sp_prefix):
                    continue
                try:
                    fsize = fp.stat().st_size
                    if fsize > _SHARED_SPACE_MAX_FILE_BYTES or used_bytes + fsize > budget_bytes:
                        continue
                    txt = fp.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                used_bytes += fsize
                shared_space_files_payload.append(
                    {
                        "space_id": sp.id,
                        "space_name": sp.name,
                        "rel_path": fp.relative_to(sp_root).as_posix(),
                        "content": txt,
                    }
                )

    manifest = {
        "format": "llmctl-user-export-v1",
        "llmctl_version": __version__,
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "secrets_redacted": not include_secrets,
        "scopes": sorted(scope_set) if scope_set is not None else ["all"],
        "counts": {
            **inventory["counts"],
            "project_files": len(project_files),
            "skills": len(skills_payload),
            "shared_space_files": len(shared_space_files_payload),
        },
    }

    tombstones_payload = load_tombstones(config)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        entries: dict[str, object] = {
            "manifest.json": manifest,
            "projects.json": projects,
            "project_files.json": project_files,
            "conversations.json": conversations,
            "cli_chats.json": cli_chats,
            "research_reports.json": reports,
            "benchmarks.json": benchmarks,
            "user_memory.json": memory_data,
            "schedules.json": schedules_payload,
            "mcp_servers.json": mcps_payload,
            "slash_commands.json": slash_payload,
            "skills.json": skills_payload,
            "rag_config.json": rag_config_payload,
            "shared_space_files.json": shared_space_files_payload,
            "tombstones.json": tombstones_payload,
        }
        if central_global_schedules is not None:
            entries["global_schedules.json"] = list(central_global_schedules)
        for name, data in entries.items():
            zf.writestr(name, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return buf.getvalue()


def export_full_central_backup_zip(
    base_config: AppConfig,
    *,
    include_secrets: bool = False,
) -> bytes:
    """Create a complete central-server backup ZIP containing all users, global tasks & models."""
    from llmctl.users import config_for_user, list_users

    users = list_users(base_config)
    global_tasks = [
        {
            **t.to_dict(),
            "runs": [
                r.to_dict()
                for r in list_scheduled_runs(base_config, t.id, limit=500, is_global=True)
            ],
        }
        for t in list_scheduled_tasks(base_config, is_global=True)
    ]
    manifest = {
        "format": "llmctl-central-backup-v1",
        "llmctl_version": __version__,
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "secrets_redacted": not include_secrets,
        "users_count": len(users),
        "global_schedules_count": len(global_tasks),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        zf.writestr(
            "users.json",
            json.dumps([u.to_dict() for u in users], indent=2, ensure_ascii=False) + "\n",
        )
        zf.writestr(
            "global_schedules.json",
            json.dumps(global_tasks, indent=2, ensure_ascii=False) + "\n",
        )
        if base_config.models_ini.is_file():
            with contextlib.suppress(OSError):
                zf.writestr(
                    "models.ini",
                    base_config.models_ini.read_text(encoding="utf-8", errors="replace"),
                )
        for usr in users:
            u_cfg = config_for_user(base_config, usr.id)
            u_zip = export_user_data_zip(u_cfg, include_secrets=include_secrets)
            zf.writestr(f"users/{usr.id}/export.zip", u_zip)
    return buf.getvalue()


def import_user_data_zip(
    config: AppConfig,
    raw_zip: bytes,
    *,
    reindex_rag: bool = True,
    apply_tombstones: bool = False,
    allow_stdio_mcp: bool | None = None,
) -> dict[str, int]:
    """Restore projects, conversations, user memory, and schedules from an exported ZIP."""
    if len(raw_zip) > MAX_IMPORT_ZIP_BYTES:
        raise ValueError("El archivo de copia de seguridad supera el límite de 50 MiB.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_zip), mode="r")
    except zipfile.BadZipFile as exc:
        raise ValueError("Archivo ZIP inválido o corrupto.") from exc

    imported = {
        "projects": 0,
        "project_files": 0,
        "conversations": 0,
        "research_reports": 0,
        "memory_facts": 0,
        "schedules": 0,
        "slash_commands": 0,
        "skills": 0,
        "mcp_servers": 0,
        "shared_space_files": 0,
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

        # 0. Sync tombstones & read-only central global tasks (when syncing central <-> node)
        active_tombstones: dict[str, dict[str, str]] = {cat: {} for cat in TOMBSTONE_CATEGORIES}
        if apply_tombstones:
            raw_tombs = _read_json("tombstones.json")
            active_tombstones = merge_tombstones(
                config, raw_tombs if isinstance(raw_tombs, dict) else None
            )
            for dead_cid in active_tombstones["conversations"]:
                delete_web_conversation(config, dead_cid)
            for dead_pid in active_tombstones["projects"]:
                delete_project(config, dead_pid)
            dead_mem_keys = set(active_tombstones["memory_facts"])
            if dead_mem_keys:
                cur_mem = load_user_memory(config)
                for f_obj in list(cur_mem.facts):
                    if f_obj.text.strip().lower() in dead_mem_keys:
                        delete_user_fact(config, f_obj.id)
            dead_sched_keys = set(active_tombstones["schedules"])
            if dead_sched_keys:
                for t_obj in list_scheduled_tasks(config):
                    if t_obj.title.strip().lower() in dead_sched_keys:
                        delete_scheduled_task(config, t_obj.id)
            raw_global_scheds = _read_json("global_schedules.json")
            if isinstance(raw_global_scheds, list):
                g_cache = synced_central_global_schedules_path(config)
                g_cache.parent.mkdir(parents=True, exist_ok=True)
                with contextlib.suppress(OSError):
                    g_cache.write_text(
                        json.dumps(raw_global_scheds, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8",
                    )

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
                if apply_tombstones and old_id and old_id in active_tombstones["projects"]:
                    continue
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

        # 1b. Project Files (idempotent by filename + char_count inside existing mapped project)
        valid_project_ids = {p.id for p in list_projects(config)}
        raw_pfiles = _read_json("project_files.json")
        if isinstance(raw_pfiles, list):
            existing_pfile_sigs: dict[str, set[tuple[str, int]]] = {}
            for pf in raw_pfiles:
                if not isinstance(pf, dict):
                    continue
                raw_pid = str(pf.get("project_id") or "").strip()
                mapped_pid = proj_id_map.get(raw_pid, raw_pid)
                fname = str(pf.get("filename") or "").strip()
                content = str(pf.get("content") or "")
                if (
                    not mapped_pid
                    or mapped_pid not in valid_project_ids
                    or not fname
                    or not content
                ):
                    continue
                if mapped_pid not in existing_pfile_sigs:
                    existing_pfile_sigs[mapped_pid] = {
                        (ef.filename.lower(), ef.char_count)
                        for ef in list_project_files(config, mapped_pid, include_content=False)
                    }
                sig = (fname.lower(), len(content))
                if sig in existing_pfile_sigs[mapped_pid]:
                    continue
                saved_pf = add_project_file(
                    config,
                    mapped_pid,
                    filename=fname,
                    content=content,
                    size_bytes=int(pf.get("size_bytes") or len(content.encode("utf-8"))),
                )
                if saved_pf is not None:
                    imported["project_files"] += 1
                    existing_pfile_sigs[mapped_pid].add(sig)

        # 2. Conversations (preserve original timestamps & never overwrite newer versions)
        raw_convs = _read_json("conversations.json")
        if isinstance(raw_convs, list):
            existing_convs = {
                ec.id: ec for ec in list_web_conversations(config, limit=10_000, project_id=None)
            }
            for c in raw_convs:
                if not isinstance(c, dict):
                    continue
                msgs = c.get("messages")
                if not isinstance(msgs, list) or not msgs:
                    continue
                cid = str(c.get("id") or "").strip()
                if apply_tombstones and cid and cid in active_tombstones["conversations"]:
                    continue
                inc_created = str(c.get("created_at") or "").strip()
                inc_updated = str(c.get("updated_at") or "").strip()
                if cid and cid in existing_convs:
                    cur_c = existing_convs[cid]
                    if cur_c.updated_at and inc_updated:
                        if inc_updated < cur_c.updated_at:
                            continue
                        if inc_updated == cur_c.updated_at and len(msgs) <= len(cur_c.messages):
                            continue
                    elif len(msgs) <= len(cur_c.messages):
                        continue
                raw_pid = str(c.get("project_id") or "").strip()
                mapped_pid = proj_id_map.get(raw_pid, "") if raw_pid else ""
                if mapped_pid and mapped_pid not in valid_project_ids:
                    mapped_pid = ""
                saved = save_web_conversation(
                    config,
                    conv_id=cid or None,
                    title=str(c.get("title") or "Conversación importada"),
                    model=str(c.get("model") or ""),
                    messages=msgs,
                    project_id=mapped_pid,
                    created_at=inc_created or None,
                    updated_at=inc_updated or None,
                )
                if saved is not None:
                    existing_convs[saved.id] = saved
                    imported["conversations"] += 1

        # 3. User Memory
        raw_mem = _read_json("user_memory.json")
        if isinstance(raw_mem, dict) and isinstance(raw_mem.get("facts"), list):
            for f in raw_mem["facts"]:
                if not isinstance(f, dict):
                    continue
                ftext = str(f.get("text") or "").strip()
                if (
                    apply_tombstones
                    and ftext
                    and ftext.lower() in active_tombstones["memory_facts"]
                ):
                    continue
                added = add_user_fact(
                    config,
                    ftext,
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
                if (
                    not title
                    or not prompt
                    or not expr
                    or title.lower() in existing_titles
                    or (apply_tombstones and title.lower() in active_tombstones["schedules"])
                ):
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
                        timeout_s=int(s.get("timeout_s") or 0),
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

        # 5b. Research Reports (idempotent by topic + report_md length)
        raw_reports = _read_json("research_reports.json")
        if isinstance(raw_reports, list):
            existing_rep_sigs = {
                (r.topic.strip().lower(), len(r.report_md or ""))
                for r in list_research_reports(config, limit=5_000)
            }
            for rep in raw_reports:
                if not isinstance(rep, dict):
                    continue
                topic = str(rep.get("topic") or "").strip()
                report_md = str(rep.get("report_md") or "")
                if not topic or not report_md:
                    continue
                rsig = (topic.lower(), len(report_md))
                if rsig in existing_rep_sigs:
                    continue
                rid = record_research_report(
                    config,
                    alias=str(rep.get("alias") or ""),
                    topic=topic,
                    depth=str(rep.get("depth") or "standard"),
                    rigor_level=int(rep.get("rigor_level") or 3),
                    provider=str(rep.get("provider") or "duckduckgo"),
                    attachments_json=json.dumps(rep.get("attachments") or [], ensure_ascii=False),
                    plan_json=json.dumps(rep.get("plan") or {}, ensure_ascii=False),
                    sources_json=json.dumps(rep.get("sources") or [], ensure_ascii=False),
                    report_md=report_md,
                    elapsed_s=float(rep.get("elapsed_s") or 0.0),
                )
                if rid is not None:
                    existing_rep_sigs.add(rsig)
                    imported["research_reports"] += 1

        # 5c. Installed Skills (safe slug-only restoration into config.skills_dir)
        raw_skills = _read_json("skills.json")
        if isinstance(raw_skills, list):
            import re as _re

            for sk in raw_skills:
                if not isinstance(sk, dict):
                    continue
                raw_name = str(sk.get("name") or "").strip()
                content = str(sk.get("content") or "")
                safe_name = _re.sub(r"[^a-zA-Z0-9._-]+", "-", raw_name).strip(".-")
                if not safe_name or not content.strip():
                    continue
                target_dir = config.skills_dir / safe_name
                target_md = target_dir / "SKILL.md"
                if target_md.is_file():
                    continue
                with contextlib.suppress(OSError):
                    target_dir.mkdir(parents=True, exist_ok=True)
                    target_md.write_text(content, encoding="utf-8")
                    imported["skills"] += 1

        # 6. MCP Servers (merge non-destructively, skip existing names/slugs)
        stdio_allowed = (
            bool(allow_stdio_mcp)
            if allow_stdio_mcp is not None
            else not (config.homelab_enabled and not config.homelab_allow_remote_stdio_mcp)
        )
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
                    if srv.transport == "stdio" and not stdio_allowed:
                        continue
                    save_mcp_server(config, srv)
                    existing_mcp_names.add(mname.lower())
                    imported["mcp_servers"] += 1
                except (ValueError, McpDuplicateError):
                    continue

        # 7. RAG Level 2 configuration (non-destructive merge)
        raw_rag_cfg = _read_json("rag_config.json")
        if isinstance(raw_rag_cfg, dict) and (
            raw_rag_cfg.get("embed_model") or raw_rag_cfg.get("embeddings_enabled")
        ):
            with contextlib.suppress(Exception):
                from llmctl.rag import save_rag_config

                save_rag_config(
                    config,
                    embed_model=str(raw_rag_cfg.get("embed_model") or ""),
                    embeddings_enabled=bool(raw_rag_cfg.get("embeddings_enabled", False)),
                )

        # 8. SharedSpace text files (strictly contained inside `<state_dir>/shared_spaces/`)
        raw_sp_files = _read_json("shared_space_files.json")
        if isinstance(raw_sp_files, list):
            spaces_root = config.state_dir / "shared_spaces"
            spaces_root.mkdir(parents=True, exist_ok=True)
            norm_root = os.path.normpath(os.path.realpath(str(spaces_root)))
            root_prefix = norm_root + os.sep
            for item in raw_sp_files:
                if not isinstance(item, dict):
                    continue
                safe_sid = re.sub(r"[^A-Za-z0-9_-]+", "_", str(item.get("space_id") or "")).strip(
                    "_"
                )
                raw_rel = str(item.get("rel_path") or "").replace("\\", "/").strip("/")
                content = str(item.get("content") or "")
                if not safe_sid or not raw_rel or not content:
                    continue
                parts = [p for p in raw_rel.split("/") if p]
                if not parts or any(p in {".", ".."} or "\x00" in p for p in parts):
                    continue
                candidate = os.path.normpath(os.path.join(norm_root, safe_sid, *parts))
                if not candidate.startswith(root_prefix):
                    continue
                try:
                    target_path = Path(candidate)
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    if (
                        not target_path.exists()
                        or target_path.read_text(encoding="utf-8", errors="replace") != content
                    ):
                        target_path.write_text(content, encoding="utf-8")
                        imported["shared_space_files"] += 1
                except OSError:
                    continue

    # Automatically refresh FTS5 RAG index when searchable content was imported/synced
    if reindex_rag and (
        imported["projects"]
        or imported["project_files"]
        or imported["conversations"]
        or imported["memory_facts"]
        or imported["shared_space_files"]
    ):
        with contextlib.suppress(Exception):
            from llmctl.rag import reindex_workspace_rag

            reindex_workspace_rag(config, compute_embeddings=False)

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
            for suffix in ("-wal", "-shm"):
                Path(f"{sched_path}{suffix}").unlink(missing_ok=True)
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
            for suffix in ("-wal", "-shm"):
                Path(f"{rag_path}{suffix}").unlink(missing_ok=True)
        from llmctl.web_sessions import clear_persistent_sessions

        clear_persistent_sessions(config)
        tombstones_path(config).unlink(missing_ok=True)
        synced_central_global_schedules_path(config).unlink(missing_ok=True)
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
