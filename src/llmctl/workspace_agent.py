"""Claude Code / Antigravity CLI-style local workspace agent with host/node role detection."""

from __future__ import annotations

import difflib
import fnmatch
import json
import os
import re
import socket
import urllib.parse
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from llmctl.config import LOOPBACK_HOSTS, AppConfig
from llmctl.nodes import (
    InferenceNode,
    load_node_link,
    load_nodes,
    resolve_inference_target,
)
from llmctl.presets import atomic_write_text

WS_LIST_DIR_FN = "ws__list_dir"
WS_READ_FILE_FN = "ws__read_file"
WS_SEARCH_FILES_FN = "ws__search_files"
WS_EDIT_FILE_FN = "ws__edit_file"
WS_WRITE_FILE_FN = "ws__write_file"
WS_DELETE_FILE_FN = "ws__delete_file"
WS_SYMBOLS_OUTLINE_FN = "ws__symbols_outline"
WS_FIND_REFERENCES_FN = "ws__find_references"

WORKSPACE_TOOL_NAMES = frozenset(
    {
        WS_LIST_DIR_FN,
        WS_READ_FILE_FN,
        WS_SEARCH_FILES_FN,
        WS_EDIT_FILE_FN,
        WS_WRITE_FILE_FN,
        WS_DELETE_FILE_FN,
        WS_SYMBOLS_OUTLINE_FN,
        WS_FIND_REFERENCES_FN,
    }
)

_MUTATING_WS_TOOLS = frozenset({WS_EDIT_FILE_FN, WS_WRITE_FILE_FN, WS_DELETE_FILE_FN})

_IGNORED_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "dist",
        "build",
        ".tox",
        ".next",
        "target",
    }
)

_MAX_READ_BYTES = 512 * 1024
_MAX_SEARCH_FILE_BYTES = 256 * 1024
_MAX_TREE_ENTRIES = 200
_MAX_SEARCH_HITS = 50


@dataclass(slots=True)
class HostNodeContext:
    """Identifies whether this CLI runs on the central server, a remote node/client, or standalone.

    Also distinguishes where LLM inference runs (local, hybrid `@node`, or remote central server)
    vs where the filesystem workspace lives (always the local directory where the CLI was opened).
    """

    host_role: str  # "central_server" | "node_client" | "local_standalone"
    is_node: bool
    node_label: str  # Matched node name if this host or inference target is a node
    inference_target: str  # "local" | "hybrid_node" | "remote_server"
    inference_node_name: str
    inference_node_slug: str
    inference_url: str
    workspace_root: str
    hostname: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def banner_summary(self) -> str:
        """Compact one-line badge for the CLI chat header."""
        if self.host_role == "central_server":
            role_txt = "Servidor central"
        elif self.host_role == "node_client":
            role_txt = (
                f"Nodo / Cliente remoto ({self.node_label})"
                if self.node_label
                else "Nodo / Cliente remoto"
            )
        else:
            role_txt = "Equipo local"

        if self.inference_target == "hybrid_node":
            inf_txt = f"Nodo híbrido «{self.inference_node_name}» (@{self.inference_node_slug})"
        elif self.inference_target == "remote_server":
            inf_txt = f"Servidor remoto ({self.inference_url})"
        else:
            inf_txt = "Local"

        return f"Rol: {role_txt} · Inferencia: {inf_txt} · Directorio: {self.workspace_root}"


def _url_host(url: str) -> str:
    try:
        parsed = urllib.parse.urlparse(url.strip())
        return (parsed.hostname or "").strip().lower()
    except ValueError:
        return ""


def _local_host_identifiers() -> set[str]:
    names: set[str] = set()
    try:
        hn = socket.gethostname().strip().lower()
        if hn:
            names.add(hn)
            names.add(hn.split(".", 1)[0])
    except OSError:
        pass
    return names


