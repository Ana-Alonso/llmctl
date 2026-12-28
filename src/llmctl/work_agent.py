"""Autonomous Cline / Orca AI-style coding agent engine for `llmctl work`.

Strictly scoped to `llmctl work` mode:
- Uses `work_providers.py` (Local, Anthropic, Gemini, OpenAI/Codex)
- Reuses `workspace_agent.py` for sandboxed file inspection & diff-gated edits
- Adds `work__run_command`, `work__git_status`, `work__git_diff`
- Exposes compact installed-skills catalog + `llmctl__load_skill` for autonomous skill usage
- Provides a thread-safe `ApprovalGate` shared by both CLI and Web UI
"""

from __future__ import annotations

import contextlib
import json
import re
import shlex
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmctl.assistant_tools import (
    LIST_SKILLS_FN,
    LOAD_SKILL_FN,
    build_skills_catalog_prompt,
    execute_builtin_assistant_tool,
)
from llmctl.config import AppConfig
from llmctl.presets import atomic_write_text
from llmctl.work_providers import (
    WorkProviderError,
    WorkProviderProfile,
    load_work_providers,
    stream_work_completion,
)
from llmctl.workspace_agent import (
    WORKSPACE_TOOL_NAMES,
    WorkspaceAgentSession,
    build_workspace_agent_tools,
)

WORK_RUN_CMD_FN = "work__run_command"
WORK_GIT_STATUS_FN = "work__git_status"
WORK_GIT_DIFF_FN = "work__git_diff"

WORK_EXTRA_TOOL_NAMES = frozenset({WORK_RUN_CMD_FN, WORK_GIT_STATUS_FN, WORK_GIT_DIFF_FN})
WORK_SKILL_TOOL_NAMES = frozenset({LIST_SKILLS_FN, LOAD_SKILL_FN})

VALID_APPROVAL_POLICIES: tuple[str, ...] = ("ask", "auto_tests", "auto_all")

_SHELL_METACHAR_RE = re.compile(r"[;&|`$><\n\r]")

_SAFE_SINGLE_BINS = frozenset(
    {
        "pytest",
        "ruff",
        "ty",
        "mypy",
        "flake8",
        "ls",
        "pwd",
        "cat",
        "head",
        "tail",
        "wc",
        "rg",
        "grep",
        "find",
    }
)

_SAFE_SUBCOMMAND_PAIRS: dict[str, frozenset[str]] = {
    "git": frozenset({"status", "diff", "log", "branch", "show", "rev-parse"}),
    "npm": frozenset({"test", "run"}),
    "pnpm": frozenset({"test", "run"}),
    "yarn": frozenset({"test"}),
    "cargo": frozenset({"test", "check", "clippy"}),
    "go": frozenset({"test", "vet"}),
    "uv": frozenset({"run"}),
}

_MAX_CMD_OUTPUT_CHARS = 12_000
_MAX_DIFF_CHARS = 16_000


def is_safe_readonly_or_test_command(command: str) -> bool:
    """Return True only for single non-chained read-only, lint, or test commands."""
    raw = (command or "").strip()
    if not raw or _SHELL_METACHAR_RE.search(raw):
        return False
    try:
        tokens = shlex.split(raw)
    except ValueError:
        return False
    if not tokens:
        return False

    first = Path(tokens[0]).name.lower()
    if first in _SAFE_SINGLE_BINS:
        if first == "ruff" and len(tokens) >= 2 and tokens[1] in {"format", "check"}:
            return "--fix" not in tokens and (tokens[1] != "format" or "--check" in tokens)
        return True

    if first in {"python", "python3"} and len(tokens) >= 3 and tokens[1] == "-m":
        return tokens[2] in {"pytest", "unittest", "ruff", "mypy", "compileall"}

    allowed_subs = _SAFE_SUBCOMMAND_PAIRS.get(first)
    if allowed_subs and len(tokens) >= 2:
        sub = tokens[1].lower()
        if first == "uv" and sub == "run" and len(tokens) >= 3:
            nested = Path(tokens[2]).name.lower()
            return nested in {"pytest", "ruff", "ty", "mypy"}
        if first in {"npm", "pnpm"} and sub == "run":
            return len(tokens) >= 3 and tokens[2].lower() in {"test", "lint", "typecheck", "check"}
        return sub in allowed_subs

    return False


