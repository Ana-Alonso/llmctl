"""HTTP, auth, RBAC, CSRF, SSE, and upstream proxy mixin for `LlmctlWebHandler`."""

from __future__ import annotations

import contextlib
import hmac
import json
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any

from llmctl.config import (
    AppConfig,
)
from llmctl.context_paths import (
    default_allowed_roots,
)
from llmctl.http_client import (
    safe_urlopen,
    validate_http_url,
)
from llmctl.mcp_client import (
    load_mcp_servers,
)
from llmctl.nodes import (
    load_node_link,
)
from llmctl.notifications import (
    publish_live_event,
)
from llmctl.users import (
    authenticate_node_token,
    config_for_user,
    get_user,
    resolve_active_user_id,
    user_shared_space_roots,
)
from llmctl.web_helpers import (
    is_llama_proxy_path as is_llama_proxy_path,
)
from llmctl.web_helpers import (
    resolve_managed_server_argv as resolve_managed_server_argv,
)

MAX_HTTP_BODY_BYTES = 26 * 1024 * 1024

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


class WebAuthAndHttpMixin:
    """Shared HTTP response, authentication, RBAC, CSRF, SSE, and proxy methods."""

    if TYPE_CHECKING:
        ui_state: Any
        command: str
        path: str
        headers: Any
        rfile: Any
        wfile: Any
        client_address: Any

        def send_response(self, code: int, message: str | None = None) -> None: ...
        def send_header(self, keyword: str, value: str) -> None: ...
        def end_headers(self) -> None: ...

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
        sess_uid = self.ui_state.session_user_id(raw_sess_tok)
        if sess_uid is not None:
            if sess_uid and get_user(self.ui_state.config, sess_uid) is None:
                # Deleted user session: fail closed and purge stale session token.
                self.ui_state.revoke_session(raw_sess_tok)
            else:
                return True, (sess_uid or None), "session"
        auth = (self.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            candidate = auth[7:].strip()
            nt_uid = authenticate_node_token(self.ui_state.config, candidate)
            if nt_uid is not None and get_user(self.ui_state.config, nt_uid) is not None:
                return True, nt_uid, "node_token"
            if self.ui_state.config.api_key and hmac.compare_digest(
                candidate, self.ui_state.config.api_key
            ):
                return True, None, "api_key"
        if not self.ui_state.login_required():
            return True, None, "none"
        return False, None, "none"

    def _locked_user_id(self) -> str | None:
        """Return non-overrideable `user_id` when bound to a node token or non-admin session."""
        ok, bound_uid, kind = self._authenticated_identity()
        if not ok or not bound_uid:
            return None
        if kind == "node_token":
            return resolve_active_user_id(self.ui_state.config, bound_uid)
        if kind == "session":
            bound_u = get_user(self.ui_state.config, bound_uid)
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
            return bool(u.role == "node" and u.id == "default" and not self._is_central_server())

        if kind == "session" and bound_uid:
            bound_u = get_user(self.ui_state.config, bound_uid)
            return bound_u is not None and _user_is_device_admin(bound_u)
        active_u = get_user(self.ui_state.config, self._active_user_id())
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
        return resolve_active_user_id(self.ui_state.config, raw_uid)

    def _user_config(self) -> AppConfig:
        return config_for_user(self.ui_state.config, self._active_user_id())

    def _user_allowed_fs_roots(self, ucfg: AppConfig) -> list[Path]:
        """Return allowed host roots for `/api/fs/browse`, attachments, and `@path` in chat.

        Non-admin users are strictly confined to their own isolated user vault and explicitly
        configured SharedSpaces rather than the server host's `$HOME` or `cwd`.
        """
        shared_roots = user_shared_space_roots(self.ui_state.config, self._active_user_id())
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
        cur_link = load_node_link(self.ui_state.config)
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
            return self.ui_state.config, True, ""

        if allow_explicit_unassigned and body is not None and "target_user" in body:
            raw_tu = str(body.get("target_user") or "").strip()
            if raw_tu.lower() in {"", "all", "__global__", "global"}:
                if is_central:
                    if require_admin_for_cross_scope and not is_admin:
                        raise PermissionError("Solo un administrador puede crear tareas globales.")
                    return self.ui_state.config, True, ""
                return config_for_user(self.ui_state.config, active_uid), False, active_uid
            uid = resolve_active_user_id(self.ui_state.config, raw_tu)
            if uid != active_uid and require_admin_for_cross_scope and not is_admin:
                raise PermissionError(
                    "Solo un administrador puede gestionar tareas de otros usuarios."
                )
            return config_for_user(self.ui_state.config, uid), False, uid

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
                return self.ui_state.config, True, ""
            uid = resolve_active_user_id(self.ui_state.config, req_uid)
            if uid != active_uid and not is_admin:
                if require_admin_for_cross_scope:
                    raise PermissionError(
                        "Solo un administrador puede gestionar tareas de otros usuarios."
                    )
            else:
                return config_for_user(self.ui_state.config, uid), False, uid

        return config_for_user(self.ui_state.config, active_uid), False, active_uid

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
        if not self.ui_state.login_required():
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

    def _cookie_secure_suffix(self) -> str:
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",", 1)[0].strip().lower()
        return "; Secure" if proto == "https" else ""

    def _client_is_loopback(self) -> bool:
        # Never trust loopback peer IP when forwarded through a local reverse proxy.
        if self.headers.get("X-Forwarded-For") or self.headers.get("Forwarded"):
            return False
        peer = str(self.client_address[0])
        return peer in {"127.0.0.1", "::1", "::ffff:127.0.0.1"}

    def _verify_same_origin_csrf(self) -> bool:
        """Reject cross-origin browser state-changing requests (CSRF defense)."""
        raw_origin = (self.headers.get("Origin") or "").strip()
        raw_referer = (self.headers.get("Referer") or "").strip()
        source = raw_origin or raw_referer
        if not source:
            return True
        if source.lower() == "null":
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"error": "csrf_rejected", "message": "Origen cross-site rechazado."},
            )
            return False
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if not host_hdr:
            return True
        try:
            parsed_src = urllib.parse.urlparse(source)
            src_host = (parsed_src.hostname or "").lower()
            src_port = parsed_src.port or (443 if parsed_src.scheme == "https" else 80)
            parsed_host = urllib.parse.urlparse(f"{parsed_src.scheme or 'http'}://{host_hdr}")
            exp_host = (parsed_host.hostname or "").lower()
            exp_port = parsed_host.port or (443 if parsed_src.scheme == "https" else 80)
        except ValueError:
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"error": "csrf_rejected", "message": "Origen cross-site rechazado."},
            )
            return False
        if src_host != exp_host or src_port != exp_port:
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"error": "csrf_rejected", "message": "Origen cross-site rechazado."},
            )
            return False
        return True

    def _read_json_body(self) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
            return None
        if length < 0 or length > MAX_HTTP_BODY_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Payload too large"})
            return None
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if length > 0 and ctype in {
            "text/plain",
            "application/x-www-form-urlencoded",
            "multipart/form-data",
        }:
            self._send_json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {"error": "Expected Content-Type: application/json"},
            )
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
            self.ui_state.login_required()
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
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Payload too large"})
                return
            raw_body = self.rfile.read(length) if length > 0 else b""

        target_url = validate_http_url(f"{self.ui_state.upstream_url}{self.path}")
        fwd_headers: dict[str, str] = {}
        for hdr in ("Content-Type", "Accept", "Authorization", "Accept-Language"):
            val = self.headers.get(hdr)
            if val:
                fwd_headers[hdr] = val

        req = urllib.request.Request(target_url, data=raw_body, headers=fwd_headers, method=method)
        try:
            with safe_urlopen(req, timeout=300.0) as resp:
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
                            f"Upstream llama-server ({self.ui_state.upstream_url}) "
                            f"unreachable: {exc}"
                        ),
                        "type": "proxy_error",
                    }
                },
            )

    def do_OPTIONS(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if self.ui_state.proxy_enabled and is_llama_proxy_path(parsed.path):
            self._proxy_to_upstream("OPTIONS")
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()