def _match_self_in_nodes(nodes: list[InferenceNode], local_names: set[str]) -> InferenceNode | None:
    """Return a registered node if its hostname/SSH target matches this local machine."""
    for node in nodes:
        if not node.enabled:
            continue
        url_h = _url_host(node.api_url)
        if url_h and url_h not in LOOPBACK_HOSTS and url_h in local_names:
            return node
        ssh = node.ssh_target.strip().lower()
        if ssh:
            ssh_host = ssh.rsplit("@", 1)[-1].split(":", 1)[0]
            if ssh_host and (ssh_host in local_names or ssh_host.split(".", 1)[0] in local_names):
                return node
    return None


def detect_host_node_context(
    config: AppConfig,
    alias: str = "",
    *,
    workspace_root: Path | None = None,
) -> tuple[HostNodeContext, AppConfig, str]:
    """Identify host role (central vs node vs standalone) and resolve `@node` inference target.

    Returns `(context, effective_inference_config, real_model_alias)`.
    """
    ws_dir = (workspace_root or Path.cwd()).expanduser().resolve()
    infer_cfg, real_alias, matched_node = resolve_inference_target(config, alias)
    api_host = _url_host(config.api_root)
    is_remote_api = bool(api_host) and api_host not in LOOPBACK_HOSTS
    homelab_host = _url_host(config.homelab_address) if config.homelab_address else ""
    local_names = _local_host_identifiers()
    hostname = socket.gethostname() if local_names else "localhost"

    nodes = load_nodes(config)
    self_node = _match_self_in_nodes(nodes, local_names)
    node_link = load_node_link(config)

    # Determine host role cleanly:
    # 0. Explicit local node_link.json -> this device is definitively a linked node
    # 1. Remote backend / remote API root -> this CLI is a node or remote client
    # 2. Homelab enabled (or hosting registered remote nodes locally) -> central server
    # 3. Matched itself as a registered node -> node_client
    # 4. Otherwise -> local standalone machine
    if node_link is not None:
        host_role = "node_client"
        is_node = True
        node_label = f"{node_link.node_name} → {node_link.central_url}"
    elif config.backend == "remote" or is_remote_api:
        host_role = "node_client"
        is_node = True
        node_label = self_node.name if self_node else (homelab_host or api_host)
    elif config.homelab_enabled or bool(nodes):
        host_role = "central_server"
        is_node = False
        node_label = ""
    elif self_node is not None:
        host_role = "node_client"
        is_node = True
        node_label = self_node.name
    else:
        host_role = "local_standalone"
        is_node = False
        node_label = ""

    if matched_node is not None:
        inf_target = "hybrid_node"
        inf_node_name = matched_node.name
        inf_node_slug = matched_node.slug
    elif is_remote_api or config.backend == "remote":
        inf_target = "remote_server"
        inf_node_name = ""
        inf_node_slug = ""
    else:
        inf_target = "local"
        inf_node_name = ""
        inf_node_slug = ""

    ctx = HostNodeContext(
        host_role=host_role,
        is_node=is_node,
        node_label=node_label,
        inference_target=inf_target,
        inference_node_name=inf_node_name,
        inference_node_slug=inf_node_slug,
        inference_url=infer_cfg.api_root,
        workspace_root=str(ws_dir),
        hostname=hostname,
    )
    return ctx, infer_cfg, real_alias


def resolve_workspace_path(workspace_root: Path, rel_path: str) -> Path:
    """Resolve *rel_path* strictly inside *workspace_root*, blocking any traversal outside it."""
    root = workspace_root.expanduser().resolve()
    raw = (rel_path or ".").strip()
    if not raw or raw == ".":
        return root
    cand = Path(raw).expanduser()
    resolved = (cand if cand.is_absolute() else (root / cand)).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PermissionError(
            f"Ruta fuera del directorio de trabajo permitido ({root}): {rel_path}"
        ) from exc
    return resolved


def _is_binary_bytes(sample: bytes) -> bool:
    return b"\x00" in sample[:4096]


def _rel_display(root: Path, path: Path) -> str:
    try:
        rel = path.relative_to(root)
        return "." if str(rel) == "" else rel.as_posix()
    except ValueError:
        return str(path)


