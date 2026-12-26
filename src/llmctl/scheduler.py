"""Zero-dependency scheduled tasks engine (5-field cron, SQLite store, background runner)."""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import threading
import time
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from llmctl.config import AppConfig
from llmctl.http_client import HttpError, request_json
from llmctl.i18n import tr
from llmctl.nodes import (
    InferenceNode,
    config_for_node,
    load_node_link,
    load_nodes,
    probe_node_models,
    resolve_inference_target,
)
from llmctl.notifications import dispatch_task_notifications
from llmctl.presets import list_presets
from llmctl.research import run_deep_research, strip_thinking_tags
from llmctl.schedules_store import (
    _SCHED_SCHEMA,
    DEFAULT_MAX_RUNS_PER_TASK,
    DEFAULT_SCHEDULER_CONCURRENCY,
    DEFAULT_SCHEDULER_DIRECT_LIMIT_CPU,
    DEFAULT_SCHEDULER_DIRECT_LIMIT_GPU,
    DEFAULT_SCHEDULER_MCP_TOP_K_CPU,
    DEFAULT_SCHEDULER_MCP_TOP_K_GPU,
    DEFAULT_SCHEDULER_TIMEOUT_S,
    MAX_SCHEDULER_TIMEOUT_S,
    MIN_SCHEDULER_TIMEOUT_S,
    SUGGESTED_TASK_TEMPLATES,
    VALID_OFFLINE_POLICIES,
    VALID_TASK_SCOPES,
    ScheduledRun,
    ScheduledTask,
    _connect,
    _ensure_schedules_db,
    _init_schedules_db,
    _parse_cron_field,
    _resolve_tzinfo,
    _row_to_task,
    _sanitize_task_timeout_s,
    build_schedule_expr,
    clear_all_schedules,
    clear_scheduled_runs,
    clock_settings_path,
    create_scheduled_task,
    cron_matches,
    delete_scheduled_run,
    delete_scheduled_task,
    format_clock_context,
    get_clock_settings,
    get_scheduled_task,
    global_schedules_db_path,
    list_scheduled_runs,
    list_scheduled_tasks,
    now_for_scheduler,
    reassign_scheduled_task,
    rename_node_slug_in_schedules,
    resolve_scheduler_mcp_limits,
    resolve_task_timeout_s,
    save_clock_settings,
    schedules_db_path,
    toggle_scheduled_task,
    update_scheduled_task,
    validate_cron_expression,
)
from llmctl.service.base import load_model_via_api
from llmctl.top import fetch_server_slots

__all__ = [
    "DEFAULT_MAX_RUNS_PER_TASK",
    "DEFAULT_SCHEDULER_CONCURRENCY",
    "DEFAULT_SCHEDULER_DIRECT_LIMIT_CPU",
    "DEFAULT_SCHEDULER_DIRECT_LIMIT_GPU",
    "DEFAULT_SCHEDULER_MCP_TOP_K_CPU",
    "DEFAULT_SCHEDULER_MCP_TOP_K_GPU",
    "DEFAULT_SCHEDULER_TIMEOUT_S",
    "MAX_SCHEDULER_TIMEOUT_S",
    "MIN_SCHEDULER_TIMEOUT_S",
    "SUGGESTED_TASK_TEMPLATES",
    "VALID_OFFLINE_POLICIES",
    "VALID_TASK_SCOPES",
    "_SCHED_SCHEMA",
    "ScheduledRun",
    "ScheduledTask",
    "TaskSchedulerDaemon",
    "_connect",
    "_ensure_schedules_db",
    "_init_schedules_db",
    "_parse_cron_field",
    "_resolve_tzinfo",
    "_row_to_task",
    "_sanitize_task_timeout_s",
    "build_schedule_expr",
    "clear_all_schedules",
    "clear_scheduled_runs",
    "clock_settings_path",
    "create_scheduled_task",
    "cron_matches",
    "delete_scheduled_run",
    "delete_scheduled_task",
    "detect_loaded_router_models",
    "execute_global_scheduled_task",
    "execute_scheduled_task",
    "format_clock_context",
    "get_clock_settings",
    "get_scheduled_task",
    "global_schedules_db_path",
    "list_scheduled_runs",
    "list_scheduled_tasks",
    "now_for_scheduler",
    "order_tasks_by_model",
    "reassign_scheduled_task",
    "rename_node_slug_in_schedules",
    "resolve_scheduler_mcp_limits",
    "resolve_task_timeout_s",
    "save_clock_settings",
    "schedules_db_path",
    "toggle_scheduled_task",
    "update_scheduled_task",
    "validate_cron_expression",
]


def _pick_server_fallback_model(config: AppConfig, explicit_fallback: str = "") -> str:
    """Pick a safe main-server model (explicit fallback -> loaded in VRAM -> first preset)."""
    clean_fb = explicit_fallback.strip()
    if clean_fb and clean_fb.lower() != "auto" and "@" not in clean_fb:
        return clean_fb
    loaded = sorted(detect_loaded_router_models(config))
    if loaded:
        return loaded[0]
    presets = list_presets(config.models_ini)
    return presets[0].name if presets else ""


def _is_local_chat_busy(config: AppConfig) -> bool:
    """Return True if any llama-server slot is actively processing a user chat turn."""
    try:
        slots = fetch_server_slots(config, timeout=1.0)
    except Exception:
        return False
    return any(bool(s.get("is_processing")) for s in slots if isinstance(s, dict))


