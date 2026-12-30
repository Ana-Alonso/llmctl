"""Isolated HTTP/SSE Web UI server exclusively for `llmctl work --web` (Cline/Orca-style).

Completely separate from `web_ui.py` so standard `llmctl web` remains 100% local/private
with zero references to external cloud providers.
"""

from __future__ import annotations

import contextlib
import json
import queue
import subprocess
import threading
import urllib.parse
import webbrowser
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from llmctl import __version__
from llmctl.config import AppConfig
from llmctl.presets import list_presets
from llmctl.service.base import list_router_models
from llmctl.skills import list_skills
from llmctl.work_agent import (
    VALID_APPROVAL_POLICIES,
    VALID_WORK_MODES,
    ApprovalGate,
    ApprovalRequest,
    WorkAgentEvent,
    WorkAgentRunner,
    create_work_session,
    delete_work_session,
    list_work_checkpoints,
    list_work_sessions,
    load_work_session,
    restore_work_checkpoint,
    save_work_session,
)
from llmctl.work_providers import (
    RECOMMENDED_PROVIDER_MODELS,
    SUPPORTED_WORK_PROVIDER_KINDS,
    WorkProviderError,
    load_work_providers,
    remove_work_provider,
    set_active_work_provider,
    test_work_provider,
    upsert_work_provider,
)
from llmctl.workspace_agent import WorkspaceAgentSession

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_MAX_BODY_BYTES = 2 * 1024 * 1024
_IGNORED_PREVIEW_DIRS = frozenset(
    {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".ruff_cache"}
)


def _lookup_workspace_file(workspace_root: Path, rel_path: str) -> Path | None:
    """Find an existing file inside *workspace_root* without building a Path from user input."""
    want = (rel_path or "").strip().replace("\\", "/").lstrip("./")
    if not want or ".." in want.split("/") or "\x00" in want:
        return None
    root = workspace_root.expanduser().resolve()
    stack: list[Path] = [root]
    visited = 0
    while stack and visited < 5000:
        cur = stack.pop()
        try:
            children = list(cur.iterdir())
        except OSError:
            continue
        for child in children:
            visited += 1
            if child.name in _IGNORED_PREVIEW_DIRS or child.is_symlink():
                continue
            try:
                rel_posix = child.relative_to(root).as_posix()
            except ValueError:
                continue
            if child.is_dir():
                if want.startswith(rel_posix + "/"):
                    stack.append(child)
            elif child.is_file() and rel_posix == want:
                return child
    return None


_STATIC_ASSETS: dict[str, tuple[str, str]] = {
    "/": ("work.html", "text/html; charset=utf-8"),
    "/work": ("work.html", "text/html; charset=utf-8"),
    "/static/work.css": ("work.css", "text/css; charset=utf-8"),
    "/static/work.js": ("work.js", "application/javascript; charset=utf-8"),
}


@dataclass
class WorkWebState:
    """Shared state for a running `llmctl work --web` server instance."""

    config: AppConfig
    workspace_root: Path
    approval_gate: ApprovalGate = field(default_factory=lambda: ApprovalGate(policy="ask"))
    active_gates: set[ApprovalGate] = field(default_factory=set)
    active_cancels: set[threading.Event] = field(default_factory=set)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def pending_approvals(self) -> list[dict[str, Any]]:
        with self.lock:
            gates = list(self.active_gates)
        items: list[dict[str, Any]] = []
        for g in gates:
            items.extend(g.pending_requests())
        return items

    def set_policy(self, policy: str) -> None:
        self.approval_gate.set_policy(policy)
        with self.lock:
            gates = list(self.active_gates)
        for g in gates:
            g.set_policy(policy)

    def resolve_approval(
        self,
        action_id: str,
        *,
        approved: bool,
        approve_session: bool = False,
        reason: str = "",
    ) -> bool:
        with self.lock:
            gates = list(self.active_gates)
        for g in gates:
            if g.resolve(
                action_id,
                approved=approved,
                approve_session=approve_session,
                reason=reason,
            ):
                if approved and approve_session:
                    self.set_policy("auto_all")
                return True
        return self.approval_gate.resolve(
            action_id,
            approved=approved,
            approve_session=approve_session,
            reason=reason,
        )

    def cancel_active_turns(self) -> None:
        with self.lock:
            cancels = list(self.active_cancels)
            gates = list(self.active_gates)
        for ev in cancels:
            ev.set()
        for g in gates:
            g.cancel_all("Cancelado por el usuario.")


