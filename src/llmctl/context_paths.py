"""Chat-native file, folder, and mixed-path (local + server + SSH) context loader."""

from __future__ import annotations

import base64
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from llmctl.attachments import (
    IMAGE_EXTENSIONS,
    MAX_ATTACHMENT_BYTES,
    Attachment,
    AttachmentError,
    extract_attachments_from_bytes,
    load_attachment_from_path,
)
from llmctl.i18n import tr
from llmctl.nodes import InferenceNode

SKIP_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "dist",
        "build",
        ".next",
        ".nuxt",
        "target",
        ".idea",
        ".vscode",
    }
)

DEFAULT_MAX_FOLDER_FILES = 40
DEFAULT_MAX_FOLDER_CHARS = 250_000
DEFAULT_MAX_REMOTE_BYTES = 12 * 1024 * 1024

# Match @<path> at start-of-string or after whitespace (never matching emails like a@b.com).
# Supports quoted paths @"...", POSIX/home/relative paths @/..., @~/..., @./..., @../...,
# Windows drive paths @C:\..., and mixed SSH/node paths @user@host:/..., @node:~/...
_AT_QUOTED_RE = re.compile(r'(?:^|(?<=\s))@"([^"\r\n]+)"')
_AT_TOKEN_RE = re.compile(
    r"(?:^|(?<=\s))@("
    r"(?:[A-Za-z0-9._-]+@)?[A-Za-z0-9._-]+:(?:/|~/|\\)[^\s]+"
    r"|~/[^\s]*"
    r"|/[^\s]+"
    r"|\.\.?/[^\s]+"
    r"|[A-Za-z]:[\\/][^\s]+"
    r")"
)
_SSH_SPEC_RE = re.compile(
    r"^(?P<target>(?:[A-Za-z0-9._-]+@)?[A-Za-z0-9._-]+):(?P<path>(?:/|~/).+)$"
)
_SAFE_SSH_TARGET_RE = re.compile(r"^(?:[A-Za-z0-9._-]+@)?[A-Za-z0-9][A-Za-z0-9._-]*$")

_REMOTE_FETCH_PY = r"""
import base64, json, os, sys
from pathlib import Path

SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", "target"}
req = json.loads(sys.stdin.read() or "{}")
target = Path(os.path.expanduser(str(req.get("path") or "")))
max_files = int(req.get("max_files") or 40)
max_bytes = int(req.get("max_bytes") or 12582912)

if target.is_file():
    data = target.read_bytes()
    if len(data) > max_bytes:
        print(json.dumps({"error": "File exceeds remote transfer limit"}))
        sys.exit(0)
    print(json.dumps({
        "kind": "file",
        "name": target.name,
        "files": [{"rel_path": target.name, "b64": base64.b64encode(data).decode("ascii")}],
    }))
elif target.is_dir():
    items = []
    total = 0
    for root, dirs, files in os.walk(target):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("."))
        for f in sorted(files):
            if f.startswith("."):
                continue
            p = Path(root) / f
            try:
                sz = p.stat().st_size
                if sz > 2 * 1024 * 1024 or total + sz > max_bytes:
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            items.append({
                "rel_path": p.relative_to(target).as_posix(),
                "b64": base64.b64encode(data).decode("ascii"),
            })
            total += len(data)
            if len(items) >= max_files:
                break
        if len(items) >= max_files:
            break
    print(json.dumps({"kind": "dir", "name": target.name or str(target), "files": items}))
else:
    print(json.dumps({"error": f"Path not found on remote host: {target}"}))
""".strip()

# Compile-time constant remote command (all user input travels via stdin JSON, never argv).
_REMOTE_SSH_COMMAND = f"python3 -c {shlex.quote(_REMOTE_FETCH_PY)}"


def default_allowed_roots(extra_roots: Sequence[Path] = ()) -> list[Path]:
    """Return canonical host directories allowed for chat `@` browsing/attaching."""
    roots: list[Path] = [Path.home(), Path(tempfile.gettempdir()), Path.cwd(), *extra_roots]
    seen: set[str] = set()
    out: list[Path] = []
    for r in roots:
        real = os.path.realpath(os.path.expanduser(str(r)))
        if real not in seen:
            seen.add(real)
            out.append(Path(real))
    return out