def _run_single_prompt_inference(
    config: AppConfig,
    task: ScheduledTask,
    *,
    infer_cfg: AppConfig,
    infer_model: str,
    infer_node: InferenceNode | None,
    prefix_note: str = "",
) -> tuple[str, str, str]:
    """Execute one task prompt against *infer_cfg*/*infer_model* returning `(status, md, err)`."""
    status = "ok"
    output_md = ""
    err_msg = ""
    try:
        if not infer_model.strip():
            raise ValueError(
                "No hay ningún modelo disponible en el servidor ni en el nodo configurado."
            )
        if task.mode == "research":
            report = run_deep_research(
                infer_model,
                task.prompt,
                infer_cfg,
                depth=task.depth,
                rigor_level=task.rigor_level,
                stream=False,
                check_hf=False,
                ignore_capabilities=infer_node is not None,
            )
            output_md = f"{prefix_note}{report.markdown}"
        else:
            from llmctl.assistant_tools import (
                WEB_SEARCH_FN,
                build_project_and_web_tools,
                execute_builtin_assistant_tool,
            )
            from llmctl.context_budget import (
                fit_messages_to_context,
                fit_tools_to_context,
                resolve_model_ctx_size,
            )
            from llmctl.mcp_client import (
                SEARCH_TOOLS_FN_NAME,
                McpError,
                call_mcp_tool,
                execute_search_tools_call,
                load_mcp_servers,
                route_mcp_tools,
            )
            from llmctl.user_context import build_user_context_prompt

            sys_parts: list[str] = [format_clock_context(config)]
            user_ctx = build_user_context_prompt(config, query=task.prompt)
            if user_ctx:
                sys_parts.append(user_ctx)

            mcp_servers = load_mcp_servers(config)
            direct_limit, mcp_top_k = resolve_scheduler_mcp_limits(
                config, is_remote_node=infer_node is not None
            )
            sched_tools, mcp_dispatch, all_mcp_by_name, catalog_hint = route_mcp_tools(
                mcp_servers, task.prompt, direct_limit=direct_limit, top_k=mcp_top_k
            )
            if catalog_hint:
                sys_parts.append(catalog_hint)

            existing_tool_names = {
                str((t.get("function") or {}).get("name") or "")
                for t in sched_tools
                if isinstance(t, dict)
            }
            for nt in build_project_and_web_tools(project_id=""):
                n_name = str((nt.get("function") or {}).get("name") or "")
                if n_name and n_name not in existing_tool_names:
                    sched_tools.append(nt)

            sched_ctx = resolve_model_ctx_size(infer_cfg, infer_model, requester=request_json)
            sched_tools = fit_tools_to_context(sched_tools, sched_ctx)

            sched_msgs: list[dict[str, Any]] = [
                {"role": "system", "content": "\n\n".join(p for p in sys_parts if p)},
                {"role": "user", "content": task.prompt},
            ]
            sched_msgs, _ = fit_messages_to_context(
                infer_cfg,
                model=infer_model,
                messages=sched_msgs,
                tools=sched_tools or None,
                ctx_size=sched_ctx,
                requester=request_json,
            )

            raw = ""
            tools_enabled = bool(sched_tools)
            task_timeout_s = resolve_task_timeout_s(config, task)
            for _tool_round in range(5):
                if _tool_round > 0:
                    sched_msgs, _ = fit_messages_to_context(
                        infer_cfg,
                        model=infer_model,
                        messages=sched_msgs,
                        tools=sched_tools if tools_enabled else None,
                        ctx_size=sched_ctx,
                        requester=request_json,
                    )
                data: Any = None
                for ctx_retry in range(4):
                    payload: dict[str, Any] = {
                        "model": infer_model,
                        "messages": sched_msgs,
                        "stream": False,
                    }
                    if tools_enabled and sched_tools:
                        payload["tools"] = sched_tools
                        payload["tool_choice"] = "auto"
                    try:
                        data = request_json(
                            infer_cfg.chat_completions_url,
                            method="POST",
                            payload=payload,
                            token=infer_cfg.api_key,
                            timeout=task_timeout_s,
                        )
                        break
                    except HttpError as ctx_exc:
                        err_lower = str(ctx_exc).lower()
                        if tools_enabled and ctx_exc.status == 400 and "tool" in err_lower:
                            tools_enabled = False
                            continue
                        from llmctl.turn_engine import ContextOverflowController

                        ctrl = ContextOverflowController(
                            ctx_size=sched_ctx,
                            tools=sched_tools,
                            tools_enabled=tools_enabled,
                            max_retries=3,
                            retries_used=ctx_retry,
                        )
                        recovered, sched_msgs = ctrl.recover(
                            str(ctx_exc),
                            config=infer_cfg,
                            model=infer_model,
                            messages=sched_msgs,
                            requester=request_json,
                        )
                        if recovered:
                            sched_ctx = ctrl.ctx_size
                            sched_tools = ctrl.tools
                            tools_enabled = ctrl.tools_enabled
                            continue
                        raise
                choices = data.get("choices") if isinstance(data, dict) else None
                msg = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
                tcalls = msg.get("tool_calls") if isinstance(msg, dict) else None
                if tools_enabled and isinstance(tcalls, list) and tcalls:
                    sched_msgs.append(
                        {
                            "role": "assistant",
                            "content": str(msg.get("content") or ""),
                            "tool_calls": tcalls,
                        }
                    )
                    for tc in tcalls:
                        if not isinstance(tc, dict):
                            continue
                        tc_id = str(tc.get("id") or "call_1")
                        fn = tc.get("function") or {}
                        fn_name = str(fn.get("name") or "")
                        raw_args = fn.get("arguments") or "{}"
                        try:
                            parsed_args = (
                                json.loads(raw_args)
                                if isinstance(raw_args, str)
                                else dict(raw_args)
                            )
                        except (json.JSONDecodeError, TypeError, ValueError):
                            parsed_args = {}
                        if fn_name == WEB_SEARCH_FN:
                            tool_out = execute_builtin_assistant_tool(
                                config, fn_name, parsed_args, default_model=infer_model
                            )
                        elif fn_name == SEARCH_TOOLS_FN_NAME:
                            tool_out = execute_search_tools_call(
                                str(parsed_args.get("query") or ""),
                                all_mcp_by_name,
                                sched_tools,
                                limit=int(parsed_args.get("limit") or 8),
                            )
                        else:
                            target = mcp_dispatch.get(fn_name)
                            if target is None:
                                tool_out = f"Error: herramienta '{fn_name}' no disponible."
                            else:
                                srv_obj, real_tool = target
                                try:
                                    tool_out = call_mcp_tool(srv_obj, real_tool, parsed_args)
                                except McpError as exc:
                                    tool_out = f"Error MCP ({srv_obj.name}): {exc}"
                        from llmctl.turn_engine import clip_tool_result

                        sched_msgs.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc_id,
                                "content": clip_tool_result(str(tool_out), ctx_size=sched_ctx),
                            }
                        )
                    continue
                raw = str(msg.get("content") or "") if isinstance(msg, dict) else ""
                break
            cleaned_out, _ = strip_thinking_tags(raw)
            output_md = f"{prefix_note}{cleaned_out}"
    except Exception as exc:
        from llmctl.troubleshoot import simplify_error_message

        status = "error"
        err_msg = simplify_error_message(str(exc))
        output_md = f"**Error ejecutando tarea:** {err_msg}"
    return status, output_md, err_msg