def _discover_provider_models(config: AppConfig, profile: Any) -> tuple[list[dict[str, Any]], str]:
    """Return `(models_list, default_model)` for a work provider (auto-detecting local models)."""
    models: list[dict[str, Any]] = []
    seen: set[str] = set()

    if profile.kind == "local":
        reachable, rows = list_router_models(config, timeout=2.0)
        if reachable and isinstance(rows, list):
            # Loaded models first
            for row in sorted(
                rows,
                key=lambda r: (
                    0 if str(r.get("status") or "").lower() == "loaded" else 1,
                    str(r.get("id") or "").lower(),
                ),
            ):
                mid = str(row.get("id") or "").strip()
                if mid and mid not in seen:
                    seen.add(mid)
                    models.append(
                        {
                            "id": mid,
                            "loaded": str(row.get("status") or "").lower() == "loaded",
                        }
                    )
        with contextlib.suppress(Exception):
            for preset in list_presets(config.models_ini):
                if preset.name and preset.name not in seen:
                    seen.add(preset.name)
                    models.append({"id": preset.name, "loaded": False})
        if profile.model and profile.model not in seen:
            models.insert(0, {"id": profile.model, "loaded": False})
        default_m = profile.model or (models[0]["id"] if models else "")
        return models, default_m

    candidates = [profile.model, *RECOMMENDED_PROVIDER_MODELS.get(profile.kind, ())]
    for mid in candidates:
        clean = str(mid or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            models.append({"id": clean, "loaded": False})
    default_m = profile.model or (models[0]["id"] if models else "")
    return models, default_m


def _git_status_short(workspace_root: Path) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            ["git", "status", "--short", "--branch"],
            cwd=str(workspace_root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return {"is_git": False, "branch": "", "changed": 0, "lines": []}
        lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
        branch = ""
        changes: list[str] = []
        for ln in lines:
            if ln.startswith("## "):
                branch = ln[3:].split("...")[0].strip()
            else:
                changes.append(ln)
        return {
            "is_git": True,
            "branch": branch,
            "changed": len(changes),
            "lines": changes[:60],
        }
    except (OSError, subprocess.TimeoutExpired):
        return {"is_git": False, "branch": "", "changed": 0, "lines": []}


def _make_work_handler(state: WorkWebState) -> type[BaseHTTPRequestHandler]:
    class WorkWebHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_security_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'",
            )

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self._send_security_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, status: int, data: bytes, content_type: str) -> None:
            self.send_response(status)
            self._send_security_headers()
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Content-Length inválido"})
                return None
            if length < 0 or length > _MAX_BODY_BYTES:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Payload excesivo"})
                return None
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "JSON inválido"})
                return None
            if not isinstance(parsed, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Se esperaba un objeto JSON"})
                return None
            return parsed

        def _send_sse_headers(self) -> None:
            self.send_response(HTTPStatus.OK)
            self._send_security_headers()
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()

        def _write_sse(self, event: str, data: dict[str, Any]) -> bool:
            chunk = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
            try:
                self.wfile.write(chunk)
                self.wfile.flush()
                return True
            except (BrokenPipeError, ConnectionResetError, OSError):
                return False

        def do_GET(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            asset = _STATIC_ASSETS.get(path)
            if asset is not None:
                fname, ctype = asset
                fpath = _STATIC_DIR / fname
                if not fpath.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Asset missing: {fname}"})
                    return
                self._send_bytes(HTTPStatus.OK, fpath.read_bytes(), ctype)
                return

            if path == "/api/work/status":
                reg = load_work_providers(state.config)
                active = reg.get_active()
                skills = list_skills(state.config.skills_dir)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "version": __version__,
                        "workspace_root": str(state.workspace_root),
                        "git": _git_status_short(state.workspace_root),
                        "active_profile": reg.active_profile,
                        "active_provider": active.to_public_dict(state.config),
                        "approval_policy": state.approval_gate.policy,
                        "pending_approvals": state.pending_approvals(),
                        "skills_count": len(skills),
                        "skills": [{"name": s.name, "description": s.description} for s in skills],
                    },
                )
                return

            if path == "/api/work/providers":
                reg = load_work_providers(state.config)
                providers = [
                    {
                        **prof.to_public_dict(state.config),
                        "active": name == reg.active_profile,
                    }
                    for name, prof in sorted(reg.profiles.items(), key=lambda kv: kv[0])
                ]
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "active_profile": reg.active_profile,
                        "supported_kinds": list(SUPPORTED_WORK_PROVIDER_KINDS),
                        "providers": providers,
                    },
                )
                return

            if path == "/api/work/models":
                reg = load_work_providers(state.config)
                prov_name = (qs.get("provider") or [reg.active_profile])[0].strip().lower()
                prof = reg.profiles.get(prov_name) or reg.get_active()
                models_list, default_model = _discover_provider_models(state.config, prof)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "provider": prof.name,
                        "kind": prof.kind,
                        "default_model": default_model,
                        "models": models_list,
                    },
                )
                return

            if path == "/api/work/files":
                try:
                    depth = max(1, min(4, int((qs.get("depth") or ["2"])[0])))
                except ValueError:
                    depth = 2
                ws = WorkspaceAgentSession(workspace_root=state.workspace_root, interactive=False)
                raw = ws.execute_tool("ws__list_dir", {"path": ".", "depth": depth})
                parsed_res = json.loads(raw)
                status = HTTPStatus.OK if parsed_res.get("ok") else HTTPStatus.BAD_REQUEST
                self._send_json(status, parsed_res)
                return

            if path == "/api/work/file":
                rel = (qs.get("path") or [""])[0].strip()
                if not rel or "\x00" in rel:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Falta path"})
                    return
                if rel.startswith(("/", "\\")) or ".." in rel.replace("\\", "/").split("/"):
                    self._send_json(
                        HTTPStatus.FORBIDDEN, {"ok": False, "error": "Ruta fuera del workspace"}
                    )
                    return
                target = _lookup_workspace_file(state.workspace_root, rel)
                if target is None:
                    self._send_json(
                        HTTPStatus.NOT_FOUND, {"ok": False, "error": f"No encontrado: {rel}"}
                    )
                    return
                try:
                    content = target.read_text(encoding="utf-8", errors="replace")[:120_000]
                except OSError as exc:
                    self._send_json(
                        HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)}
                    )
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "path": rel, "content": content})
                return

            if path == "/api/work/sessions":
                sessions = [
                    {
                        "id": s.id,
                        "title": s.title,
                        "provider": s.provider,
                        "model": s.model,
                        "approval_policy": s.approval_policy,
                        "updated_at": s.updated_at,
                        "message_count": len(s.messages),
                    }
                    for s in list_work_sessions(state.config)
                ]
                self._send_json(HTTPStatus.OK, {"ok": True, "sessions": sessions})
                return

            if path.startswith("/api/work/sessions/"):
                rest = path.removeprefix("/api/work/sessions/").strip("/")
                if rest.endswith("/checkpoints"):
                    sid = rest.removesuffix("/checkpoints").strip("/")
                    self._send_json(
                        HTTPStatus.OK,
                        {"checkpoints": list_work_checkpoints(state.config, sid)},
                    )
                    return
                sid = rest
                sess = load_work_session(state.config, sid)
                if sess is None:
                    self._send_json(
                        HTTPStatus.NOT_FOUND, {"ok": False, "error": "Sesión no encontrada"}
                    )
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "session": sess.to_dict()})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Ruta no encontrada: {path}"})

        def do_DELETE(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            if path.startswith("/api/work/providers/"):
                name = urllib.parse.unquote(path.removeprefix("/api/work/providers/").strip("/"))
                try:
                    removed = remove_work_provider(state.config, name)
                except WorkProviderError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                    return
                if not removed:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "No encontrado"})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "removed": name})
                return

            if path.startswith("/api/work/sessions/"):
                rest = path.removeprefix("/api/work/sessions/").strip("/")
                if rest.endswith("/checkpoints"):
                    sid = rest.removesuffix("/checkpoints").strip("/")
                    self._send_json(
                        HTTPStatus.OK,
                        {"checkpoints": list_work_checkpoints(state.config, sid)},
                    )
                    return
                sid = rest
                ok = delete_work_session(state.config, sid)
                self._send_json(HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND, {"ok": ok})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Ruta no encontrada: {path}"})

        def do_POST(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            body = self._read_json_body()
            if body is None:
                return

            if path == "/api/work/providers":
                raw_key = body.get("api_key")
                api_key_val: str | None = (
                    None if raw_key is None or str(raw_key) == "" else str(raw_key)
                )
                try:
                    reg = upsert_work_provider(
                        state.config,
                        name=str(body.get("name") or ""),
                        kind=str(body.get("kind") or ""),
                        model=str(body.get("model") or ""),
                        base_url=str(body.get("base_url") or ""),
                        api_key=api_key_val,
                        api_key_env=str(body.get("api_key_env") or ""),
                        activate=bool(body.get("activate", False)),
                    )
                except WorkProviderError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                    return
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "active_profile": reg.active_profile,
                        "providers": [
                            {**p.to_public_dict(state.config), "active": n == reg.active_profile}
                            for n, p in sorted(reg.profiles.items())
                        ],
                    },
                )
                return

            if path == "/api/work/providers/use":
                name = str(body.get("name") or "").strip()
                try:
                    reg = set_active_work_provider(state.config, name)
                except WorkProviderError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "active_profile": reg.active_profile})
                return

            if path == "/api/work/providers/test":
                reg = load_work_providers(state.config)
                name = str(body.get("name") or reg.active_profile).strip().lower()
                prof = reg.profiles.get(name)
                if prof is None:
                    self._send_json(
                        HTTPStatus.NOT_FOUND,
                        {"ok": False, "error": f"Perfil '{name}' no encontrado"},
                    )
                    return
                ok, msg = test_work_provider(state.config, prof)
                self._send_json(HTTPStatus.OK, {"ok": ok, "profile": prof.name, "message": msg})
                return

            if path == "/api/work/policy":
                policy = str(body.get("policy") or "").strip().lower()
                if policy not in VALID_APPROVAL_POLICIES:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"ok": False, "error": f"Política inválida: {policy!r}"},
                    )
                    return
                state.set_policy(policy)
                self._send_json(HTTPStatus.OK, {"ok": True, "policy": state.approval_gate.policy})
                return

            if path == "/api/work/sessions":
                reg = load_work_providers(state.config)
                active = reg.get_active()
                sess = create_work_session(
                    state.config,
                    workspace_root=state.workspace_root,
                    provider=active.name,
                    model=active.model,
                    approval_policy=state.approval_gate.policy,
                    title=str(body.get("title") or "Nueva sesión de trabajo"),
                )
                self._send_json(HTTPStatus.OK, {"ok": True, "session": sess.to_dict()})
                return

            if path == "/api/work/approve":
                action_id = str(body.get("action_id") or "").strip()
                approved = bool(body.get("approved", False))
                approve_session = bool(body.get("approve_session", False))
                reason = str(body.get("reason") or "").strip()
                ok = state.resolve_approval(
                    action_id,
                    approved=approved,
                    approve_session=approve_session,
                    reason=reason,
                )
                self._send_json(
                    HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND,
                    {"ok": ok, "policy": state.approval_gate.policy},
                )
                return

            if path == "/api/work/cancel":
                state.cancel_active_turns()
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/work/caveman":
                from llmctl.caveman import normalize_caveman_level
                from llmctl.config import set_config_caveman

                lvl = normalize_caveman_level(body.get("level") or body.get("caveman"))
                saved = set_config_caveman(state.config.config_file, lvl)
                state.config.caveman = saved
                self._send_json(HTTPStatus.OK, {"ok": True, "caveman": saved})
                return

            if path.startswith("/api/work/sessions/") and path.endswith("/restore"):
                parts = path.removeprefix("/api/work/sessions/").split("/")
                # Expected: <sid>/checkpoints/<cid>/restore
                if len(parts) == 4 and parts[1] == "checkpoints" and parts[3] == "restore":
                    try:
                        res = restore_work_checkpoint(state.config, parts[0], parts[2])
                    except FileNotFoundError as exc:
                        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
                        return
                    self._send_json(HTTPStatus.OK, res)
                    return

            if path == "/api/work/chat/stream":
                self._handle_chat_stream(body)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Ruta no encontrada: {path}"})

        def _handle_chat_stream(self, body: dict[str, Any]) -> None:
            prompt = str(body.get("prompt") or "").strip()
            if not prompt:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Prompt vacío"})
                return

            reg = load_work_providers(state.config)
            prov_name = str(body.get("provider") or reg.active_profile).strip().lower()
            profile = reg.profiles.get(prov_name)
            if profile is None:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": f"Proveedor no encontrado: '{prov_name}'"},
                )
                return

            model_override = str(body.get("model") or "").strip()
            if not model_override and not profile.model and profile.kind == "local":
                _loc_models, auto_m = _discover_provider_models(state.config, profile)
                model_override = auto_m
            policy = str(body.get("policy") or state.approval_gate.policy).strip().lower()
            if policy in VALID_APPROVAL_POLICIES:
                state.approval_gate.set_policy(policy)

            sid = str(body.get("session_id") or "").strip()
            session = load_work_session(state.config, sid) if sid else None
            if session is None:
                session = create_work_session(
                    state.config,
                    workspace_root=state.workspace_root,
                    provider=profile.name,
                    model=model_override or profile.model,
                    approval_policy=state.approval_gate.policy,
                    title=prompt[:64],
                )
            session.messages.append({"role": "user", "content": prompt})
            if session.title == "Nueva sesión de trabajo":
                session.title = prompt[:64]
            session.provider = profile.name
            session.model = model_override or profile.model
            save_work_session(state.config, session)

            ev_q: queue.Queue[WorkAgentEvent | None] = queue.Queue()
            turn_cancel = threading.Event()

            # Per-turn ApprovalGate prevents concurrent browser tabs from clobbering each other
            def _on_approval_req(req: ApprovalRequest) -> None:
                ev_q.put(WorkAgentEvent(kind="approval_required", data=req.to_dict()))

            turn_gate = ApprovalGate(
                policy=state.approval_gate.policy,
                on_request=_on_approval_req,
            )
            with state.lock:
                state.active_gates.add(turn_gate)
                state.active_cancels.add(turn_cancel)

            work_mode = str(body.get("work_mode") or "act").strip().lower()
            if work_mode not in VALID_WORK_MODES:
                work_mode = "act"
            from llmctl.caveman import normalize_caveman_level

            req_caveman = normalize_caveman_level(
                body.get("caveman") if "caveman" in body else state.config.caveman
            )
            runner = WorkAgentRunner(
                state.config,
                workspace_root=state.workspace_root,
                provider=profile,
                approval_gate=turn_gate,
                model_override=model_override,
                work_mode=work_mode,
                caveman=req_caveman,
                session_id=session.id,
            )

            def _worker() -> None:
                try:
                    res = runner.run_turn(
                        session.messages,
                        on_event=ev_q.put,
                        cancel_check=turn_cancel.is_set,
                    )
                    session.messages.append({"role": "assistant", "content": res.reply})
                    session.approval_policy = turn_gate.policy
                    save_work_session(state.config, session)
                except Exception as exc:
                    ev_q.put(WorkAgentEvent(kind="error", data={"message": str(exc)}))
                finally:
                    ev_q.put(None)

            self._send_sse_headers()
            self._write_sse(
                "session",
                {
                    "session_id": session.id,
                    "title": session.title,
                    "provider": profile.name,
                    "model": model_override or profile.model,
                    "policy": turn_gate.policy,
                },
            )
            worker = threading.Thread(target=_worker, daemon=True)
            worker.start()

            try:
                while True:
                    try:
                        item = ev_q.get(timeout=15.0)
                    except queue.Empty:
                        try:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            turn_cancel.set()
                            turn_gate.cancel_all("Cliente desconectado.")
                            break
                        continue
                    if item is None:
                        break
                    if not self._write_sse(item.kind, item.data):
                        turn_cancel.set()
                        turn_gate.cancel_all("Cliente desconectado.")
                        break
            finally:
                turn_cancel.set()
                turn_gate.cancel_all("Turno finalizado.")
                with state.lock:
                    state.active_gates.discard(turn_gate)
                    state.active_cancels.discard(turn_cancel)

    return WorkWebHandler