def build_workspace_agent_tools() -> list[dict[str, Any]]:
    """Return OpenAI tool schemas for reading, searching, and editing files in the CLI workspace."""
    return [
        {
            "type": "function",
            "function": {
                "name": WS_LIST_DIR_FN,
                "description": (
                    "Lista archivos y subdirectorios dentro del directorio de trabajo actual "
                    "del CLI (ignorando .git, node_modules, .venv, __pycache__)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Subdirectorio relativo al workspace (default: '.').",
                        },
                        "depth": {
                            "type": "integer",
                            "description": "Profundidad máxima de recorrido (1..4, default: 2).",
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": WS_READ_FILE_FN,
                "description": (
                    "Lee el contenido de un archivo del directorio de trabajo actual con números "
                    "de línea."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Ruta relativa del archivo dentro del workspace.",
                        },
                        "start_line": {
                            "type": "integer",
                            "description": "Línea inicial 1-indexada (default: 1).",
                        },
                        "end_line": {
                            "type": "integer",
                            "description": "Línea final inclusiva (default: 200).",
                        },
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": WS_SEARCH_FILES_FN,
                "description": (
                    "Busca texto o expresión regular en los archivos del directorio de trabajo "
                    "actual y devuelve archivo:línea y extracto."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Texto o regex a buscar.",
                        },
                        "path": {
                            "type": "string",
                            "description": "Subcarpeta opcional donde buscar (default: '.').",
                        },
                        "glob": {
                            "type": "string",
                            "description": "Patrón de nombre de archivo opcional (ej: '*.py').",
                        },
                        "max_results": {
                            "type": "integer",
                            "description": "Máximo de coincidencias (default: 30, máx: 50).",
                        },
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": WS_EDIT_FILE_FN,
                "description": (
                    "Modifica un archivo existente reemplazando un bloque exacto `old_text` por "
                    "`new_text`. Muestra un diff al usuario y solicita confirmación antes de "
                    "guardar."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Ruta relativa del archivo a editar.",
                        },
                        "old_text": {
                            "type": "string",
                            "description": "Texto exacto existente a sustituir.",
                        },
                        "new_text": {
                            "type": "string",
                            "description": "Nuevo texto de reemplazo.",
                        },
                        "replace_all": {
                            "type": "boolean",
                            "description": "Si true, reemplaza todas las apariciones.",
                        },
                    },
                    "required": ["path", "old_text", "new_text"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": WS_WRITE_FILE_FN,
                "description": (
                    "Crea un archivo nuevo (o sobrescribe uno existente si overwrite=true) dentro "
                    "del workspace, pidiendo confirmación al usuario."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Ruta relativa del archivo a crear/escribir.",
                        },
                        "content": {
                            "type": "string",
                            "description": "Contenido completo UTF-8 del archivo.",
                        },
                        "overwrite": {
                            "type": "boolean",
                            "description": "Permitir sobrescribir si el archivo ya existe.",
                        },
                    },
                    "required": ["path", "content"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": WS_DELETE_FILE_FN,
                "description": (
                    "Elimina un archivo concreto dentro del workspace tras confirmación explícita "
                    "del usuario."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Ruta relativa del archivo a eliminar.",
                        },
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": WS_SYMBOLS_OUTLINE_FN,
                "description": (
                    "Devuelve el mapa compacto de símbolos (clases, funciones, métodos, imports "
                    "y rangos de líneas) de un archivo sin leerlo entero. Úsala antes de "
                    "ws__read_file para ahorrar tokens."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Ruta relativa del archivo dentro del workspace.",
                        },
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": WS_FIND_REFERENCES_FN,
                "description": (
                    "Busca definiciones y referencias/llamadas de un símbolo (función, clase, "
                    "variable) en todo el workspace (estilo TokenSave, bajo consumo de tokens)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {
                            "type": "string",
                            "description": "Nombre exacto del símbolo a localizar.",
                        },
                        "max_hits": {
                            "type": "integer",
                            "description": "Máximo de referencias a devolver (por defecto 40).",
                        },
                    },
                    "required": ["symbol"],
                },
            },
        },
    ]