@dataclass(slots=True)
class ApprovalRequest:
    """Pending mutation or shell command awaiting user confirmation."""

    action_id: str
    kind: str  # "file_edit" | "command"
    target: str
    summary: str
    diff: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ApprovalDecision:
    """User decision on an ApprovalRequest."""

    approved: bool
    approve_session: bool = False
    reason: str = ""


class ApprovalGate:
    """Thread-safe approval gate supporting CLI prompts and async Web UI resolution."""

    def __init__(
        self,
        *,
        policy: str = "ask",
        prompt_cb: Callable[[ApprovalRequest], ApprovalDecision] | None = None,
        on_request: Callable[[ApprovalRequest], None] | None = None,
        wait_timeout_s: float = 600.0,
    ) -> None:
        self.policy = policy if policy in VALID_APPROVAL_POLICIES else "ask"
        self._prompt_cb = prompt_cb
        self._on_request = on_request
        self._wait_timeout_s = wait_timeout_s
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[ApprovalRequest, threading.Event]] = {}
        self._decisions: dict[str, ApprovalDecision] = {}

    def set_policy(self, policy: str) -> None:
        if policy in VALID_APPROVAL_POLICIES:
            with self._lock:
                self.policy = policy

    def pending_requests(self) -> list[dict[str, Any]]:
        with self._lock:
            return [req.to_dict() for req, _ev in self._pending.values()]

    def resolve(
        self,
        action_id: str,
        *,
        approved: bool,
        approve_session: bool = False,
        reason: str = "",
    ) -> bool:
        """Resolve a pending Web UI approval request and wake the waiting agent thread."""
        with self._lock:
            entry = self._pending.get(action_id)
            if entry is None:
                return False
            if approve_session and approved:
                self.policy = "auto_all"
            self._decisions[action_id] = ApprovalDecision(
                approved=approved,
                approve_session=approve_session,
                reason=reason,
            )
            entry[1].set()
            return True

    def cancel_all(self, reason: str = "Cancelado por el usuario.") -> int:
        """Immediately unblock and reject every pending approval request."""
        with self._lock:
            pending_items = list(self._pending.items())
            for action_id, (_req, ev) in pending_items:
                self._decisions[action_id] = ApprovalDecision(approved=False, reason=reason)
                ev.set()
            return len(pending_items)

    def request_approval(
        self,
        *,
        kind: str,
        target: str,
        summary: str,
        diff: str = "",
        auto_allowed: bool = False,
    ) -> ApprovalDecision:
        """Check policy and either auto-approve or block until user decides."""
        with self._lock:
            cur_policy = self.policy
        if cur_policy == "auto_all" or auto_allowed:
            return ApprovalDecision(approved=True)

        req = ApprovalRequest(
            action_id=f"act_{uuid.uuid4().hex[:10]}",
            kind=kind,
            target=target,
            summary=summary,
            diff=diff,
        )
        if self._prompt_cb is not None:
            decision = self._prompt_cb(req)
            if decision.approved and decision.approve_session:
                self.set_policy("auto_all")
            return decision

        ev = threading.Event()
        with self._lock:
            self._pending[req.action_id] = (req, ev)
        if self._on_request is not None:
            self._on_request(req)

        signaled = ev.wait(timeout=self._wait_timeout_s)
        with self._lock:
            self._pending.pop(req.action_id, None)
            decision = self._decisions.pop(req.action_id, None)
        if not signaled or decision is None:
            return ApprovalDecision(
                approved=False, reason="Tiempo de espera de aprobación agotado."
            )
        return decision


@dataclass(slots=True)
class WorkAgentEvent:
    """Structured event emitted by `WorkAgentRunner` for CLI or Web UI SSE."""

    kind: str  # status|thinking|token|tool_start|approval_required|tool_done|usage|done|error
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"event": self.kind, **self.data}


@dataclass(slots=True)
class WorkSession:
    """Persisted `llmctl work` agent session (isolated from standard web chats)."""

    id: str
    title: str
    workspace_root: str
    provider: str = "local"
    model: str = ""
    approval_policy: str = "ask"
    created_at: str = ""
    updated_at: str = ""
    messages: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def work_sessions_dir(config: AppConfig) -> Path:
    d = config.state_dir / "work_sessions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def create_work_session(
    config: AppConfig,
    *,
    workspace_root: Path,
    provider: str = "local",
    model: str = "",
    approval_policy: str = "ask",
    title: str = "Nueva sesión de trabajo",
) -> WorkSession:
    now = _utc_now_iso()
    sess = WorkSession(
        id=f"ws_{uuid.uuid4().hex[:12]}",
        title=title.strip() or "Nueva sesión de trabajo",
        workspace_root=str(workspace_root.expanduser().resolve()),
        provider=provider,
        model=model,
        approval_policy=approval_policy if approval_policy in VALID_APPROVAL_POLICIES else "ask",
        created_at=now,
        updated_at=now,
        messages=[],
    )
    save_work_session(config, sess)
    return sess