def _collect_all_enabled_central_nodes(
    base_config: AppConfig,
) -> list[tuple[str, str, AppConfig, InferenceNode]]:
    """Return `(owner_uid, owner_display, owner_cfg, node)` for all enabled nodes across users."""
    from llmctl.users import config_for_user, list_users

    entries: list[tuple[str, str, AppConfig, InferenceNode]] = []
    seen_ids: set[str] = set()
    for usr in list_users(base_config):
        ucfg = config_for_user(base_config, usr.id)
        for node in load_nodes(ucfg):
            if not node.enabled or node.id in seen_ids:
                continue
            seen_ids.add(node.id)
            entries.append((usr.id, usr.display_name or usr.username, ucfg, node))
    return entries


def _pick_node_model(
    task_model: str, node_models: Sequence[str], fallback_models: Sequence[str]
) -> str:
    """Resolve the best model alias on a child node for a global scheduled task."""
    avail = [m.strip() for m in (node_models or fallback_models) if m and m.strip()]
    req = task_model.strip()
    if req and req.lower() != "auto":
        base_req = req.split("@", 1)[0].strip()
        if base_req in avail:
            return base_req
    return avail[0] if avail else ""


def evaluate_stop_condition(
    config: AppConfig,
    model: str,
    stop_condition: str,
    output_md: str,
    *,
    requester: Any = request_json,
) -> tuple[bool, str]:
    """Evaluate a scheduled task's stop condition against its output.

    Supports deterministic prefixes (`contains:<text>`, `regex:<pattern>`) as well as
    natural-language conditions evaluated via a lightweight JSON verdict from the model.
    """
    cond = (stop_condition or "").strip()
    if not cond or not output_md:
        return False, ""

    low = cond.lower()
    if low.startswith("contains:"):
        needle = cond.split(":", 1)[1].strip()
        if needle and needle.lower() in output_md.lower():
            return True, tr(
                f"Condición cumplida: la salida contiene «{needle}».",
                f"Stop condition met: output contains '{needle}'.",
            )
        return False, ""

    if low.startswith("regex:"):
        pattern = cond.split(":", 1)[1].strip()
        if not pattern:
            return False, ""
        try:
            if re.search(pattern, output_md, flags=re.IGNORECASE):
                return True, tr(
                    f"Condición cumplida: coincidencia con /{pattern}/.",
                    f"Stop condition met: matched /{pattern}/.",
                )
        except re.error:
            return False, ""
        return False, ""

    if not model.strip():
        return False, ""

    eval_payload = {
        "model": model.strip(),
        "temperature": 0.0,
        "max_tokens": 140,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Evalúa si el resultado de una tarea programada cumple la condición de parada "
                    "indicada por el usuario. Responde ÚNICAMENTE con JSON válido en una línea: "
                    '{"stop": true|false, "reason": "motivo breve"}.'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Condición de parada:\n{cond}\n\nResultado de la tarea:\n{output_md[:4000]}"
                ),
            },
        ],
    }
    try:
        resp = requester(
            config.chat_completions_url,
            method="POST",
            payload=eval_payload,
            token=config.api_key,
            timeout=45.0,
        )
        choices = resp.get("choices") if isinstance(resp, dict) else None
        raw_content = ""
        if isinstance(choices, list) and choices:
            msg = choices[0].get("message") if isinstance(choices[0], dict) else None
            if isinstance(msg, dict):
                raw_content = str(msg.get("content") or "").strip()
        if not raw_content:
            return False, ""
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content, flags=re.I | re.S).strip()
        m_obj = re.search(r"\{.*\}", cleaned, flags=re.S)
        parsed = json.loads(m_obj.group(0) if m_obj else cleaned)
        if isinstance(parsed, dict) and parsed.get("stop") is True:
            reason = str(parsed.get("reason") or cond).strip()[:240]
            return True, reason
    except Exception:
        return False, ""
    return False, ""