def _resolve_contained_path(raw_path: str, allowed_roots: Sequence[Path]) -> Path:
    """Resolve *raw_path* and enforce strict containment inside one of *allowed_roots*."""
    expanded = os.path.expanduser(raw_path.strip())
    if not expanded:
        raise AttachmentError(tr("Ruta vacía.", "Empty path."))
    abs_target = os.path.realpath(expanded)
    for root in allowed_roots:
        root_real = os.path.realpath(str(root))
        try:
            rel = os.path.relpath(abs_target, root_real)
        except ValueError:
            continue
        candidate = os.path.normpath(os.path.join(root_real, rel))
        if candidate == root_real or candidate.startswith(root_real + os.sep):
            return Path(candidate)
    raise AttachmentError(
        tr(
            "Ruta fuera de las carpetas autorizadas (Home, carpeta de trabajo o rutas MCP): {path}",
            "Path is outside allowed roots (Home, workspace, or configured MCP paths): {path}",
            path=raw_path,
        )
    )


def _should_skip_relpath(parts: Sequence[str]) -> bool:
    for part in parts:
        if not part:
            continue
        if part in SKIP_DIR_NAMES or (part.startswith(".") and part not in {".", ".."}):
            return True
    return False


def resolve_registered_node_ssh_path(
    raw_spec: str,
    nodes: Sequence[InferenceNode],
) -> tuple[InferenceNode, str] | None:
    """Match `node:/path` against registered hybrid nodes with `ssh_target` configured.

    Always returns the trusted server-side *InferenceNode* object from `nodes.json`, never a
    user-supplied hostname string.
    """
    clean = raw_spec.strip()
    if len(clean) >= 2 and clean[0].isalpha() and clean[1] == ":":
        return None
    m = _SSH_SPEC_RE.match(clean)
    if not m:
        return None
    raw_target = m.group("target").strip().lower()
    remote_path = m.group("path").strip()

    for node in nodes:
        if node.ssh_target and (
            node.slug == raw_target
            or node.name.strip().lower() == raw_target
            or node.id.lower() == raw_target
            or node.ssh_target.strip().lower() == raw_target
        ):
            return node, remote_path
    return None


def parse_ssh_path_spec(
    raw_spec: str,
    nodes: Sequence[InferenceNode] = (),
) -> tuple[str, int, str, str] | None:
    """Parse `node:/path` or `user@host:/path` into `(ssh_target, ssh_port, remote_path, label)`.

    Returns None if *raw_spec* is a normal local path (including Windows drives like `C:/...`).
    """
    reg = resolve_registered_node_ssh_path(raw_spec, nodes)
    if reg is not None:
        node, remote_path = reg
        return node.ssh_target.strip(), int(node.ssh_port or 22), remote_path, node.name

    clean = raw_spec.strip()
    if len(clean) >= 2 and clean[0].isalpha() and clean[1] == ":":
        return None
    m = _SSH_SPEC_RE.match(clean)
    if not m:
        return None
    raw_target = m.group("target").strip()
    remote_path = m.group("path").strip()
    if not _SAFE_SSH_TARGET_RE.match(raw_target):
        return None
    if "@" not in raw_target and "." not in raw_target and "-" not in raw_target:
        return None

    label = raw_target.split("@", 1)[1] if "@" in raw_target else raw_target
    return raw_target, 22, remote_path, label


def extract_at_path_tokens(text: str) -> tuple[list[str], str]:
    """Extract inline `@path` mentions from *text* without touching email addresses.

    Returns `(paths, cleaned_text)`.
    """
    found: list[str] = []

    def _collect_quoted(m: re.Match[str]) -> str:
        val = m.group(1).strip()
        if val:
            found.append(val)
        return ""

    working = _AT_QUOTED_RE.sub(_collect_quoted, text)

    def _collect_bare(m: re.Match[str]) -> str:
        val = m.group(1).rstrip(".,;:!?)")
        if val:
            found.append(val)
        trailing = m.group(1)[len(val) :]
        return trailing

    working = _AT_TOKEN_RE.sub(_collect_bare, working)
    cleaned = re.sub(r"[ \t]{2,}", " ", working).strip()
    unique = list(dict.fromkeys(found))
    return unique, cleaned