def save_work_session(config: AppConfig, session: WorkSession) -> Path:
    session.updated_at = _utc_now_iso()
    path = work_sessions_dir(config) / f"{session.id}.json"
    atomic_write_text(path, json.dumps(session.to_dict(), indent=2, ensure_ascii=False) + "\n")
    return path


def load_work_session(config: AppConfig, session_id: str) -> WorkSession | None:
    clean_id = re.sub(r"[^a-zA-Z0-9_-]", "", session_id or "")
    if not clean_id:
        return None
    path = work_sessions_dir(config) / f"{clean_id}.json"
    if not path.is_file():
        return None
    with contextlib.suppress(OSError, json.JSONDecodeError, ValueError):
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return WorkSession(
                id=str(raw.get("id") or clean_id),
                title=str(raw.get("title") or "Sesión"),
                workspace_root=str(raw.get("workspace_root") or "."),
                provider=str(raw.get("provider") or "local"),
                model=str(raw.get("model") or ""),
                approval_policy=str(raw.get("approval_policy") or "ask"),
                created_at=str(raw.get("created_at") or ""),
                updated_at=str(raw.get("updated_at") or ""),
                messages=list(raw.get("messages") or []),
            )
    return None


def list_work_sessions(config: AppConfig, *, limit: int = 30) -> list[WorkSession]:
    sessions: list[WorkSession] = []
    for path in work_sessions_dir(config).glob("*.json"):
        sess = load_work_session(config, path.stem)
        if sess is not None:
            sessions.append(sess)
    sessions.sort(key=lambda s: s.updated_at or s.created_at, reverse=True)
    return sessions[:limit]


def delete_work_session(config: AppConfig, session_id: str) -> bool:
    clean_id = re.sub(r"[^a-zA-Z0-9_-]", "", session_id or "")
    if not clean_id:
        return False
    path = work_sessions_dir(config) / f"{clean_id}.json"
    if path.is_file():
        path.unlink()
        return True
    return False


def build_work_agent_tools() -> list[dict[str, Any]]:
    """Return full OpenAI-schema toolset for `llmctl work` (files, shell, git, skills)."""
    tools = list(build_workspace_agent_tools())
    tools.extend(
        [
            {
                "type": "function",
                "function": {
                    "name": WORK_RUN_CMD_FN,
                    "description": (
                        "Ejecuta un comando de terminal dentro del workspace del proyecto "
                        "(tests, linters, builds, git). Requiere aprobación del usuario salvo "
                        "que esté permitida la política auto_tests/auto_all."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "command": {
                                "type": "string",
                                "description": "Comando exacto a ejecutar en el workspace.",
                            },
                            "timeout_s": {
                                "type": "integer",
                                "description": "Timeout en segundos (por defecto 60, máx 300).",
                            },
                        },
                        "required": ["command"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": WORK_GIT_STATUS_FN,
                    "description": "Muestra `git status --short --branch` del workspace actual.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": WORK_GIT_DIFF_FN,
                    "description": "Muestra el diff de git del workspace o de un archivo concreto.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "description": "Ruta relativa opcional a inspeccionar.",
                            },
                            "staged": {
                                "type": "boolean",
                                "description": "Si es true, muestra el diff staged (--cached).",
                            },
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": LIST_SKILLS_FN,
                    "description": "Lista las skills (SKILL.md) instaladas en llmctl.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": LOAD_SKILL_FN,
                    "description": (
                        "Carga el contenido completo (SKILL.md) de una skill instalada para "
                        "seguir sus instrucciones en la tarea actual."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "name": {
                                "type": "string",
                                "description": "Nombre de la skill a cargar.",
                            }
                        },
                        "required": ["name"],
                    },
                },
            },
        ]
    )
    return tools