def _execute_multi_user_scheduled_task(
    base_config: AppConfig,
    task: ScheduledTask,
    *,
    notify: bool = True,
    wait_for_idle_s: float = 0.0,
) -> ScheduledRun:
    """Execute a `scope='users'` task once and deliver results & notifications to all recipients."""
    from llmctl.users import config_for_user, resolve_recipient_user_ids

    t0 = time.monotonic()
    ran_at = now_for_scheduler(base_config).strftime("%Y-%m-%d %H:%M")
    recipients = resolve_recipient_user_ids(base_config, task.target_users, task.target_teams)

    with _connect(_ensure_schedules_db(base_config, is_global=True)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET last_status = 'running', last_error = '' WHERE id = ?",
            (task.id,),
        )

    infer_cfg, infer_model, infer_node = resolve_inference_target(base_config, task.model)
    if infer_node is None:
        if wait_for_idle_s > 0:
            deadline = time.monotonic() + wait_for_idle_s
            while _is_local_chat_busy(base_config) and time.monotonic() < deadline:
                time.sleep(min(2.0, max(0.2, deadline - time.monotonic())))
        if not infer_model.strip() or infer_model.strip().lower() == "auto":
            infer_model = _pick_server_fallback_model(base_config, task.fallback_model)

    status, output_md, err_msg = _run_single_prompt_inference(
        base_config,
        task,
        infer_cfg=infer_cfg,
        infer_model=infer_model,
        infer_node=infer_node,
    )

    stop_reason = ""
    auto_disabled = False
    if status == "ok" and task.stop_condition.strip():
        stopped, reason = evaluate_stop_condition(
            infer_cfg, infer_model, task.stop_condition, output_md
        )
        if stopped:
            auto_disabled = True
            stop_reason = reason
            status = "stopped_by_condition"
            output_md = (
                f"{output_md}\n\n---\n> 🛑 **Tarea detenida automáticamente:** {stop_reason}"
            )

    recip_note = (
        f"> 👥 **Enviada a {len(recipients)} usuario(s):** {', '.join(recipients)}\n\n"
        if recipients
        else ""
    )
    final_md = recip_note + output_md
    elapsed = round(max(0.01, time.monotonic() - t0), 2)
    keep_runs = max(1, int(task.max_runs or DEFAULT_MAX_RUNS_PER_TASK))

    with _connect(_ensure_schedules_db(base_config, is_global=True)) as conn:
        if auto_disabled:
            conn.execute(
                "UPDATE scheduled_tasks SET enabled = 0, last_run_at = ?, last_status = ?, "
                "last_error = ?, stop_triggered_reason = ? WHERE id = ?",
                (ran_at, status, err_msg, stop_reason, task.id),
            )
        else:
            conn.execute(
                "UPDATE scheduled_tasks SET last_run_at = ?, last_status = ?, last_error = ? "
                "WHERE id = ?",
                (ran_at, status, err_msg, task.id),
            )
        cur = conn.execute(
            "INSERT INTO scheduled_runs (task_id, ran_at, status, output_md, elapsed_s) "
            "VALUES (?, ?, ?, ?, ?)",
            (task.id, ran_at, status, final_md, elapsed),
        )
        run_id = int(cur.lastrowid or 0)
        conn.execute(
            "DELETE FROM scheduled_runs WHERE task_id = ? AND id NOT IN ("
            "SELECT id FROM scheduled_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?"
            ")",
            (task.id, task.id, keep_runs),
        )

    run_obj = ScheduledRun(
        id=run_id,
        task_id=task.id,
        ran_at=ran_at,
        status=status,
        output_md=final_md,
        elapsed_s=elapsed,
    )
    if notify:
        for uid in recipients:
            ucfg = config_for_user(base_config, uid)
            with contextlib.suppress(Exception):
                dispatch_task_notifications(
                    ucfg,
                    task_id=task.id,
                    title=f"[Equipo] {task.title}",
                    output_md=final_md,
                    status="ok" if status == "stopped_by_condition" else status,
                    ran_at=ran_at,
                    user_id=uid,
                )
    return run_obj