def browse_filesystem_entries(
    query: str,
    *,
    limit: int = 25,
    allowed_roots: Sequence[Path] | None = None,
) -> list[dict[str, object]]:
    """Return matching directories and files inside *allowed_roots* for live `@` autocomplete."""
    roots = list(allowed_roots) if allowed_roots is not None else default_allowed_roots()
    raw = query.strip()
    home = Path.home().resolve()

    if not raw or raw in {"~", "~/"}:
        raw_base = str(home)
        prefix = ""
        show_hidden = False
        use_tilde = True
    else:
        use_tilde = raw.startswith("~/")
        expanded = os.path.expanduser(raw)
        if raw.endswith(("/", "\\")):
            raw_base = expanded
            prefix = ""
            show_hidden = False
        else:
            p = Path(expanded)
            raw_base = str(p.parent)
            prefix = p.name
            show_hidden = prefix.startswith(".")

    try:
        base_dir = _resolve_contained_path(raw_base, roots)
    except AttachmentError:
        return []

    if not base_dir.is_dir():
        return []

    prefix_low = prefix.lower()
    entries: list[dict[str, object]] = []
    try:
        children = list(base_dir.iterdir())
    except OSError:
        return []

    dirs: list[Path] = []
    files: list[Path] = []
    for child in children:
        name = child.name
        if not show_hidden and name.startswith("."):
            continue
        if name in SKIP_DIR_NAMES:
            continue
        if prefix_low and not name.lower().startswith(prefix_low):
            continue
        try:
            if child.is_dir():
                dirs.append(child)
            elif child.is_file():
                files.append(child)
        except OSError:
            continue

    dirs.sort(key=lambda p: p.name.lower())
    files.sort(key=lambda p: p.name.lower())

    for item in [*dirs, *files][: max(1, limit)]:
        is_dir = item in dirs
        full_str = str(item)
        display_str = full_str
        if use_tilde:
            try:
                rel = item.relative_to(home)
                display_str = f"~/{rel.as_posix()}"
            except ValueError:
                display_str = full_str
        if is_dir and not display_str.endswith("/"):
            display_str += "/"
        size_bytes = 0
        if not is_dir:
            try:
                size_bytes = item.stat().st_size
            except OSError:
                size_bytes = 0
        entries.append(
            {
                "name": item.name,
                "path": full_str,
                "display_path": display_str,
                "kind": "dir" if is_dir else "file",
                "size_bytes": size_bytes,
            }
        )
    return entries


def _pack_folder_attachments(
    folder_label: str,
    file_entries: Sequence[tuple[str, bytes]],
    *,
    source_path: str = "",
    max_files: int = DEFAULT_MAX_FOLDER_FILES,
    max_total_chars: int = DEFAULT_MAX_FOLDER_CHARS,
) -> list[Attachment]:
    """Extract and bundle multiple files from a folder into one document Attachment (+ images)."""
    text_blocks: list[str] = []
    images: list[Attachment] = []
    total_chars = 0
    total_bytes = 0
    included = 0
    skipped = 0

    for rel_path, raw_bytes in file_entries:
        rel_parts = Path(rel_path).parts
        if _should_skip_relpath(rel_parts):
            continue
        if included >= max_files:
            skipped += 1
            continue
        if len(raw_bytes) > MAX_ATTACHMENT_BYTES:
            skipped += 1
            continue
        try:
            extracted = extract_attachments_from_bytes(
                Path(rel_path).name,
                raw_bytes,
                render_scanned_pdf_images=False,
            )
        except AttachmentError:
            skipped += 1
            continue

        file_added = False
        for att in extracted:
            if att.kind == "image" and att.data_url and len(images) < 4:
                att.name = rel_path
                images.append(att)
                file_added = True
            elif att.text.strip():
                remaining = max_total_chars - total_chars
                if remaining <= 200:
                    skipped += 1
                    continue
                snippet = att.text.strip()
                if len(snippet) > remaining:
                    snippet = snippet[:remaining] + "\n... [truncado por límite de carpeta]"
                text_blocks.append(f"### {rel_path}\n```\n{snippet}\n```")
                total_chars += len(snippet)
                file_added = True
        if file_added:
            included += 1
            total_bytes += len(raw_bytes)

    if not text_blocks and not images:
        raise AttachmentError(
            tr(
                "No se encontraron archivos legibles dentro de «{name}».",
                "No readable files were found inside '{name}'.",
                name=folder_label,
            )
        )

    out: list[Attachment] = []
    if text_blocks:
        warnings: list[str] = []
        if skipped:
            warnings.append(
                tr(
                    "Se omitieron {n} archivos adicionales o binarios.",
                    "Skipped {n} additional or binary files.",
                    n=skipped,
                )
            )
        header = tr(
            "[Carpeta: {label} · {n} archivo(s) incluidos]",
            "[Folder: {label} · {n} file(s) included]",
            label=folder_label,
            n=included,
        )
        out.append(
            Attachment(
                name=f"{folder_label} ({included} archivos)",
                kind="document",
                mime_type="text/plain",
                text=f"{header}\n\n" + "\n\n".join(text_blocks),
                size_bytes=total_bytes,
                source_path=source_path,
                warnings=warnings,
            )
        )
    out.extend(images)
    return out


