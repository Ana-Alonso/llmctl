"""Domain endpoint handlers mixin (reports, schedules, MCP, research) for `LlmctlWebHandler`."""

from __future__ import annotations

import shlex
import threading
import uuid
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

from llmctl.config import (
    AppConfig,
    parse_rigor_level,
)
from llmctl.exporter import build_docx_bytes
from llmctl.http_client import (
    HttpError,
)
from llmctl.mcp_client import (
    McpDuplicateError,
    McpServerConfig,
    load_mcp_servers,
    save_mcp_server,
    test_and_discover_mcp,
)
from llmctl.nodes import (
    resolve_inference_target,
)
from llmctl.notifications import (
    publish_live_event,
)
from llmctl.research import (
    CapabilityGateError,
    ResearchPlan,
    ensure_deep_research_eligible,
    generate_research_plan,
    run_deep_research,
)
from llmctl.scheduler import (
    build_schedule_expr,
    create_scheduled_task,
)
from llmctl.troubleshoot import simplify_error_message
from llmctl.users import (
    get_user,
)
from llmctl.web_helpers import (
    is_llama_proxy_path as is_llama_proxy_path,
)
from llmctl.web_helpers import (
    resolve_managed_server_argv as resolve_managed_server_argv,
)
from llmctl.web_helpers import (
    safe_download_filename as _safe_download_filename,
)


