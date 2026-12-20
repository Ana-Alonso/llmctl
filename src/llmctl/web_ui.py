"""Zero-dependency local Gemini-style Web UI server (`llmctl web`) for Chat & Deep Research."""

from __future__ import annotations

import base64
import contextlib
import hmac
import json
import queue
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from llmctl import __version__
from llmctl.assistant_tools import (
    BUILTIN_ASSISTANT_FN_NAMES,
    CREATE_TASK_FN,
    assistant_tools_system_hint,
    build_builtin_assistant_tools,
    build_project_and_web_tools,
    build_schedule_builder_system_prompt,
    execute_builtin_assistant_tool,
    fallback_create_scheduled_task_from_text,
    should_enable_assistant_tools,
    should_enable_web_search_tool,
)
from llmctl.attachments import (
    SUPPORTED_EXTENSIONS_DISPLAY,
    Attachment,
    AttachmentError,
    extract_attachments_from_bytes,
)
from llmctl.chat import VALID_REASONING_EFFORTS, normalize_reasoning_effort
from llmctl.config import (
    LOOPBACK_HOSTS,
    AppConfig,
    normalize_api_root,
    parse_rigor_level,
    verify_web_password,
)
from llmctl.context_budget import (
    clear_runtime_ctx_size,
    compute_context_budget,
    fit_messages_to_context,
    fit_tools_to_context,
    max_tool_result_chars,
    parse_ctx_overflow_error,
    record_runtime_ctx_size,
    resolve_model_ctx_size,
)
from llmctl.context_paths import (
    browse_filesystem_entries,
    build_folder_attachment_from_uploads,
    default_allowed_roots,
    extract_at_path_tokens,
    load_any_path_spec,
)
from llmctl.exporter import build_docx_bytes
from llmctl.hardware import detect_hardware
from llmctl.history import (
    CONVERSATION_RETENTION_DAYS,
    add_project_file,
    build_project_context_prompt,
    count_research_reports,
    count_web_conversations,
    create_project,
    delete_project,
    delete_project_file,
    delete_research_report,
    delete_web_conversation,
    get_project,
    get_research_report,
    get_web_conversation,
    list_project_files,
    list_projects,
    list_research_reports,
    list_web_conversations,
    move_web_conversation,
    rename_web_conversation,
    save_web_conversation,
    search_web_conversations_rag,
    update_project,
)
from llmctl.http_client import (
    HttpError,
    check_json_endpoint,
    request_json,
    stream_sse_json,
    validate_http_url,
)
from llmctl.i18n import tr
from llmctl.live_sync import NodeSyncDaemon, StateWatcherDaemon
from llmctl.mcp_client import (
    SEARCH_TOOLS_FN_NAME,
    McpDuplicateError,
    McpError,
    McpServerConfig,
    add_mcp_paths,
    build_openai_tools_from_mcps,
    call_mcp_tool,
    delete_mcp_server,
    execute_search_tools_call,
    list_popular_mcp_catalog,
    load_mcp_servers,
    parse_slash_mcp_command,
    route_mcp_tools,
    save_mcp_server,
    test_and_discover_mcp,
    toggle_mcp_server,
)
from llmctl.nodes import (
    InferenceNode,
    NodeDuplicateError,
    NodeLinkConfig,
    build_central_connect_info,
    build_node_hierarchy,
    clear_node_link,
    collect_central_nodes_overview,
    collect_hybrid_models,
    compute_state_fingerprint,
    delete_node,
    ensure_persistent_ssh_bridge,
    get_local_bridge_status,
    is_heartbeat_fresh,
    load_node_link,
    load_nodes,
    probe_central_server,
    register_node_with_central,
    resolve_inference_target,
    resolve_reachable_child_api_url,
    save_node,
    save_node_link,
    sync_node_with_central,
    test_and_refresh_node,
    toggle_node,
    transfer_node_data_to_central,
    update_node,
    upsert_child_node_heartbeat,
)
from llmctl.notifications import (
    get_notification_bus,
    load_notification_settings,
    publish_live_event,
    save_notification_settings,
    send_discord_notification,
    send_telegram_notification,
)
from llmctl.presets import PresetDuplicateError, ensure_ini
from llmctl.privacy import (
    export_full_central_backup_zip,
    export_user_data_zip,
    get_data_inventory,
    import_user_data_zip,
    load_synced_central_global_schedules,
    purge_user_data,
)
from llmctl.research import (
    CapabilityGateError,
    ResearchPlan,
    ResearchReport,
    ResearchSource,
    ensure_deep_research_eligible,
    generate_research_plan,
    run_deep_research,
)
from llmctl.scheduler import (
    SUGGESTED_TASK_TEMPLATES,
    TaskSchedulerDaemon,
    build_schedule_expr,
    clear_scheduled_runs,
    create_scheduled_task,
    delete_scheduled_run,
    delete_scheduled_task,
    execute_global_scheduled_task,
    execute_scheduled_task,
    format_clock_context,
    get_clock_settings,
    global_schedules_db_path,
    list_scheduled_runs,
    list_scheduled_tasks,
    reassign_scheduled_task,
    rename_node_slug_in_schedules,
    save_clock_settings,
    schedules_db_path,
    toggle_scheduled_task,
    update_scheduled_task,
)
from llmctl.service.base import (
    build_server_argv,
    list_router_models,
    load_model_via_api,
    try_api_unload,
    unload_model_via_api,
)
from llmctl.service.systemd import SystemdBackend
from llmctl.skills import (
    expand_skill_slash_command,
    import_local_skills,
    install_skill_from_github,
    list_skills,
    remove_skill,
)
from llmctl.slash_commands import (
    delete_custom_slash_command,
    expand_custom_slash_command,
    load_custom_slash_commands,
    save_custom_slash_command,
)
from llmctl.telegram_bot import (
    TelegramAssistantDaemon,
    get_active_telegram_status,
    inspect_telegram_bot,
)
from llmctl.tester import list_deep_research_models
from llmctl.troubleshoot import simplify_error_message
from llmctl.ui import Console
from llmctl.updater import (
    check_latest_release,
    collect_update_nodes,
    propagate_update_to_nodes,
    schedule_detached_restart,
    update_local_llmctl,
)
from llmctl.user_context import (
    add_user_fact,
    build_user_context_prompt,
    clear_user_memory,
    delete_user_fact,
    learn_from_exchange,
    load_user_memory,
    parse_learn_command,
    set_user_memory_enabled,
)
from llmctl.users import (
    VALID_SHARED_SCOPES,
    add_user_shared_space,
    any_user_has_password,
    authenticate_node_token,
    authenticate_user_credentials,
    config_for_user,
    create_user,
    create_user_node_token,
    delete_user,
    delete_user_shared_space,
    get_user,
    list_users,
    rename_user,
    resolve_active_user_id,
    revoke_user_node_token,
    set_user_password,
    update_user_sharing_policy,
    user_shared_space_roots,
)
from llmctl.web_central import build_central_overview_payload
from llmctl.web_models import (
    add_preset_from_web,
    collect_system_health,
    compute_hardware_edit_limits,
    enforce_memory_safety_before_run,
    ensure_model_loaded_for_chat,
    list_managed_presets,
    recommend_parallel_models,
    remove_preset_from_web,
    safe_web_error,
    search_hf_gguf_models,
    tune_preset_from_web,
    update_models_max_from_web,
    update_preset_options_from_web,
)
from llmctl.web_search import RIGOR_PROFILES
from llmctl.web_sessions import (
    LoginRateLimiter,
    create_persistent_session,
    get_persistent_session_info,
    list_persistent_sessions,
    revoke_other_persistent_sessions,
    revoke_persistent_session,
    revoke_user_persistent_sessions,
)
from llmctl.web_spa import FAVICON_SVG, SPA_CSS, SPA_HTML, SPA_JS

MAX_HTTP_BODY_BYTES = 26 * 1024 * 1024
MAX_STORED_ATTACHMENTS = 50
MAX_STORED_JOBS = 30

_NODE_TOKEN_ALLOWED_ENDPOINTS: dict[str, frozenset[str]] = {
    "GET": frozenset(
        {
            "/api/auth/status",
            "/api/config",
            "/api/nodes",
            "/api/nodes/sync/bundle",
        }
    ),
    "POST": frozenset(
        {
            "/api/nodes/register",
            "/api/nodes/sync/bundle",
            "/api/privacy/import",
        }
    ),
}

_SW_KILLSWITCH_JS = (
    "self.addEventListener('install', () => self.skipWaiting());\n"
    "self.addEventListener('activate', (e) => {\n"
    "  e.waitUntil((\n"
    "    caches.keys().then((ks) => Promise.all(ks.map((k) => caches.delete(k))))\n"
    "      .then(() => self.registration.unregister())\n"
    "      .then(() => self.clients.matchAll({ type: 'window' }))\n"
    "      .then((cs) => cs.forEach((c) => c.navigate(c.url)))\n"
    "  ));\n"
    "});\n"
)


def _compact_hardware_vram() -> dict[str, object]:
    """Return lightweight GPU VRAM / unified / CPU RAM telemetry for the Web UI."""
    try:
        hw = detect_hardware()
        gpu_name = hw.gpus[0].name if hw.gpus else ""
        used = hw.vram_used_gb
        total = hw.vram_total_gb
        ram_total = float(hw.ram_total_gb or 0.0)
        ram_avail = float(hw.ram_available_gb) if hw.ram_available_gb is not None else ram_total
        ram_used = round(max(0.0, ram_total - ram_avail), 2) if ram_total > 0 else None
        has_gpu = bool(hw.gpus) and total > 0
        if has_gpu and not hw.unified_memory:
            memory_mode = "vram"
            memory_label = "VRAM"
            pct = round((used / total) * 100, 1) if (used is not None and total > 0) else None
        elif has_gpu and hw.unified_memory:
            memory_mode = "unified"
            memory_label = "Memoria unificada"
            pct = (
                round((ram_used / ram_total) * 100, 1)
                if (ram_used is not None and ram_total > 0)
                else None
            )
        else:
            memory_mode = "ram"
            memory_label = "RAM (CPU)"
            pct = (
                round((ram_used / ram_total) * 100, 1)
                if (ram_used is not None and ram_total > 0)
                else None
            )
        return {
            "gpu_name": gpu_name,
            "vram_total_gb": round(total, 2),
            "vram_used_gb": round(used, 2) if used is not None else None,
            "vram_pct": pct,
            "unified_memory": hw.unified_memory,
            "ram_total_gb": round(ram_total, 2),
            "ram_available_gb": round(ram_avail, 2),
            "ram_used_gb": ram_used,
            "memory_mode": memory_mode,
            "memory_label": memory_label,
        }
    except Exception:
        return {
            "gpu_name": "",
            "vram_total_gb": 0.0,
            "vram_used_gb": None,
            "vram_pct": None,
            "memory_mode": "ram",
            "memory_label": "RAM (CPU)",
        }


_LLAMA_PROXY_EXACT = frozenset(
    {
        "/health",
        "/slots",
        "/props",
        "/metrics",
        "/infill",
        "/tokenize",
        "/detokenize",
        "/completion",
        "/embedding",
        "/lora-adapters",
        "/apply-template",
        "/models",
    }
)
_LLAMA_PROXY_PREFIXES = ("/v1/", "/models/")


def is_llama_proxy_path(path: str) -> bool:
    """Return True when *path* belongs to llama-server's OpenAI/router API surface."""
    return path in _LLAMA_PROXY_EXACT or path.startswith(_LLAMA_PROXY_PREFIXES)


def _same_listen_endpoint(host: str, port: int, upstream_url: str) -> bool:
    parsed = urllib.parse.urlparse(upstream_url)
    up_host = (parsed.hostname or "").strip().lower()
    up_port = parsed.port or (443 if parsed.scheme == "https" else 80)
    listen_host = host.strip().lower()
    if up_port != port:
        return False
    if up_host == listen_host:
        return True
    wildcard_hosts = {"0.0.0.0", "::"}  # noqa: S104
    return (up_host in LOOPBACK_HOSTS and listen_host in (LOOPBACK_HOSTS | wildcard_hosts)) or (
        listen_host in LOOPBACK_HOSTS and up_host in wildcard_hosts
    )


_CHAT_QUALITY_SYSTEM_PROMPT = (
    "Responde siempre en el mismo idioma en el que te escribe el usuario. Si te habla en "
    "español, razona y responde en español natural, gramaticalmente correcto, con buena "
    "ortografía, tildes y puntuación, evitando anglicismos o traducciones literales del inglés. "
    "Formatea la respuesta en Markdown limpio y legible (párrafos claros, listas, tablas o "
    "bloques de código cuando aporten valor) y nunca incluyas tu razonamiento interno ni "
    "etiquetas de pensamiento dentro de la respuesta visible."
)

_INLINE_THINK_RE = re.compile(
    r"<(?:think|thought|thinking|reasoning)>[\s\S]*?</(?:think|thought|thinking|reasoning)>\s*"
    r"|<\|channel>thought[\s\S]*?<channel\|>\s*"
    r"|<\|thought\|>[\s\S]*?<\|/thought\|>\s*",
    re.IGNORECASE,
)
_ORPHAN_THINK_END_RE = re.compile(
    r"^[\s\S]*?</(?:think|thought|thinking|reasoning)>\s*",
    re.IGNORECASE,
)


def _clean_visible_reply(text: str) -> str:
    """Strip any inline reasoning/thinking tags from visible assistant replies."""
    cleaned = _INLINE_THINK_RE.sub("", text)
    cleaned = _ORPHAN_THINK_END_RE.sub("", cleaned)
    return cleaned.strip()