def build_folder_attachment_from_uploads(
    folder_name: str,
    files_payload: Sequence[dict[str, Any]],
    *,
    max_files: int = DEFAULT_MAX_FOLDER_FILES,
    max_total_chars: int = DEFAULT_MAX_FOLDER_CHARS,
) -> list[Attachment]:
    """Build a bundled folder Attachment from browser-uploaded local device files (mixed path)."""
    clean_folder = Path(folder_name.strip() or "carpeta-local").name
    decoded: list[tuple[str, bytes]] = []
    for item in files_payload:
        if not isinstance(item, dict):
            continue
        rel = str(item.get("rel_path") or item.get("filename") or "").strip().lstrip("/\\")
        raw_b64 = str(item.get("content_b64") or "").strip()
        if not rel or not raw_b64:
            continue
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        try:
            raw_bytes = base64.b64decode(raw_b64, validate=True)
        except ValueError:
            continue
        decoded.append((rel, raw_bytes))
    return _pack_folder_attachments(
        f"local:{clean_folder}",
        decoded,
        source_path=f"local://{clean_folder}",
        max_files=max_files,
        max_total_chars=max_total_chars,
    )


def load_path_as_attachments(
    raw_path: str,
    *,
    allowed_roots: Sequence[Path] | None = None,
    max_files: int = DEFAULT_MAX_FOLDER_FILES,
    max_total_chars: int = DEFAULT_MAX_FOLDER_CHARS,
    render_scanned_pdf_images: bool = True,
) -> list[Attachment]:
    """Load a contained local/server file OR directory into normalized Attachment objects."""
    roots = list(allowed_roots) if allowed_roots is not None else default_allowed_roots()
    target = _resolve_contained_path(raw_path, roots)
    if target.is_file():
        return load_attachment_from_path(
            target, render_scanned_pdf_images=render_scanned_pdf_images
        )
    if target.is_dir():
        collected: list[tuple[str, bytes]] = []
        for root, dirnames, filenames in os.walk(target):
            dirnames[:] = sorted(
                d for d in dirnames if d not in SKIP_DIR_NAMES and not d.startswith(".")
            )
            for fname in sorted(filenames):
                if fname.startswith("."):
                    continue
                full = Path(root) / fname
                rel = full.relative_to(target).as_posix()
                try:
                    if full.stat().st_size > MAX_ATTACHMENT_BYTES:
                        continue
                    data = full.read_bytes()
                except OSError:
                    continue
                collected.append((rel, data))
                if len(collected) >= max_files * 2:
                    break
            if len(collected) >= max_files * 2:
                break
        return _pack_folder_attachments(
            target.name or str(target),
            collected,
            source_path=str(target),
            max_files=max_files,
            max_total_chars=max_total_chars,
        )

    raise AttachmentError(tr("Ruta no encontrada: {path}", "Path not found: {path}", path=raw_path))