def execute_global_scheduled_task(
    base_config: AppConfig,
    task_id: int,
    *,
    notify: bool = True,
    wait_for_idle_s: float = 0.0,
) -> ScheduledRun:
    """Run a central-server task (`global` across all nodes, or `users` fan-out to recipients)."""
    from llmctl.users import config_for_user, list_users

    task = get_scheduled_task(base_config, task_id, is_global=True)
    if task is None:
        raise KeyError(f"Tarea global #{task_id} no encontrada.")

    if task.scope == "users":
        return _execute_multi_user_scheduled_task(
            base_config, task, notify=notify, wait_for_idle_s=wait_for_idle_s
        )

    t0 = time.monotonic()
    ran_at = now_for_scheduler(base_config).strftime("%Y-%m-%d %H:%M")
    policy = task.offline_policy if task.offline_policy in VALID_OFFLINE_POLICIES else "fallback"

    with _connect(_ensure_schedules_db(base_config, is_global=True)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET last_status = 'running', last_error = '' WHERE id = ?",
            (task.id,),
        )

    child_nodes = _collect_all_enabled_central_nodes(base_config)
    sections: list[str] = []
    errors: list[str] = []
    ok_count = 0
    total_targets = 0
    deferred_count = 0
    skipped_count = 0

    # 1. Execute on central server itself when it has a local model or no child nodes exist
    central_req_model = task.model.strip()
    if "@" in central_req_model or not central_req_model or central_req_model.lower() == "auto":
        central_model = _pick_server_fallback_model(base_config, task.fallback_model)
    else:
        central_model = central_req_model

    if central_model or not child_nodes:
        total_targets += 1
        if wait_for_idle_s > 0:
            deadline = time.monotonic() + wait_for_idle_s
            while _is_local_chat_busy(base_config) and time.monotonic() < deadline:
                time.sleep(min(2.0, max(0.2, deadline - time.monotonic())))
        c_status, c_md, c_err = _run_single_prompt_inference(
            base_config,
            task,
            infer_cfg=base_config,
            infer_model=central_model,
            infer_node=None,
        )
        if c_status == "ok":
            ok_count += 1
            sections.append(f"### Servidor central (`{central_model}`)\n\n{c_md}")
        else:
            errors.append(f"Servidor central: {c_err}")
            sections.append(f"### Servidor central\n\n{c_md}")

    # 2. Execute across every enabled registered child node
    for _owner_uid, owner_display, owner_cfg, node in child_nodes:
        total_targets += 1
        node_label = f"Nodo @{node.slug} ({owner_display})"
        node_ok, probed_models, _node_err = probe_node_models(node, timeout=2.0)
        if not node_ok:
            if policy == "defer":
                deferred_count += 1
                sections.append(
                    f"### {node_label}\n\n"
                    "⏳ En espera: nodo apagado; se reintentará al volver online."
                )
                continue
            if policy == "skip":
                skipped_count += 1
                sections.append(
                    f"### {node_label}\n\n⏭️ Omitido: el nodo estaba apagado a las {ran_at}."
                )
                continue
            fb_model = _pick_server_fallback_model(base_config, task.fallback_model)
            if fb_model:
                fb_note = (
                    f"> ⚡ Nodo «{node.name}» apagado — respaldo en servidor (`{fb_model}`).\n\n"
                )
                n_status, n_md, n_err = _run_single_prompt_inference(
                    owner_cfg,
                    task,
                    infer_cfg=base_config,
                    infer_model=fb_model,
                    infer_node=None,
                    prefix_note=fb_note,
                )
                if n_status == "ok":
                    ok_count += 1
                else:
                    errors.append(f"{node_label}: {n_err}")
                sections.append(f"### {node_label}\n\n{n_md}")
            else:
                errors.append(f"{node_label}: nodo apagado y sin modelo de respaldo.")
                sections.append(
                    f"### {node_label}\n\n**Error:** nodo apagado y sin modelo de respaldo."
                )
            continue

        node_model = _pick_node_model(task.model, probed_models, node.cached_models)
        if not node_model:
            errors.append(f"{node_label}: sin modelos disponibles.")
            sections.append(f"### {node_label}\n\n**Error:** sin modelos disponibles en el nodo.")
            continue

        n_status, n_md, n_err = _run_single_prompt_inference(
            owner_cfg,
            task,
            infer_cfg=config_for_node(owner_cfg, node),
            infer_model=node_model,
            infer_node=node,
        )
        if n_status == "ok":
            ok_count += 1
            sections.append(f"### {node_label} (`{node_model}@{node.slug}`)\n\n{n_md}")
        else:
            errors.append(f"{node_label}: {n_err}")
            sections.append(f"### {node_label}\n\n{n_md}")

    if ok_count > 0:
        status = "ok"
    elif deferred_count > 0 and not errors:
        status = "waiting_node"
    elif skipped_count > 0 and not errors:
        status = "skipped"
    else:
        status = "error"

    err_msg = " · ".join(errors)[:500]
    summary_header = (
        f"> 🌐 **Ejecución global (todos los nodos):** {ok_count}/{total_targets} completados\n\n"
    )
    output_md = summary_header + "\n\n---\n\n".join(sections)

    stop_reason = ""
    auto_disabled = False
    if status == "ok" and task.stop_condition.strip():
        stopped, reason = evaluate_stop_condition(
            base_config, central_model, task.stop_condition, output_md
        )
        if stopped:
            auto_disabled = True
            stop_reason = reason
            status = "stopped_by_condition"
            output_md = (
                f"{output_md}\n\n---\n> 🛑 **Tarea detenida automáticamente:** {stop_reason}"
            )

    elapsed = round(max(0.01, time.monotonic() - t0), 2)
    keep_runs = max(1, int(task.max_runs or DEFAULT_MAX_RUNS_PER_TASK))
    with _connect(_ensure_schedules_db(base_config, is_global=True)) as conn:
        if auto_disabled:
            conn.execute(
                "UPDATE scheduled_tasks SET enabled = 0, last_run_at = ?, last_status = ?, "
                "last_error = ?, stop_triggered_reason = ? WHERE id = ?",
                (ran_at, status, err_msg, stop_reason, task.id),
            )
        else:
            conn.execute(
                "UPDATE scheduled_tasks SET last_run_at = ?, last_status = ?, last_error = ? "
                "WHERE id = ?",
                (ran_at, status, err_msg, task.id),
            )
        cur = conn.execute(
            "INSERT INTO scheduled_runs (task_id, ran_at, status, output_md, elapsed_s) "
            "VALUES (?, ?, ?, ?, ?)",
            (task.id, ran_at, status, output_md, elapsed),
        )
        run_id = int(cur.lastrowid or 0)
        conn.execute(
            "DELETE FROM scheduled_runs WHERE task_id = ? AND id NOT IN ("
            "SELECT id FROM scheduled_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?"
            ")",
            (task.id, task.id, keep_runs),
        )
    run_obj = ScheduledRun(
        id=run_id,
        task_id=task.id,
        ran_at=ran_at,
        status=status,
        output_md=output_md,
        elapsed_s=elapsed,
    )
    if notify:
        for usr in list_users(base_config):
            ucfg = config_for_user(base_config, usr.id)
            with contextlib.suppress(Exception):
                dispatch_task_notifications(
                    ucfg,
                    task_id=task.id,
                    title=f"[Global] {task.title}",
                    output_md=output_md,
                    status=status,
                    ran_at=ran_at,
                    user_id=usr.id,
                )
    return run_obj