def _safe_download_filename(stem: str, ext: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", stem.strip()).strip("-.")[:64]
    return f"{clean or 'llmctl-research'}.{ext.lstrip('.')}"


@dataclass
class _ResearchJob:
    job_id: str
    owner_user_id: str = "default"
    history_events: list[dict[str, Any]] = field(default_factory=list)
    done: bool = False
    report: ResearchReport | None = None
    error: str = ""
    cancel_event: threading.Event = field(default_factory=threading.Event)
    cond: threading.Condition = field(default_factory=threading.Condition)

    def cancel(self) -> None:
        self.cancel_event.set()

    def push(self, event_name: str, payload: dict[str, Any]) -> None:
        item = {"event": event_name, "data": payload}
        with self.cond:
            self.history_events.append(item)
            self.cond.notify_all()

    def finish(self) -> None:
        with self.cond:
            self.done = True
            self.cond.notify_all()


class WebUIState:
    """Thread-safe in-memory state for a running `llmctl web` server instance."""

    def __init__(
        self,
        config: AppConfig,
        *,
        default_model: str = "",
        upstream_url: str = "",
        proxy_enabled: bool = True,
    ) -> None:
        resolved_upstream = (
            normalize_api_root(upstream_url) if upstream_url.strip() else config.api_root
        )
        self.upstream_url = resolved_upstream.rstrip("/")
        self.proxy_enabled = proxy_enabled
        self.config = (
            replace(config, api_root=self.upstream_url)
            if self.upstream_url != config.api_root
            else config
        )
        self.default_model = default_model
        self.boot_id = uuid.uuid4().hex[:12]
        self._lock = threading.Lock()
        self._attachments: OrderedDict[str, tuple[str, Attachment]] = OrderedDict()
        self._plans: OrderedDict[
            str, tuple[str, ResearchPlan, list[ResearchSource], list[Attachment]]
        ] = OrderedDict()
        self._jobs: OrderedDict[str, _ResearchJob] = OrderedDict()
        self._sessions: dict[str, tuple[float, str]] = {}
        self._model_vram_gb: dict[str, float] = {}
        self.login_limiter = LoginRateLimiter()
        self.shutdown_event = threading.Event()

    def request_shutdown(self) -> None:
        """Signal all long-lived SSE streams and research watchers to exit cleanly."""
        self.shutdown_event.set()
        get_notification_bus().notify_shutdown()
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            with job.cond:
                job.cond.notify_all()

    def record_model_vram(
        self,
        alias: str,
        vram_gb: float | None,
        *,
        active_loaded: list[str] | None = None,
    ) -> None:
        with self._lock:
            if active_loaded is not None:
                active_set = set(active_loaded)
                self._model_vram_gb = {
                    k: v for k, v in self._model_vram_gb.items() if k in active_set
                }
            if alias and vram_gb is not None and vram_gb > 0:
                self._model_vram_gb[alias] = round(vram_gb, 2)

    def clear_model_vram(self, alias: str = "") -> None:
        with self._lock:
            if alias:
                self._model_vram_gb.pop(alias, None)
            else:
                self._model_vram_gb.clear()

    def get_model_vram_map(self, active_loaded: list[str] | None = None) -> dict[str, float]:
        with self._lock:
            if active_loaded is not None:
                active_set = set(active_loaded)
                self._model_vram_gb = {
                    k: v for k, v in self._model_vram_gb.items() if k in active_set
                }
            return dict(self._model_vram_gb)

    def login_required(self) -> bool:
        return bool(
            (self.config.homelab_require_login and self.config.homelab_password_hash)
            or any_user_has_password(self.config)
        )

    def create_session(self, *, ttl_seconds: float = 7 * 86400.0, user_id: str = "") -> str:
        uid = user_id.strip()
        tok = create_persistent_session(self.config, ttl_seconds=ttl_seconds, user_id=uid)
        now = time.time()
        with self._lock:
            expired = [k for k, (exp, _u) in self._sessions.items() if exp <= now]
            for k in expired:
                self._sessions.pop(k, None)
            self._sessions[tok] = (now + ttl_seconds, uid)
        return tok

    def session_user_id(self, tok: str) -> str | None:
        """Return bound `user_id` (`''` for legacy global session) if valid, else `None`."""
        clean = tok.strip()
        if not clean:
            return None
        now = time.time()
        with self._lock:
            entry = self._sessions.get(clean)
            if entry is not None:
                exp, uid = entry
                if exp <= now:
                    self._sessions.pop(clean, None)
                    return None
                return uid
        info = get_persistent_session_info(self.config, clean)
        if info is not None:
            persisted_uid, persisted_exp = info
            with self._lock:
                self._sessions[clean] = (persisted_exp, persisted_uid)
            return persisted_uid
        return None

    def validate_session(self, tok: str) -> bool:
        return self.session_user_id(tok) is not None

    def revoke_session(self, tok: str) -> None:
        clean = tok.strip()
        if not clean:
            return
        with self._lock:
            self._sessions.pop(clean, None)
        revoke_persistent_session(self.config, clean)

    def revoke_user_sessions(self, user_id: str) -> int:
        """Revoke all in-memory and persistent sessions bound to *user_id*."""
        clean_uid = user_id.strip()
        if not clean_uid:
            return 0
        with self._lock:
            self._sessions = {k: v for k, v in self._sessions.items() if v[1] != clean_uid}
        return revoke_user_persistent_sessions(self.config, clean_uid)

    def revoke_other_sessions(self, keep_tok: str, *, user_id: str | None = None) -> int:
        clean = keep_tok.strip()
        filter_uid = user_id.strip() if isinstance(user_id, str) else None
        with self._lock:
            if filter_uid is not None:
                self._sessions = {
                    k: v
                    for k, v in self._sessions.items()
                    if v[1] != filter_uid or (clean and k == clean)
                }
            elif clean and clean in self._sessions:
                self._sessions = {clean: self._sessions[clean]}
            else:
                self._sessions.clear()
        return revoke_other_persistent_sessions(self.config, keep_token=clean, user_id=filter_uid)

    def store_attachment(self, att: Attachment, *, user_id: str = "default") -> str:
        att_id = uuid.uuid4().hex[:12]
        owner = (user_id or "default").strip() or "default"
        with self._lock:
            self._attachments[att_id] = (owner, att)
            while len(self._attachments) > MAX_STORED_ATTACHMENTS:
                self._attachments.popitem(last=False)
        return att_id

    def get_attachments(self, ids: list[str], *, user_id: str = "default") -> list[Attachment]:
        owner = (user_id or "default").strip() or "default"
        with self._lock:
            out: list[Attachment] = []
            for aid in ids:
                entry = self._attachments.get(aid)
                if entry is not None and entry[0] == owner:
                    out.append(entry[1])
            return out

    def delete_attachment(self, att_id: str, *, user_id: str = "default") -> bool:
        owner = (user_id or "default").strip() or "default"
        with self._lock:
            entry = self._attachments.get(att_id)
            if entry is None or entry[0] != owner:
                return False
            self._attachments.pop(att_id, None)
            return True

    def store_plan(
        self,
        plan: ResearchPlan,
        local_sources: list[ResearchSource],
        attachments: list[Attachment],
        *,
        user_id: str = "default",
    ) -> str:
        plan_id = uuid.uuid4().hex[:12]
        owner = (user_id or "default").strip() or "default"
        with self._lock:
            self._plans[plan_id] = (owner, plan, local_sources, attachments)
            while len(self._plans) > MAX_STORED_JOBS:
                self._plans.popitem(last=False)
        return plan_id

    def get_plan(
        self, plan_id: str, *, user_id: str = "default"
    ) -> tuple[ResearchPlan, list[ResearchSource], list[Attachment]] | None:
        owner = (user_id or "default").strip() or "default"
        with self._lock:
            entry = self._plans.get(plan_id)
            if entry is None or entry[0] != owner:
                return None
            return entry[1], entry[2], entry[3]

    def create_job(self, *, user_id: str = "default") -> _ResearchJob:
        job_id = uuid.uuid4().hex[:12]
        owner = (user_id or "default").strip() or "default"
        job = _ResearchJob(job_id=job_id, owner_user_id=owner)
        with self._lock:
            self._jobs[job_id] = job
            while len(self._jobs) > MAX_STORED_JOBS:
                self._jobs.popitem(last=False)
        return job

    def get_job(self, job_id: str, *, user_id: str = "default") -> _ResearchJob | None:
        owner = (user_id or "default").strip() or "default"
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.owner_user_id != owner:
                return None
            return job


def _make_handler(state: WebUIState) -> type[BaseHTTPRequestHandler]:
    class LlmctlWebHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 60.0

        def log_message(self, format: str, *args: object) -> None:
            return

        def _send_bytes(
            self,
            status: int,
            data: bytes,
            content_type: str,
            *,
            extra_headers: dict[str, str] | list[tuple[str, str]] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            if extra_headers:
                pairs = extra_headers.items() if isinstance(extra_headers, dict) else extra_headers
                for k, v in pairs:
                    safe_k = str(k).replace("\r", "").replace("\n", "")
                    safe_v = str(v).replace("\r", "").replace("\n", "")
                    self.send_header(safe_k, safe_v)
            self.end_headers()
            self.wfile.write(data)

        def _send_json(
            self,
            status: int,
            payload: Any,
            *,
            extra_headers: dict[str, str] | list[tuple[str, str]] | None = None,
        ) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(
                status, raw, "application/json; charset=utf-8", extra_headers=extra_headers
            )

        def _extract_session_cookie(self) -> str:
            raw_cookie = self.headers.get("Cookie") or ""
            for part in raw_cookie.split(";"):
                st = part.strip()
                if st.startswith("llmctl_session="):
                    return st[len("llmctl_session=") :].strip()
            return ""

        def _extract_user_cookie(self) -> str:
            raw_cookie = self.headers.get("Cookie") or ""
            for part in raw_cookie.split(";"):
                st = part.strip()
                if st.startswith("llmctl_user="):
                    return urllib.parse.unquote(st[len("llmctl_user=") :].strip())
            return ""

        def _authenticated_identity(self) -> tuple[bool, str | None, str]:
            """Return `(is_authed, bound_user_id, kind)` with per-user & node-token checks."""
            raw_sess_tok = self._extract_session_cookie()
            sess_uid = state.session_user_id(raw_sess_tok)
            if sess_uid is not None:
                if sess_uid and get_user(state.config, sess_uid) is None:
                    # Deleted user session: fail closed and purge stale session token.
                    state.revoke_session(raw_sess_tok)
                else:
                    return True, (sess_uid or None), "session"
            auth = (self.headers.get("Authorization") or "").strip()
            if auth.lower().startswith("bearer "):
                candidate = auth[7:].strip()
                nt_uid = authenticate_node_token(state.config, candidate)
                if nt_uid is not None and get_user(state.config, nt_uid) is not None:
                    return True, nt_uid, "node_token"
                if state.config.api_key and hmac.compare_digest(candidate, state.config.api_key):
                    return True, None, "api_key"
            if not state.login_required():
                return True, None, "none"
            return False, None, "none"

        def _locked_user_id(self) -> str | None:
            """Return non-overrideable `user_id` when bound to a node token or non-admin session."""
            ok, bound_uid, kind = self._authenticated_identity()
            if not ok or not bound_uid:
                return None
            if kind == "node_token":
                return resolve_active_user_id(state.config, bound_uid)
            if kind == "session":
                bound_u = get_user(state.config, bound_uid)
                if bound_u is None:
                    return bound_uid
                if bound_u.role != "admin":
                    return bound_u.id
            return None

        def _is_admin(self) -> bool:
            """Return True if caller has admin (or local secondary-node owner) privileges."""
            ok, bound_uid, kind = self._authenticated_identity()
            if not ok or kind == "node_token":
                return False

            def _user_is_device_admin(u: Any) -> bool:
                if u is None:
                    return True
                if u.role == "admin":
                    return True
                # On a linked secondary node, the local `default` account has role="node"
                # and represents the local device owner.
                return bool(
                    u.role == "node" and u.id == "default" and not self._is_central_server()
                )

            if kind == "session" and bound_uid:
                bound_u = get_user(state.config, bound_uid)
                return bound_u is not None and _user_is_device_admin(bound_u)
            active_u = get_user(state.config, self._active_user_id())
            return _user_is_device_admin(active_u)

        def _require_admin(self, message: str = "Se requieren permisos de administrador.") -> bool:
            if self._is_admin():
                return True
            self._send_json(HTTPStatus.FORBIDDEN, {"error": message})
            return False

        def _active_user_id(self) -> str:
            locked = self._locked_user_id()
            if locked is not None:
                return locked
            hdr_uid = (self.headers.get("X-LLMCTL-User") or "").strip()
            raw_uid = hdr_uid or self._extract_user_cookie()
            if not raw_uid:
                _ok, bound_uid, kind = self._authenticated_identity()
                if kind == "session" and bound_uid:
                    raw_uid = bound_uid
            return resolve_active_user_id(state.config, raw_uid)

        def _user_config(self) -> AppConfig:
            return config_for_user(state.config, self._active_user_id())

        def _user_allowed_fs_roots(self, ucfg: AppConfig) -> list[Path]:
            """Return allowed host roots for `/api/fs/browse`, attachments, and `@path` in chat.

            Non-admin users are strictly confined to their own isolated user vault and explicitly
            configured SharedSpaces rather than the server host's `$HOME` or `cwd`.
            """
            shared_roots = user_shared_space_roots(state.config, self._active_user_id())
            if self._is_admin():
                mcp_roots = [
                    Path(a)
                    for srv in load_mcp_servers(ucfg)
                    if srv.transport == "stdio"
                    for a in srv.args
                    if a.startswith(("/", "~"))
                ]
                return default_allowed_roots([*mcp_roots, *shared_roots])
            raw_roots = [ucfg.state_dir, ucfg.config_file.parent, *shared_roots]
            seen: set[str] = set()
            out: list[Path] = []
            for r in raw_roots:
                real = str(Path(r).expanduser().resolve())
                if real not in seen:
                    seen.add(real)
                    out.append(Path(real))
            return out

        def _is_central_server(self) -> bool:
            cur_link = load_node_link(state.config)
            return not (cur_link is not None and cur_link.enabled)

        def _resolve_schedule_scope(
            self,
            *,
            body: dict[str, Any] | None = None,
            qs: dict[str, list[str]] | None = None,
            allow_explicit_unassigned: bool = False,
            require_admin_for_cross_scope: bool = True,
        ) -> tuple[AppConfig, bool, str]:
            """Resolve `(store_config, is_global, owner_uid)` for schedule endpoints."""
            is_central = self._is_central_server()
            active_uid = self._active_user_id()
            is_admin = self._is_admin()
            raw_scope = ""
            if qs and qs.get("scope"):
                raw_scope = str(qs["scope"][0] or "").strip().lower()
            elif body and "scope" in body:
                raw_scope = str(body.get("scope") or "").strip().lower()
            if raw_scope == "global" and is_central:
                if require_admin_for_cross_scope and not is_admin:
                    raise PermissionError(
                        "Solo un administrador puede gestionar tareas globales del servidor."
                    )
                return state.config, True, ""

            if allow_explicit_unassigned and body is not None and "target_user" in body:
                raw_tu = str(body.get("target_user") or "").strip()
                if raw_tu.lower() in {"", "all", "__global__", "global"}:
                    if is_central:
                        if require_admin_for_cross_scope and not is_admin:
                            raise PermissionError(
                                "Solo un administrador puede crear tareas globales."
                            )
                        return state.config, True, ""
                    return config_for_user(state.config, active_uid), False, active_uid
                uid = resolve_active_user_id(state.config, raw_tu)
                if uid != active_uid and require_admin_for_cross_scope and not is_admin:
                    raise PermissionError(
                        "Solo un administrador puede gestionar tareas de otros usuarios."
                    )
                return config_for_user(state.config, uid), False, uid

            req_uid = ""
            if qs and qs.get("user_id"):
                req_uid = str(qs["user_id"][0] or "").strip()
            elif body and body.get("user_id"):
                req_uid = str(body.get("user_id") or "").strip()
            if req_uid:
                if req_uid.lower() in {"__global__", "global", "all"} and is_central:
                    if require_admin_for_cross_scope and not is_admin:
                        raise PermissionError(
                            "Solo un administrador puede gestionar tareas globales del servidor."
                        )
                    return state.config, True, ""
                uid = resolve_active_user_id(state.config, req_uid)
                if uid != active_uid and not is_admin:
                    if require_admin_for_cross_scope:
                        raise PermissionError(
                            "Solo un administrador puede gestionar tareas de otros usuarios."
                        )
                else:
                    return config_for_user(state.config, uid), False, uid

            return config_for_user(state.config, active_uid), False, active_uid

        def _publish_user_event(self, event_name: str, **fields: Any) -> None:
            publish_live_event(event_name, user_id=self._active_user_id(), **fields)

        def _is_authenticated(self) -> bool:
            ok, _uid, _kind = self._authenticated_identity()
            return ok

        def _require_auth(self, path: str) -> bool:
            ok, _uid, kind = self._authenticated_identity()
            if kind == "node_token":
                allowed = _NODE_TOKEN_ALLOWED_ENDPOINTS.get(self.command.upper(), frozenset())
                if path not in allowed:
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {
                            "error": "node_token_scope",
                            "message": (
                                "Los tokens de nodo solo tienen acceso a endpoints de "
                                "sincronización y registro."
                            ),
                        },
                    )
                    return False
                return True
            if not state.login_required():
                return True
            if not path.startswith("/api/") or path in {
                "/api/auth/status",
                "/api/auth/login",
                "/api/auth/logout",
            }:
                return True
            if ok:
                return True
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"error": "auth_required", "message": "Inicia sesión para continuar."},
            )
            return False

        def _client_is_loopback(self) -> bool:
            peer = str(self.client_address[0])
            return peer in {"127.0.0.1", "::1", "::ffff:127.0.0.1"}

        def _read_json_body(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
                return None
            if length < 0 or length > MAX_HTTP_BODY_BYTES:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Payload too large"})
                return None
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON: {exc}"})
                return None
            if not isinstance(parsed, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected JSON object"})
                return None
            return parsed

        def _send_sse_headers(self) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()

        def _write_sse(self, event_name: str, payload: dict[str, Any]) -> bool:
            chunk = (
                f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            ).encode()
            try:
                self.wfile.write(chunk)
                self.wfile.flush()
                return True
            except (BrokenPipeError, ConnectionResetError, OSError):
                return False

        def _proxy_to_upstream(self, method: str) -> None:
            """Transparently forward llama-server OpenAI/router requests (including SSE streams)."""
            parsed_proxy_path = urllib.parse.urlparse(self.path).path
            auth_ok, _auth_uid, auth_kind = self._authenticated_identity()
            if auth_kind == "node_token":
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {
                        "error": {
                            "message": "Node tokens cannot access upstream proxy endpoints",
                            "type": "node_token_scope",
                        }
                    },
                )
                return
            if (
                state.login_required()
                and parsed_proxy_path != "/health"
                and method != "OPTIONS"
                and not auth_ok
            ):
                self._send_json(
                    HTTPStatus.UNAUTHORIZED,
                    {
                        "error": {
                            "message": "Authentication required",
                            "type": "auth_required",
                        }
                    },
                )
                return
            raw_body: bytes | None = None
            if method in {"POST", "PUT", "PATCH"}:
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
                    return
                if length < 0 or length > MAX_HTTP_BODY_BYTES:
                    self._send_json(
                        HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Payload too large"}
                    )
                    return
                raw_body = self.rfile.read(length) if length > 0 else b""

            target_url = validate_http_url(f"{state.upstream_url}{self.path}")
            fwd_headers: dict[str, str] = {}
            for hdr in ("Content-Type", "Accept", "Authorization", "Accept-Language"):
                val = self.headers.get(hdr)
                if val:
                    fwd_headers[hdr] = val

            req = urllib.request.Request(
                target_url, data=raw_body, headers=fwd_headers, method=method
            )
            try:
                with urllib.request.urlopen(req, timeout=300.0) as resp:
                    status = getattr(resp, "status", 200)
                    ctype = (
                        str(resp.headers.get("Content-Type") or "application/json")
                        if hasattr(resp, "headers")
                        else "application/json"
                    )
                    if "text/event-stream" in ctype.lower():
                        self.send_response(status)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Connection", "close")
                        self.end_headers()
                        for line in resp:
                            try:
                                self.wfile.write(line)
                                self.wfile.flush()
                            except (BrokenPipeError, ConnectionResetError, OSError):
                                break
                        return
                    payload = resp.read()
                    self._send_bytes(status, payload, ctype)
            except urllib.error.HTTPError as exc:
                err_body = b""
                with contextlib.suppress(Exception):
                    err_body = exc.read()
                ctype = (
                    str(exc.headers.get("Content-Type") or "application/json")
                    if getattr(exc, "headers", None)
                    else "application/json"
                )
                self._send_bytes(exc.code, err_body, ctype)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                self._send_json(
                    HTTPStatus.BAD_GATEWAY,
                    {
                        "error": {
                            "message": (
                                f"Upstream llama-server ({state.upstream_url}) unreachable: {exc}"
                            ),
                            "type": "proxy_error",
                        }
                    },
                )

        def do_OPTIONS(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if state.proxy_enabled and is_llama_proxy_path(parsed.path):
                self._proxy_to_upstream("OPTIONS")
                return
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()

        def do_PUT(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if state.proxy_enabled and is_llama_proxy_path(path):
                self._proxy_to_upstream("PUT")
                return
            if not self._require_auth(path):
                return
            body = self._read_json_body()
            if body is None:
                return
            ucfg = self._user_config()
            if path == "/api/users/sharing":
                uid = self._active_user_id()
                try:
                    updated_u = update_user_sharing_policy(
                        state.config,
                        uid,
                        mode=str(body["mode"]) if "mode" in body else None,
                        shared_scopes=(
                            [str(s) for s in body["shared_scopes"]]
                            if isinstance(body.get("shared_scopes"), list)
                            else None
                        ),
                        shared_root=str(body["shared_root"]) if "shared_root" in body else None,
                        target_node_ids=(
                            [str(n) for n in body["target_node_ids"]]
                            if isinstance(body.get("target_node_ids"), list)
                            else None
                        ),
                        strict_containment=True,
                        restrict_to_user_vault=not self._is_admin(),
                    )
                except (ValueError, TypeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                publish_live_event("nodes_updated", user_id=updated_u.id)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "user": updated_u.to_dict(),
                        "node_sharing": updated_u.node_sharing.to_dict(),
                    },
                )
                return
            m_user_put = re.match(r"^/api/users/([A-Za-z0-9_-]+)$", path)
            if m_user_put:
                target_uid = m_user_put.group(1)
                active_uid = self._active_user_id()
                active_u = get_user(state.config, active_uid)
                if target_uid != active_uid and active_u is not None and active_u.role != "admin":
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": "Solo un administrador puede renombrar a otros usuarios."},
                    )
                    return
                new_display = str(body.get("display_name") or body.get("name") or "").strip()
                raw_uname = body.get("username")
                new_uname = (
                    str(raw_uname).strip()
                    if raw_uname is not None and str(raw_uname).strip()
                    else None
                )
                try:
                    renamed_u = rename_user(
                        state.config,
                        target_uid,
                        display_name=new_display,
                        username=new_uname,
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                publish_live_event("users_updated", user_id=renamed_u.id)
                self._send_json(HTTPStatus.OK, {"ok": True, "user": renamed_u.to_dict()})
                return
            m_user_pw = re.match(r"^/api/users/([A-Za-z0-9_-]+)/password$", path)
            if m_user_pw:
                target_uid = resolve_active_user_id(state.config, m_user_pw.group(1))
                active_uid = self._active_user_id()
                active_u = get_user(state.config, active_uid)
                if target_uid != active_uid and active_u is not None and active_u.role != "admin":
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {
                            "error": (
                                "Solo un administrador puede cambiar la contraseña de otro usuario."
                            )
                        },
                    )
                    return
                try:
                    updated_u = set_user_password(
                        state.config, target_uid, str(body.get("password") or "")
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                publish_live_event("users_updated", user_id=updated_u.id)
                self._send_json(HTTPStatus.OK, {"ok": True, "user": updated_u.to_dict()})
                return
            m_sched_put = re.match(r"^/api/schedules/(\d+)$", path)
            if m_sched_put:
                task_id = int(m_sched_put.group(1))
                put_qs = urllib.parse.parse_qs(parsed.query)
                try:
                    sched_cfg, sched_is_global, sched_uid = self._resolve_schedule_scope(
                        body=body, qs=put_qs
                    )
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                    return
                if "new_target_user" in body and self._is_central_server() and not self._is_admin():
                    raw_ntu_chk = str(body.get("new_target_user") or "").strip()
                    dst_glob_chk = raw_ntu_chk.lower() in {"", "all", "__global__", "global"}
                    dst_uid_chk = (
                        "" if dst_glob_chk else resolve_active_user_id(state.config, raw_ntu_chk)
                    )
                    if dst_glob_chk or dst_uid_chk != self._active_user_id():
                        self._send_json(
                            HTTPStatus.FORBIDDEN,
                            {"error": "Solo un administrador puede reasignar tareas."},
                        )
                        return
                try:
                    sched_expr: str | None = None
                    sched_label: str | None = None
                    if any(
                        k in body for k in ("preset", "time", "weekday", "custom_cron", "run_date")
                    ):
                        sched_expr, sched_label = build_schedule_expr(
                            str(body.get("preset") or "daily").strip().lower(),
                            time_hhmm=str(body.get("time") or "09:00").strip(),
                            weekday=int(body.get("weekday", 1)),
                            custom_cron=str(body.get("custom_cron") or "").strip(),
                            run_date=str(body.get("run_date") or "").strip(),
                        )
                    elif "schedule_expr" in body:
                        sched_expr = str(body.get("schedule_expr") or "").strip()
                        sched_label = str(body.get("schedule_label") or sched_expr).strip()
                    updated_task = update_scheduled_task(
                        sched_cfg,
                        task_id,
                        title=str(body["title"]) if "title" in body else None,
                        prompt=str(body["prompt"]) if "prompt" in body else None,
                        schedule_expr=sched_expr,
                        schedule_label=sched_label,
                        model=str(body["model"]) if "model" in body else None,
                        max_runs=int(body["max_runs"]) if body.get("max_runs") else None,
                        offline_policy=(
                            str(body["offline_policy"]) if "offline_policy" in body else None
                        ),
                        fallback_model=(
                            str(body["fallback_model"]) if "fallback_model" in body else None
                        ),
                        enabled=bool(body["enabled"]) if "enabled" in body else None,
                        timeout_s=(
                            int(body["timeout_s"])
                            if "timeout_s" in body and body["timeout_s"] not in {None, ""}
                            else (
                                int(body["timeout"])
                                if "timeout" in body and body["timeout"] not in {None, ""}
                                else None
                            )
                        ),
                        is_global=sched_is_global,
                    )
                    if (
                        updated_task is not None
                        and "new_target_user" in body
                        and self._is_central_server()
                    ):
                        raw_ntu = str(body.get("new_target_user") or "").strip()
                        dst_global = raw_ntu.lower() in {"", "all", "__global__", "global"}
                        dst_uid = (
                            "" if dst_global else resolve_active_user_id(state.config, raw_ntu)
                        )
                        if dst_global != sched_is_global or dst_uid != sched_uid:
                            moved = reassign_scheduled_task(
                                state.config,
                                updated_task.id,
                                from_global=sched_is_global,
                                from_user_id=sched_uid,
                                to_global=dst_global,
                                to_user_id=dst_uid,
                            )
                            if moved is not None:
                                updated_task = moved
                                sched_is_global = dst_global
                                sched_uid = dst_uid
                except (ValueError, TypeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                if updated_task is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Tarea no encontrada."})
                    return
                if sched_is_global:
                    publish_live_event("schedule_updated", task_id=updated_task.id, scope="global")
                else:
                    publish_live_event(
                        "schedule_updated", task_id=updated_task.id, user_id=sched_uid
                    )
                self._send_json(HTTPStatus.OK, {"task": updated_task.to_dict()})
                return
            m_conv_put = re.match(r"^/api/conversations/([A-Za-z0-9_-]+)$", path)
            if m_conv_put:
                cid = m_conv_put.group(1)
                has_title = "title" in body and bool(str(body.get("title") or "").strip())
                has_project = "project_id" in body
                if not has_title and not has_project:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Debes indicar 'title' o 'project_id'."},
                    )
                    return
                updated_conv = None
                try:
                    if has_project:
                        updated_conv = move_web_conversation(
                            ucfg, cid, str(body.get("project_id") or "")
                        )
                        if updated_conv is None:
                            self._send_json(
                                HTTPStatus.NOT_FOUND, {"error": "Conversación no encontrada."}
                            )
                            return
                    if has_title:
                        updated_conv = rename_web_conversation(
                            ucfg, cid, str(body.get("title") or "").strip()
                        )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                if updated_conv is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Conversación no encontrada."})
                    return
                self._publish_user_event("conversations_updated", id=updated_conv.id)
                if has_project:
                    self._publish_user_event("projects_updated", project_id=updated_conv.project_id)
                self._send_json(
                    HTTPStatus.OK,
                    {"conversation": updated_conv.to_dict(include_messages=False)},
                )
                return
            m_mcp = re.match(r"^/api/mcps/([A-Za-z0-9_-]+)$", path)
            if m_mcp:
                self._handle_mcp_update(m_mcp.group(1), body)
                return
            m_node = re.match(r"^/api/nodes/([A-Za-z0-9_-]+)$", path)
            if m_node:
                node_ref = urllib.parse.unquote(m_node.group(1))
                try:
                    raw_port = body.get("ssh_port")
                    saved_node, old_slug, new_slug = update_node(
                        ucfg,
                        node_ref,
                        name=str(body["name"]) if "name" in body else None,
                        api_url=(
                            str(body["api_url"])
                            if "api_url" in body
                            else (str(body["url"]) if "url" in body else None)
                        ),
                        api_key=str(body["api_key"]) if "api_key" in body else None,
                        clear_api_key=bool(body.get("clear_api_key", False)),
                        ssh_target=str(body["ssh_target"]) if "ssh_target" in body else None,
                        ssh_port=int(raw_port) if raw_port not in (None, "") else None,
                        parent_node_id=(
                            str(body["parent_node_id"]) if "parent_node_id" in body else None
                        ),
                        can_host_subnodes=(
                            bool(body["can_host_subnodes"]) if "can_host_subnodes" in body else None
                        ),
                        shared_scopes=(
                            [str(s) for s in body["shared_scopes"]]
                            if isinstance(body.get("shared_scopes"), list)
                            else None
                        ),
                    )
                    if old_slug != new_slug:
                        rename_node_slug_in_schedules(ucfg, old_slug, new_slug)
                    if body.get("auto_test", True):
                        saved_node = test_and_refresh_node(ucfg, saved_node.id)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": safe_web_error(exc)})
                    return
                except NodeDuplicateError as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": safe_web_error(exc)})
                    return
                except (ValueError, TypeError, OSError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                self._publish_user_event("nodes_updated", node_id=saved_node.id)
                publish_live_event("models_updated", node_id=saved_node.id)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "node": saved_node.to_public_dict(),
                        "old_slug": old_slug,
                        "new_slug": new_slug,
                    },
                )
                return
            m_mod = re.match(r"^/api/models/([^/]+)$", path)
            if m_mod:
                if not self._require_admin("Solo un administrador puede modificar modelos."):
                    return
                alias = urllib.parse.unquote(m_mod.group(1))
                opts_val = body.get("options")
                raw_opts: dict[str, Any] = opts_val if isinstance(opts_val, dict) else body
                reload_flag = bool(body.get("reload", False))
                try:
                    res = update_preset_options_from_web(
                        state.config, alias, raw_opts, reload_model=reload_flag
                    )
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": safe_web_error(exc)})
                    return
                except (ValueError, OSError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                publish_live_event("models_updated", alias=alias)
                self._send_json(HTTPStatus.OK, res)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if state.proxy_enabled and is_llama_proxy_path(path):
                self._proxy_to_upstream("GET")
                return

            if path in {"/favicon.svg", "/favicon.ico", "/static/favicon.svg"}:
                self._send_bytes(
                    HTTPStatus.OK,
                    FAVICON_SVG.encode("utf-8"),
                    "image/svg+xml; charset=utf-8",
                    extra_headers={"Cache-Control": "public, max-age=86400"},
                )
                return

            if path == "/manifest.webmanifest":
                manifest = {
                    "name": "llmctl · Asistente IA Local",
                    "short_name": "llmctl",
                    "description": "Interfaz web local y privada para modelos GGUF, MCP y tareas.",
                    "start_url": "/",
                    "display": "standalone",
                    "background_color": "#0c0e11",
                    "theme_color": "#0c0e11",
                    "icons": [
                        {
                            "src": "/favicon.svg",
                            "sizes": "any",
                            "type": "image/svg+xml",
                            "purpose": "any maskable",
                        }
                    ],
                }
                self._send_bytes(
                    HTTPStatus.OK,
                    json.dumps(manifest, ensure_ascii=False).encode("utf-8"),
                    "application/manifest+json; charset=utf-8",
                    extra_headers={"Cache-Control": "public, max-age=3600"},
                )
                return

            if path == "/static/styles.css":
                self._send_bytes(
                    HTTPStatus.OK,
                    SPA_CSS.encode("utf-8"),
                    "text/css; charset=utf-8",
                    extra_headers={"Cache-Control": "no-cache"},
                )
                return

            if path == "/static/app.js":
                self._send_bytes(
                    HTTPStatus.OK,
                    SPA_JS.encode("utf-8"),
                    "application/javascript; charset=utf-8",
                    extra_headers={"Cache-Control": "no-cache"},
                )
                return

            if path in {"/sw.js", "/service-worker.js", "/registerSW.js"}:
                self._send_bytes(
                    HTTPStatus.OK,
                    _SW_KILLSWITCH_JS.encode("utf-8"),
                    "application/javascript; charset=utf-8",
                    extra_headers={
                        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                        "Service-Worker-Allowed": "/",
                    },
                )
                return

            if path in {"/", "/index.html"}:
                html_bytes = SPA_HTML.encode("utf-8")
                self._send_bytes(
                    HTTPStatus.OK,
                    html_bytes,
                    "text/html; charset=utf-8",
                    extra_headers={
                        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                        "Pragma": "no-cache",
                        "Expires": "0",
                        "Clear-Site-Data": '"cache"',
                        "Content-Security-Policy": (
                            "default-src 'self'; "
                            "script-src 'unsafe-inline'; "
                            "style-src 'unsafe-inline'; "
                            "img-src 'self' data:; "
                            "base-uri 'self'; "
                            "object-src 'none'; "
                            "frame-ancestors 'none';"
                        ),
                    },
                )
                return

            if path == "/api/auth/status":
                authed = self._is_authenticated()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "require_login": state.login_required(),
                        "authenticated": authed,
                        "homelab_enabled": state.config.homelab_enabled,
                        "homelab_address": state.config.homelab_address if authed else "",
                    },
                )
                return

            if not self._require_auth(path):
                return

            if path == "/api/auth/sessions":
                cur_tok = self._extract_session_cookie()
                scope_uid = None if self._is_admin() else self._active_user_id()
                sessions = list_persistent_sessions(
                    state.config, current_token=cur_tok, user_id=scope_uid
                )
                self._send_json(
                    HTTPStatus.OK,
                    {"sessions": sessions, "count": len(sessions)},
                )
                return

            if path == "/api/commands":
                cmds = [c.to_dict() for c in load_custom_slash_commands(self._user_config())]
                self._send_json(HTTPStatus.OK, {"commands": cmds})
                return

            if path == "/api/vram":
                hw = _compact_hardware_vram()
                reachable, rows = list_router_models(state.config, timeout=1.5)
                models_status: dict[str, str] = {}
                loaded_models: list[str] = []
                for row in rows:
                    mid = str(row.get("id") or "").strip()
                    st = str(row.get("status") or "").strip().lower()
                    if mid:
                        models_status[mid] = st
                        if st == "loaded":
                            loaded_models.append(mid)
                vram_map = state.get_model_vram_map(loaded_models)
                used_gb = hw.get("vram_used_gb")
                if (
                    len(loaded_models) == 1
                    and loaded_models[0] not in vram_map
                    and isinstance(used_gb, (int, float))
                    and used_gb > 0
                ):
                    vram_map[loaded_models[0]] = round(float(used_gb), 2)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "hardware": hw,
                        "server_reachable": reachable,
                        "loaded_models": loaded_models,
                        "models_status": models_status,
                        "model_vram_gb": vram_map,
                    },
                )
                return

            if path == "/api/config":
                reachable, _ = check_json_endpoint(
                    state.config.health_url, token=state.config.api_key, timeout=1.5
                )
                models = list_deep_research_models(
                    state.config, check_hf=False, check_router=reachable
                )
                hw = _compact_hardware_vram()
                loaded_aliases = [m.alias for m in models if m.router_status == "loaded"]
                vram_map = state.get_model_vram_map(loaded_aliases)
                used_gb = hw.get("vram_used_gb")
                if (
                    len(loaded_aliases) == 1
                    and loaded_aliases[0] not in vram_map
                    and isinstance(used_gb, (int, float))
                    and used_gb > 0
                ):
                    vram_map[loaded_aliases[0]] = round(float(used_gb), 2)
                ucfg = self._user_config()
                active_uid = self._active_user_id()
                all_users = list_users(state.config)
                active_u = get_user(state.config, active_uid) or all_users[0]
                hybrid_models, node_summaries = collect_hybrid_models(ucfg, timeout=1.5)
                all_models: list[dict[str, object]] = []
                for m in models:
                    md = m.to_dict()
                    if m.router_status == "loaded" and m.alias in vram_map:
                        md["vram_gb"] = vram_map[m.alias]
                    all_models.append(md)
                all_models.extend(hybrid_models)
                default_alias = state.default_model or (
                    str(all_models[0]["alias"]) if all_models else ""
                )
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "models": all_models,
                        "nodes": node_summaries,
                        "default_model": default_alias,
                        "search_provider": state.config.search_provider,
                        "research_depth": state.config.research_depth,
                        "research_rigor": state.config.research_rigor,
                        "rigor_profiles": [RIGOR_PROFILES[i].to_dict() for i in range(1, 6)],
                        "lang": state.config.lang,
                        "api_root": state.config.api_root,
                        "upstream_url": state.upstream_url,
                        "proxy_enabled": state.proxy_enabled,
                        "server_reachable": reachable,
                        "hardware": hw,
                        "models_max": state.config.models_max,
                        "loaded_models": loaded_aliases,
                        "model_vram_gb": vram_map,
                        "homelab": {
                            "enabled": state.config.homelab_enabled,
                            "require_login": state.login_required(),
                            "address": state.config.homelab_address,
                            "ssh_enabled": state.config.homelab_ssh_enabled,
                            "ssh_target": state.config.homelab_ssh_target,
                            "allow_remote_stdio_mcp": state.config.homelab_allow_remote_stdio_mcp,
                        },
                        "has_search_api_key": bool(state.config.search_api_key),
                        "supported_extensions": SUPPORTED_EXTENSIONS_DISPLAY,
                        "node_link": (
                            nl.to_dict()
                            if (nl := load_node_link(state.config)) is not None
                            else None
                        ),
                        "active_user": active_u.to_dict(),
                        "users_count": len(all_users),
                    },
                )
                return

            if path == "/api/users":
                active_uid = self._active_user_id()
                users_list = list_users(state.config)
                active_u = get_user(state.config, active_uid) or users_list[0]
                visible_users = users_list if self._is_admin() else [active_u]
                cur_link = load_node_link(state.config)
                is_node_dev = cur_link is not None and cur_link.enabled
                enriched_users: list[dict[str, Any]] = []
                for usr in visible_users:
                    u_dict = usr.to_dict()
                    u_cfg = config_for_user(state.config, usr.id)
                    u_counts: dict[str, Any] = {}
                    with contextlib.suppress(Exception):
                        u_counts = dict(get_data_inventory(u_cfg).get("counts", {}))
                    u_nodes = load_nodes(u_cfg)
                    u_node_rows: list[dict[str, Any]] = []
                    for n in u_nodes:
                        eff_st = n.last_status
                        if eff_st != "online" and is_heartbeat_fresh(n.last_seen_at):
                            eff_st = "connected"
                        u_node_rows.append(
                            {
                                "id": n.id,
                                "name": n.name,
                                "slug": n.slug,
                                "status": eff_st,
                                "enabled": n.enabled,
                                "api_url": n.api_url,
                                "last_sync_at": n.last_sync_at,
                                "sync_status": n.sync_status,
                            }
                        )
                    u_dict["stats"] = {
                        "conversations": int(
                            u_counts.get("conversations_total")
                            or u_counts.get("conversations")
                            or 0
                        ),
                        "projects": int(u_counts.get("projects") or 0),
                        "memory_facts": int(u_counts.get("memory_facts") or 0),
                        "schedules": int(
                            u_counts.get("scheduled_tasks") or u_counts.get("schedules") or 0
                        ),
                        "mcps": int(u_counts.get("mcp_servers") or u_counts.get("mcps") or 0),
                        "nodes": len(u_node_rows),
                        "online_nodes": sum(1 for n in u_node_rows if n["status"] == "online"),
                        "connected_nodes": sum(
                            1 for n in u_node_rows if n["status"] in {"online", "connected"}
                        ),
                    }
                    u_dict["nodes"] = u_node_rows
                    u_dict["storage_scope"] = (
                        str(state.config.state_dir)
                        if usr.id == "default"
                        else str(state.config.state_dir / "users" / usr.id)
                    )
                    enriched_users.append(u_dict)
                active_dict = next(
                    (u for u in enriched_users if u["id"] == active_u.id),
                    active_u.to_dict(),
                )
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "active_user_id": active_u.id,
                        "active_user": active_dict,
                        "users": enriched_users,
                        "valid_scopes": list(VALID_SHARED_SCOPES),
                        "device_role": "node" if is_node_dev else "central",
                        "node_link": cur_link.to_dict() if cur_link is not None else None,
                    },
                )
                return

            if path == "/api/central/overview":
                if not self._require_admin("Solo un administrador puede acceder al panel central."):
                    return
                gpu_info: dict[str, Any] = {}
                with contextlib.suppress(Exception):
                    gpu_info = dict(_compact_hardware_vram())
                payload = build_central_overview_payload(
                    state.config,
                    active_uid=self._active_user_id(),
                    is_central=self._is_central_server(),
                    gpu_info=gpu_info,
                )
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/central/backup":
                active_u = get_user(state.config, self._active_user_id())
                if active_u is not None and active_u.role != "admin":
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": "Solo un administrador puede descargar el backup completo."},
                    )
                    return
                inc_sec = (qs.get("include_secrets", ["0"])[0] or "0").strip().lower() in {
                    "1",
                    "true",
                    "yes",
                }
                zip_bytes = export_full_central_backup_zip(state.config, include_secrets=inc_sec)
                fname = f"llmctl-central-backup-{time.strftime('%Y%m%d-%H%M')}.zip"
                self._send_bytes(
                    HTTPStatus.OK,
                    zip_bytes,
                    "application/zip",
                    extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'},
                )
                return

            if path == "/api/users/node-tokens":
                active_u = get_user(state.config, self._active_user_id())
                tokens = [t.to_public_dict() for t in (active_u.node_tokens if active_u else [])]
                self._send_json(
                    HTTPStatus.OK,
                    {"user_id": self._active_user_id(), "tokens": tokens},
                )
                return

            ucfg = self._user_config()
            if path == "/api/schedules":
                active_uid = self._active_user_id()
                is_central = self._is_central_server()
                users_list = list_users(state.config)
                user_map = {u.id: u for u in users_list}
                active_u = user_map.get(active_uid)
                active_disp = (
                    (active_u.display_name or active_u.username) if active_u else active_uid
                )
                tasks_raw = list_scheduled_tasks(ucfg)
                tasks_out = [
                    {
                        **t.to_dict(),
                        "scope": "user",
                        "target_user": t.target_user or active_uid,
                        "owner_user_id": active_uid,
                        "owner_display_name": active_disp,
                    }
                    for t in tasks_raw
                ]
                global_tasks_out: list[dict[str, Any]] = (
                    [
                        {
                            **gt.to_dict(),
                            "scope": "global",
                            "target_user": "",
                            "owner_user_id": "",
                            "owner_display_name": "Todos los nodos (Global)",
                            "read_only": False,
                        }
                        for gt in list_scheduled_tasks(state.config, is_global=True)
                    ]
                    if is_central
                    else [
                        {
                            **gt,
                            "scope": "global",
                            "target_user": "",
                            "owner_user_id": "",
                            "owner_display_name": "Servidor central (Global · solo lectura)",
                            "read_only": True,
                        }
                        for gt in load_synced_central_global_schedules(ucfg)
                    ]
                )
                all_user_tasks_out: list[dict[str, Any]] = []
                inc_all = (qs.get("include_all_users", [""])[0] or "").strip().lower() in {
                    "1",
                    "true",
                    "yes",
                }
                if is_central and inc_all and (active_u is None or active_u.role == "admin"):
                    for usr in users_list:
                        u_cfg_i = config_for_user(state.config, usr.id)
                        u_disp = usr.display_name or usr.username
                        all_user_tasks_out.extend(
                            {
                                **ut.to_dict(),
                                "scope": "user",
                                "target_user": ut.target_user or usr.id,
                                "owner_user_id": usr.id,
                                "owner_display_name": u_disp,
                            }
                            for ut in list_scheduled_tasks(u_cfg_i)
                        )
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "tasks": tasks_out,
                        "global_tasks": global_tasks_out,
                        "all_user_tasks": all_user_tasks_out,
                        "device_role": "central" if is_central else "node",
                        "active_user_id": active_uid,
                        "users": [
                            {
                                "id": u.id,
                                "username": u.username,
                                "display_name": u.display_name,
                                "role": u.role,
                            }
                            for u in users_list
                        ],
                        "suggestions": SUGGESTED_TASK_TEMPLATES,
                        "storage_path": str(schedules_db_path(ucfg)),
                        "global_storage_path": str(global_schedules_db_path(state.config)),
                        "clock": get_clock_settings(ucfg),
                    },
                )
                return

            if path == "/api/schedules/clock":
                self._send_json(HTTPStatus.OK, {"clock": get_clock_settings(ucfg)})
                return

            m_sruns = re.match(r"^/api/schedules/(\d+)/runs$", path)
            if m_sruns:
                try:
                    sched_cfg, sched_is_global, _sched_uid = self._resolve_schedule_scope(
                        qs=qs, require_admin_for_cross_scope=False
                    )
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                    return
                runs = list_scheduled_runs(
                    sched_cfg, int(m_sruns.group(1)), is_global=sched_is_global
                )
                self._send_json(HTTPStatus.OK, {"runs": [r.to_dict() for r in runs]})
                return

            if path == "/api/mcps":
                servers = load_mcp_servers(ucfg)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "servers": [s.to_public_dict() for s in servers],
                        "catalog": list_popular_mcp_catalog(),
                    },
                )
                return

            if path == "/api/nodes/connect-info":
                if not self._require_admin(
                    "Solo un administrador puede consultar la información de conexión del servidor."
                ):
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                req_name = (qs.get("name") or [""])[0]
                raw_rport = (qs.get("remote_port") or [""])[0].strip()
                req_rport: int | None = None
                if raw_rport:
                    with contextlib.suppress(ValueError):
                        req_rport = int(raw_rport)
                self._send_json(
                    HTTPStatus.OK,
                    build_central_connect_info(
                        state.config, node_name=req_name, remote_port=req_rport
                    ),
                )
                return

            if path == "/api/nodes":
                raw_nodes = load_nodes(ucfg)
                _, node_summaries = collect_hybrid_models(ucfg, timeout=1.5)
                if not node_summaries:
                    node_summaries = [n.to_public_dict() for n in raw_nodes]
                cur_link = load_node_link(state.config)
                central_status = probe_central_server(cur_link) if cur_link is not None else None
                inv_counts = get_data_inventory(ucfg).get("counts", {})
                active_u = get_user(state.config, self._active_user_id())
                is_node_dev = cur_link is not None and cur_link.enabled
                central_overview = (
                    collect_central_nodes_overview(state.config)
                    if (not is_node_dev and active_u is not None and active_u.role == "admin")
                    else []
                )
                sync_state = (
                    {
                        "auto_sync": cur_link.auto_sync,
                        "sync_interval_s": cur_link.sync_interval_s,
                        "last_heartbeat_at": cur_link.last_heartbeat_at,
                        "last_sync_at": cur_link.last_sync_at,
                        "last_sync_status": cur_link.last_sync_status,
                        "last_sync_error": cur_link.last_sync_error,
                    }
                    if cur_link is not None
                    else {
                        "auto_sync": True,
                        "mode": "central",
                        "registered_children": len(raw_nodes),
                        "online_children": sum(
                            1 for n in node_summaries if n.get("last_status") == "online"
                        ),
                    }
                )
                live_status_by_id = {
                    str(ns.get("id") or ""): str(ns.get("last_status") or "")
                    for ns in node_summaries
                    if isinstance(ns, dict)
                }
                for rn in raw_nodes:
                    live_st = live_status_by_id.get(rn.id)
                    if live_st:
                        rn.last_status = live_st
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "device_role": "node" if is_node_dev else "central",
                        "nodes": node_summaries,
                        "node_hierarchy": build_node_hierarchy(raw_nodes),
                        "central_nodes_overview": central_overview,
                        "node_sharing": (
                            active_u.node_sharing.to_dict() if active_u is not None else {}
                        ),
                        "node_link": cur_link.to_dict() if cur_link is not None else None,
                        "bridge_status": get_local_bridge_status(cur_link),
                        "central_status": central_status,
                        "sync_state": sync_state,
                        "local_data_counts": inv_counts,
                    },
                )
                return

            if path == "/api/nodes/sync/bundle":
                locked = self._locked_user_id()
                req_user = locked or (
                    (qs.get("central_user", [""])[0] or "").strip() or self._active_user_id()
                )
                target_uid = resolve_active_user_id(state.config, req_user)
                target_cfg = config_for_user(state.config, target_uid)
                raw_scopes_qs = (qs.get("scopes", [""])[0] or "").strip()
                req_scopes = (
                    [s.strip().lower() for s in raw_scopes_qs.split(",") if s.strip()]
                    if raw_scopes_qs
                    else None
                )
                req_node = str((qs.get("node") or [""])[0]).strip()
                central_globals = (
                    [
                        {
                            **gt.to_dict(),
                            "runs": [
                                r.to_dict()
                                for r in list_scheduled_runs(
                                    state.config, gt.id, limit=10, is_global=True
                                )
                            ],
                        }
                        for gt in list_scheduled_tasks(state.config, is_global=True)
                    ]
                    if self._is_central_server()
                    else None
                )
                raw_zip = export_user_data_zip(
                    target_cfg,
                    include_secrets=False,
                    scopes=req_scopes,
                    sync_node_ref=req_node,
                    central_global_schedules=central_globals,
                )
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "user_id": target_uid,
                        "central_fingerprint": compute_state_fingerprint(target_cfg),
                        "zip_bytes": len(raw_zip),
                        "content_b64": base64.b64encode(raw_zip).decode("ascii"),
                    },
                )
                return

            if path == "/api/node-link":
                if not self._require_admin(
                    "Solo un administrador puede consultar el vínculo del nodo."
                ):
                    return
                cur_link = load_node_link(state.config)
                central_status = probe_central_server(cur_link) if cur_link is not None else None
                inv_counts = get_data_inventory(ucfg).get("counts", {})
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "node_link": cur_link.to_dict() if cur_link is not None else None,
                        "bridge_status": get_local_bridge_status(cur_link),
                        "central_status": central_status,
                        "local_data_counts": inv_counts,
                    },
                )
                return

            if path == "/api/fs/browse":
                qs = urllib.parse.parse_qs(parsed.query)
                q_str = (qs.get("q") or [""])[0]
                try:
                    lim = max(1, min(60, int((qs.get("limit") or ["25"])[0])))
                except ValueError:
                    lim = 25
                entries = browse_filesystem_entries(
                    q_str,
                    limit=lim,
                    allowed_roots=self._user_allowed_fs_roots(ucfg),
                )
                self._send_json(HTTPStatus.OK, {"entries": entries, "query": q_str})
                return

            if path == "/api/skills":
                skills_list = [
                    {
                        "name": sk.name,
                        "description": sk.description,
                        "path": str(sk.path),
                    }
                    for sk in list_skills(ucfg.skills_dir)
                ]
                self._send_json(
                    HTTPStatus.OK,
                    {"skills": skills_list, "skills_dir": str(ucfg.skills_dir)},
                )
                return

            if path == "/api/memory":
                mem = load_user_memory(ucfg)
                self._send_json(HTTPStatus.OK, mem.to_dict())
                return

            if path == "/api/rag/stats":
                from llmctl.rag import get_rag_stats, load_rag_config

                rag_data = get_rag_stats(ucfg)
                rag_cfg = load_rag_config(ucfg)
                raw_emb = rag_data.get("embeddings_total")
                emb_count = int(raw_emb) if isinstance(raw_emb, int) else 0
                rag_data["configured_embed_model"] = rag_cfg.get("embed_model", "")
                rag_data["embeddings_enabled"] = bool(
                    rag_cfg.get("embeddings_enabled") or emb_count > 0
                )
                self._send_json(HTTPStatus.OK, rag_data)
                return

            if path == "/api/ssh":
                active_u = get_user(state.config, self._active_user_id())
                if active_u is not None and active_u.role != "admin":
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": "Solo un administrador puede consultar sesiones SSH."},
                    )
                    return
                from llmctl.ssh_sessions import list_ssh_connections

                conns = list_ssh_connections(include_incoming=False, tunnels_only=False)
                self._send_json(
                    HTTPStatus.OK,
                    {"connections": [c.to_dict() for c in conns]},
                )
                return

            if path == "/api/projects":
                projects = list_projects(ucfg)
                self._send_json(
                    HTTPStatus.OK,
                    {"projects": [p.to_dict() for p in projects]},
                )
                return

            m_proj = re.match(r"^/api/projects/([A-Za-z0-9_-]+)$", path)
            if m_proj:
                proj = get_project(ucfg, m_proj.group(1))
                if proj is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Project not found"})
                    return
                convs = list_web_conversations(ucfg, limit=100, project_id=proj.id)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "project": proj.to_dict(),
                        "conversations": [c.to_dict(include_messages=False) for c in convs],
                    },
                )
                return

            if path == "/api/conversations":
                q_term = (qs.get("q", [""])[0] or "").strip() or None
                proj_filter: str | None = None
                if "project_id" in qs:
                    proj_filter = (qs.get("project_id", [""])[0] or "").strip()
                try:
                    limit = max(1, min(200, int(qs.get("limit", ["30"])[0])))
                    offset = max(0, int(qs.get("offset", ["0"])[0]))
                except ValueError:
                    limit, offset = 30, 0
                if q_term:
                    items, total = search_web_conversations_rag(
                        ucfg,
                        q_term,
                        limit=limit,
                        offset=offset,
                        project_id=proj_filter,
                    )
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "conversations": items,
                            "total": total,
                            "has_more": (offset + len(items)) < total,
                            "retention_days": CONVERSATION_RETENTION_DAYS,
                            "rag_search": True,
                        },
                    )
                    return
                convs = list_web_conversations(
                    ucfg,
                    limit=limit,
                    offset=offset,
                    search=None,
                    project_id=proj_filter,
                )
                total = count_web_conversations(ucfg, search=None, project_id=proj_filter)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "conversations": [c.to_dict(include_messages=False) for c in convs],
                        "total": total,
                        "has_more": (offset + len(convs)) < total,
                        "retention_days": CONVERSATION_RETENTION_DAYS,
                        "rag_search": False,
                    },
                )
                return

            m_conv = re.match(r"^/api/conversations/([A-Za-z0-9_-]+)$", path)
            if m_conv:
                conv = get_web_conversation(ucfg, m_conv.group(1))
                if conv is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Conversation not found"})
                    return
                self._send_json(HTTPStatus.OK, conv.to_dict(include_messages=True))
                return

            if path == "/api/privacy/inventory":
                self._send_json(HTTPStatus.OK, get_data_inventory(ucfg))
                return

            if path == "/api/privacy/export":
                inc_sec = (qs.get("include_secrets", ["0"])[0] or "").strip().lower() in {
                    "1",
                    "true",
                    "yes",
                }
                zip_bytes = export_user_data_zip(ucfg, include_secrets=inc_sec)
                self._send_bytes(
                    HTTPStatus.OK,
                    zip_bytes,
                    "application/zip",
                    extra_headers={
                        "Content-Disposition": 'attachment; filename="llmctl-mis-datos.zip"'
                    },
                )
                return

            if path == "/api/notifications/config":
                ns = load_notification_settings(ucfg)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "notifications": ns.to_public_dict(),
                        "telegram_status": get_active_telegram_status(ucfg),
                    },
                )
                return

            if path == "/api/notifications/events":
                sub_user_id = self._active_user_id()
                self._send_sse_headers()
                bus = get_notification_bus()
                sub_q = bus.subscribe()
                try:
                    if not self._write_sse(
                        "ready",
                        {
                            "ts": int(time.time()),
                            "boot_id": state.boot_id,
                            "version": __version__,
                            "user_id": sub_user_id,
                        },
                    ):
                        return
                    while not state.shutdown_event.is_set():
                        try:
                            ev = sub_q.get(timeout=20.0)
                        except queue.Empty:
                            if state.shutdown_event.is_set():
                                return
                            if not self._write_sse("ping", {"ts": int(time.time())}):
                                return
                            continue
                        if ev.get("event") == "__shutdown__" or state.shutdown_event.is_set():
                            return
                        ev_uid = str(ev.get("user_id") or "").strip()
                        if ev_uid and ev_uid != sub_user_id:
                            continue
                        ev_name = str(ev.get("event") or "scheduled_done")
                        if not self._write_sse(ev_name, ev):
                            return
                finally:
                    bus.unsubscribe(sub_q)
                return

            if path == "/api/update/check":
                chk = check_latest_release()
                act_u = get_user(state.config, self._active_user_id())
                is_admin = act_u is None or act_u.role == "admin"
                all_nodes = collect_update_nodes(
                    state.config if is_admin else ucfg, all_users=is_admin
                )
                ssh_nodes = sum(1 for n in all_nodes if n.enabled and n.ssh_target.strip())
                auto_sync_nodes = sum(
                    1
                    for n in all_nodes
                    if n.enabled
                    and not n.ssh_target.strip()
                    and (n.auto_registered or bool(n.last_seen_at.strip()))
                )
                self._send_json(
                    HTTPStatus.OK,
                    {
                        **chk.to_dict(),
                        "nodes_total": len([n for n in all_nodes if n.enabled]),
                        "nodes_with_ssh": ssh_nodes,
                        "nodes_auto_sync": auto_sync_nodes,
                    },
                )
                return

            if path == "/api/models/presets":
                managed = list_managed_presets(state.config, check_router=True)
                loaded_n = sum(1 for m in managed if m.get("router_status") == "loaded")
                _, node_summaries = collect_hybrid_models(ucfg, timeout=1.5)
                if not node_summaries:
                    node_summaries = [n.to_public_dict() for n in load_nodes(ucfg)]
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "presets": managed,
                        "nodes": node_summaries,
                        "models_max": state.config.models_max,
                        "loaded_count": loaded_n,
                        "hardware": _compact_hardware_vram(),
                        "hardware_limits": compute_hardware_edit_limits(),
                        "parallel_recommendation": recommend_parallel_models(
                            state.config, managed_presets=managed
                        ),
                    },
                )
                return

            if path == "/api/models/search":
                q_hf = (qs.get("q") or [""])[0]
                trusted_only = (qs.get("trusted") or ["0"])[0] in {"1", "true", "yes"}
                try:
                    lim = max(1, min(25, int((qs.get("limit") or ["12"])[0])))
                except ValueError:
                    lim = 12
                try:
                    results = search_hf_gguf_models(
                        state.config, q_hf, limit=lim, only_trusted=trusted_only
                    )
                except (HttpError, ValueError, OSError) as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": safe_web_error(exc)})
                    return
                self._send_json(HTTPStatus.OK, {"results": results})
                return

            if path == "/api/system/health":
                if not self._require_admin(
                    "Solo un administrador puede consultar el diagnóstico del sistema."
                ):
                    return
                try:
                    lines_n = max(10, min(200, int((qs.get("lines") or ["80"])[0])))
                except ValueError:
                    lines_n = 80
                from llmctl.rag import get_rag_stats

                health_payload = collect_system_health(state.config, log_lines=lines_n)
                health_payload["rag"] = get_rag_stats(ucfg)
                self._send_json(HTTPStatus.OK, health_payload)
                return

            m_pfiles = re.match(r"^/api/projects/([A-Za-z0-9_-]+)/files$", path)
            if m_pfiles:
                pid = m_pfiles.group(1)
                files = list_project_files(ucfg, pid)
                from llmctl.rag import get_rag_stats

                self._send_json(
                    HTTPStatus.OK,
                    {
                        "files": [f.to_dict() for f in files],
                        "rag": get_rag_stats(ucfg),
                    },
                )
                return

            if path == "/api/research/history":
                q_term = (qs.get("q", [""])[0] or "").strip() or None
                try:
                    limit = max(1, min(200, int(qs.get("limit", ["30"])[0])))
                    offset = max(0, int(qs.get("offset", ["0"])[0]))
                except ValueError:
                    limit, offset = 30, 0
                entries = list_research_reports(ucfg, limit=limit, offset=offset, search=q_term)
                total = count_research_reports(ucfg, search=q_term)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "reports": [e.to_dict(include_report=False) for e in entries],
                        "total": total,
                        "has_more": (offset + len(entries)) < total,
                    },
                )
                return

            m_hist = re.match(r"^/api/research/history/(\d+)$", path)
            if m_hist:
                entry = get_research_report(ucfg, int(m_hist.group(1)))
                if entry is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Report not found"})
                    return
                self._send_json(HTTPStatus.OK, entry.to_dict(include_report=True))
                return

            m_exp = re.match(r"^/api/research/export/(\d+)$", path)
            if m_exp:
                entry = get_research_report(ucfg, int(m_exp.group(1)))
                if entry is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Report not found"})
                    return
                fmt = (qs.get("format", ["md"])[0] or "md").strip().lower()
                self._send_report_download(
                    entry.report_md,
                    title=entry.topic,
                    subtitle=f"Model: {entry.alias} | Rigor: {entry.rigor_level}/5",
                    fmt=fmt,
                )
                return

            m_ev = re.match(r"^/api/research/([a-f0-9]+)/events$", path)
            if m_ev:
                job = state.get_job(m_ev.group(1), user_id=self._active_user_id())
                if job is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Research job not found"})
                    return
                self._send_sse_headers()
                # Cursor-based replay & live streaming over history_events (no duplicates/drops)
                idx = 0
                while not state.shutdown_event.is_set():
                    with job.cond:
                        if (
                            idx >= len(job.history_events)
                            and not job.done
                            and not state.shutdown_event.is_set()
                        ):
                            job.cond.wait(timeout=15.0)
                        batch = list(job.history_events[idx:])
                        is_done = job.done
                    if state.shutdown_event.is_set():
                        return
                    if batch:
                        for item in batch:
                            if not self._write_sse(item["event"], item["data"]):
                                return
                            idx += 1
                        continue
                    if is_done:
                        break
                    if not self._write_sse("ping", {"ts": int(time.time())}):
                        return
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_DELETE(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if state.proxy_enabled and is_llama_proxy_path(parsed.path):
                self._proxy_to_upstream("DELETE")
                return
            if not self._require_auth(parsed.path):
                return
            ucfg = self._user_config()
            if parsed.path == "/api/node-link":
                if not self._require_admin(
                    "Solo un administrador puede desvincular este dispositivo."
                ):
                    return
                removed = clear_node_link(state.config)
                publish_live_event("nodes_updated")
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_nt_del = re.match(r"^/api/users/node-tokens/([A-Za-z0-9_-]+)$", parsed.path)
            if m_nt_del:
                removed = revoke_user_node_token(
                    state.config, self._active_user_id(), m_nt_del.group(1)
                )
                if removed:
                    publish_live_event("users_updated", user_id=self._active_user_id())
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_space_del = re.match(r"^/api/users/shared-spaces/([A-Za-z0-9_-]+)$", parsed.path)
            if m_space_del:
                removed = delete_user_shared_space(
                    state.config, self._active_user_id(), m_space_del.group(1)
                )
                if removed:
                    with contextlib.suppress(Exception):
                        from llmctl.rag import index_shared_spaces

                        index_shared_spaces(ucfg)
                    publish_live_event("nodes_updated")
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_user_del = re.match(r"^/api/users/([A-Za-z0-9_-]+)$", parsed.path)
            if m_user_del:
                target_uid = m_user_del.group(1)
                active_uid = self._active_user_id()
                _auth_ok, sess_bound_uid, auth_kind = self._authenticated_identity()
                caller_is_admin = self._is_admin()
                if target_uid != active_uid and not caller_is_admin:
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": "Solo un administrador puede eliminar a otros usuarios."},
                    )
                    return
                qs_del = urllib.parse.parse_qs(parsed.query)
                purge_flag = (qs_del.get("purge_data", ["0"])[0] or "").lower() in {
                    "1",
                    "true",
                    "yes",
                }
                try:
                    removed = delete_user(state.config, target_uid, purge_data=purge_flag)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                extra_hdrs: list[tuple[str, str]] | None = None
                switched_to_default = False
                if removed:
                    state.revoke_user_sessions(target_uid)
                    if target_uid == active_uid:
                        if auth_kind == "session" and sess_bound_uid == target_uid:
                            # Self-deletion of session-bound user: clear session & user cookies.
                            extra_hdrs = [
                                (
                                    "Set-Cookie",
                                    "llmctl_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0",
                                ),
                                (
                                    "Set-Cookie",
                                    "llmctl_user=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0",
                                ),
                            ]
                        elif caller_is_admin or not state.login_required():
                            switched_to_default = True
                            extra_hdrs = [
                                (
                                    "Set-Cookie",
                                    "llmctl_user=default; Path=/; HttpOnly; SameSite=Lax",
                                )
                            ]
                    publish_live_event("users_updated", deleted_user_id=target_uid)
                self._send_json(
                    HTTPStatus.OK,
                    {"deleted": removed, "switched_to_default": switched_to_default},
                    extra_headers=extra_hdrs,
                )
                return
            m_att = re.match(r"^/api/attachments/([a-f0-9]+)$", parsed.path)
            if m_att:
                removed = state.delete_attachment(m_att.group(1), user_id=self._active_user_id())
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_cmd = re.match(r"^/api/commands/([A-Za-z0-9_-]+)$", parsed.path)
            if m_cmd:
                name = urllib.parse.unquote(m_cmd.group(1))
                removed = delete_custom_slash_command(ucfg, name)
                if not removed:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Comando no encontrado"})
                    return
                publish_live_event("commands_updated", name=name, user_id=self._active_user_id())
                self._send_json(HTTPStatus.OK, {"deleted": True, "name": name})
                return
            m_sk = re.match(r"^/api/skills/([A-Za-z0-9._-]+)$", parsed.path)
            if m_sk:
                sk_name = urllib.parse.unquote(m_sk.group(1))
                removed = remove_skill(ucfg.skills_dir, sk_name)
                if not removed:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Skill no encontrada"})
                    return
                publish_live_event("commands_updated", user_id=self._active_user_id())
                self._send_json(HTTPStatus.OK, {"deleted": True, "name": sk_name})
                return
            del_qs = urllib.parse.parse_qs(parsed.query)
            m_srun_del = re.match(r"^/api/schedules/runs/(\d+)$", parsed.path)
            if m_srun_del:
                try:
                    sched_cfg, sched_is_global, _sched_uid = self._resolve_schedule_scope(qs=del_qs)
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                    return
                removed = delete_scheduled_run(
                    sched_cfg, int(m_srun_del.group(1)), is_global=sched_is_global
                )
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_sruns_clr = re.match(r"^/api/schedules/(\d+)/runs$", parsed.path)
            if m_sruns_clr:
                try:
                    sched_cfg, sched_is_global, _sched_uid = self._resolve_schedule_scope(qs=del_qs)
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                    return
                cleared = clear_scheduled_runs(
                    sched_cfg, int(m_sruns_clr.group(1)), is_global=sched_is_global
                )
                self._send_json(HTTPStatus.OK, {"deleted_count": cleared})
                return
            m_sched = re.match(r"^/api/schedules/(\d+)$", parsed.path)
            if m_sched:
                try:
                    sched_cfg, sched_is_global, sched_uid = self._resolve_schedule_scope(qs=del_qs)
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                    return
                removed = delete_scheduled_task(
                    sched_cfg, int(m_sched.group(1)), is_global=sched_is_global
                )
                if removed:
                    if sched_is_global:
                        publish_live_event("schedule_updated", scope="global")
                    else:
                        publish_live_event("schedule_updated", user_id=sched_uid)
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            if parsed.path == "/api/memory":
                cleared = clear_user_memory(ucfg)
                self._publish_user_event("memory_updated", added=0)
                self._send_json(HTTPStatus.OK, {"cleared": cleared})
                return
            m_mem = re.match(r"^/api/memory/facts/([A-Za-z0-9_-]+)$", parsed.path)
            if m_mem:
                removed = delete_user_fact(ucfg, m_mem.group(1))
                if removed:
                    self._publish_user_event("memory_updated", added=0)
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_pfile_del = re.match(
                r"^/api/projects/([A-Za-z0-9_-]+)/files/([A-Za-z0-9_-]+)$", parsed.path
            )
            if m_pfile_del:
                removed = delete_project_file(ucfg, m_pfile_del.group(1), m_pfile_del.group(2))
                if removed:
                    self._publish_user_event("projects_updated", project_id=m_pfile_del.group(1))
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_proj_del = re.match(r"^/api/projects/([A-Za-z0-9_-]+)$", parsed.path)
            if m_proj_del:
                removed = delete_project(ucfg, m_proj_del.group(1))
                if removed:
                    self._publish_user_event("projects_updated")
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_mod_del = re.match(r"^/api/models/([^/]+)$", parsed.path)
            if m_mod_del:
                if not self._require_admin("Solo un administrador puede eliminar modelos."):
                    return
                alias = urllib.parse.unquote(m_mod_del.group(1))
                try:
                    res = remove_preset_from_web(state.config, alias)
                except (KeyError, FileNotFoundError) as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": safe_web_error(exc)})
                    return
                publish_live_event("models_updated", alias=alias)
                self._send_json(HTTPStatus.OK, res)
                return
            m_mcp = re.match(r"^/api/mcps/([A-Za-z0-9_-]+)$", parsed.path)
            if m_mcp:
                removed = delete_mcp_server(ucfg, m_mcp.group(1))
                if removed:
                    self._publish_user_event("mcp_updated")
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_node = re.match(r"^/api/nodes/([A-Za-z0-9_-]+)$", parsed.path)
            if m_node:
                removed = delete_node(ucfg, m_node.group(1))
                if removed:
                    with contextlib.suppress(Exception):
                        from llmctl.rag import index_shared_spaces

                        index_shared_spaces(ucfg)
                    self._publish_user_event("nodes_updated")
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_conv = re.match(r"^/api/conversations/([A-Za-z0-9_-]+)$", parsed.path)
            if m_conv:
                removed = delete_web_conversation(ucfg, m_conv.group(1))
                if removed:
                    self._publish_user_event("conversations_updated")
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_rep = re.match(r"^/api/research/history/(\d+)$", parsed.path)
            if m_rep:
                removed = delete_research_report(ucfg, int(m_rep.group(1)))
                self._send_json(HTTPStatus.OK, {"deleted": removed})
                return
            m_ssh = re.match(r"^/api/ssh/(\d+)$", parsed.path)
            if m_ssh:
                active_u = get_user(state.config, self._active_user_id())
                if active_u is not None and active_u.role != "admin":
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": "Solo un administrador puede cerrar sesiones SSH."},
                    )
                    return
                from llmctl.ssh_sessions import close_ssh_connection

                result = close_ssh_connection(int(m_ssh.group(1)), force=False)
                status = HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_REQUEST
                self._send_json(status, result)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if state.proxy_enabled and is_llama_proxy_path(path):
                self._proxy_to_upstream("POST")
                return
            body = self._read_json_body()
            if body is None:
                return

            if path == "/api/auth/login":
                if not state.login_required():
                    self._send_json(HTTPStatus.OK, {"ok": True, "require_login": False})
                    return
                client_ip = str(self.client_address[0]) or "unknown"
                allowed, retry_after = state.login_limiter.check(client_ip)
                if not allowed:
                    self._send_json(
                        HTTPStatus.TOO_MANY_REQUESTS,
                        {
                            "ok": False,
                            "error": (
                                f"Demasiados intentos fallidos. Espera {retry_after}s "
                                "antes de volver a intentarlo."
                            ),
                            "retry_after": retry_after,
                        },
                        extra_headers={"Retry-After": str(retry_after)},
                    )
                    return
                pw = str(body.get("password") or "")
                req_uname = str(body.get("username") or "").strip()
                authed_acc = authenticate_user_credentials(state.config, req_uname, pw)
                if (
                    authed_acc is None
                    and not req_uname
                    and state.config.homelab_password_hash
                    and verify_web_password(pw, state.config.homelab_password_hash)
                ):
                    authed_acc = get_user(state.config, "default")
                if authed_acc is None:
                    state.login_limiter.record_failure(client_ip)
                    self._send_json(
                        HTTPStatus.UNAUTHORIZED,
                        {"ok": False, "error": "Usuario o contraseña incorrectos."},
                    )
                    return
                state.login_limiter.reset(client_ip)
                tok = state.create_session(user_id=authed_acc.id)
                cookie = f"llmctl_session={tok}; Path=/; HttpOnly; SameSite=Strict; Max-Age=604800"
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "authenticated": True,
                        "user": authed_acc.to_dict(),
                    },
                    extra_headers={"Set-Cookie": cookie},
                )
                return

            if path == "/api/auth/logout":
                state.revoke_session(self._extract_session_cookie())
                cookie = "llmctl_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
                self._send_json(
                    HTTPStatus.OK,
                    {"ok": True, "authenticated": False},
                    extra_headers={"Set-Cookie": cookie},
                )
                return

            if not self._require_auth(path):
                return

            ucfg = self._user_config()

            if path == "/api/auth/sessions/revoke-others":
                cur_tok = self._extract_session_cookie()
                scope_uid = None if self._is_admin() else self._active_user_id()
                revoked = state.revoke_other_sessions(cur_tok, user_id=scope_uid)
                self._send_json(HTTPStatus.OK, {"ok": True, "revoked": revoked})
                return

            if path == "/api/update/apply":
                scope = str(body.get("scope") or "local").strip().lower()
                if scope in {"local", "all"} and not self._require_admin(
                    "Solo un administrador puede actualizar el servidor local."
                ):
                    return
                node_ref = str(body.get("node_ref") or "").strip() or None
                restart_flag = bool(body.get("restart", False))
                local_res = None
                node_results = []
                try:
                    if scope in {"local", "all"}:
                        # Defer restart until after node propagation & HTTP response so
                        # `llmctl-web` does not kill itself mid-request.
                        local_res = update_local_llmctl(restart=False)
                    if scope in {"nodes", "all"} or node_ref is not None:
                        act_u = get_user(state.config, self._active_user_id())
                        is_admin = act_u is None or act_u.role == "admin"
                        target_ver = (
                            local_res.new_version
                            if (local_res is not None and local_res.ok and local_res.new_version)
                            else ""
                        )
                        node_results = propagate_update_to_nodes(
                            state.config if is_admin else ucfg,
                            node_ref=node_ref,
                            restart=True,
                            all_users=is_admin,
                            target_version=target_ver,
                        )
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": safe_web_error(exc)})
                    return
                ok_all = (local_res is None or local_res.ok) and all(
                    r.ok or r.status in {"no_ssh", "queued"} for r in node_results
                )
                will_restart = bool(
                    restart_flag
                    and local_res is not None
                    and local_res.ok
                    and shutil.which("llmctl") is not None
                )
                local_payload = local_res.to_dict() if local_res is not None else None
                if local_payload is not None and will_restart:
                    local_payload["restarted"] = True
                self._send_json(
                    HTTPStatus.OK if ok_all else HTTPStatus.BAD_GATEWAY,
                    {
                        "ok": ok_all,
                        "restart_scheduled": will_restart,
                        "local": local_payload,
                        "nodes": [r.to_dict() for r in node_results],
                    },
                )
                if will_restart:
                    schedule_detached_restart(delay_seconds=1.2)
                return

            if path == "/api/models/parallel-limit":
                if not self._require_admin(
                    "Solo un administrador puede cambiar el límite de modelos paralelos."
                ):
                    return
                raw_max = body.get("models_max")
                try:
                    if raw_max is None:
                        raise ValueError("Indica un valor válido para models_max (1-8).")
                    res = update_models_max_from_web(state.config, int(raw_max))
                except (ValueError, TypeError, OSError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                rec = recommend_parallel_models(state.config)
                publish_live_event("models_updated", models_max=res["models_max"])
                self._send_json(HTTPStatus.OK, {**res, "parallel_recommendation": rec})
                return

            if path == "/api/commands":
                try:
                    saved_cmd = save_custom_slash_command(
                        self._user_config(),
                        name=str(body.get("name") or ""),
                        description=str(body.get("description") or ""),
                        prompt_template=str(body.get("prompt_template") or ""),
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._publish_user_event("commands_updated", name=saved_cmd.name)
                self._send_json(HTTPStatus.OK, {"command": saved_cmd.to_dict()})
                return

            if path == "/api/attachments/extract":
                filename = str(body.get("filename") or "").strip()
                content_b64 = str(body.get("content_b64") or "").strip()
                if not filename or not content_b64:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST, {"error": "Missing filename or content_b64"}
                    )
                    return
                if "," in content_b64 and content_b64.startswith("data:"):
                    content_b64 = content_b64.split(",", 1)[1]
                try:
                    raw_bytes = base64.b64decode(content_b64, validate=True)
                    extracted = extract_attachments_from_bytes(filename, raw_bytes)
                except (ValueError, AttachmentError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return

                include_text = bool(body.get("include_text", False))
                store_att = bool(body.get("store", not include_text))
                items: list[dict[str, object]] = []
                for att in extracted:
                    summary = att.to_summary_dict()
                    if store_att:
                        aid = state.store_attachment(att, user_id=self._active_user_id())
                        summary["id"] = aid
                    if att.kind == "image" and att.data_url:
                        summary["thumbnail_url"] = att.data_url
                    if include_text and att.text:
                        summary["text"] = att.text[:32000]
                    items.append(summary)
                self._send_json(HTTPStatus.OK, {"attachments": items})
                return

            if path == "/api/attachments/path":
                raw_p = str(body.get("path") or "").strip()
                if not raw_p:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing path"})
                    return
                ucfg_att = self._user_config()
                try:
                    extracted = load_any_path_spec(
                        raw_p,
                        nodes=load_nodes(ucfg_att),
                        allowed_roots=self._user_allowed_fs_roots(ucfg_att),
                    )
                except (ValueError, OSError, AttachmentError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                items = []
                for att in extracted:
                    summary = att.to_summary_dict()
                    summary["id"] = state.store_attachment(att, user_id=self._active_user_id())
                    if att.kind == "image" and att.data_url:
                        summary["thumbnail_url"] = att.data_url
                    items.append(summary)
                self._send_json(HTTPStatus.OK, {"attachments": items})
                return

            if path == "/api/attachments/folder":
                folder_name = str(body.get("folder_name") or "carpeta-local").strip()
                files_list = body.get("files")
                if not isinstance(files_list, list) or not files_list:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing files list"})
                    return
                try:
                    extracted = build_folder_attachment_from_uploads(folder_name, files_list)
                except (ValueError, AttachmentError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                items = []
                for att in extracted:
                    summary = att.to_summary_dict()
                    summary["id"] = state.store_attachment(att, user_id=self._active_user_id())
                    if att.kind == "image" and att.data_url:
                        summary["thumbnail_url"] = att.data_url
                    items.append(summary)
                self._send_json(HTTPStatus.OK, {"attachments": items})
                return

            if path == "/api/export":
                md = str(body.get("markdown") or "")
                fmt = str(body.get("format") or "md").strip().lower()
                title = str(body.get("title") or "llmctl-research").strip()
                subtitle = str(body.get("subtitle") or "").strip()
                if not md.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Empty markdown"})
                    return
                self._send_report_download(md, title=title, subtitle=subtitle, fmt=fmt)
                return

            if path == "/api/models/add":
                if not self._require_admin("Solo un administrador puede añadir modelos."):
                    return
                try:
                    res = add_preset_from_web(
                        state.config,
                        hf_repo=str(body.get("hf_repo") or ""),
                        model_path=str(body.get("model_path") or ""),
                        alias=str(body.get("alias") or ""),
                        auto_tune=bool(body.get("auto_tune", True)),
                    )
                except PresetDuplicateError as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": safe_web_error(exc)})
                    return
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                except (HttpError, OSError) as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": safe_web_error(exc)})
                    return
                publish_live_event("models_updated")
                self._send_json(HTTPStatus.CREATED, res)
                return

            if path == "/api/models/tune":
                if not self._require_admin("Solo un administrador puede ajustar modelos."):
                    return
                alias = str(body.get("alias") or body.get("model") or "").strip()
                raw_ctx = body.get("ctx_size")
                ctx_opt: int | None = None
                if raw_ctx is not None and str(raw_ctx).strip():
                    try:
                        ctx_opt = int(str(raw_ctx).strip())
                    except ValueError:
                        ctx_opt = None
                try:
                    res = tune_preset_from_web(
                        state.config, alias, ctx_size=ctx_opt, apply=bool(body.get("apply", True))
                    )
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": safe_web_error(exc)})
                    return
                except (ValueError, HttpError, OSError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                if body.get("apply", True):
                    publish_live_event("models_updated", alias=alias)
                self._send_json(HTTPStatus.OK, res)
                return

            m_pfile_add = re.match(r"^/api/projects/([A-Za-z0-9_-]+)/files$", path)
            if m_pfile_add:
                pid = m_pfile_add.group(1)
                filename = str(body.get("filename") or "documento.txt").strip()
                content_b64 = str(body.get("content_b64") or "").strip()
                raw_text = str(body.get("text") or "").strip()
                size_b = 0
                if content_b64:
                    if "," in content_b64 and content_b64.startswith("data:"):
                        content_b64 = content_b64.split(",", 1)[1]
                    try:
                        raw_bytes = base64.b64decode(content_b64, validate=True)
                        size_b = len(raw_bytes)
                        extracted = extract_attachments_from_bytes(filename, raw_bytes)
                    except (ValueError, AttachmentError) as exc:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                        return
                    raw_text = "\n\n".join(a.text for a in extracted if a.text.strip())
                try:
                    pf = add_project_file(ucfg, pid, filename, raw_text, size_bytes=size_b)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": safe_web_error(exc)})
                    return
                except PresetDuplicateError as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": safe_web_error(exc)})
                    return
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                self._publish_user_event("projects_updated", project_id=pid)
                self._send_json(HTTPStatus.CREATED, {"file": pf.to_dict()})
                return

            if path == "/api/models/load":
                alias = str(body.get("model") or "").strip()
                if not alias:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Falta el alias del modelo."})
                    return
                before_hw = _compact_hardware_vram()
                before_used = before_hw.get("vram_used_gb")
                infer_cfg, infer_model, infer_node = resolve_inference_target(ucfg, alias)
                safety_notice = ""
                if infer_node is None:
                    with contextlib.suppress(Exception):
                        safety = enforce_memory_safety_before_run(state.config, infer_model)
                        safety_notice = str(safety.get("reason") or "")
                ok, detail = load_model_via_api(
                    infer_cfg, infer_model, timeout=300.0, requester=request_json
                )
                clear_runtime_ctx_size(infer_cfg.api_root, infer_model)
                after_hw = _compact_hardware_vram()
                after_used = after_hw.get("vram_used_gb")
                _, rows = list_router_models(state.config, timeout=1.5)
                loaded_now = [
                    str(r["id"]) for r in rows if str(r.get("status") or "").lower() == "loaded"
                ]
                model_vram: float | None = None
                if ok and isinstance(after_used, (int, float)) and after_used > 0:
                    if isinstance(before_used, (int, float)) and after_used > before_used + 0.15:
                        model_vram = round(float(after_used - before_used), 2)
                    elif len(loaded_now) <= 1:
                        model_vram = round(float(after_used), 2)
                    state.record_model_vram(alias, model_vram, active_loaded=loaded_now)
                if ok:
                    publish_live_event(
                        "models_updated",
                        alias=alias,
                        loaded_model=alias,
                        loaded_models=loaded_now,
                    )
                clean_detail = detail if ok else simplify_error_message(detail)
                self._send_json(
                    HTTPStatus.OK if ok else HTTPStatus.BAD_GATEWAY,
                    {
                        "ok": ok,
                        "model": alias,
                        "detail": clean_detail,
                        "safety_notice": safety_notice,
                        **({} if ok else {"error": clean_detail}),
                        "hardware": after_hw,
                        "model_vram_gb": model_vram,
                        "loaded_models": loaded_now,
                    },
                )
                return

            if path == "/api/models/unload":
                unload_all = bool(body.get("all", False))
                alias = str(body.get("model") or "").strip()
                if unload_all or not alias:
                    ok, detail = try_api_unload(state.config, timeout=20.0)
                    if ok:
                        state.clear_model_vram()
                        publish_live_event("models_updated", loaded_models=[])
                    clean_detail = detail if ok else simplify_error_message(detail)
                    self._send_json(
                        HTTPStatus.OK if ok else HTTPStatus.BAD_GATEWAY,
                        {
                            "ok": ok,
                            "detail": clean_detail,
                            **({} if ok else {"error": clean_detail}),
                            "hardware": _compact_hardware_vram(),
                            "loaded_models": [],
                        },
                    )
                    return
                infer_cfg, infer_model, _ = resolve_inference_target(ucfg, alias)
                ok, detail = unload_model_via_api(
                    infer_cfg, infer_model, timeout=20.0, requester=request_json
                )
                clear_runtime_ctx_size(infer_cfg.api_root, infer_model)
                if ok:
                    state.clear_model_vram(alias)
                _, rows = list_router_models(state.config, timeout=1.5)
                loaded_now = [
                    str(r["id"]) for r in rows if str(r.get("status") or "").lower() == "loaded"
                ]
                if ok:
                    publish_live_event("models_updated", alias=alias, loaded_models=loaded_now)
                clean_detail = detail if ok else simplify_error_message(detail)
                self._send_json(
                    HTTPStatus.OK if ok else HTTPStatus.BAD_GATEWAY,
                    {
                        "ok": ok,
                        "model": alias,
                        "detail": clean_detail,
                        **({} if ok else {"error": clean_detail}),
                        "hardware": _compact_hardware_vram(),
                        "loaded_models": loaded_now,
                    },
                )
                return

            if path == "/api/chat":
                self._handle_chat_stream(body)
                return

            if path == "/api/research/plan":
                self._handle_research_plan(body)
                return

            if path == "/api/research/start":
                self._handle_research_start(body)
                return

            m_rcancel = re.match(r"^/api/research/([a-f0-9]+)/cancel$", path)
            if m_rcancel:
                job = state.get_job(m_rcancel.group(1), user_id=self._active_user_id())
                if job is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Research job not found"})
                    return
                job.cancel()
                self._send_json(HTTPStatus.OK, {"ok": True, "cancelled": True})
                return

            if path == "/api/users":
                active_u = get_user(state.config, self._active_user_id())
                if active_u is not None and active_u.role != "admin":
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": "Solo un administrador puede crear usuarios."},
                    )
                    return
                try:
                    acc = create_user(
                        state.config,
                        username=str(body.get("username") or ""),
                        display_name=str(body.get("display_name") or ""),
                        role=str(body.get("role") or "member"),
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                publish_live_event("users_updated", created_user_id=acc.id)
                self._send_json(HTTPStatus.CREATED, {"user": acc.to_dict()})
                return

            if path == "/api/users/switch":
                req_uid = str(body.get("user_id") or body.get("username") or "").strip()
                target_u = get_user(state.config, req_uid)
                if target_u is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Usuario no encontrado."})
                    return
                locked = self._locked_user_id()
                if locked is not None and target_u.id != locked:
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": "Tu sesión no tiene permisos para cambiar a otro usuario."},
                    )
                    return
                cookie_val = (
                    f"llmctl_user={urllib.parse.quote(target_u.id)}; Path=/; HttpOnly; SameSite=Lax"
                )
                self._send_json(
                    HTTPStatus.OK,
                    {"active_user_id": target_u.id, "active_user": target_u.to_dict()},
                    extra_headers={"Set-Cookie": cookie_val},
                )
                return

            if path == "/api/users/node-tokens":
                active_uid = self._active_user_id()
                active_u = get_user(state.config, active_uid)
                req_uid = str(body.get("user_id") or "").strip()
                target_uid = (
                    resolve_active_user_id(state.config, req_uid)
                    if (req_uid and (active_u is None or active_u.role == "admin"))
                    else active_uid
                )
                label = str(body.get("label") or "Nodo secundario").strip()
                try:
                    rec_meta, raw_tok = create_user_node_token(
                        state.config, target_uid, label=label
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                publish_live_event("users_updated", user_id=target_uid)
                self._send_json(
                    HTTPStatus.CREATED,
                    {"ok": True, "token": raw_tok, "record": rec_meta, "user_id": target_uid},
                )
                return

            if path == "/api/users/shared-spaces":
                uid = self._active_user_id()
                raw_scopes = body.get("scopes")
                raw_nodes = body.get("node_ids")
                try:
                    sp = add_user_shared_space(
                        state.config,
                        uid,
                        name=str(body.get("name") or ""),
                        location=str(body.get("location") or ""),
                        scopes=(
                            [str(s) for s in raw_scopes] if isinstance(raw_scopes, list) else None
                        ),
                        node_ids=(
                            [str(n) for n in raw_nodes] if isinstance(raw_nodes, list) else None
                        ),
                        description=str(body.get("description") or ""),
                        strict_containment=True,
                        restrict_to_user_vault=not self._is_admin(),
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                updated_u = get_user(state.config, uid)
                with contextlib.suppress(Exception):
                    from llmctl.rag import index_shared_spaces

                    index_shared_spaces(ucfg)
                publish_live_event("nodes_updated", user_id=uid)
                self._send_json(
                    HTTPStatus.CREATED,
                    {
                        "space": sp.to_dict(),
                        "node_sharing": (
                            updated_u.node_sharing.to_dict() if updated_u is not None else {}
                        ),
                    },
                )
                return

            if path == "/api/schedules":
                self._handle_schedule_create(body)
                return

            if path == "/api/schedules/clock":
                tz_val = body.get("timezone")
                off_val = body.get("offset_minutes")
                target_iso = body.get("target_iso")
                try:
                    updated_clock = save_clock_settings(
                        ucfg,
                        timezone=str(tz_val) if tz_val is not None else None,
                        offset_minutes=(int(off_val) if off_val is not None else None),
                        target_iso=(str(target_iso) if target_iso is not None else None),
                    )
                except (ValueError, TypeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._publish_user_event("schedule_updated")
                self._send_json(HTTPStatus.OK, {"clock": updated_clock})
                return

            m_stog = re.match(r"^/api/schedules/(\d+)/toggle$", path)
            if m_stog:
                post_qs = urllib.parse.parse_qs(parsed.query)
                try:
                    sched_cfg, sched_is_global, sched_uid = self._resolve_schedule_scope(
                        body=body, qs=post_qs
                    )
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                    return
                updated = toggle_scheduled_task(
                    sched_cfg,
                    int(m_stog.group(1)),
                    bool(body.get("enabled", True)),
                    is_global=sched_is_global,
                )
                if updated is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Task not found"})
                    return
                if sched_is_global:
                    publish_live_event("schedule_updated", task_id=updated.id, scope="global")
                else:
                    publish_live_event("schedule_updated", task_id=updated.id, user_id=sched_uid)
                self._send_json(HTTPStatus.OK, {"task": updated.to_dict()})
                return

            m_srun = re.match(r"^/api/schedules/(\d+)/run$", path)
            if m_srun:
                post_qs = urllib.parse.parse_qs(parsed.query)
                try:
                    sched_cfg, sched_is_global, _sched_uid = self._resolve_schedule_scope(
                        body=body, qs=post_qs
                    )
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                    return
                try:
                    if sched_is_global:
                        run_res = execute_global_scheduled_task(state.config, int(m_srun.group(1)))
                    else:
                        run_res = execute_scheduled_task(sched_cfg, int(m_srun.group(1)))
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, {"run": run_res.to_dict()})
                return

            if path == "/api/conversations":
                raw_msgs = body.get("messages")
                if not isinstance(raw_msgs, list):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing messages list"})
                    return
                saved_conv = save_web_conversation(
                    ucfg,
                    conv_id=str(body.get("id") or "").strip() or None,
                    title=str(body.get("title") or "").strip() or "Conversación",
                    model=str(body.get("model") or state.default_model).strip(),
                    messages=raw_msgs,
                    project_id=str(body.get("project_id") or "").strip(),
                )
                self._publish_user_event("conversations_updated", id=saved_conv.id)
                self._send_json(
                    HTTPStatus.OK,
                    {"conversation": saved_conv.to_dict(include_messages=False)},
                )
                return

            if path == "/api/skills":
                action = str(body.get("action") or "add").strip().lower()
                if action == "import":
                    imported = import_local_skills(ucfg.skills_dir)
                    publish_live_event("commands_updated", user_id=self._active_user_id())
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "installed": imported,
                            "skills": [
                                {
                                    "name": sk.name,
                                    "description": sk.description,
                                    "path": str(sk.path),
                                }
                                for sk in list_skills(ucfg.skills_dir)
                            ],
                        },
                    )
                    return
                source = str(body.get("source") or "").strip()
                skill_filter = str(body.get("skill_name") or "").strip() or None
                if not source:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Indica un repositorio GitHub (ej: owner/repo)."},
                    )
                    return
                try:
                    installed = install_skill_from_github(
                        source, ucfg.skills_dir, skill_filter=skill_filter
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": safe_web_error(exc)})
                    return
                publish_live_event("commands_updated", user_id=self._active_user_id())
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "installed": installed,
                        "skills": [
                            {
                                "name": sk.name,
                                "description": sk.description,
                                "path": str(sk.path),
                            }
                            for sk in list_skills(ucfg.skills_dir)
                        ],
                    },
                )
                return

            if path == "/api/memory/toggle":
                store = set_user_memory_enabled(ucfg, bool(body.get("enabled", True)))
                self._publish_user_event("memory_updated", added=0)
                self._send_json(HTTPStatus.OK, store.to_dict())
                return

            if path == "/api/rag/reindex":
                from llmctl.rag import get_rag_stats, reindex_workspace_rag, save_rag_config

                use_emb = bool(body.get("embeddings", False))
                emb_model = str(body.get("embed_model") or "").strip()
                if "embed_model" in body or "embeddings" in body:
                    save_rag_config(ucfg, embed_model=emb_model, embeddings_enabled=use_emb)
                stats = reindex_workspace_rag(
                    ucfg,
                    compute_embeddings=use_emb,
                    embed_model_override=emb_model,
                )
                fresh = get_rag_stats(ucfg)
                self._send_json(HTTPStatus.OK, {"ok": True, **stats, "rag": fresh})
                return

            if path == "/api/memory/facts":
                fact_txt = str(body.get("text") or "").strip()
                fact_cat = str(body.get("category") or "contexto").strip()
                fact = add_user_fact(ucfg, fact_txt, category=fact_cat)
                if fact is None:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Recuerdo vacío o duplicado"},
                    )
                    return
                self._publish_user_event("memory_updated", added=1)
                self._send_json(HTTPStatus.CREATED, {"fact": fact.to_dict()})
                return

            if path == "/api/projects":
                try:
                    proj = create_project(
                        ucfg,
                        name=str(body.get("name") or ""),
                        description=str(body.get("description") or ""),
                        instructions=str(body.get("instructions") or ""),
                        color=str(body.get("color") or "#6ea8fe"),
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._publish_user_event("projects_updated", project_id=proj.id)
                self._send_json(HTTPStatus.CREATED, {"project": proj.to_dict()})
                return

            m_proj_upd = re.match(r"^/api/projects/([A-Za-z0-9_-]+)$", path)
            if m_proj_upd:
                updated_proj = update_project(
                    ucfg,
                    m_proj_upd.group(1),
                    name=body.get("name") if "name" in body else None,
                    description=body.get("description") if "description" in body else None,
                    instructions=body.get("instructions") if "instructions" in body else None,
                    color=body.get("color") if "color" in body else None,
                )
                if updated_proj is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Project not found"})
                    return
                self._publish_user_event("projects_updated", project_id=updated_proj.id)
                self._send_json(HTTPStatus.OK, {"project": updated_proj.to_dict()})
                return

            if path == "/api/privacy/import":
                content_b64 = str(body.get("content_b64") or "").strip()
                if not content_b64:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing content_b64"})
                    return
                if "," in content_b64 and content_b64.startswith("data:"):
                    content_b64 = content_b64.split(",", 1)[1]
                active_uid = self._active_user_id()
                locked_uid = self._locked_user_id()
                req_user = str(body.get("central_user") or "").strip()
                if locked_uid is not None:
                    target_uid = locked_uid
                elif req_user:
                    target_uid = resolve_active_user_id(state.config, req_user)
                    if target_uid != active_uid and not self._require_admin(
                        "Solo un administrador puede importar datos en la cuenta de otro usuario."
                    ):
                        return
                else:
                    target_uid = active_uid
                target_cfg = config_for_user(state.config, target_uid)
                try:
                    raw_zip = base64.b64decode(content_b64, validate=True)
                    allow_stdio = not (
                        state.config.homelab_enabled
                        and not state.config.homelab_allow_remote_stdio_mcp
                    )
                    imported = import_user_data_zip(
                        target_cfg, raw_zip, allow_stdio_mcp=allow_stdio
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                publish_live_event("conversations_updated", user_id=target_uid)
                publish_live_event("projects_updated", user_id=target_uid)
                publish_live_event("memory_updated", user_id=target_uid, added=0)
                self._send_json(
                    HTTPStatus.OK, {"ok": True, "user_id": target_uid, "imported": imported}
                )
                return

            if path == "/api/privacy/purge":
                scopes = body.get("scopes")
                if not isinstance(scopes, list) or not scopes:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST, {"error": "Indica al menos una categoría a borrar."}
                    )
                    return
                try:
                    res = purge_user_data(ucfg, [str(s) for s in scopes])
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "purged": res})
                return

            if path == "/api/notifications/config":
                try:
                    updated_ns = save_notification_settings(ucfg, body)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "notifications": updated_ns.to_public_dict(),
                        "telegram_status": get_active_telegram_status(ucfg),
                    },
                )
                return

            if path == "/api/notifications/telegram/detect":
                ns = load_notification_settings(ucfg)
                tok = str(body.get("telegram_bot_token") or "").strip() or ns.telegram_bot_token
                clear_wh = bool(body.get("clear_webhook", True))
                res = inspect_telegram_bot(tok, clear_webhook=clear_wh)
                self._send_json(
                    HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST,
                    res,
                )
                return

            if path == "/api/notifications/test":
                channel = str(body.get("channel") or "").strip().lower()
                ns = load_notification_settings(ucfg)
                if channel == "telegram":
                    tok = str(body.get("telegram_bot_token") or "").strip() or ns.telegram_bot_token
                    cid = str(body.get("telegram_chat_id") or "").strip() or ns.telegram_chat_id
                    ok, detail = send_telegram_notification(
                        tok,
                        cid,
                        title="llmctl · Prueba de notificación",
                        body="Bot de Telegram conectado con tus tareas programadas.",
                    )
                    self._send_json(
                        HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST,
                        {"ok": ok, "detail": detail},
                    )
                    return
                if channel == "discord":
                    hook = (
                        str(body.get("discord_webhook_url") or "").strip() or ns.discord_webhook_url
                    )
                    ok, detail = send_discord_notification(
                        hook,
                        title="llmctl · Prueba de notificación",
                        body="Webhook de Discord conectado con tus tareas programadas.",
                    )
                    self._send_json(
                        HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST,
                        {"ok": ok, "detail": detail},
                    )
                    return
                if channel == "browser":
                    delivered = get_notification_bus().publish(
                        {
                            "event": "scheduled_done",
                            "user_id": self._active_user_id(),
                            "task_id": 0,
                            "title": "llmctl · Prueba de notificación",
                            "status": "ok",
                            "ran_at": time.strftime("%Y-%m-%d %H:%M"),
                            "preview": "Las notificaciones push del navegador están activas.",
                        }
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "subscribers": delivered})
                    return
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Unknown channel: {channel}"})
                return

            if path == "/api/mcps":
                self._handle_mcp_save(body)
                return

            m_mtest = re.match(r"^/api/mcps/([A-Za-z0-9_-]+)/test$", path)
            if m_mtest:
                try:
                    srv_res = test_and_discover_mcp(ucfg, m_mtest.group(1))
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                    return
                self._publish_user_event("mcp_updated", server_id=srv_res.id)
                self._send_json(HTTPStatus.OK, {"server": srv_res.to_public_dict()})
                return

            m_mtog = re.match(r"^/api/mcps/([A-Za-z0-9_-]+)/toggle$", path)
            if m_mtog:
                srv_t = toggle_mcp_server(ucfg, m_mtog.group(1), bool(body.get("enabled", True)))
                if srv_t is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "MCP server not found"})
                    return
                self._publish_user_event("mcp_updated", server_id=srv_t.id)
                self._send_json(HTTPStatus.OK, {"server": srv_t.to_public_dict()})
                return

            m_mpaths = re.match(r"^/api/mcps/([A-Za-z0-9_-]+)/paths$", path)
            if m_mpaths:
                raw_paths = body.get("paths") or body.get("path") or ""
                try:
                    srv_p = add_mcp_paths(ucfg, m_mpaths.group(1), raw_paths)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                if srv_p is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "MCP server not found"})
                    return
                if body.get("auto_connect", True):
                    srv_p = test_and_discover_mcp(ucfg, srv_p.id)
                self._send_json(HTTPStatus.OK, {"server": srv_p.to_public_dict()})
                return

            if path == "/api/node-link":
                if not self._require_admin(
                    "Solo un administrador puede configurar el vínculo del nodo."
                ):
                    return
                try:
                    prev_link = load_node_link(state.config)
                    saved_link = save_node_link(
                        state.config,
                        NodeLinkConfig(
                            node_name=str(body.get("node_name") or "").strip(),
                            central_url=str(body.get("central_url") or "").strip(),
                            enabled=True,
                            central_ssh=str(body.get("central_ssh") or "").strip(),
                            ssh_port=int(body.get("ssh_port") or 22),
                            local_port=int(body.get("local_port") or 8081),
                            remote_port=int(body.get("remote_port") or 18081),
                            central_user=str(
                                body.get("central_user")
                                or (prev_link.central_user if prev_link else "default")
                            ).strip()
                            or "default",
                            auto_sync=bool(
                                body.get(
                                    "auto_sync",
                                    prev_link.auto_sync if prev_link is not None else True,
                                )
                            ),
                            sync_interval_s=int(
                                body.get(
                                    "sync_interval_s",
                                    prev_link.sync_interval_s if prev_link is not None else 30,
                                )
                            ),
                            node_api_url=str(
                                body.get(
                                    "node_api_url",
                                    prev_link.node_api_url if prev_link is not None else "",
                                )
                                or ""
                            ).strip(),
                            central_api_key=str(body.get("central_api_key") or "").strip(),
                            auto_bridge=bool(
                                body.get(
                                    "auto_bridge",
                                    prev_link.auto_bridge if prev_link is not None else True,
                                )
                            ),
                        ),
                        clear_central_api_key=bool(body.get("clear_central_api_key", False)),
                    )
                except (ValueError, TypeError, OSError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                bridge_res: dict[str, Any] | None = None
                if saved_link.central_ssh and saved_link.auto_bridge:
                    with contextlib.suppress(Exception):
                        bridge_res = ensure_persistent_ssh_bridge(state.config, saved_link)
                        saved_link = load_node_link(state.config) or saved_link
                reg_res = register_node_with_central(state.config, saved_link)
                saved_link = load_node_link(state.config) or saved_link
                central_status = probe_central_server(saved_link)
                publish_live_event("nodes_updated")
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "node_link": saved_link.to_dict(),
                        "bridge": bridge_res,
                        "bridge_status": get_local_bridge_status(saved_link),
                        "central_status": central_status,
                        "registration": reg_res,
                    },
                )
                return

            if path == "/api/node-link/bridge":
                if not self._require_admin(
                    "Solo un administrador puede gestionar el túnel SSH del nodo."
                ):
                    return
                cur_link = load_node_link(state.config)
                if cur_link is None or not cur_link.enabled:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"ok": False, "error": "Este dispositivo no está vinculado como nodo."},
                    )
                    return
                if not cur_link.central_ssh.strip():
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {
                            "ok": False,
                            "error": (
                                "Configura primero «SSH del servidor central» en «Editar vínculo»."
                            ),
                        },
                    )
                    return
                bridge_res = ensure_persistent_ssh_bridge(state.config, cur_link, force=True)
                cur_link = load_node_link(state.config) or cur_link
                if bridge_res.get("ok"):
                    with contextlib.suppress(Exception):
                        register_node_with_central(state.config, cur_link)
                publish_live_event("nodes_updated")
                status_code = HTTPStatus.OK if bridge_res.get("ok") else HTTPStatus.BAD_GATEWAY
                self._send_json(
                    status_code,
                    {
                        "ok": bool(bridge_res.get("ok")),
                        "bridge": bridge_res,
                        "bridge_status": get_local_bridge_status(cur_link),
                    },
                )
                return

            if path in {"/api/node-link/sync", "/api/nodes/sync"}:
                cur_link = load_node_link(state.config)
                needs_admin = path == "/api/node-link/sync" or (
                    cur_link is not None and cur_link.enabled
                )
                if needs_admin and not self._require_admin(
                    "Solo un administrador puede sincronizar el vínculo del nodo."
                ):
                    return
                if cur_link is not None and cur_link.enabled:
                    if cur_link.central_ssh.strip() and cur_link.auto_bridge:
                        with contextlib.suppress(Exception):
                            ensure_persistent_ssh_bridge(state.config, cur_link)
                            cur_link = load_node_link(state.config) or cur_link
                    res = sync_node_with_central(state.config, cur_link, force=True)
                    publish_live_event("nodes_updated")
                    if res.get("pulled"):
                        publish_live_event("conversations_updated")
                        publish_live_event("projects_updated")
                        publish_live_event("memory_updated", added=0)
                    status_code = HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_GATEWAY
                    self._send_json(status_code, res)
                    return
                # Central mode: refresh all child nodes immediately
                refreshed_nodes: list[dict[str, Any]] = []
                for nd in load_nodes(ucfg):
                    if not nd.enabled:
                        continue
                    with contextlib.suppress(Exception):
                        rn = test_and_refresh_node(ucfg, nd.id, timeout=2.5)
                        refreshed_nodes.append(rn.to_public_dict())
                publish_live_event("nodes_updated")
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "mode": "central",
                        "checked": len(refreshed_nodes),
                        "nodes": refreshed_nodes,
                    },
                )
                return

            if path == "/api/nodes/register":
                locked = self._locked_user_id()
                req_user = locked or (
                    str(body.get("central_user") or "").strip() or self._active_user_id()
                )
                target_uid = resolve_active_user_id(state.config, req_user)
                target_cfg = config_for_user(state.config, target_uid)
                raw_models = body.get("models")
                models_list = (
                    [str(m).strip() for m in raw_models if str(m).strip()]
                    if isinstance(raw_models, list)
                    else []
                )
                try:
                    raw_adv_url = str(body.get("api_url") or body.get("url") or "").strip()
                    client_ip = str(self.client_address[0] or "").strip()
                    eff_api_url = resolve_reachable_child_api_url(
                        raw_adv_url,
                        client_ip=client_ip,
                        local_port=int(body.get("local_port") or 8081),
                        web_port=int(body.get("web_port") or 8080),
                    )
                    reg_node = upsert_child_node_heartbeat(
                        target_cfg,
                        node_name=str(body.get("node_name") or body.get("name") or "").strip(),
                        api_url=eff_api_url,
                        models=models_list,
                        owner_user_id=target_uid,
                        ssh_target=str(body.get("ssh_target") or "").strip(),
                        ssh_port=int(body.get("ssh_port") or 22),
                        parent_node_id=str(body.get("parent_node_id") or "").strip(),
                        node_version=str(body.get("node_version") or "").strip(),
                    )
                except (ValueError, TypeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                publish_live_event("nodes_updated", user_id=target_uid, node_id=reg_node.id)
                owner_acc = get_user(state.config, target_uid)
                local_models = [
                    m.get("alias", "")
                    for m in list_managed_presets(state.config, check_router=False)
                    if m.get("alias")
                ]
                from llmctl.updater import is_newer_version

                pending_ver = reg_node.pending_update_version.strip()
                update_requested = bool(
                    pending_ver
                    and (
                        not reg_node.node_version
                        or is_newer_version(pending_ver, reg_node.node_version)
                    )
                )
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "node": reg_node.to_public_dict(),
                        "owner_user_id": target_uid,
                        "central_version": __version__,
                        "central_fingerprint": compute_state_fingerprint(target_cfg),
                        "central_models": local_models,
                        "update_requested": update_requested,
                        "target_version": pending_ver if update_requested else "",
                        "node_sharing": (
                            owner_acc.node_sharing.to_dict() if owner_acc is not None else {}
                        ),
                    },
                )
                return

            if path == "/api/nodes/sync/bundle":
                locked = self._locked_user_id()
                req_user = locked or (
                    str(body.get("central_user") or "").strip() or self._active_user_id()
                )
                target_uid = resolve_active_user_id(state.config, req_user)
                target_cfg = config_for_user(state.config, target_uid)
                b64 = str(body.get("content_b64") or "").strip()
                if not b64:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing content_b64"})
                    return
                try:
                    raw_zip = base64.b64decode(b64, validate=True)
                    allow_stdio = not (
                        state.config.homelab_enabled
                        and not state.config.homelab_allow_remote_stdio_mcp
                    )
                    imported = import_user_data_zip(
                        target_cfg,
                        raw_zip,
                        reindex_rag=False,
                        apply_tombstones=True,
                        allow_stdio_mcp=allow_stdio,
                    )
                except (ValueError, RuntimeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                if (
                    imported.get("projects")
                    or imported.get("project_files")
                    or imported.get("conversations")
                    or imported.get("memory_facts")
                ):

                    def _bg_reindex(cfg_ref: AppConfig = target_cfg) -> None:
                        with contextlib.suppress(Exception):
                            from llmctl.rag import reindex_workspace_rag

                            reindex_workspace_rag(cfg_ref, compute_embeddings=False)

                    threading.Thread(
                        target=_bg_reindex, name="llmctl-sync-rag", daemon=True
                    ).start()
                # Mark syncing child node's sync timestamp if provided
                sync_node_name = str(body.get("node_name") or "").strip()
                now_sync_iso = datetime.now(UTC).isoformat(timespec="seconds")
                if sync_node_name:
                    with contextlib.suppress(Exception):
                        for nd in load_nodes(target_cfg):
                            if (
                                nd.name.strip().lower() == sync_node_name.lower()
                                or nd.slug == sync_node_name.lower()
                            ):
                                nd.last_sync_at = now_sync_iso
                                nd.sync_status = "synced"
                                nd.last_sync_error = ""
                                nd.last_seen_at = now_sync_iso
                                nd.last_status = "online"
                                save_node(target_cfg, nd)
                                break
                publish_live_event("nodes_updated", user_id=target_uid)
                publish_live_event("conversations_updated", user_id=target_uid)
                publish_live_event("projects_updated", user_id=target_uid)
                publish_live_event("memory_updated", user_id=target_uid, added=0)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "user_id": target_uid,
                        "imported": imported,
                        "central_fingerprint": compute_state_fingerprint(target_cfg),
                        "synced_at": now_sync_iso,
                    },
                )
                return

            if path == "/api/node-link/transfer-data":
                if not self._require_admin(
                    "Solo un administrador puede transferir los datos del dispositivo."
                ):
                    return
                try:
                    res = transfer_node_data_to_central(
                        state.config,
                        central_url=str(body.get("central_url") or ""),
                        central_password=str(body.get("central_password") or ""),
                        central_api_key=str(body.get("central_api_key") or ""),
                        central_user=str(body.get("central_user") or ""),
                        include_secrets=bool(body.get("include_secrets", True)),
                        purge_local=bool(body.get("purge_local", False)),
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": safe_web_error(exc)})
                    return
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": safe_web_error(exc)})
                    return
                publish_live_event("nodes_updated")
                if res.get("purged_local"):
                    publish_live_event("conversations_updated")
                    publish_live_event("memory_updated", added=0)
                    publish_live_event("schedule_updated")
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/nodes":
                raw_scopes = body.get("shared_scopes")
                node_obj = InferenceNode(
                    id=str(body.get("id") or "").strip() or f"node_{uuid.uuid4().hex[:8]}",
                    name=str(body.get("name") or "").strip(),
                    api_url=str(body.get("api_url") or body.get("url") or "").strip(),
                    api_key=str(body.get("api_key") or "").strip(),
                    enabled=bool(body.get("enabled", True)),
                    ssh_target=str(body.get("ssh_target") or "").strip(),
                    ssh_port=int(body.get("ssh_port") or 22),
                    parent_node_id=str(body.get("parent_node_id") or "").strip(),
                    owner_user_id=self._active_user_id(),
                    can_host_subnodes=bool(body.get("can_host_subnodes", True)),
                    shared_scopes=(
                        [str(s).strip().lower() for s in raw_scopes if str(s).strip()]
                        if isinstance(raw_scopes, list)
                        else []
                    ),
                )
                try:
                    saved_node = save_node(ucfg, node_obj)
                    if body.get("auto_test", True):
                        saved_node = test_and_refresh_node(ucfg, saved_node.id)
                except NodeDuplicateError as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
                    return
                except (ValueError, KeyError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._publish_user_event("nodes_updated", node_id=saved_node.id)
                self._send_json(HTTPStatus.CREATED, {"node": saved_node.to_public_dict()})
                return

            m_ntest = re.match(r"^/api/nodes/([A-Za-z0-9_-]+)/test$", path)
            if m_ntest:
                try:
                    node_res = test_and_refresh_node(ucfg, m_ntest.group(1))
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                    return
                self._publish_user_event("nodes_updated", node_id=node_res.id)
                self._send_json(HTTPStatus.OK, {"node": node_res.to_public_dict()})
                return

            m_ntog = re.match(r"^/api/nodes/([A-Za-z0-9_-]+)/toggle$", path)
            if m_ntog:
                node_t = toggle_node(ucfg, m_ntog.group(1), bool(body.get("enabled", True)))
                if node_t is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Node not found"})
                    return
                self._publish_user_event("nodes_updated", node_id=node_t.id)
                self._send_json(HTTPStatus.OK, {"node": node_t.to_public_dict()})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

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

        def _handle_chat_stream(self, body: dict[str, Any]) -> None:
            ucfg = self._user_config()
            model = str(body.get("model") or state.default_model).strip()
            raw_messages = body.get("messages")
            att_ids = [str(x) for x in body.get("attachment_ids", []) if x]
            ephemeral = bool(body.get("ephemeral", False))
            project_id = str(body.get("project_id") or "").strip()
            conv_id = str(body.get("conversation_id") or "").strip()
            if not model or not isinstance(raw_messages, list) or not raw_messages:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing model or messages"})
                return

            messages: list[dict[str, Any]] = [
                {"role": str(m.get("role") or "user"), "content": m.get("content", "")}
                for m in raw_messages
                if isinstance(m, dict)
            ]
            last_user_plain = ""
            for m in reversed(messages):
                if m.get("role") == "user":
                    last_user_plain = str(m.get("content") or "")
                    break

            # Direct `/learn [text]` command to save user context from Web UI chat
            infer_cfg, infer_model, infer_node = resolve_inference_target(ucfg, model)
            is_learn, learn_cat, learn_text = parse_learn_command(last_user_plain)
            if is_learn:
                self._send_sse_headers()
                if learn_text:
                    saved_fact = add_user_fact(
                        ucfg,
                        learn_text,
                        category=learn_cat,
                        source_conv_id="" if ephemeral else conv_id,
                    )
                    if saved_fact is not None:
                        get_notification_bus().publish(
                            {
                                "event": "memory_updated",
                                "user_id": self._active_user_id(),
                                "added": 1,
                                "facts": [saved_fact.to_dict()],
                            }
                        )
                        reply = (
                            f"Guardado en tu memoria personal (**{saved_fact.category}**): "
                            f"«{saved_fact.text}»"
                        )
                    else:
                        reply = "Ese recuerdo ya existía en tu memoria personal."
                else:
                    prev_user = ""
                    prev_asst = ""
                    for m in reversed(messages[:-1]):
                        role = m.get("role")
                        if role == "assistant" and not prev_asst:
                            prev_asst = str(m.get("content") or "")
                        elif role == "user" and not prev_user:
                            prev_user = str(m.get("content") or "")
                        if prev_user and prev_asst:
                            break
                    if not prev_user:
                        reply = (
                            "Uso: `/learn <dato sobre ti>` o `/learn [preferencia] <dato>`.\n\n"
                            "También puedes escribir `/learn` tras una conversación para extraer "
                            "recuerdos nuevos automáticamente."
                        )
                    else:
                        added = learn_from_exchange(
                            infer_cfg,
                            model=infer_model,
                            user_message=prev_user,
                            assistant_message=prev_asst,
                            conv_id="" if ephemeral else conv_id,
                        )
                        if added:
                            get_notification_bus().publish(
                                {
                                    "event": "memory_updated",
                                    "user_id": self._active_user_id(),
                                    "added": len(added),
                                    "facts": [f.to_dict() for f in added],
                                }
                            )
                            bullets = "\n".join(f"- **[{f.category}]** {f.text}" for f in added)
                            reply = f"Aprendido y guardado en tu memoria personal:\n\n{bullets}"
                        else:
                            reply = (
                                "No se detectaron datos duraderos nuevos en los últimos mensajes."
                            )
                self._write_sse("token", {"text": reply})
                self._write_sse("done", {"ok": True})
                return

            # Dynamic Context Budget Manager: allocate 15% system/memory, 25% project RAG,
            # 45% history, 15% reply headroom based on the active model's real live ctx-size.
            active_ctx_size = resolve_model_ctx_size(infer_cfg, infer_model, requester=request_json)
            ctx_budget = compute_context_budget(active_ctx_size)

            custom_sys = str(body.get("system_prompt") or "").strip()
            custom_temp: float | None = None
            raw_temp = body.get("temperature")
            if raw_temp is not None and str(raw_temp).strip() != "":
                with contextlib.suppress(TypeError, ValueError):
                    custom_temp = max(0.0, min(2.0, float(raw_temp)))
            reasoning_effort = ""
            raw_effort = body.get("reasoning_effort")
            if raw_effort is not None and str(raw_effort).strip():
                with contextlib.suppress(ValueError):
                    reasoning_effort = normalize_reasoning_effort(str(raw_effort))

            assistant_mode = str(body.get("assistant_mode") or "").strip().lower()
            is_schedule_builder = assistant_mode == "schedule_builder"

            # Inject language/formatting guidance & current server clock (on non-ephemeral chats
            # or assistant/project contexts), custom session prompt, project RAG, and user memory
            sys_blocks: list[str] = []
            if is_schedule_builder:
                local_aliases = [
                    m.get("alias", "")
                    for m in list_managed_presets(state.config, check_router=False)
                    if m.get("alias")
                ]
                node_model_refs: list[str] = []
                for nd in load_nodes(ucfg):
                    if not nd.enabled:
                        continue
                    node_model_refs.extend(f"{cm}@{nd.slug}" for cm in nd.cached_models[:6])
                sys_blocks.append(
                    build_schedule_builder_system_prompt(
                        active_model=model,
                        local_models=local_aliases,
                        node_models=node_model_refs,
                        now_label=format_clock_context(ucfg),
                    )
                )
            elif (
                not ephemeral or project_id or custom_sys or should_enable_assistant_tools(messages)
            ):
                sys_blocks.append(_CHAT_QUALITY_SYSTEM_PROMPT)
                sys_blocks.append(format_clock_context(ucfg))
            if custom_sys:
                sys_blocks.append(custom_sys[:4000])
            if project_id:
                proj_ctx = build_project_context_prompt(
                    ucfg,
                    project_id,
                    exclude_conv_id=conv_id,
                    query=last_user_plain,
                    max_tokens=ctx_budget.rag_tokens,
                )
                if proj_ctx:
                    sys_blocks.append(proj_ctx)
            if not ephemeral:
                user_ctx = build_user_context_prompt(
                    ucfg,
                    query=last_user_plain,
                    max_tokens=ctx_budget.system_tokens,
                )
                if user_ctx:
                    sys_blocks.append(user_ctx)
            if sys_blocks:
                combined_sys = "\n\n".join(sys_blocks)
                if messages and messages[0].get("role") == "system":
                    messages[0]["content"] = f"{messages[0]['content']}\n\n{combined_sys}"
                else:
                    messages.insert(0, {"role": "system", "content": combined_sys})

            attachments = state.get_attachments(att_ids, user_id=self._active_user_id())
            if messages and messages[-1]["role"] == "user":
                raw_last = str(messages[-1].get("content") or "")
                at_paths, cleaned_last = extract_at_path_tokens(raw_last)
                if at_paths:
                    active_nodes = load_nodes(ucfg)
                    allowed_chat_roots = self._user_allowed_fs_roots(ucfg)
                    inline_atts: list[Attachment] = []
                    for pspec in at_paths:
                        with contextlib.suppress(AttachmentError, OSError, ValueError):
                            inline_atts.extend(
                                load_any_path_spec(
                                    pspec,
                                    nodes=active_nodes,
                                    allowed_roots=allowed_chat_roots,
                                )
                            )
                    if inline_atts:
                        attachments = [*attachments, *inline_atts]
                        messages[-1]["content"] = cleaned_last or raw_last
            if attachments and messages and messages[-1]["role"] == "user":
                last_text = str(messages[-1].get("content") or "")
                text_parts = [last_text] if last_text.strip() else []
                img_urls: list[str] = []
                for att in attachments:
                    if att.kind == "image" and att.data_url:
                        img_urls.append(att.data_url)
                    elif att.text:
                        text_parts.append(f"[{att.name}]\n```\n{att.text[:200_000]}\n```")
                combined = "\n\n".join(text_parts)
                if img_urls:
                    parts: list[dict[str, Any]] = [
                        {
                            "type": "text",
                            "text": combined or tr("Analiza esta imagen.", "Analyze this image."),
                        }
                    ]
                    parts.extend({"type": "image_url", "image_url": {"url": u}} for u in img_urls)
                    messages[-1]["content"] = parts
                else:
                    messages[-1]["content"] = combined

            # Expand user-defined custom `/` slash command if matched
            matched_custom_cmd, expanded_custom_prompt = expand_custom_slash_command(
                ucfg, last_user_plain
            )
            if matched_custom_cmd is not None:
                for m in reversed(messages):
                    if m.get("role") == "user":
                        if isinstance(m.get("content"), str):
                            m["content"] = expanded_custom_prompt
                        break
                last_user_plain = expanded_custom_prompt

            # Expand installed user skill (`/skill <name> ...` or `/<skill-name> ...`)
            matched_skill, skill_sys_block, skill_user_prompt = expand_skill_slash_command(
                ucfg.skills_dir, last_user_plain
            )
            if matched_skill is not None:
                for m in reversed(messages):
                    if m.get("role") == "user":
                        if isinstance(m.get("content"), str):
                            m["content"] = skill_user_prompt
                        break
                last_user_plain = skill_user_prompt
                if messages and messages[0].get("role") == "system":
                    messages[0]["content"] = f"{messages[0]['content']}\n\n{skill_sys_block}"
                else:
                    messages.insert(0, {"role": "system", "content": skill_sys_block})

            use_mcps = bool(body.get("use_mcps", True))
            mcp_servers = load_mcp_servers(ucfg) if use_mcps else []
            slash_srv, slash_tool, slash_rest = parse_slash_mcp_command(
                last_user_plain, mcp_servers
            )
            all_mcp_tools_by_name: dict[str, dict[str, Any]] = {}
            if slash_srv is not None:
                # Strip `/mcp-slug` from the last user message and scope MCP tools to that target
                for m in reversed(messages):
                    if m.get("role") == "user":
                        if isinstance(m.get("content"), str):
                            m["content"] = slash_rest or f"Usa {slash_srv.name}"
                        break
                last_user_plain = slash_rest or last_user_plain
                scoped_servers = [slash_srv]
                if slash_tool is not None:
                    mcp_tools, mcp_dispatch = build_openai_tools_from_mcps(scoped_servers)
                    mcp_tools = [
                        t
                        for t in mcp_tools
                        if mcp_dispatch.get(
                            str((t.get("function") or {}).get("name") or ""), (None, "")
                        )[1]
                        == slash_tool
                    ]
                    catalog_hint = ""
                else:
                    mcp_tools, mcp_dispatch, all_mcp_tools_by_name, catalog_hint = route_mcp_tools(
                        scoped_servers, last_user_plain, direct_limit=16, top_k=10
                    )
                slash_hint = (
                    f"El usuario invocó el conector MCP «{slash_srv.name}»"
                    + (f" (herramienta «{slash_tool}»)" if slash_tool else "")
                    + ". Tienes acceso a las herramientas disponibles de este conector: "
                    "decide cuáles necesitas llamar para responder con datos reales."
                    + (f"\n\n{catalog_hint}" if catalog_hint else "")
                )
                if messages and messages[0].get("role") == "system":
                    messages[0]["content"] = f"{messages[0]['content']}\n\n{slash_hint}"
                else:
                    messages.insert(0, {"role": "system", "content": slash_hint})
            else:
                mcp_tools, mcp_dispatch, all_mcp_tools_by_name, catalog_hint = route_mcp_tools(
                    mcp_servers, last_user_plain
                )
                if catalog_hint:
                    if messages and messages[0].get("role") == "system":
                        messages[0]["content"] = f"{messages[0]['content']}\n\n{catalog_hint}"
                    else:
                        messages.insert(0, {"role": "system", "content": catalog_hint})
                if should_enable_assistant_tools(messages, force=is_schedule_builder):
                    mcp_tools = [*build_builtin_assistant_tools(), *mcp_tools]
                    if not is_schedule_builder:
                        a_hint = assistant_tools_system_hint()
                        if messages and messages[0].get("role") == "system":
                            messages[0]["content"] = f"{messages[0]['content']}\n\n{a_hint}"
                        else:
                            messages.insert(0, {"role": "system", "content": a_hint})
                if not is_schedule_builder and should_enable_web_search_tool(
                    messages, project_id=project_id
                ):
                    extra_tools = build_project_and_web_tools(project_id=project_id)
                    existing_names = {
                        str((t.get("function") or {}).get("name") or "") for t in mcp_tools
                    }
                    mcp_tools = [
                        *[
                            t
                            for t in extra_tools
                            if str((t.get("function") or {}).get("name") or "")
                            not in existing_names
                        ],
                        *mcp_tools,
                    ]

            self._send_sse_headers()

            try:
                client_disconnected = False

                def _is_client_gone() -> bool:
                    nonlocal client_disconnected
                    if client_disconnected:
                        return True
                    try:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        client_disconnected = True
                    return client_disconnected

                # Safety-first RAM/VRAM guard + auto-load selected local model if none loaded
                if infer_node is None and infer_model:
                    with contextlib.suppress(Exception):
                        load_info = ensure_model_loaded_for_chat(state.config, infer_model)
                        if load_info.get("notice"):
                            self._write_sse("status", {"text": str(load_info["notice"])})
                        if load_info.get("loaded_now"):
                            loaded_msg = (
                                f"Modelo «{infer_model}» cargado en memoria automáticamente."
                            )
                            self._write_sse("status", {"text": loaded_msg})
                            publish_live_event("models_updated", loaded_model=infer_model)
                        elif load_info.get("unloaded"):
                            publish_live_event("models_updated")

                # Silent auto-compaction/chunking if real token count exceeds model ctx_size
                if mcp_tools:
                    mcp_tools = fit_tools_to_context(mcp_tools, active_ctx_size)
                messages, _ctx_info = fit_messages_to_context(
                    infer_cfg,
                    model=infer_model,
                    messages=messages,
                    tools=mcp_tools or None,
                    ctx_size=active_ctx_size,
                    conv_id="" if ephemeral else conv_id,
                    on_progress=None,
                    cancel_check=_is_client_gone,
                    requester=request_json,
                )
                if client_disconnected:
                    return
                if _ctx_info.get("chunked"):
                    self._write_sse(
                        "status",
                        {
                            "text": (
                                f"Contexto adaptado automáticamente al límite del modelo "
                                f"({_ctx_info.get('ctx_size', active_ctx_size)} tokens)."
                            )
                        },
                    )

                full_reply_parts: list[str] = []
                saw_thinking = False
                executed_tools = False
                created_schedule_via_tool = False
                max_rounds = 5 if mcp_tools else 1
                for round_idx in range(max_rounds):
                    if client_disconnected:
                        return
                    if round_idx > 0:
                        messages, _ = fit_messages_to_context(
                            infer_cfg,
                            model=infer_model,
                            messages=messages,
                            tools=mcp_tools or None,
                            ctx_size=active_ctx_size,
                            conv_id="" if ephemeral else conv_id,
                            on_progress=None,
                            cancel_check=_is_client_gone,
                            requester=request_json,
                        )

                    round_content_parts: list[str] = []
                    tool_calls_acc: dict[int, dict[str, Any]] = {}
                    include_tools_this_round = bool(mcp_tools and round_idx < max_rounds - 1)

                    for ctx_retry in range(4):
                        req_payload: dict[str, Any] = {
                            "model": infer_model,
                            "messages": messages,
                            "stream": True,
                        }
                        if custom_temp is not None:
                            req_payload["temperature"] = custom_temp
                        if reasoning_effort in VALID_REASONING_EFFORTS:
                            req_payload["reasoning_effort"] = reasoning_effort
                        # On the last round after tool loops, omit tools to force final answer
                        if include_tools_this_round:
                            req_payload["tools"] = mcp_tools
                            req_payload["tool_choice"] = "auto"

                        round_content_parts = []
                        tool_calls_acc = {}
                        try:
                            for chunk in stream_sse_json(
                                infer_cfg.chat_completions_url,
                                payload=req_payload,
                                token=infer_cfg.api_key,
                                timeout=300.0,
                                cancel_check=_is_client_gone,
                            ):
                                choices = chunk.get("choices")
                                if not isinstance(choices, list) or not choices:
                                    continue
                                choice0 = choices[0] if isinstance(choices[0], dict) else {}
                                delta = choice0.get("delta") or choice0.get("message")
                                if not isinstance(delta, dict):
                                    continue
                                r_tok = (
                                    delta.get("reasoning_content")
                                    or delta.get("reasoning")
                                    or delta.get("thinking")
                                )
                                if isinstance(r_tok, str) and r_tok:
                                    saw_thinking = True
                                    if not self._write_sse("thinking", {"text": r_tok}):
                                        return
                                tc_deltas = delta.get("tool_calls")
                                if isinstance(tc_deltas, list):
                                    for tc_d in tc_deltas:
                                        if not isinstance(tc_d, dict):
                                            continue
                                        raw_idx = tc_d.get("index")
                                        tc_idx = int(raw_idx) if isinstance(raw_idx, int) else 0
                                        slot = tool_calls_acc.setdefault(
                                            tc_idx,
                                            {
                                                "id": "",
                                                "type": "function",
                                                "function": {"name": "", "arguments": ""},
                                            },
                                        )
                                        if tc_d.get("id"):
                                            slot["id"] = str(tc_d["id"])
                                        if tc_d.get("type"):
                                            slot["type"] = str(tc_d["type"])
                                        fn_d = tc_d.get("function")
                                        if isinstance(fn_d, dict):
                                            if fn_d.get("name"):
                                                slot["function"]["name"] += str(fn_d["name"])
                                            if fn_d.get("arguments"):
                                                slot["function"]["arguments"] += str(
                                                    fn_d["arguments"]
                                                )
                                c_tok = delta.get("content")
                                if isinstance(c_tok, str) and c_tok:
                                    round_content_parts.append(c_tok)
                                    if not tool_calls_acc:
                                        full_reply_parts.append(c_tok)
                                        if not self._write_sse("token", {"text": c_tok}):
                                            return
                            break
                        except HttpError as ctx_exc:
                            parsed_ovf = parse_ctx_overflow_error(str(ctx_exc))
                            if (
                                parsed_ovf is not None
                                and ctx_retry < 3
                                and not round_content_parts
                                and not client_disconnected
                            ):
                                _req_tok, avail_ctx = parsed_ovf
                                active_ctx_size = avail_ctx
                                record_runtime_ctx_size(infer_cfg.api_root, infer_model, avail_ctx)
                                if ctx_retry == 0 and include_tools_this_round:
                                    mcp_tools = fit_tools_to_context(
                                        mcp_tools, avail_ctx, aggressive=True
                                    )
                                elif ctx_retry == 1 and include_tools_this_round:
                                    mcp_tools = fit_tools_to_context(
                                        mcp_tools[:3], avail_ctx, max_fraction=0.18, aggressive=True
                                    )
                                elif ctx_retry >= 2:
                                    include_tools_this_round = False
                                target_ctx = (
                                    avail_ctx
                                    if ctx_retry == 0
                                    else max(
                                        1024, int(avail_ctx * (0.78 if ctx_retry == 1 else 0.65))
                                    )
                                )
                                messages, _ = fit_messages_to_context(
                                    infer_cfg,
                                    model=infer_model,
                                    messages=messages,
                                    tools=mcp_tools if include_tools_this_round else None,
                                    ctx_size=target_ctx,
                                    conv_id="" if ephemeral else conv_id,
                                    force_compact=True,
                                    on_progress=None,
                                    cancel_check=_is_client_gone,
                                    requester=request_json,
                                )
                                self._write_sse(
                                    "status",
                                    {
                                        "text": (
                                            f"Ajustando contexto automáticamente a {avail_ctx} "
                                            "tokens para continuar la conversación..."
                                        )
                                    },
                                )
                                continue
                            raise

                    if client_disconnected:
                        return

                    tcalls = [
                        tool_calls_acc[k]
                        for k in sorted(tool_calls_acc)
                        if tool_calls_acc[k]["function"]["name"]
                    ]
                    if not tcalls:
                        break
                    executed_tools = True

                    messages.append(
                        {
                            "role": "assistant",
                            "content": "".join(round_content_parts),
                            "tool_calls": tcalls,
                        }
                    )
                    for idx_tc, tc in enumerate(tcalls):
                        if client_disconnected:
                            return
                        tc_id = str(tc.get("id") or f"mcp_{idx_tc}")
                        fn = tc.get("function") or {}
                        fn_name = str(fn.get("name") or "")
                        raw_args = fn.get("arguments")
                        try:
                            parsed_args = (
                                json.loads(raw_args)
                                if isinstance(raw_args, str) and raw_args.strip()
                                else (raw_args if isinstance(raw_args, dict) else {})
                            )
                        except json.JSONDecodeError:
                            parsed_args = {}
                        if fn_name in BUILTIN_ASSISTANT_FN_NAMES:
                            self._write_sse(
                                "tool",
                                {
                                    "server": "llmctl",
                                    "tool": fn_name.removeprefix("llmctl__"),
                                    "status": "running",
                                },
                            )
                            allow_stdio = not (
                                state.config.homelab_enabled
                                and not state.config.homelab_allow_remote_stdio_mcp
                                and not self._client_is_loopback()
                            )
                            tool_out = execute_builtin_assistant_tool(
                                ucfg,
                                fn_name,
                                parsed_args,
                                default_model=infer_model,
                                allow_stdio_mcp=allow_stdio,
                                project_id=project_id,
                                exclude_conv_id="" if ephemeral else conv_id,
                            )
                            if fn_name == CREATE_TASK_FN:
                                with contextlib.suppress(json.JSONDecodeError, TypeError):
                                    parsed_out = json.loads(tool_out)
                                    if isinstance(parsed_out, dict) and parsed_out.get("ok"):
                                        created_schedule_via_tool = True
                            self._write_sse(
                                "tool",
                                {
                                    "server": "llmctl",
                                    "tool": fn_name.removeprefix("llmctl__"),
                                    "status": "done",
                                    "preview": tool_out[:160],
                                },
                            )
                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc_id,
                                    "name": fn_name,
                                    "content": tool_out[:10_000],
                                }
                            )
                            continue
                        if fn_name == SEARCH_TOOLS_FN_NAME:
                            q_val = str(parsed_args.get("query") or "")
                            lim_val = int(parsed_args.get("limit") or 8)
                            self._write_sse(
                                "tool",
                                {
                                    "server": "llmctl",
                                    "tool": "search_tools",
                                    "status": "running",
                                },
                            )
                            tool_out = execute_search_tools_call(
                                q_val, all_mcp_tools_by_name, mcp_tools, limit=lim_val
                            )
                            self._write_sse(
                                "tool",
                                {
                                    "server": "llmctl",
                                    "tool": "search_tools",
                                    "status": "done",
                                    "preview": tool_out[:160],
                                },
                            )
                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc_id,
                                    "name": fn_name,
                                    "content": tool_out[:10_000],
                                }
                            )
                            continue
                        target = mcp_dispatch.get(fn_name)
                        if target is None:
                            tool_out = json.dumps({"error": f"Unknown MCP tool: {fn_name}"})
                        else:
                            srv_obj, real_name = target
                            self._write_sse(
                                "tool",
                                {
                                    "server": srv_obj.name,
                                    "tool": real_name,
                                    "status": "running",
                                },
                            )
                            try:
                                tool_out = call_mcp_tool(srv_obj, real_name, parsed_args)
                            except McpError as mexc:
                                tool_out = json.dumps({"error": str(mexc)})
                            self._write_sse(
                                "tool",
                                {
                                    "server": srv_obj.name,
                                    "tool": real_name,
                                    "status": "done",
                                    "preview": tool_out[:160],
                                },
                            )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc_id,
                                "name": fn_name,
                                "content": tool_out[: max_tool_result_chars(active_ctx_size)],
                            }
                        )

                # Guarantee a visible final answer (never end with only reasoning & blank body)
                if not client_disconnected and not _clean_visible_reply("".join(full_reply_parts)):
                    recovery_msgs = [
                        *messages,
                        {
                            "role": "system",
                            "content": (
                                "Responde ahora directamente al usuario con el resultado final "
                                "claro y visible en su idioma. No dejes la respuesta vacía ni "
                                "solo en el razonamiento interno."
                            ),
                        },
                    ]
                    rec_payload: dict[str, Any] = {
                        "model": infer_model,
                        "messages": recovery_msgs,
                        "stream": True,
                    }
                    if custom_temp is not None:
                        rec_payload["temperature"] = custom_temp
                    if reasoning_effort in VALID_REASONING_EFFORTS:
                        rec_payload["reasoning_effort"] = reasoning_effort
                    with contextlib.suppress(HttpError, OSError, ValueError):
                        for chunk in stream_sse_json(
                            infer_cfg.chat_completions_url,
                            payload=rec_payload,
                            token=infer_cfg.api_key,
                            timeout=120.0,
                            cancel_check=_is_client_gone,
                        ):
                            choices = chunk.get("choices")
                            if not isinstance(choices, list) or not choices:
                                continue
                            choice0 = choices[0] if isinstance(choices[0], dict) else {}
                            delta = choice0.get("delta") or choice0.get("message")
                            if not isinstance(delta, dict):
                                continue
                            c_tok = delta.get("content")
                            if isinstance(c_tok, str) and c_tok:
                                full_reply_parts.append(c_tok)
                                if not self._write_sse("token", {"text": c_tok}):
                                    return

                # Guarantee scheduled task creation in schedule_builder mode even when
                # smaller local models answer in prose without emitting a tool call.
                if (
                    is_schedule_builder
                    and not created_schedule_via_tool
                    and not client_disconnected
                    and last_user_plain.strip()
                ):
                    fb_task = fallback_create_scheduled_task_from_text(
                        ucfg,
                        last_user_plain,
                        default_model=model or infer_model,
                    )
                    if fb_task is not None:
                        created_schedule_via_tool = True
                        executed_tools = True
                        self._write_sse(
                            "tool",
                            {
                                "server": "llmctl",
                                "tool": "create_scheduled_task",
                                "status": "done",
                                "task_id": fb_task.id,
                                "preview": f"Tarea #{fb_task.id}: {fb_task.title}",
                            },
                        )
                        prefix = (
                            "\n\n---\n" if _clean_visible_reply("".join(full_reply_parts)) else ""
                        )
                        confirm_md = (
                            f"{prefix}✅ **Tarea programada creada (#{fb_task.id})**\n"
                            f"- **Título:** {fb_task.title}\n"
                            f"- **Horario:** {fb_task.schedule_label} (`{fb_task.schedule_expr}`)\n"
                            f"- **Modelo:** `{fb_task.model or 'auto'}`\n\n"
                            "Ya aparece activa en la pestaña **Programado**."
                        )
                        full_reply_parts.append(confirm_md)
                        if not self._write_sse("token", {"text": confirm_md}):
                            return

                if not client_disconnected and not _clean_visible_reply("".join(full_reply_parts)):
                    if executed_tools:
                        fallback_msg = (
                            "⚠️ Se ejecutaron las herramientas solicitadas, pero el modelo no "
                            "emitió texto final visible. Pulsa **Regenerar** para obtener la "
                            "respuesta."
                        )
                    elif saw_thinking:
                        fallback_msg = (
                            "⚠️ El modelo completó el razonamiento sin emitir una respuesta "
                            "visible. Pulsa **Regenerar** o reformula la petición."
                        )
                    else:
                        fallback_msg = (
                            "⚠️ El modelo no devolvió contenido visible. Pulsa **Regenerar** "
                            "para reintentar."
                        )
                    full_reply_parts.append(fallback_msg)
                    if not self._write_sse("token", {"text": fallback_msg}):
                        return

                self._write_sse("done", {"ok": True})
                if not ephemeral and last_user_plain.strip():
                    reply_text = _clean_visible_reply("".join(full_reply_parts))

                    learn_uid = self._active_user_id()

                    def _learn_bg(uid_ref: str = learn_uid) -> None:
                        with contextlib.suppress(Exception):
                            if conv_id and get_web_conversation(ucfg, conv_id) is None:
                                return
                            added = learn_from_exchange(
                                infer_cfg,
                                model=infer_model,
                                user_message=last_user_plain,
                                assistant_message=reply_text,
                                conv_id=conv_id,
                            )
                            if added:
                                get_notification_bus().publish(
                                    {
                                        "event": "memory_updated",
                                        "user_id": uid_ref,
                                        "added": len(added),
                                        "facts": [f.to_dict() for f in added],
                                    }
                                )

                    threading.Thread(target=_learn_bg, daemon=True).start()
            except HttpError as exc:
                self._write_sse("error", {"message": simplify_error_message(str(exc))})

        def _handle_schedule_create(self, body: dict[str, Any]) -> None:
            try:
                sched_cfg, sched_is_global, sched_uid = self._resolve_schedule_scope(
                    body=body, allow_explicit_unassigned=True
                )
            except PermissionError as exc:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                return
            preset = str(body.get("preset") or "daily").strip().lower()
            time_hhmm = str(body.get("time") or "09:00").strip()
            custom_cron = str(body.get("custom_cron") or "").strip()
            run_date = str(body.get("run_date") or "").strip()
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
                eff_model = str(raw_model).strip() if raw_model is not None else state.default_model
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
                    scope="global" if sched_is_global else "user",
                    target_user="" if sched_is_global else sched_uid,
                    is_global=sched_is_global,
                )
            except (ValueError, TypeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            if sched_is_global:
                publish_live_event("schedule_updated", task_id=task.id, scope="global")
            else:
                publish_live_event("schedule_updated", task_id=task.id, user_id=sched_uid)
            owner_u = get_user(state.config, sched_uid) if sched_uid else None
            task_payload = {
                **task.to_dict(),
                "owner_user_id": "" if sched_is_global else sched_uid,
                "owner_display_name": (
                    "Todos los nodos (Global)"
                    if sched_is_global
                    else (owner_u.display_name or owner_u.username if owner_u else sched_uid)
                ),
            }
            self._send_json(HTTPStatus.CREATED, {"task": task_payload})

        def _handle_mcp_save(self, body: dict[str, Any]) -> None:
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
            if (
                srv.transport == "stdio"
                and state.config.homelab_enabled
                and not state.config.homelab_allow_remote_stdio_mcp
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

            if (
                transport == "stdio"
                and state.config.homelab_enabled
                and not state.config.homelab_allow_remote_stdio_mcp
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
                    "url": str(body.get("url", existing.url)).strip()
                    if transport == "http"
                    else "",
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
            model = str(body.get("model") or state.default_model).strip()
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
            attachments = state.get_attachments(att_ids, user_id=uid)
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

            plan_id = state.store_plan(plan, local_sources, attachments, user_id=uid)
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
            model = str(body.get("model") or state.default_model).strip()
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
            stored = state.get_plan(plan_id, user_id=uid) if plan_id else None
            if isinstance(plan_raw, dict):
                approved_plan = ResearchPlan.from_dict(plan_raw)
            elif stored is not None:
                approved_plan = stored[0]
            else:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing research plan"})
                return

            prepared_local = stored[1] if stored is not None else None
            attachments = (
                stored[2] if stored is not None else state.get_attachments(att_ids, user_id=uid)
            )
            job = state.create_job(user_id=uid)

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
                        job.push(
                            "cancelled", {"message": "Investigación cancelada por el usuario."}
                        )
                    else:
                        job.push("error", {"message": clean_err})
                finally:
                    job.finish()

            threading.Thread(target=_worker, daemon=True).start()
            self._send_json(HTTPStatus.ACCEPTED, {"job_id": job.job_id})

    return LlmctlWebHandler


class _LlmctlWebServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that never blocks shutdown on long-lived SSE handler threads."""

    daemon_threads = True
    block_on_close = False

    def __init__(
        self,
        server_address: tuple[str, int],
        request_handler_class: type[BaseHTTPRequestHandler],
        *,
        ui_state: WebUIState,
    ) -> None:
        self.ui_state = ui_state
        super().__init__(server_address, request_handler_class)

    def shutdown(self) -> None:
        self.ui_state.request_shutdown()
        super().shutdown()

    def server_close(self) -> None:
        self.ui_state.request_shutdown()
        super().server_close()


def create_web_server(
    config: AppConfig,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    default_model: str = "",
    upstream_url: str = "",
    proxy_enabled: bool = True,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer without starting its forever loop."""
    state = WebUIState(
        config,
        default_model=default_model,
        upstream_url=upstream_url,
        proxy_enabled=proxy_enabled,
    )
    return _LlmctlWebServer((host, port), _make_handler(state), ui_state=state)


def _override_host_port_argv(argv: list[str], host: str, port: int) -> list[str]:
    """Return *argv* with `--host` and `--port` replaced (or appended) for proxy upstream."""
    out: list[str] = []
    i = 0
    seen_host = False
    seen_port = False
    while i < len(argv):
        tok = argv[i]
        if tok == "--host" and i + 1 < len(argv):
            out.extend(["--host", host])
            seen_host = True
            i += 2
            continue
        if tok.startswith("--host="):
            out.extend(["--host", host])
            seen_host = True
            i += 1
            continue
        if tok == "--port" and i + 1 < len(argv):
            out.extend(["--port", str(port)])
            seen_port = True
            i += 2
            continue
        if tok.startswith("--port="):
            out.extend(["--port", str(port)])
            seen_port = True
            i += 1
            continue
        out.append(tok)
        i += 1
    if not seen_host:
        out.extend(["--host", host])
    if not seen_port:
        out.extend(["--port", str(port)])
    return out


def _read_systemd_exec_start(unit_path: Path) -> list[str] | None:
    if not unit_path.is_file():
        return None
    try:
        content = unit_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("ExecStart="):
            raw_cmd = stripped[len("ExecStart=") :].strip().replace("%%", "%")
            if not raw_cmd:
                return None
            try:
                parts = shlex.split(raw_cmd)
            except ValueError:
                return None
            if parts and Path(parts[0]).is_file():
                return parts
    return None


def resolve_managed_server_argv(
    config: AppConfig,
    upstream_host: str,
    upstream_port: int,
    *,
    systemd_unit_path: Path | None = None,
) -> list[str]:
    """Build argv for managed upstream llama-server, reusing systemd ExecStart when available."""
    if config.sys_platform != "win32":
        unit = (
            systemd_unit_path if systemd_unit_path is not None else SystemdBackend(config).unit_path
        )
        unit_argv = _read_systemd_exec_start(unit)
        if unit_argv:
            return _override_host_port_argv(unit_argv, upstream_host, upstream_port)

    upstream_cfg = replace(
        config,
        host=upstream_host,
        port=upstream_port,
        api_root=f"http://{upstream_host}:{upstream_port}",
    )
    return build_server_argv(upstream_cfg)


def _spawn_managed_llama_server(
    config: AppConfig,
    upstream_host: str,
    upstream_port: int,
    console: Console,
) -> subprocess.Popen[bytes]:
    ensure_ini(config.models_ini)
    argv = resolve_managed_server_argv(config, upstream_host, upstream_port)
    log_path = config.log_dir / "llama-server-proxy.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    console.info(
        tr(
            "Iniciando llama-server interno en http://{host}:{port}...",
            "Starting managed llama-server on http://{host}:{port}...",
            host=upstream_host,
            port=upstream_port,
        )
    )
    with log_path.open("wb") as log_fh:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
        )

    health_url = f"http://{upstream_host}:{upstream_port}/health"
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail_txt = ""
            with contextlib.suppress(OSError):
                lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                tail_txt = "\n".join(lines[-12:]).strip()
            cmd_str = " ".join(shlex.quote(p) for p in argv)
            detail = f"\nComando: {cmd_str}"
            if tail_txt:
                detail += f"\n--- Salida de llama-server ({log_path}) ---\n{tail_txt}"
            raise RuntimeError(
                tr(
                    "llama-server terminó inesperadamente (código {code}).{detail}",
                    "llama-server exited unexpectedly (code {code}).{detail}",
                    code=proc.returncode,
                    detail=detail,
                )
            )
        ok, _ = check_json_endpoint(health_url, token=config.api_key, timeout=1.0)
        if ok:
            break
        time.sleep(0.35)
    return proc


def run_web_server(
    config: AppConfig,
    console: Console,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    default_model: str = "",
    upstream_url: str = "",
    proxy_mode: bool = False,
    start_server: bool = False,
    open_browser: bool = True,
) -> int:
    """Start the local Web UI + transparent llama-server reverse proxy (`llmctl web`)."""
    if host.strip().lower() not in LOOPBACK_HOSTS:
        console.warn(
            tr(
                "AVISO: llmctl web está escuchando fuera de localhost ({host}). "
                "Asegúrate de estar en una red privada segura.",
                "WARNING: llmctl web is binding outside localhost ({host}). "
                "Make sure you are on a trusted private network.",
                host=host,
            )
        )

    resolved_upstream = (
        normalize_api_root(upstream_url) if upstream_url.strip() else config.api_root
    )
    managed_proc: subprocess.Popen[bytes] | None = None

    if start_server:
        if _same_listen_endpoint(host, port, resolved_upstream):
            up_port = port + 1 if port < 65535 else 8081
            resolved_upstream = f"http://127.0.0.1:{up_port}"
        parsed_up = urllib.parse.urlparse(resolved_upstream)
        up_host = parsed_up.hostname or "127.0.0.1"
        up_port = parsed_up.port or 8081
        try:
            managed_proc = _spawn_managed_llama_server(config, up_host, up_port, console)
        except (FileNotFoundError, RuntimeError, OSError) as exc:
            console.error(str(exc))
            return 1
    elif _same_listen_endpoint(host, port, resolved_upstream):
        alt_port = port + 1 if port < 65535 else 8081
        console.error(
            tr(
                "Conflicto de puerto: `llmctl web` y el upstream `llama-server` apuntan ambos a "
                "{host}:{port}.\n"
                "  Opción 1 (1 comando): `llmctl web --proxy --start-server` "
                "(levanta llama-server en :{alt} y la Web UI + proxy en :{port}).\n"
                "  Opción 2 (servicio existente): mueve llama-server al puerto {alt} en "
                "config.toml y ejecuta `llmctl web --port {port} "
                "--upstream http://127.0.0.1:{alt}`.",
                "Port conflict: both `llmctl web` and upstream `llama-server` target "
                "{host}:{port}.\n"
                "  Option 1 (1 command): `llmctl web --proxy --start-server` "
                "(starts llama-server on :{alt} and Web UI + proxy on :{port}).\n"
                "  Option 2 (existing service): move llama-server to port {alt} in config.toml "
                "and run `llmctl web --port {port} --upstream http://127.0.0.1:{alt}`.",
                host=host,
                port=port,
                alt=alt_port,
            )
        )
        return 1

    try:
        server = create_web_server(
            config,
            host=host,
            port=port,
            default_model=default_model,
            upstream_url=resolved_upstream,
            proxy_enabled=True,
        )
    except OSError as exc:
        if managed_proc is not None:
            managed_proc.terminate()
        console.error(
            tr(
                "No se pudo iniciar el servidor web en {host}:{port}: {err}",
                "Could not bind web server on {host}:{port}: {err}",
                host=host,
                port=port,
                err=exc,
            )
        )
        return 1

    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    title = (
        tr("llmctl Web UI + Proxy transparente", "llmctl Web UI + Transparent Proxy")
        if proxy_mode or actual_port == 8080
        else tr("llmctl Web UI", "llmctl Web UI")
    )
    console.header(title)
    console.ok(tr("Servidor activo en {url}", "Server listening on {url}", url=url))
    console.info(
        tr(
            "Proxy API (/v1/*, /models, /slots, /health) -> {up}",
            "API proxy (/v1/*, /models, /slots, /health) -> {up}",
            up=resolved_upstream,
        )
    )
    console.info(tr("Pulsa Ctrl+C para detener.", "Press Ctrl+C to stop."))

    if open_browser and host.strip().lower() in {"127.0.0.1", "localhost"}:
        with contextlib.suppress(Exception):
            webbrowser.open(url)

    prev_sigterm = None
    if hasattr(signal, "SIGTERM") and threading.current_thread() is threading.main_thread():

        def _handle_sigterm(_signum: int, _frame: Any) -> None:
            threading.Thread(target=server.shutdown, daemon=True).start()

        with contextlib.suppress(ValueError, OSError):
            prev_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)

    effective_daemon_cfg = (
        replace(config, api_root=resolved_upstream)
        if resolved_upstream != config.api_root
        else config
    )
    scheduler_daemon = TaskSchedulerDaemon(effective_daemon_cfg)
    scheduler_daemon.start()
    telegram_daemon = TelegramAssistantDaemon(effective_daemon_cfg)
    telegram_daemon.start()
    watcher_daemon = StateWatcherDaemon(effective_daemon_cfg)
    watcher_daemon.start()
    node_sync_daemon = NodeSyncDaemon(effective_daemon_cfg)
    node_sync_daemon.start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        console.line("")
    finally:
        node_sync_daemon.stop()
        watcher_daemon.stop()
        telegram_daemon.stop()
        scheduler_daemon.stop()
        if prev_sigterm is not None:
            with contextlib.suppress(ValueError, OSError):
                signal.signal(signal.SIGTERM, prev_sigterm)
        server.server_close()
        if managed_proc is not None:
            with contextlib.suppress(OSError):
                managed_proc.terminate()
                try:
                    managed_proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    managed_proc.kill()
                    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                        managed_proc.wait(timeout=2.0)
    return 0