class WorkWebServer(ThreadingHTTPServer):
    """Threaded HTTP server for `llmctl work --web`."""

    allow_reuse_address = True
    daemon_threads = True


def create_work_web_server(
    config: AppConfig,
    *,
    workspace_root: Path,
    host: str = "127.0.0.1",
    port: int = 8090,
    approval_policy: str = "ask",
) -> tuple[WorkWebServer, WorkWebState]:
    """Instantiate a `WorkWebServer` (usable in tests with `port=0`)."""
    state = WorkWebState(
        config=config,
        workspace_root=workspace_root.expanduser().resolve(),
        approval_gate=ApprovalGate(policy=approval_policy),
    )
    server = WorkWebServer((host, port), _make_work_handler(state))
    return server, state


def run_work_web_server(
    config: AppConfig,
    console: Any,
    *,
    workspace_root: Path,
    host: str = "127.0.0.1",
    port: int = 8090,
    approval_policy: str = "ask",
    open_browser: bool = True,
) -> int:
    """Start `llmctl work --web` and serve until interrupted."""
    try:
        server, _state = create_work_web_server(
            config,
            workspace_root=workspace_root,
            host=host,
            port=port,
            approval_policy=approval_policy,
        )
    except OSError as exc:
        console.error(f"No se pudo iniciar llmctl work --web en {host}:{port}: {exc}")
        return 1

    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    console.header(f"llmctl work --web · {url}")
    console.info(f"Workspace: {workspace_root.expanduser().resolve()}")
    console.info("Modo aislado: proveedores cloud (Anthropic, Gemini, OpenAI/Codex) solo aquí.")
    if open_browser:
        with contextlib.suppress(Exception):
            webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        console.line("")
    finally:
        server.server_close()
    return 0