def execute_scheduled_task(
    config: AppConfig,
    task_id: int,
    *,
    notify: bool = True,
    wait_for_idle_s: float = 0.0,
) -> ScheduledRun:
    """Run one user-scoped scheduled task with chat-safe VRAM protection & offline resilience."""
    task = get_scheduled_task(config, task_id)
    if task is None:
        raise KeyError(f"Tarea programada #{task_id} no encontrada.")

    t0 = time.monotonic()
    ran_at = now_for_scheduler(config).strftime("%Y-%m-%d %H:%M")

    infer_cfg, infer_model, infer_node = resolve_inference_target(config, task.model)
    prefix_note = ""
    policy = task.offline_policy if task.offline_policy in VALID_OFFLINE_POLICIES else "fallback"

    # 1. Offline hybrid node resilience: probe before failing or disrupting anything
    if infer_node is not None:
        node_ok, _node_models, _node_err = probe_node_models(infer_node, timeout=2.0)
        if not node_ok:
            if policy == "defer":
                msg = (
                    f"Esperando a que el nodo «{infer_node.name}» vuelva a estar online "
                    "para ejecutar esta tarea."
                )
                with _connect(_ensure_schedules_db(config)) as conn:
                    conn.execute(
                        "UPDATE scheduled_tasks SET last_status = 'waiting_node', "
                        "last_error = ? WHERE id = ?",
                        (msg, task.id),
                    )
                return ScheduledRun(
                    id=0,
                    task_id=task.id,
                    ran_at=ran_at,
                    status="waiting_node",
                    output_md=msg,
                    elapsed_s=0.0,
                )
            if policy == "skip":
                skip_md = (
                    f"⏭️ Tarea omitida: el nodo «{infer_node.name}» estaba apagado a las {ran_at}."
                )
                keep_runs = max(1, int(task.max_runs or DEFAULT_MAX_RUNS_PER_TASK))
                with _connect(_ensure_schedules_db(config)) as conn:
                    conn.execute(
                        "UPDATE scheduled_tasks SET last_run_at = ?, last_status = 'skipped', "
                        "last_error = '' WHERE id = ?",
                        (ran_at, task.id),
                    )
                    cur = conn.execute(
                        "INSERT INTO scheduled_runs "
                        "(task_id, ran_at, status, output_md, elapsed_s) "
                        "VALUES (?, ?, 'skipped', ?, 0.0)",
                        (task.id, ran_at, skip_md),
                    )
                    run_id = int(cur.lastrowid or 0)
                    conn.execute(
                        "DELETE FROM scheduled_runs WHERE task_id = ? AND id NOT IN ("
                        "SELECT id FROM scheduled_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?"
                        ")",
                        (task.id, task.id, keep_runs),
                    )
                return ScheduledRun(
                    id=run_id,
                    task_id=task.id,
                    ran_at=ran_at,
                    status="skipped",
                    output_md=skip_md,
                    elapsed_s=0.0,
                )
            # Default: fallback to main server model
            fb_model = _pick_server_fallback_model(config, task.fallback_model)
            if fb_model:
                prefix_note = (
                    f"> ⚡ Nodo «{infer_node.name}» apagado — ejecutado con respaldo en el "
                    f"servidor (`{fb_model}`).\n\n"
                )
                infer_cfg = config
                infer_model = fb_model
                infer_node = None

    # 2. Local server protection: never interrupt an active chat & support Auto/VRAM restore
    restore_prev_model = ""
    if infer_node is None:
        if wait_for_idle_s > 0:
            deadline = time.monotonic() + wait_for_idle_s
            while _is_local_chat_busy(config) and time.monotonic() < deadline:
                time.sleep(min(2.0, max(0.2, deadline - time.monotonic())))
        if not infer_model.strip() or infer_model.strip().lower() == "auto":
            infer_model = _pick_server_fallback_model(config, task.fallback_model)
        pre_loaded = detect_loaded_router_models(config)
        if pre_loaded and infer_model and infer_model not in pre_loaded and config.models_max <= 1:
            restore_prev_model = sorted(pre_loaded)[0]
        # Safety-first: if >1 model is loaded and RAM/VRAM spikes, unload idle models first
        with contextlib.suppress(Exception):
            from llmctl.web_models import enforce_memory_safety_before_run

            safety = enforce_memory_safety_before_run(config, infer_model)
            if safety.get("reason"):
                prefix_note += f"> 🛡️ {safety['reason']}\n\n"

    with _connect(_ensure_schedules_db(config)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET last_status = 'running', last_error = '' WHERE id = ?",
            (task.id,),
        )

    try:
        status, output_md, err_msg = _run_single_prompt_inference(
            config,
            task,
            infer_cfg=infer_cfg,
            infer_model=infer_model,
            infer_node=infer_node,
            prefix_note=prefix_note,
        )
    finally:
        # Restore user's previously loaded VRAM model if this task evicted it
        if restore_prev_model and not _is_local_chat_busy(config):
            with contextlib.suppress(Exception):
                post_loaded = detect_loaded_router_models(config)
                if restore_prev_model not in post_loaded:
                    load_model_via_api(config, restore_prev_model)

    stop_reason = ""
    auto_disabled = False
    if status == "ok" and task.stop_condition.strip():
        stopped, reason = evaluate_stop_condition(
            infer_cfg, infer_model, task.stop_condition, output_md
        )
        if stopped:
            auto_disabled = True
            stop_reason = reason
            status = "stopped_by_condition"
            output_md = (
                f"{output_md}\n\n---\n> 🛑 **Tarea detenida automáticamente:** {stop_reason}"
            )

    elapsed = round(max(0.01, time.monotonic() - t0), 2)
    keep_runs = max(1, int(task.max_runs or DEFAULT_MAX_RUNS_PER_TASK))
    with _connect(_ensure_schedules_db(config)) as conn:
        if auto_disabled:
            conn.execute(
                "UPDATE scheduled_tasks SET enabled = 0, last_run_at = ?, last_status = ?, "
                "last_error = ?, stop_triggered_reason = ? WHERE id = ?",
                (ran_at, status, err_msg, stop_reason, task.id),
            )
        else:
            conn.execute(
                "UPDATE scheduled_tasks SET last_run_at = ?, last_status = ?, last_error = ? "
                "WHERE id = ?",
                (ran_at, status, err_msg, task.id),
            )
        cur = conn.execute(
            "INSERT INTO scheduled_runs (task_id, ran_at, status, output_md, elapsed_s) "
            "VALUES (?, ?, ?, ?, ?)",
            (task.id, ran_at, status, output_md, elapsed),
        )
        run_id = int(cur.lastrowid or 0)
        conn.execute(
            "DELETE FROM scheduled_runs WHERE task_id = ? AND id NOT IN ("
            "SELECT id FROM scheduled_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?"
            ")",
            (task.id, task.id, keep_runs),
        )
    run_obj = ScheduledRun(
        id=run_id,
        task_id=task.id,
        ran_at=ran_at,
        status=status,
        output_md=output_md,
        elapsed_s=elapsed,
    )
    if notify:
        with contextlib.suppress(Exception):
            dispatch_task_notifications(
                config,
                task_id=task.id,
                title=task.title,
                output_md=output_md,
                status=status,
                ran_at=ran_at,
                user_id=task.target_user or "",
            )
    return run_obj