def load_ssh_path_as_attachments(
    ssh_target: str,
    remote_path: str,
    *,
    ssh_port: int = 22,
    label: str = "",
    max_files: int = DEFAULT_MAX_FOLDER_FILES,
    max_total_chars: int = DEFAULT_MAX_FOLDER_CHARS,
    timeout: float = 20.0,
) -> list[Attachment]:
    """Read a file or folder from a trusted SSH host into Attachment objects (mixed path).

    The remote path and limits are passed strictly via stdin JSON to a constant Python command,
    so user-supplied paths never appear in the subprocess command line.
    """
    clean_target = ssh_target.strip()
    if not _SAFE_SSH_TARGET_RE.match(clean_target):
        raise AttachmentError(tr("Destino SSH inválido.", "Invalid SSH destination."))
    ssh_bin = shutil.which("ssh")
    if not ssh_bin:
        raise AttachmentError(
            tr("No se encontró 'ssh' en PATH.", "'ssh' binary not found in PATH.")
        )
    port_num = max(1, min(65535, int(ssh_port)))
    cmd = [ssh_bin, "-o", "BatchMode=yes"]
    if port_num != 22:
        cmd.extend(["-p", str(port_num)])
    cmd.extend(["--", clean_target, _REMOTE_SSH_COMMAND])
    stdin_payload = json.dumps(
        {
            "path": remote_path,
            "max_files": int(max_files),
            "max_bytes": int(DEFAULT_MAX_REMOTE_BYTES),
        }
    )

    try:
        proc = subprocess.run(
            cmd,
            input=stdin_payload,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise AttachmentError(
            tr(
                "No se pudo leer la ruta remota por SSH ({target}): {err}",
                "Could not read remote path over SSH ({target}): {err}",
                target=clean_target,
                err=exc,
            )
        ) from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise AttachmentError(
            tr(
                "Error leyendo {path} en {target} vía SSH: {err}",
                "Failed reading {path} on {target} via SSH: {err}",
                path=remote_path,
                target=clean_target,
                err=detail or f"exit {proc.returncode}",
            )
        )

    try:
        payload = json.loads(proc.stdout.strip())
    except json.JSONDecodeError as exc:
        raise AttachmentError(f"Respuesta inválida desde {clean_target}: {exc}") from exc

    if not isinstance(payload, dict) or payload.get("error"):
        raise AttachmentError(str(payload.get("error") or "Error leyendo ruta remota"))

    host_lbl = label or clean_target
    raw_files = payload.get("files") or []
    decoded: list[tuple[str, bytes]] = []
    for item in raw_files:
        if not isinstance(item, dict):
            continue
        rel = str(item.get("rel_path") or "").strip()
        b64 = str(item.get("b64") or "").strip()
        if not rel or not b64:
            continue
        decoded.append((rel, base64.b64decode(b64)))

    if payload.get("kind") == "file" and decoded:
        rel, raw_bytes = decoded[0]
        ext = Path(rel).suffix.lower()
        atts = extract_attachments_from_bytes(
            rel, raw_bytes, render_scanned_pdf_images=ext not in IMAGE_EXTENSIONS
        )
        for a in atts:
            a.name = f"{host_lbl}:{a.name}"
            a.source_path = f"ssh://{clean_target}:{remote_path}"
        return atts

    folder_name = str(payload.get("name") or Path(remote_path).name or "remoto")
    return _pack_folder_attachments(
        f"{host_lbl}:{folder_name}",
        decoded,
        source_path=f"ssh://{clean_target}:{remote_path}",
        max_files=max_files,
        max_total_chars=max_total_chars,
    )


def load_any_path_spec(
    raw_spec: str,
    *,
    nodes: Sequence[InferenceNode] = (),
    allowed_roots: Sequence[Path] | None = None,
    max_files: int = DEFAULT_MAX_FOLDER_FILES,
    max_total_chars: int = DEFAULT_MAX_FOLDER_CHARS,
) -> list[Attachment]:
    """Resolve a contained host path OR a registered hybrid-node SSH path (Web UI safe)."""
    reg = resolve_registered_node_ssh_path(raw_spec, nodes)
    if reg is not None:
        node, remote_path = reg
        return load_ssh_path_as_attachments(
            node.ssh_target.strip(),
            remote_path,
            ssh_port=int(node.ssh_port or 22),
            label=node.name,
            max_files=max_files,
            max_total_chars=max_total_chars,
        )
    return load_path_as_attachments(
        raw_spec,
        allowed_roots=allowed_roots,
        max_files=max_files,
        max_total_chars=max_total_chars,
    )


def load_cli_path_spec(
    raw_spec: str,
    *,
    nodes: Sequence[InferenceNode] = (),
    max_files: int = DEFAULT_MAX_FOLDER_FILES,
    max_total_chars: int = DEFAULT_MAX_FOLDER_CHARS,
) -> list[Attachment]:
    """Resolve any local path or SSH path (`user@host:/path` / `node:/path`) from local CLI."""
    ssh_parsed = parse_ssh_path_spec(raw_spec, nodes=nodes)
    if ssh_parsed is not None:
        ssh_target, ssh_port, remote_path, label = ssh_parsed
        return load_ssh_path_as_attachments(
            ssh_target,
            remote_path,
            ssh_port=ssh_port,
            label=label,
            max_files=max_files,
            max_total_chars=max_total_chars,
        )
    target = Path(raw_spec.strip()).expanduser()
    roots = default_allowed_roots([target.parent if target.is_file() else target])
    return load_path_as_attachments(
        raw_spec,
        allowed_roots=roots,
        max_files=max_files,
        max_total_chars=max_total_chars,
    )