class WebDomainHandlersMixin:
    """Domain-specific POST/PUT/download handlers extracted from `LlmctlWebHandler`."""

    if TYPE_CHECKING:
        ui_state: Any

        def _send_bytes(
            self,
            status: int,
            data: bytes,
            content_type: str,
            *,
            extra_headers: dict[str, str] | list[tuple[str, str]] | None = None,
        ) -> None: ...
        def _send_json(
            self,
            status: int,
            payload: object,
            *,
            extra_headers: dict[str, str] | list[tuple[str, str]] | None = None,
        ) -> None: ...
        def _active_user_id(self) -> str: ...
        def _user_config(self) -> AppConfig: ...
        def _require_admin(self, message: str = "") -> bool: ...
        def _client_is_loopback(self) -> bool: ...
        def _resolve_schedule_scope(
            self, *, body: dict[str, Any] | None = None, allow_explicit_unassigned: bool = False
        ) -> tuple[AppConfig, bool, str]: ...
        def _publish_user_event(self, event_name: str, **fields: Any) -> None: ...

    def _send_report_download(
        self,
        markdown_text: str,
        *,
        title: str,
        subtitle: str,
        fmt: str,
    ) -> None:
        if fmt == "docx":
            payload = build_docx_bytes(markdown_text, title=title, subtitle=subtitle)
            fname = _safe_download_filename(title, "docx")
            self._send_bytes(
                HTTPStatus.OK,
                payload,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'},
            )
            return
        payload = (markdown_text.rstrip() + "\n").encode("utf-8")
        fname = _safe_download_filename(title, "md")
        self._send_bytes(
            HTTPStatus.OK,
            payload,
            "text/markdown; charset=utf-8",
            extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    def _handle_schedule_create(self, body: dict[str, Any]) -> None:
        raw_scope = str(body.get("scope") or "").strip().lower()
        raw_target_users = (
            [str(u).strip() for u in body.get("target_users") or [] if str(u).strip()]
            if isinstance(body.get("target_users"), list)
            else []
        )
        raw_target_teams = (
            [str(t).strip() for t in body.get("target_teams") or [] if str(t).strip()]
            if isinstance(body.get("target_teams"), list)
            else []
        )
        is_multi_user = raw_scope == "users" or bool(raw_target_users or raw_target_teams)
        if is_multi_user:
            if not self._require_admin(
                "Solo un administrador puede enviar tareas a varios usuarios o equipos."
            ):
                return
            from llmctl.users import resolve_recipient_user_ids

            resolved_recips = resolve_recipient_user_ids(
                self.ui_state.config, raw_target_users, raw_target_teams
            )
            if not resolved_recips:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Selecciona al menos un usuario o equipo con miembros."},
                )
                return
            sched_cfg = self.ui_state.config
            sched_is_global = True
            sched_uid = ""
            eff_scope = "users"
        else:
            try:
                sched_cfg, sched_is_global, sched_uid = self._resolve_schedule_scope(
                    body=body, allow_explicit_unassigned=True
                )
            except PermissionError as exc:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                return
            eff_scope = "global" if sched_is_global else "user"
            resolved_recips = []
        preset = str(body.get("preset") or "daily").strip().lower()
        time_hhmm = str(body.get("time") or "09:00").strip()
        custom_cron = str(body.get("custom_cron") or "").strip()
        run_date = str(body.get("run_date") or "").strip()
        stop_condition = str(body.get("stop_condition") or "").strip()
        try:
            weekday = int(body.get("weekday", 1))
            expr, label = build_schedule_expr(
                preset,
                time_hhmm=time_hhmm,
                weekday=weekday,
                custom_cron=custom_cron,
                run_date=run_date,
            )
            raw_model = body.get("model")
            eff_model = (
                str(raw_model).strip() if raw_model is not None else self.ui_state.default_model
            )
            task = create_scheduled_task(
                sched_cfg,
                title=str(body.get("title") or ""),
                prompt=str(body.get("prompt") or ""),
                schedule_expr=expr,
                schedule_label=label,
                mode="chat",
                model=eff_model,
                rigor_level=3,
                depth="quick",
                max_runs=int(body.get("max_runs") or 50),
                offline_policy=str(body.get("offline_policy") or "fallback"),
                fallback_model=str(body.get("fallback_model") or ""),
                timeout_s=int(body.get("timeout_s") or body.get("timeout") or 0),
                scope=eff_scope,
                target_user="" if sched_is_global else sched_uid,
                stop_condition=stop_condition,
                target_users=raw_target_users if is_multi_user else [],
                target_teams=raw_target_teams if is_multi_user else [],
                is_global=sched_is_global,
            )
        except (ValueError, TypeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        if sched_is_global:
            publish_live_event("schedule_updated", task_id=task.id, scope=eff_scope)
        else:
            publish_live_event("schedule_updated", task_id=task.id, user_id=sched_uid)
        owner_u = get_user(self.ui_state.config, sched_uid) if sched_uid else None
        task_payload = {
            **task.to_dict(),
            "owner_user_id": "" if sched_is_global else sched_uid,
            "owner_display_name": (
                f"Equipo ({len(resolved_recips)} usuarios)"
                if is_multi_user
                else (
                    "Todos los nodos (Global)"
                    if sched_is_global
                    else (owner_u.display_name or owner_u.username if owner_u else sched_uid)
                )
            ),
        }
        self._send_json(HTTPStatus.CREATED, {"task": task_payload})

    def _handle_mcp_save(self, body: dict[str, Any]) -> None:
        team_id_mcp = str(body.get("team_id") or "").strip()
        if team_id_mcp:
            if not self._require_admin(
                "Solo un administrador puede añadir conectores MCP compartidos a un equipo."
            ):
                return
            try:
                from llmctl.users import config_for_team

                ucfg = config_for_team(self.ui_state.config, team_id_mcp)
            except ValueError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                return
        else:
            ucfg = self._user_config()
        raw_args = body.get("args")
        if isinstance(raw_args, str):
            try:
                parsed_args = shlex.split(raw_args)
            except ValueError:
                parsed_args = raw_args.split()
        elif isinstance(raw_args, list):
            parsed_args = [str(a) for a in raw_args]
        else:
            parsed_args = []

        raw_env = body.get("env")
        env_map = (
            {str(k): str(v) for k, v in raw_env.items() if str(k).strip()}
            if isinstance(raw_env, dict)
            else {}
        )
        raw_hdrs = body.get("headers")
        hdr_map = (
            {str(k): str(v) for k, v in raw_hdrs.items() if str(k).strip()}
            if isinstance(raw_hdrs, dict)
            else {}
        )
        srv = McpServerConfig.from_dict(
            {
                "id": body.get("id") or uuid.uuid4().hex[:10],
                "name": body.get("name") or "",
                "transport": body.get("transport") or "stdio",
                "command": body.get("command") or "",
                "args": parsed_args,
                "env": env_map,
                "url": body.get("url") or "",
                "headers": hdr_map,
                "enabled": bool(body.get("enabled", True)),
            }
        )
        if srv.transport == "stdio":
            if not self._require_admin("Solo un administrador puede añadir conectores MCP Stdio."):
                return
            if (
                self.ui_state.config.homelab_enabled
                and not self.ui_state.config.homelab_allow_remote_stdio_mcp
                and not self._client_is_loopback()
            ):
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {
                        "error": (
                            "Por seguridad, añadir conectores MCP Stdio desde clientes remotos "
                            "está desactivado en modo Homelab (usa MCP HTTP o actívalo con "
                            "llmctl config --set-homelab --allow-remote-stdio)."
                        )
                    },
                )
                return
        try:
            saved = save_mcp_server(ucfg, srv)
            if body.get("auto_connect", True):
                saved = test_and_discover_mcp(ucfg, saved.id)
        except McpDuplicateError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
            return
        except (ValueError, KeyError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._publish_user_event("mcp_updated", server_id=saved.id)
        self._send_json(HTTPStatus.CREATED, {"server": saved.to_public_dict()})

    def _handle_mcp_update(self, server_id: str, body: dict[str, Any]) -> None:
        ucfg = self._user_config()
        servers = load_mcp_servers(ucfg)
        existing = next((s for s in servers if s.id == server_id), None)
        if existing is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Servidor MCP no encontrado."})
            return

        transport = str(body.get("transport") or existing.transport).strip().lower()
        if transport not in {"stdio", "http"}:
            transport = existing.transport

        if transport == "stdio":
            if not self._require_admin("Solo un administrador puede editar conectores MCP Stdio."):
                return
            if (
                self.ui_state.config.homelab_enabled
                and not self.ui_state.config.homelab_allow_remote_stdio_mcp
                and not self._client_is_loopback()
            ):
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {
                        "error": (
                            "Por seguridad, editar conectores MCP Stdio desde clientes remotos "
                            "está desactivado en modo Homelab."
                        )
                    },
                )
                return

        raw_args = body.get("args", existing.args)
        if isinstance(raw_args, str):
            try:
                parsed_args = shlex.split(raw_args)
            except ValueError:
                parsed_args = raw_args.split()
        elif isinstance(raw_args, list):
            parsed_args = [str(a) for a in raw_args if str(a).strip()]
        else:
            parsed_args = list(existing.args)

        new_env = dict(existing.env)
        raw_env = body.get("env")
        if isinstance(raw_env, dict):
            if body.get("replace_env"):
                new_env = {str(k): str(v) for k, v in raw_env.items() if str(k).strip()}
            else:
                for k, v in raw_env.items():
                    ks = str(k).strip()
                    vs = str(v)
                    if ks and vs.strip():
                        new_env[ks] = vs

        new_hdrs = dict(existing.headers)
        raw_hdrs = body.get("headers")
        if isinstance(raw_hdrs, dict):
            if body.get("replace_headers"):
                new_hdrs = {str(k): str(v) for k, v in raw_hdrs.items() if str(k).strip()}
            else:
                for k, v in raw_hdrs.items():
                    ks = str(k).strip()
                    vs = str(v)
                    if ks and vs.strip():
                        new_hdrs[ks] = vs

        updated = McpServerConfig.from_dict(
            {
                "id": existing.id,
                "name": str(body.get("name") or existing.name).strip(),
                "transport": transport,
                "command": str(body.get("command", existing.command)).strip()
                if transport == "stdio"
                else "",
                "args": parsed_args if transport == "stdio" else [],
                "env": new_env if transport == "stdio" else {},
                "url": str(body.get("url", existing.url)).strip() if transport == "http" else "",
                "headers": new_hdrs if transport == "http" else {},
                "enabled": bool(body.get("enabled", existing.enabled)),
                "cached_tools": list(existing.cached_tools),
                "last_status": existing.last_status,
                "last_error": existing.last_error,
            }
        )
        try:
            saved = save_mcp_server(
                ucfg,
                updated,
                replace_env=bool(body.get("replace_env")),
                replace_headers=bool(body.get("replace_headers")),
            )
            if body.get("auto_connect", True):
                saved = test_and_discover_mcp(ucfg, saved.id)
        except McpDuplicateError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
            return
        except (ValueError, KeyError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._publish_user_event("mcp_updated", server_id=saved.id)
        self._send_json(HTTPStatus.OK, {"server": saved.to_public_dict()})

    def _handle_research_plan(self, body: dict[str, Any]) -> None:
        ucfg = self._user_config()
        model = str(body.get("model") or self.ui_state.default_model).strip()
        topic = str(body.get("topic") or "").strip()
        depth = str(body.get("depth") or ucfg.research_depth).strip().lower()
        rigor = parse_rigor_level(body.get("rigor_level"), default=ucfg.research_rigor)
        local_only = bool(body.get("local_only", False))
        att_ids = [str(x) for x in body.get("attachment_ids", []) if x]

        if not model:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing model"})
            return
        infer_cfg, infer_model, infer_node = resolve_inference_target(ucfg, model)
        if infer_node is None:
            try:
                ensure_deep_research_eligible(
                    infer_model, infer_cfg, ignore_capabilities=False, check_hf=False
                )
            except CapabilityGateError as exc:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {
                        "error": "capability_gate",
                        "message": str(exc),
                        "capabilities": exc.capabilities.to_dict(),
                        "eligible_models": exc.eligible_models,
                    },
                )
                return

        uid = self._active_user_id()
        attachments = self.ui_state.get_attachments(att_ids, user_id=uid)
        try:
            plan, local_sources, warnings = generate_research_plan(
                infer_model,
                topic,
                infer_cfg,
                attachments=attachments,
                depth=depth,
                rigor_level=rigor,
                local_only=local_only,
            )
        except (ValueError, HttpError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": simplify_error_message(str(exc))})
            return

        plan_id = self.ui_state.store_plan(plan, local_sources, attachments, user_id=uid)
        self._send_json(
            HTTPStatus.OK,
            {
                "plan_id": plan_id,
                "plan": plan.to_dict(),
                "local_sources": [s.to_dict() for s in local_sources],
                "warnings": warnings,
            },
        )

    def _handle_research_start(self, body: dict[str, Any]) -> None:
        ucfg = self._user_config()
        model = str(body.get("model") or self.ui_state.default_model).strip()
        plan_id = str(body.get("plan_id") or "").strip()
        plan_raw = body.get("plan")
        depth = str(body.get("depth") or ucfg.research_depth).strip().lower()
        rigor = parse_rigor_level(body.get("rigor_level"), default=ucfg.research_rigor)
        provider_name = str(body.get("provider") or ucfg.search_provider).strip().lower()
        local_only = bool(body.get("local_only", False))
        att_ids = [str(x) for x in body.get("attachment_ids", []) if x]

        if not model:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing model"})
            return
        infer_cfg, infer_model, infer_node = resolve_inference_target(ucfg, model)
        if infer_node is None:
            try:
                ensure_deep_research_eligible(
                    infer_model, infer_cfg, ignore_capabilities=False, check_hf=False
                )
            except CapabilityGateError as exc:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {
                        "error": "capability_gate",
                        "message": str(exc),
                        "capabilities": exc.capabilities.to_dict(),
                        "eligible_models": exc.eligible_models,
                    },
                )
                return

        uid = self._active_user_id()
        stored = self.ui_state.get_plan(plan_id, user_id=uid) if plan_id else None
        if isinstance(plan_raw, dict):
            approved_plan = ResearchPlan.from_dict(plan_raw)
        elif stored is not None:
            approved_plan = stored[0]
        else:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing research plan"})
            return

        prepared_local = stored[1] if stored is not None else None
        attachments = (
            stored[2] if stored is not None else self.ui_state.get_attachments(att_ids, user_id=uid)
        )
        job = self.ui_state.create_job(user_id=uid)

        def _worker() -> None:
            try:
                report = run_deep_research(
                    infer_model,
                    approved_plan.topic,
                    infer_cfg,
                    attachments=attachments,
                    approved_plan=approved_plan,
                    prepared_local_sources=prepared_local,
                    depth=depth,
                    rigor_level=rigor,
                    provider_name=provider_name,
                    local_only=local_only,
                    ignore_capabilities=infer_node is not None,
                    check_hf=False,
                    stream=True,
                    on_event=lambda ev: job.push("progress", ev.to_dict()),
                    on_token=lambda tok: job.push("token", {"text": tok}),
                    on_thinking=lambda th: job.push("thinking", {"text": th}),
                    cancel_event=job.cancel_event,
                )
                job.report = report
                if not job.cancel_event.is_set():
                    job.push("done", report.to_dict())
                    publish_live_event(
                        "history_updated",
                        user_id=uid,
                        report_id=getattr(report, "history_id", None),
                    )
            except Exception as exc:
                clean_err = simplify_error_message(str(exc))
                job.error = clean_err
                if job.cancel_event.is_set():
                    job.push("cancelled", {"message": "Investigación cancelada por el usuario."})
                else:
                    job.push("error", {"message": clean_err})
            finally:
                job.finish()

        threading.Thread(target=_worker, daemon=True).start()
        self._send_json(HTTPStatus.ACCEPTED, {"job_id": job.job_id})