def detect_loaded_router_models(config: AppConfig, *, timeout: float = 1.2) -> set[str]:
    """Return aliases currently loaded in llama-server VRAM (best-effort, never raises)."""
    try:
        data = request_json(config.router_models_url, token=config.api_key, timeout=timeout)
    except Exception:
        return set()
    items = data.get("data", []) if isinstance(data, dict) else []
    if not isinstance(items, list):
        return set()
    loaded: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        status_obj = item.get("status")
        st_val = (
            str(status_obj.get("value") or "").lower()
            if isinstance(status_obj, dict)
            else str(status_obj or "").lower()
        )
        if mid and st_val == "loaded":
            loaded.add(mid)
    return loaded


def order_tasks_by_model(
    tasks: Sequence[ScheduledTask],
    *,
    loaded_models: Iterable[str] = (),
) -> list[ScheduledTask]:
    """Group due tasks by `model` (VRAM-loaded models first) to avoid redundant VRAM swaps."""
    loaded_set = {m.strip() for m in loaded_models if m and m.strip()}
    groups: dict[str, list[ScheduledTask]] = {}
    for task in tasks:
        key = task.model.strip()
        groups.setdefault(key, []).append(task)
    for bucket in groups.values():
        bucket.sort(key=lambda t: t.id)
    ordered_keys = sorted(
        groups.keys(),
        key=lambda m: (0 if m in loaded_set else 1, -len(groups[m]), m.lower()),
    )
    ordered: list[ScheduledTask] = []
    for key in ordered_keys:
        ordered.extend(groups[key])
    return ordered