def build_work_agent_system_prompt(
    workspace_root: Path,
    *,
    provider: WorkProviderProfile,
    skills_dir: Path,
    user_text: str = "",
) -> str:
    """System prompt for `llmctl work` autonomous coding agent."""
    base = (
        "Eres **llmctl work**, un agente de ingeniería de software autónomo (estilo Cline / "
        "Orca AI) operando sobre el workspace local:\n"
        f"- Directorio raíz: `{workspace_root.resolve()}`\n"
        f"- Proveedor activo: `{provider.name}` "
        f"({provider.kind}, modelo `{provider.model or 'auto'}`)\n\n"
        "Principios de trabajo:\n"
        "1. Antes de modificar código, inspecciona los archivos relevantes (`ws__list_dir`, "
        "`ws__search_files`, `ws__read_file`, `work__git_status`).\n"
        "2. Realiza ediciones precisas con `ws__edit_file` o `ws__write_file`. El usuario revisará "
        "el diff y aprobará o rechazará con comentarios.\n"
        "3. Valida tus cambios ejecutando linters y tests con `work__run_command`.\n"
        "4. Si el usuario rechaza una acción con un motivo, ajusta tu plan según su indicación.\n"
        "5. Si una skill del catálogo encaja (o si el usuario pide usar las skills que necesites), "
        "cárgala primero con `llmctl__load_skill(name)` y aplica sus reglas.\n"
        "6. Responde siempre en el idioma del usuario con un resumen conciso de lo hecho."
    )
    skills_cat = build_skills_catalog_prompt(
        skills_dir,
        user_text=user_text,
        always_include=True,
        include_fallback_bodies=False,
    )
    if skills_cat:
        return f"{base}\n\n{skills_cat}"
    return base