def build_workspace_agent_system_prompt(ctx: HostNodeContext) -> str:
    """Build the system prompt telling the LLM its host/node role and workspace tools."""
    if ctx.host_role == "node_client":
        node_clause = (
            f"Este CLI se está ejecutando en un **NODO / cliente remoto** "
            f"(equipo `{ctx.hostname}`, conectado a `{ctx.inference_url}`)."
        )
    elif ctx.host_role == "central_server":
        node_clause = f"Este CLI se está ejecutando en el **SERVIDOR CENTRAL** (`{ctx.hostname}`)."
    else:
        node_clause = f"Este CLI se está ejecutando en un **equipo local** (`{ctx.hostname}`)."

    if ctx.inference_target == "hybrid_node":
        inf_clause = (
            f"Tu inferencia corre en el nodo híbrido «{ctx.inference_node_name}» "
            f"(`@{ctx.inference_node_slug}`), pero las herramientas `ws__*` operan SIEMPRE "
            f"sobre el directorio local del terminal (`{ctx.workspace_root}`)."
        )
    else:
        inf_clause = (
            f"Las herramientas `ws__*` operan directamente sobre el directorio de trabajo "
            f"local `{ctx.workspace_root}`."
        )

    return (
        "Tienes activo el **Modo Workspace CLI** de `llmctl` (estilo agente de código en "
        "terminal).\n"
        f"- Identidad del equipo: {node_clause}\n"
        f"- Ubicación de archivos e inferencia: {inf_clause}\n"
        f"- Directorio raíz permitido: `{ctx.workspace_root}` (no puedes salir de esta ruta).\n\n"
        "Reglas de trabajo:\n"
        "1. Antes de proponer o aplicar cambios en código/archivos, inspecciona primero con "
        "`ws__list_dir`, `ws__search_files` y `ws__read_file`.\n"
        "2. Para modificar archivos existentes prefiere `ws__edit_file` (reemplazo quirúrgico) "
        "frente a reescribir todo el archivo con `ws__write_file`.\n"
        "3. Si el usuario rechaza un cambio (`rejected_by_user: true`), respeta su decisión y "
        "pregunta cómo prefiere proceder.\n"
        "4. Responde siempre con un resumen claro y visible de lo leído o modificado."
    )


def format_unified_diff(rel_path: str, before: str, after: str, *, max_lines: int = 80) -> str:
    """Build a compact unified diff string between *before* and *after*."""
    diff_lines = list(
        difflib.unified_diff(
            before.splitlines(),
            after.splitlines(),
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
            lineterm="",
            n=2,
        )
    )
    if not diff_lines:
        return "(sin cambios)"
    if len(diff_lines) > max_lines:
        extra = len(diff_lines) - max_lines
        diff_lines = [*diff_lines[:max_lines], f"... (+{extra} líneas más)"]
    return "\n".join(diff_lines)