class TaskSchedulerDaemon:
    """Model-ordered, concurrency-bounded background scheduler started inside `llmctl web`."""

    def __init__(
        self,
        config: AppConfig,
        *,
        poll_interval_s: float = 30.0,
        max_concurrent: int = DEFAULT_SCHEDULER_CONCURRENCY,
    ) -> None:
        self.config = config
        self.poll_interval_s = poll_interval_s
        self.max_concurrent = max(1, int(max_concurrent))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ran_keys: set[tuple[str, int, str]] = set()
        self._sem = threading.Semaphore(self.max_concurrent)
        self._queue_lock = threading.Lock()
        self._pending_items: list[tuple[AppConfig, int, bool, tuple[str, int, bool]]] = []
        self._in_flight: set[tuple[str, int, bool]] = set()
        self._drain_thread: threading.Thread | None = None

    def _reset_stale_running_tasks(self) -> None:
        """Reset any tasks left stuck in `last_status = 'running'` after an unclean shutdown."""
        msg = "Reiniciada tras apagado inesperado del servidor."
        for _uid, ucfg in self._user_configs():
            with contextlib.suppress(sqlite3.Error, OSError):
                db_path = schedules_db_path(ucfg)
                if db_path.is_file():
                    with _connect(db_path) as conn:
                        conn.execute(
                            "UPDATE scheduled_tasks SET last_status = 'error', last_error = ? "
                            "WHERE last_status = 'running'",
                            (msg,),
                        )
        if self._is_central_server():
            with contextlib.suppress(sqlite3.Error, OSError):
                gdb = global_schedules_db_path(self.config)
                if gdb.is_file():
                    with _connect(gdb) as conn:
                        conn.execute(
                            "UPDATE scheduled_tasks SET last_status = 'error', last_error = ? "
                            "WHERE last_status = 'running'",
                            (msg,),
                        )

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._reset_stale_running_tasks()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="llmctl-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _is_central_server(self) -> bool:
        with contextlib.suppress(Exception):
            link = load_node_link(self.config)
            if link is not None and link.enabled:
                return False
        return True

    def _user_configs(self) -> list[tuple[str, AppConfig]]:
        """Return `(user_id, isolated_config)` for every registered user on this server."""
        from llmctl.users import config_for_user, list_users

        try:
            users = list_users(self.config)
            if users:
                return [(u.id, config_for_user(self.config, u.id)) for u in users]
        except Exception:
            pass
        return [("default", self.config)]

    def tick(self, now: datetime | None = None) -> list[int]:
        """Collect due tasks across all isolated users + central global tasks and enqueue."""
        due_entries: list[tuple[AppConfig, ScheduledTask, bool]] = []
        active_minute_keys: set[str] = set()
        for uid, ucfg in self._user_configs():
            current = now or now_for_scheduler(ucfg)
            minute_key = current.strftime("%Y-%m-%d %H:%M")
            active_minute_keys.add(minute_key)
            for task in list_scheduled_tasks(ucfg):
                if not task.enabled:
                    continue
                if task.last_status == "running" or task.last_run_at == minute_key:
                    continue
                # Resume deferred tasks automatically as soon as their target node is back online
                if task.last_status == "waiting_node":
                    _, _, target_node = resolve_inference_target(ucfg, task.model)
                    if target_node is not None:
                        node_ok, _, _ = probe_node_models(target_node, timeout=1.5)
                        if node_ok:
                            due_entries.append((ucfg, task, False))
                    continue
                sig = (uid, task.id, minute_key)
                if sig in self._ran_keys:
                    continue
                if cron_matches(task.schedule_expr, current):
                    self._ran_keys.add(sig)
                    due_entries.append((ucfg, task, False))
                    if task.schedule_expr.strip().startswith("@once "):
                        toggle_scheduled_task(ucfg, task.id, False)

        # Evaluate unassigned global central-server tasks (run across all nodes)
        if self._is_central_server():
            g_current = now or now_for_scheduler(self.config)
            g_minute_key = g_current.strftime("%Y-%m-%d %H:%M")
            active_minute_keys.add(g_minute_key)
            for gtask in list_scheduled_tasks(self.config, is_global=True):
                if not gtask.enabled:
                    continue
                if gtask.last_status == "running" or gtask.last_run_at == g_minute_key:
                    continue
                if gtask.last_status == "waiting_node":
                    nodes_all = _collect_all_enabled_central_nodes(self.config)
                    if any(probe_node_models(nd, timeout=1.5)[0] for _, _, _, nd in nodes_all):
                        due_entries.append((self.config, gtask, True))
                    continue
                gsig = ("__global__", gtask.id, g_minute_key)
                if gsig in self._ran_keys:
                    continue
                if cron_matches(gtask.schedule_expr, g_current):
                    self._ran_keys.add(gsig)
                    due_entries.append((self.config, gtask, True))
                    if gtask.schedule_expr.strip().startswith("@once "):
                        toggle_scheduled_task(self.config, gtask.id, False, is_global=True)

        if not due_entries:
            return []

        loaded = detect_loaded_router_models(self.config) if len(due_entries) > 1 else set()
        meta_by_key = {id(t): (ucfg, is_glob) for ucfg, t, is_glob in due_entries}
        ordered = order_tasks_by_model([t for _cfg, t, _g in due_entries], loaded_models=loaded)

        enqueued: list[tuple[AppConfig, int, bool, tuple[str, int, bool]]] = []
        triggered: list[int] = []
        with self._queue_lock:
            for t in ordered:
                t_cfg, is_glob = meta_by_key[id(t)]
                flight_key = (
                    "__global__" if is_glob else str(t_cfg.config_file.parent),
                    t.id,
                    is_glob,
                )
                if flight_key in self._in_flight:
                    continue
                self._in_flight.add(flight_key)
                enqueued.append((t_cfg, t.id, is_glob, flight_key))
                triggered.append(t.id)
            if enqueued:
                self._pending_items.extend(enqueued)
                if self._drain_thread is None or not self._drain_thread.is_alive():
                    self._drain_thread = threading.Thread(
                        target=self._drain_queue, name="llmctl-sched-queue", daemon=True
                    )
                    self._drain_thread.start()

        # Keep memory bounded
        if len(self._ran_keys) > 200:
            self._ran_keys = {k for k in self._ran_keys if k[2] in active_minute_keys}
        return triggered

    def _drain_queue(self) -> None:
        while not self._stop.is_set():
            with self._queue_lock:
                if not self._pending_items:
                    return
                task_cfg, task_id, is_global, flight_key = self._pending_items.pop(0)
            if self.max_concurrent == 1:
                try:
                    self._safe_run_for_config(task_cfg, task_id, is_global=is_global)
                finally:
                    with self._queue_lock:
                        self._in_flight.discard(flight_key)
            else:
                self._sem.acquire()
                threading.Thread(
                    target=self._run_and_release,
                    args=(task_cfg, task_id, is_global, flight_key),
                    daemon=True,
                ).start()

    def _run_and_release(
        self,
        task_cfg: AppConfig,
        task_id: int,
        is_global: bool = False,
        flight_key: tuple[str, int, bool] | None = None,
    ) -> None:
        try:
            self._safe_run_for_config(task_cfg, task_id, is_global=is_global)
        finally:
            if flight_key is not None:
                with self._queue_lock:
                    self._in_flight.discard(flight_key)
            self._sem.release()

    def _safe_run_for_config(
        self, task_cfg: AppConfig, task_id: int, *, is_global: bool = False
    ) -> None:
        if is_global:
            with contextlib.suppress(Exception):
                execute_global_scheduled_task(self.config, task_id, wait_for_idle_s=60.0)
            return
        if task_cfg is self.config:
            self._safe_run(task_id)
            return
        with contextlib.suppress(Exception):
            execute_scheduled_task(task_cfg, task_id, wait_for_idle_s=60.0)

    def _safe_run(self, task_id: int) -> None:
        with contextlib.suppress(Exception):
            execute_scheduled_task(self.config, task_id, wait_for_idle_s=60.0)

    def _loop(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(Exception):
                self.tick()
            self._stop.wait(self.poll_interval_s)