def _run_workspace_subprocess(
    workspace_root: Path,
    args: list[str],
    *,
    timeout_s: int = 60,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    timeout = max(5, min(300, int(timeout_s or 60)))
    try:
        proc = subprocess.Popen(
            args,
            cwd=str(workspace_root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as exc:
        return {
            "ok": False,
            "exit_code": -1,
            "stdout": "",
            "stderr": str(exc),
            "truncated": False,
        }

    deadline = time.monotonic() + timeout
    stdout = ""
    stderr = ""
    try:
        while True:
            if cancel_check is not None and cancel_check():
                with contextlib.suppress(OSError):
                    proc.terminate()
                try:
                    stdout, stderr = proc.communicate(timeout=1.0)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(OSError):
                        proc.kill()
                    stdout, stderr = proc.communicate()
                return {
                    "ok": False,
                    "exit_code": -1,
                    "cancelled": True,
                    "stdout": (stdout or "")[:_MAX_CMD_OUTPUT_CHARS],
                    "stderr": (stderr or "Comando cancelado por el usuario.")[
                        :_MAX_CMD_OUTPUT_CHARS
                    ],
                    "truncated": False,
                }
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                with contextlib.suppress(OSError):
                    proc.terminate()
                try:
                    stdout, stderr = proc.communicate(timeout=1.0)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(OSError):
                        proc.kill()
                    stdout, stderr = proc.communicate()
                return {
                    "ok": False,
                    "exit_code": -1,
                    "stdout": (stdout or "")[:_MAX_CMD_OUTPUT_CHARS],
                    "stderr": f"Timeout: el comando superó {timeout}s.",
                    "truncated": False,
                }
            try:
                stdout, stderr = proc.communicate(timeout=min(0.15, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
    except OSError as exc:
        return {
            "ok": False,
            "exit_code": -1,
            "stdout": "",
            "stderr": str(exc),
            "truncated": False,
        }

    stdout = stdout or ""
    stderr = stderr or ""
    truncated = len(stdout) > _MAX_CMD_OUTPUT_CHARS or len(stderr) > _MAX_CMD_OUTPUT_CHARS
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "stdout": stdout[:_MAX_CMD_OUTPUT_CHARS],
        "stderr": stderr[:_MAX_CMD_OUTPUT_CHARS],
        "truncated": truncated,
    }


@dataclass(slots=True)
class WorkTurnResult:
    """Result returned after one `WorkAgentRunner.run_turn` execution."""

    reply: str
    thinking: str
    tool_calls_count: int
    usage: dict[str, int]


class WorkAgentRunner:
    """Multi-round autonomous tool-calling runner for `llmctl work` (CLI & Web UI)."""

    def __init__(
        self,
        config: AppConfig,
        *,
        workspace_root: Path,
        provider: WorkProviderProfile,
        approval_gate: ApprovalGate,
        model_override: str = "",
        max_rounds: int = 16,
    ) -> None:
        self.config = config
        self.workspace_root = workspace_root.expanduser().resolve()
        self.provider = provider
        self.approval_gate = approval_gate
        self.model_override = model_override.strip()
        self.max_rounds = max(1, min(32, max_rounds))
        self._last_rejection_reason: list[str] = []

        def _ws_approval_cb(action_label: str, rel_path: str, diff_text: str) -> str:
            dec = self.approval_gate.request_approval(
                kind="file_edit",
                target=rel_path,
                summary=f"{action_label}: {rel_path}",
                diff=diff_text,
            )
            if not dec.approved:
                self._last_rejection_reason.append(dec.reason)
                return "n"
            return "a" if dec.approve_session else "y"

        self._ws_session = WorkspaceAgentSession(
            workspace_root=self.workspace_root,
            auto_approve=False,
            confirm_callback=_ws_approval_cb,
        )

    def _execute_tool(
        self,
        fn_name: str,
        args: dict[str, Any],
        *,
        cancel_check: Callable[[], bool] | None = None,
    ) -> str:
        if fn_name in WORKSPACE_TOOL_NAMES:
            # Keep WorkspaceAgentSession.auto_approve synced with ApprovalGate policy
            self._ws_session.auto_approve = self.approval_gate.policy == "auto_all"
            self._last_rejection_reason.clear()
            out = self._ws_session.execute_tool(fn_name, args)
            if self._last_rejection_reason and '"ok": false' in out.lower():
                reason = self._last_rejection_reason[-1]
                with contextlib.suppress(json.JSONDecodeError):
                    parsed = json.loads(out)
                    if isinstance(parsed, dict) and reason:
                        parsed["user_reason"] = reason
                        return json.dumps(parsed, ensure_ascii=False)
            return out

        if fn_name in WORK_SKILL_TOOL_NAMES:
            return execute_builtin_assistant_tool(self.config, fn_name, args)

        if fn_name == WORK_GIT_STATUS_FN:
            res = _run_workspace_subprocess(
                self.workspace_root,
                ["git", "status", "--short", "--branch"],
                timeout_s=15,
            )
            return json.dumps(res, ensure_ascii=False)

        if fn_name == WORK_GIT_DIFF_FN:
            cmd = ["git", "diff"]
            if args.get("staged"):
                cmd.append("--cached")
            rel = str(args.get("path") or "").strip()
            if rel:
                cmd.extend(["--", rel])
            res = _run_workspace_subprocess(self.workspace_root, cmd, timeout_s=20)
            if len(res.get("stdout", "")) > _MAX_DIFF_CHARS:
                res["stdout"] = res["stdout"][:_MAX_DIFF_CHARS]
                res["truncated"] = True
            return json.dumps(res, ensure_ascii=False)

        if fn_name == WORK_RUN_CMD_FN:
            command = str(args.get("command") or "").strip()
            if not command:
                return json.dumps({"ok": False, "error": "Comando vacío."}, ensure_ascii=False)
            timeout_s = int(args.get("timeout_s") or 60)
            auto_ok = (
                self.approval_gate.policy == "auto_tests"
                and is_safe_readonly_or_test_command(command)
            )
            dec = self.approval_gate.request_approval(
                kind="command",
                target=command,
                summary=f"Ejecutar comando: {command}",
                diff=f"$ {command}\n# cwd: {self.workspace_root}",
                auto_allowed=auto_ok,
            )
            if not dec.approved:
                return json.dumps(
                    {
                        "ok": False,
                        "rejected": True,
                        "error": dec.reason or "Comando rechazado por el usuario.",
                    },
                    ensure_ascii=False,
                )
            cmd_argv = ["/bin/sh", "-c", command]
            res = _run_workspace_subprocess(
                self.workspace_root,
                cmd_argv,
                timeout_s=timeout_s,
                cancel_check=cancel_check,
            )
            return json.dumps(res, ensure_ascii=False)

        return json.dumps(
            {"ok": False, "error": f"Herramienta desconocida: {fn_name}"}, ensure_ascii=False
        )

    def run_turn(
        self,
        messages: list[dict[str, Any]],
        *,
        on_event: Callable[[WorkAgentEvent], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> WorkTurnResult:
        """Run one user turn with multi-round autonomous tool execution."""

        def _emit(kind: str, **data: Any) -> None:
            if on_event is not None:
                on_event(WorkAgentEvent(kind=kind, data=data))

        last_user = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                last_user = str(m.get("content") or "")
                break

        sys_prompt = build_work_agent_system_prompt(
            self.workspace_root,
            provider=self.provider,
            skills_dir=self.config.skills_dir,
            user_text=last_user,
        )
        turn_msgs: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            *[dict(m) for m in messages if m.get("role") != "system"],
        ]
        tools = build_work_agent_tools()

        total_prompt_tokens = 0
        total_completion_tokens = 0
        total_tool_calls = 0
        all_reply_parts: list[str] = []
        all_thinking_parts: list[str] = []

        for _round in range(self.max_rounds):
            if cancel_check is not None and cancel_check():
                break
            round_text: list[str] = []
            round_tools: list[dict[str, Any]] = []

            for ev in stream_work_completion(
                self.config,
                self.provider,
                turn_msgs,
                model_override=self.model_override,
                tools=tools,
                cancel_check=cancel_check,
            ):
                if ev.kind == "thinking" and ev.text:
                    all_thinking_parts.append(ev.text)
                    _emit("thinking", text=ev.text)
                elif ev.kind == "token" and ev.text:
                    round_text.append(ev.text)
                    all_reply_parts.append(ev.text)
                    _emit("token", text=ev.text)
                elif ev.kind == "tool_call" and ev.tool_call is not None:
                    round_tools.append(ev.tool_call)
                elif ev.kind == "usage" and ev.usage is not None:
                    total_prompt_tokens += int(ev.usage.get("prompt_tokens") or 0)
                    total_completion_tokens += int(ev.usage.get("completion_tokens") or 0)
                    _emit("usage", usage=ev.usage)

            if not round_tools:
                break

            turn_msgs.append(
                {
                    "role": "assistant",
                    "content": "".join(round_text),
                    "tool_calls": round_tools,
                }
            )
            for tc in round_tools:
                if cancel_check is not None and cancel_check():
                    break
                tc_id = str(tc.get("id") or f"call_{uuid.uuid4().hex[:8]}")
                fn_raw = tc.get("function")
                fn: dict[str, Any] = fn_raw if isinstance(fn_raw, dict) else {}
                fn_name = str(fn.get("name") or "")
                raw_args = fn.get("arguments")
                args: dict[str, Any] = {}
                if isinstance(raw_args, dict):
                    args = raw_args
                elif isinstance(raw_args, str) and raw_args.strip():
                    with contextlib.suppress(json.JSONDecodeError):
                        parsed = json.loads(raw_args)
                        if isinstance(parsed, dict):
                            args = parsed

                total_tool_calls += 1
                _emit("tool_start", id=tc_id, tool=fn_name, args=args)
                result_str = self._execute_tool(fn_name, args, cancel_check=cancel_check)
                _emit("tool_done", id=tc_id, tool=fn_name, result=result_str[:4000])
                turn_msgs.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "name": fn_name,
                        "content": result_str,
                    }
                )

        usage = {
            "prompt_tokens": total_prompt_tokens,
            "completion_tokens": total_completion_tokens,
        }
        reply = "".join(all_reply_parts)
        thinking = "".join(all_thinking_parts)
        _emit("done", ok=True, reply=reply, usage=usage, tool_calls=total_tool_calls)
        return WorkTurnResult(
            reply=reply,
            thinking=thinking,
            tool_calls_count=total_tool_calls,
            usage=usage,
        )


def _cli_prompt_approval(console: Any, req: ApprovalRequest) -> ApprovalDecision:
    console.line("")
    console.header(f"Aprobación requerida ({req.kind}): {req.summary}")
    if req.diff:
        for line in req.diff.splitlines()[:80]:
            if line.startswith("+") and not line.startswith("+++"):
                console.line(console.green(line))
            elif line.startswith("-") and not line.startswith("---"):
                console.line(console.red(line))
            else:
                console.line(line)
    try:
        ans = input("¿Aprobar? [a=aprobar / r=rechazar / s=aprobar todo en sesión]: ").strip()
    except (EOFError, KeyboardInterrupt):
        return ApprovalDecision(approved=False, reason="Cancelado por el usuario.")
    low = ans.lower()
    if low in {"s", "siempre", "all", "always"}:
        return ApprovalDecision(approved=True, approve_session=True)
    if low in {"a", "y", "yes", "si", "sí"}:
        return ApprovalDecision(approved=True)
    reason = ""
    if low.startswith("r "):
        reason = ans[2:].strip()
    return ApprovalDecision(approved=False, reason=reason or "Rechazado por el usuario.")


def run_work_cli(config: AppConfig, console: Any, args: Any) -> int:
    """Interactive or single-shot CLI entrypoint for `llmctl work`."""
    reg = load_work_providers(config)
    prov_name = str(getattr(args, "provider", "") or "").strip().lower() or reg.active_profile
    profile = reg.profiles.get(prov_name)
    if profile is None:
        console.error(
            f"Perfil de proveedor '{prov_name}' no encontrado. "
            "Usa `llmctl work providers list` para ver los disponibles."
        )
        return 1

    model_override = str(getattr(args, "model", "") or "").strip()
    raw_dir = str(getattr(args, "workspace_dir", "") or "").strip()
    workspace_root = Path(raw_dir).expanduser().resolve() if raw_dir else Path.cwd().resolve()
    if not workspace_root.is_dir():
        console.error(f"Directorio de workspace no válido: {workspace_root}")
        return 1

    policy = str(getattr(args, "approval", "") or "ask").strip().lower()
    if policy not in VALID_APPROVAL_POLICIES:
        policy = "ask"

    prompt_cb = None if console.json_mode else (lambda r: _cli_prompt_approval(console, r))
    gate = ApprovalGate(policy=policy, prompt_cb=prompt_cb)
    runner = WorkAgentRunner(
        config,
        workspace_root=workspace_root,
        provider=profile,
        approval_gate=gate,
        model_override=model_override,
    )

    session_id = str(getattr(args, "session_id", "") or "").strip()
    session = (
        load_work_session(config, session_id)
        if session_id
        else create_work_session(
            config,
            workspace_root=workspace_root,
            provider=profile.name,
            model=model_override or profile.model,
            approval_policy=policy,
        )
    )
    if session is None:
        console.error(f"Sesión de trabajo no encontrada: '{session_id}'.")
        return 1

    one_shot = " ".join(getattr(args, "prompt", None) or []).strip()

    def _run_one(user_text: str) -> int:
        session.messages.append({"role": "user", "content": user_text})
        if session.title == "Nueva sesión de trabajo":
            session.title = user_text[:60]

        def _on_ev(ev: WorkAgentEvent) -> None:
            if console.json_mode:
                return
            if ev.kind == "token":
                console.stdout.write(str(ev.data.get("text") or ""))
                console.stdout.flush()
            elif ev.kind == "tool_start":
                console.info(f"\n[work] -> {ev.data.get('tool')}({ev.data.get('args')})")

        try:
            res = runner.run_turn(session.messages, on_event=_on_ev)
        except WorkProviderError as exc:
            console.error(str(exc))
            return 1

        session.messages.append({"role": "assistant", "content": res.reply})
        save_work_session(config, session)

        if console.json_mode:
            console.emit_json(
                {
                    "ok": True,
                    "session_id": session.id,
                    "provider": profile.name,
                    "model": model_override or profile.model,
                    "reply": res.reply,
                    "tool_calls": res.tool_calls_count,
                    "usage": res.usage,
                }
            )
        else:
            console.line("")
        return 0

    if one_shot:
        return _run_one(one_shot)

    console.header(
        f"llmctl work · proveedor={profile.name} ({profile.kind}) · "
        f"modelo={model_override or profile.model or 'auto'} · política={gate.policy}"
    )
    console.info(f"Workspace: {workspace_root} · Sesión: {session.id}")
    console.info("Comandos: /approval <ask|auto_tests|auto_all>, /exit")

    while True:
        try:
            user_in = input("\nwork> ").strip()
        except (EOFError, KeyboardInterrupt):
            console.line("")
            return 0
        if not user_in:
            continue
        if user_in in {"/exit", "/quit", "exit", "quit"}:
            return 0
        if user_in.startswith("/approval "):
            new_pol = user_in.split(maxsplit=1)[1].strip().lower()
            if new_pol in VALID_APPROVAL_POLICIES:
                gate.set_policy(new_pol)
                session.approval_policy = new_pol
                save_work_session(config, session)
                console.ok(f"Política de aprobación cambiada a '{new_pol}'.")
            else:
                console.error(f"Política inválida. Usa: {', '.join(VALID_APPROVAL_POLICIES)}")
            continue
        _run_one(user_in)