@dataclass
class WorkspaceAgentSession:
    """Stateful workspace tool executor holding root path and approval policy."""

    workspace_root: Path
    auto_approve: bool = False
    interactive: bool = True
    on_status: Callable[[str], None] | None = None
    confirm_callback: Callable[[str, str, str], str] | None = None

    def _emit(self, msg: str) -> None:
        if self.on_status is not None:
            self.on_status(msg)

    def _ask_approval(self, action_label: str, rel_path: str, diff_text: str) -> bool:
        if self.auto_approve:
            return True
        if not self.interactive and self.confirm_callback is None:
            return False
        if self.confirm_callback is not None:
            decision = str(self.confirm_callback(action_label, rel_path, diff_text) or "").strip()
        else:
            print(f"\n── {action_label}: {rel_path} ──")
            if diff_text:
                print(diff_text)
            try:
                decision = input(
                    f"¿Aplicar {action_label} en '{rel_path}'? "
                    "[s=sí / N=no / a=aprobar todo en esta sesión]: "
                ).strip()
            except (EOFError, KeyboardInterrupt):
                decision = "n"
        low = decision.lower()
        if low in {"a", "all", "siempre", "always"}:
            self.auto_approve = True
            return True
        return low in {"s", "si", "sí", "y", "yes"}

    def execute_tool(self, fn_name: str, args: dict[str, Any]) -> str:
        """Execute one `ws__*` workspace tool and return a compact JSON string."""
        root = self.workspace_root.expanduser().resolve()
        try:
            if fn_name == WS_LIST_DIR_FN:
                return self._do_list_dir(root, args)
            if fn_name == WS_READ_FILE_FN:
                return self._do_read_file(root, args)
            if fn_name == WS_SEARCH_FILES_FN:
                return self._do_search_files(root, args)
            if fn_name == WS_EDIT_FILE_FN:
                return self._do_edit_file(root, args)
            if fn_name == WS_WRITE_FILE_FN:
                return self._do_write_file(root, args)
            if fn_name == WS_DELETE_FILE_FN:
                return self._do_delete_file(root, args)
            if fn_name == WS_SYMBOLS_OUTLINE_FN:
                from llmctl.code_graph import outline_file

                rel = str(args.get("path") or "").strip()
                self._emit(f"[ws] Esquema de símbolos: {rel}...")
                return json.dumps(outline_file(root, rel), ensure_ascii=False)
            if fn_name == WS_FIND_REFERENCES_FN:
                from llmctl.code_graph import find_symbol_references

                sym = str(args.get("symbol") or "").strip()
                max_h = max(1, min(100, int(args.get("max_hits") or 40)))
                self._emit(f"[ws] Buscando referencias de '{sym}'...")
                return json.dumps(
                    find_symbol_references(root, sym, max_hits=max_h), ensure_ascii=False
                )
            return json.dumps({"ok": False, "error": f"Herramienta desconocida: {fn_name}"})
        except (PermissionError, FileNotFoundError, IsADirectoryError, ValueError, OSError) as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    def _do_list_dir(self, root: Path, args: dict[str, Any]) -> str:
        sub = str(args.get("path") or ".")
        depth = max(1, min(4, int(args.get("depth") or 2)))
        target = resolve_workspace_path(root, sub)
        if not target.exists():
            raise FileNotFoundError(f"Directorio no encontrado: {sub}")
        if not target.is_dir():
            raise ValueError(f"La ruta no es un directorio: {sub}")
        self._emit(f"[ws] Listando {_rel_display(root, target)} (profundidad {depth})...")

        entries: list[dict[str, Any]] = []
        truncated = False

        def _walk(cur: Path, cur_depth: int) -> None:
            nonlocal truncated
            if cur_depth > depth or truncated:
                return
            try:
                children = sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            except OSError:
                return
            for child in children:
                if child.name in _IGNORED_DIRS:
                    continue
                if len(entries) >= _MAX_TREE_ENTRIES:
                    truncated = True
                    return
                if child.is_symlink():
                    try:
                        if not child.resolve().is_relative_to(root):
                            continue
                    except OSError:
                        continue
                rel = _rel_display(root, child)
                if child.is_dir():
                    entries.append({"path": rel + "/", "type": "dir"})
                    if cur_depth < depth:
                        _walk(child, cur_depth + 1)
                else:
                    try:
                        sz = child.stat().st_size
                    except OSError:
                        sz = 0
                    entries.append({"path": rel, "type": "file", "size_bytes": sz})

        _walk(target, 1)
        return json.dumps(
            {
                "ok": True,
                "root": str(root),
                "path": _rel_display(root, target),
                "entries": entries,
                "truncated": truncated,
            },
            ensure_ascii=False,
        )

    def _do_read_file(self, root: Path, args: dict[str, Any]) -> str:
        rel_in = str(args.get("path") or "").strip()
        if not rel_in:
            raise ValueError("Falta el parámetro 'path'.")
        target = resolve_workspace_path(root, rel_in)
        if not target.is_file():
            raise FileNotFoundError(f"Archivo no encontrado: {rel_in}")
        start_line = max(1, int(args.get("start_line") or 1))
        end_line = max(start_line, min(start_line + 400, int(args.get("end_line") or 200)))
        rel_disp = _rel_display(root, target)
        self._emit(f"[ws] Leyendo {rel_disp} (L{start_line}-L{end_line})...")

        with target.open("rb") as fh:
            raw = fh.read(_MAX_READ_BYTES + 1)
        if _is_binary_bytes(raw[:8192]):
            try:
                file_sz = target.stat().st_size
            except OSError:
                file_sz = len(raw)
            return json.dumps(
                {
                    "ok": False,
                    "error": f"'{rel_disp}' parece un archivo binario ({file_sz} bytes).",
                },
                ensure_ascii=False,
            )
        text = raw[:_MAX_READ_BYTES].decode("utf-8", errors="replace")
        lines = text.splitlines()
        total_lines = len(lines)
        slice_lines = lines[start_line - 1 : end_line]
        numbered = "\n".join(f"{idx}: {ln}" for idx, ln in enumerate(slice_lines, start=start_line))
        return json.dumps(
            {
                "ok": True,
                "path": rel_disp,
                "total_lines": total_lines,
                "start_line": start_line,
                "end_line": min(end_line, total_lines),
                "truncated_bytes": len(raw) > _MAX_READ_BYTES,
                "content": numbered,
            },
            ensure_ascii=False,
        )

    def _do_search_files(self, root: Path, args: dict[str, Any]) -> str:
        query = str(args.get("query") or "").strip()
        if not query:
            raise ValueError("Falta el parámetro 'query'.")
        sub = str(args.get("path") or ".")
        glob_pat = str(args.get("glob") or "*").strip() or "*"
        max_hits = max(1, min(_MAX_SEARCH_HITS, int(args.get("max_results") or 30)))
        base = resolve_workspace_path(root, sub)
        if not base.exists():
            raise FileNotFoundError(f"Ruta no encontrada: {sub}")
        self._emit(f"[ws] Buscando «{query}» en {_rel_display(root, base)}...")

        try:
            rx = re.compile(query, re.IGNORECASE)
        except re.error:
            rx = re.compile(re.escape(query), re.IGNORECASE)

        hits: list[dict[str, Any]] = []
        files_to_scan: list[Path] = []
        if base.is_file():
            files_to_scan.append(base)
        else:
            for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
                dirnames[:] = sorted(
                    d
                    for d in dirnames
                    if d not in _IGNORED_DIRS and not (Path(dirpath) / d).is_symlink()
                )
                for fname in sorted(filenames):
                    if glob_pat != "*" and not fnmatch.fnmatch(fname, glob_pat):
                        continue
                    cand = Path(dirpath) / fname
                    if cand.is_symlink():
                        try:
                            if not cand.resolve().is_relative_to(root):
                                continue
                        except OSError:
                            continue
                    files_to_scan.append(cand)

        for fpath in files_to_scan:
            if len(hits) >= max_hits:
                break
            try:
                if fpath.stat().st_size > _MAX_SEARCH_FILE_BYTES:
                    continue
                raw = fpath.read_bytes()
            except OSError:
                continue
            if _is_binary_bytes(raw):
                continue
            text = raw.decode("utf-8", errors="replace")
            rel = _rel_display(root, fpath)
            for lineno, line in enumerate(text.splitlines(), start=1):
                if rx.search(line):
                    hits.append({"path": rel, "line": lineno, "text": line.strip()[:200]})
                    if len(hits) >= max_hits:
                        break

        return json.dumps(
            {"ok": True, "query": query, "matches": hits, "count": len(hits)},
            ensure_ascii=False,
        )

    def _do_edit_file(self, root: Path, args: dict[str, Any]) -> str:
        rel_in = str(args.get("path") or "").strip()
        old_text = str(args.get("old_text") or "")
        new_text = str(args.get("new_text") or "")
        raw_replace_all = args.get("replace_all", False)
        replace_all = (
            raw_replace_all.strip().lower() in {"1", "true", "yes", "on"}
            if isinstance(raw_replace_all, str)
            else bool(raw_replace_all)
        )
        if not rel_in or not old_text:
            raise ValueError("Se requieren 'path' y 'old_text' no vacíos.")
        target = resolve_workspace_path(root, rel_in)
        if not target.is_file():
            raise FileNotFoundError(f"Archivo no encontrado: {rel_in}")
        rel_disp = _rel_display(root, target)
        before = target.read_text(encoding="utf-8", errors="replace")
        count = before.count(old_text)
        if count == 0:
            return json.dumps(
                {
                    "ok": False,
                    "error": f"No se encontró `old_text` exacto en '{rel_disp}'. Lee el archivo "
                    "primero para copiar el fragmento exacto.",
                },
                ensure_ascii=False,
            )
        if count > 1 and not replace_all:
            return json.dumps(
                {
                    "ok": False,
                    "error": f"`old_text` aparece {count} veces en '{rel_disp}'. Añade más líneas "
                    "de contexto o usa replace_all=true.",
                },
                ensure_ascii=False,
            )
        after = (
            before.replace(old_text, new_text)
            if replace_all
            else before.replace(old_text, new_text, 1)
        )
        diff_txt = format_unified_diff(rel_disp, before, after)
        if not self._ask_approval("edición", rel_disp, diff_txt):
            return json.dumps(
                {"ok": False, "rejected_by_user": True, "path": rel_disp},
                ensure_ascii=False,
            )
        atomic_write_text(target, after)
        self._emit(f"[ws] Editado {rel_disp} ({count if replace_all else 1} reemplazo).")
        return json.dumps(
            {
                "ok": True,
                "path": rel_disp,
                "replacements": count if replace_all else 1,
                "diff": diff_txt,
            },
            ensure_ascii=False,
        )

    def _do_write_file(self, root: Path, args: dict[str, Any]) -> str:
        rel_in = str(args.get("path") or "").strip()
        content = str(args.get("content") or "")
        raw_overwrite = args.get("overwrite", False)
        overwrite = (
            raw_overwrite.strip().lower() in {"1", "true", "yes", "on"}
            if isinstance(raw_overwrite, str)
            else bool(raw_overwrite)
        )
        if not rel_in:
            raise ValueError("Falta el parámetro 'path'.")
        target = resolve_workspace_path(root, rel_in)
        rel_disp = _rel_display(root, target)
        existed = target.exists()
        if existed and target.is_dir():
            raise IsADirectoryError(f"La ruta es un directorio: {rel_disp}")
        if existed and not overwrite:
            return json.dumps(
                {
                    "ok": False,
                    "error": f"El archivo '{rel_disp}' ya existe. Usa ws__edit_file o "
                    "overwrite=true.",
                },
                ensure_ascii=False,
            )
        before = target.read_text(encoding="utf-8", errors="replace") if existed else ""
        diff_txt = format_unified_diff(rel_disp, before, content)
        action = "sobrescritura" if existed else "creación"
        if not self._ask_approval(action, rel_disp, diff_txt):
            return json.dumps(
                {"ok": False, "rejected_by_user": True, "path": rel_disp},
                ensure_ascii=False,
            )
        atomic_write_text(target, content)
        self._emit(f"[ws] Guardado {rel_disp} ({len(content)} caracteres).")
        return json.dumps(
            {
                "ok": True,
                "path": rel_disp,
                "created": not existed,
                "bytes": len(content.encode("utf-8")),
            },
            ensure_ascii=False,
        )

    def _do_delete_file(self, root: Path, args: dict[str, Any]) -> str:
        rel_in = str(args.get("path") or "").strip()
        if not rel_in:
            raise ValueError("Falta el parámetro 'path'.")
        target = resolve_workspace_path(root, rel_in)
        if not target.exists():
            raise FileNotFoundError(f"Archivo no encontrado: {rel_in}")
        if target.is_dir():
            raise IsADirectoryError("ws__delete_file solo permite eliminar archivos individuales.")
        rel_disp = _rel_display(root, target)
        if not self._ask_approval("borrado", rel_disp, f"Se eliminará el archivo: {rel_disp}"):
            return json.dumps(
                {"ok": False, "rejected_by_user": True, "path": rel_disp},
                ensure_ascii=False,
            )
        target.unlink()
        self._emit(f"[ws] Eliminado {rel_disp}.")
        return json.dumps({"ok": True, "path": rel_disp, "deleted": True}, ensure_ascii=False)
