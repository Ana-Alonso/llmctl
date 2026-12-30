"""Zero-dependency repository packer (`llmctl pack`, Repomix-style) for AI context.

Walks a local directory or Git repository while respecting `.gitignore`, skipping binaries
and heavy lockfiles, estimating tokens per file, and optionally compressing source files
to structural outlines (imports, classes, function signatures) via Python `ast` + regex.
"""

from __future__ import annotations

import ast
import fnmatch
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

CHARS_PER_TOKEN = 3.2

DEFAULT_IGNORE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        ".env",
        "env",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        ".tox",
        "dist",
        "build",
        ".next",
        ".nuxt",
        "target",
        "coverage",
        "htmlcov",
        ".idea",
        ".vscode",
        ".gradle",
        "vendor",
    }
)

DEFAULT_IGNORE_FILES: frozenset[str] = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "uv.lock",
        "poetry.lock",
        "Cargo.lock",
        "composer.lock",
        "Gemfile.lock",
        "go.sum",
        ".DS_Store",
        "Thumbs.db",
    }
)

BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".bmp",
        ".ico",
        ".svg",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".bin",
        ".pyc",
        ".pyo",
        ".whl",
        ".egg",
        ".jar",
        ".class",
        ".o",
        ".a",
        ".gguf",
        ".safetensors",
        ".pt",
        ".pth",
        ".onnx",
        ".mp3",
        ".mp4",
        ".wav",
        ".avi",
        ".mkv",
        ".mov",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".sqlite",
        ".sqlite3",
        ".db",
    }
)

_MAX_SINGLE_FILE_BYTES = 512 * 1024

_GENERIC_SIG_RE = re.compile(
    r"^\s*(?:"
    r"export\s+(?:default\s+)?(?:async\s+)?(?:function|class|interface|type|const|enum)\b|"
    r"(?:async\s+)?function\s+\w+|"
    r"(?:public|private|protected|internal|pub)?\s*(?:async\s+)?(?:fn|func|class|struct|enum|trait|interface)\s+\w+|"
    r"import\s+|from\s+\S+\s+import\s+|use\s+\S+;|package\s+\w+"
    r")"
)


@dataclass
class PackedFile:
    """One file included in a packed repository bundle."""

    rel_path: str
    content: str
    size_bytes: int
    tokens: int
    compressed: bool = False


@dataclass
class PackResult:
    """Summary and rendered output of `pack_repository`."""

    root: str
    format: str
    compressed: bool
    files: list[PackedFile] = field(default_factory=list)
    skipped_count: int = 0
    truncated_by_budget: bool = False
    total_tokens: int = 0
    output: str = ""


def estimate_tokens(text: str) -> int:
    """Fast token estimate aligned with `context_budget.CHARS_PER_TOKEN`."""
    if not text:
        return 0
    return max(1, int(len(text) / CHARS_PER_TOKEN))


def _load_gitignore_patterns(root: Path) -> list[str]:
    gi = root / ".gitignore"
    if not gi.is_file():
        return []
    patterns: list[str] = []
    try:
        for raw in gi.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("!"):
                continue
            patterns.append(line)
    except OSError:
        return []
    return patterns


def _matches_gitignore(rel_posix: str, is_dir: bool, patterns: list[str]) -> bool:
    name = rel_posix.rsplit("/", 1)[-1]
    for pat in patterns:
        dir_only = pat.endswith("/")
        clean = pat.rstrip("/")
        if dir_only and not is_dir:
            # Also ignore anything inside an ignored directory
            target_dir = clean.lstrip("/")
            if rel_posix.startswith(target_dir + "/") or f"/{target_dir}/" in f"/{rel_posix}":
                return True
            continue
        if "/" in clean.lstrip("/"):
            target = clean.lstrip("/")
            if fnmatch.fnmatch(rel_posix, target) or fnmatch.fnmatch(rel_posix, f"{target}/*"):
                return True
        else:
            if fnmatch.fnmatch(name, clean) or fnmatch.fnmatch(rel_posix, f"*/{clean}"):
                return True
    return False


def _looks_binary(raw: bytes) -> bool:
    if not raw:
        return False
    sample = raw[:4096]
    return b"\x00" in sample


def compress_source_content(rel_path: str, content: str) -> str:
    """Compress source code to structural outlines (imports, classes, function signatures)."""
    ext = Path(rel_path).suffix.lower()
    if ext == ".py":
        try:
            tree = ast.parse(content)
        except SyntaxError:
            pass
        else:
            lines = content.splitlines()
            out: list[str] = []
            for node in tree.body:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    out.append(lines[node.lineno - 1])
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    sig = lines[node.lineno - 1]
                    doc = ast.get_docstring(node)
                    first_doc = f"  # {doc.splitlines()[0][:90]}" if doc else ""
                    end_ln = node.end_lineno or node.lineno
                    out.append(f"{sig}  # L{node.lineno}-L{end_ln}{first_doc}")
                elif isinstance(node, ast.ClassDef):
                    cls_end = node.end_lineno or node.lineno
                    out.append(f"{lines[node.lineno - 1]}  # L{node.lineno}-L{cls_end}")
                    out.extend(
                        f"    {lines[item.lineno - 1].strip()}  "
                        f"# L{item.lineno}-L{item.end_lineno or item.lineno}"
                        for item in node.body
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    )
            if out:
                return "\n".join(out)

    # Generic fallback for JS/TS/Go/Rust/etc.
    sig_lines = [
        f"L{idx}: {line.rstrip()}"
        for idx, line in enumerate(content.splitlines(), start=1)
        if _GENERIC_SIG_RE.match(line)
    ]
    if sig_lines:
        return "\n".join(sig_lines[:200])
    # For non-code docs (md, json, toml, yaml), trim blank lines & cap
    trimmed = [ln.rstrip() for ln in content.splitlines() if ln.strip()]
    return "\n".join(trimmed[:120])


def _render_tree(rel_paths: list[str]) -> str:
    tree: dict[str, object] = {}
    for rp in rel_paths:
        cur = tree
        for part in rp.split("/"):
            nxt = cur.setdefault(part, {})
            if isinstance(nxt, dict):
                cur = nxt

    lines: list[str] = []

    def _walk(node: dict[str, object], prefix: str = "") -> None:
        items = sorted(node.items(), key=lambda kv: (not bool(kv[1]), kv[0].lower()))
        for idx, (name, child) in enumerate(items):
            last = idx == len(items) - 1
            branch = "└── " if last else "├── "
            is_dir = isinstance(child, dict) and bool(child)
            lines.append(f"{prefix}{branch}{name}{'/' if is_dir else ''}")
            if is_dir and isinstance(child, dict):
                _walk(child, prefix + ("    " if last else "│   "))

    _walk(tree)
    return "\n".join(lines)


def pack_repository(
    root_path: str | Path,
    *,
    compress: bool = False,
    fmt: str = "md",
    max_tokens: int = 0,
    max_files: int = 500,
    include_globs: list[str] | None = None,
    exclude_globs: list[str] | None = None,
) -> PackResult:
    """Pack a repository or folder into a single AI-ready Markdown or XML bundle."""
    root = Path(root_path).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Directorio no encontrado: {root}")

    clean_fmt = "xml" if (fmt or "").strip().lower() == "xml" else "md"
    gi_patterns = _load_gitignore_patterns(root)
    if exclude_globs:
        gi_patterns.extend(exclude_globs)

    collected: list[PackedFile] = []
    skipped = 0

    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir

        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            if d in DEFAULT_IGNORE_DIRS or d.startswith("."):
                skipped += 1
                continue
            d_rel = f"{rel_dir}/{d}" if rel_dir else d
            if _matches_gitignore(d_rel, True, gi_patterns):
                skipped += 1
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fn in sorted(filenames):
            if fn in DEFAULT_IGNORE_FILES:
                skipped += 1
                continue
            ext = Path(fn).suffix.lower()
            if ext in BINARY_EXTENSIONS:
                skipped += 1
                continue
            f_rel = f"{rel_dir}/{fn}" if rel_dir else fn
            if _matches_gitignore(f_rel, False, gi_patterns):
                skipped += 1
                continue
            if include_globs and not any(
                fnmatch.fnmatch(f_rel, g) or fnmatch.fnmatch(fn, g) for g in include_globs
            ):
                skipped += 1
                continue

            full = Path(dirpath) / fn
            try:
                st = full.stat()
                if st.st_size > _MAX_SINGLE_FILE_BYTES:
                    skipped += 1
                    continue
                raw = full.read_bytes()
            except OSError:
                skipped += 1
                continue

            if _looks_binary(raw):
                skipped += 1
                continue

            text = raw.decode("utf-8", errors="replace")
            body = compress_source_content(f_rel, text) if compress else text
            toks = estimate_tokens(body)
            collected.append(
                PackedFile(
                    rel_path=f_rel,
                    content=body,
                    size_bytes=st.st_size,
                    tokens=toks,
                    compressed=compress,
                )
            )
            if len(collected) >= max_files:
                break
        if len(collected) >= max_files:
            break

    # Apply max_tokens budget if requested
    budget = max(0, int(max_tokens or 0))
    included: list[PackedFile] = []
    truncated = False
    running_tokens = 250  # Reserve for tree + header
    for pf in collected:
        if budget > 0 and running_tokens + pf.tokens > budget:
            truncated = True
            skipped += 1
            continue
        included.append(pf)
        running_tokens += pf.tokens

    tree_str = _render_tree([f.rel_path for f in included])
    top_files = sorted(included, key=lambda f: f.tokens, reverse=True)[:10]

    if clean_fmt == "xml":
        parts = [
            f'<repository root="{root.name}" files="{len(included)}" '
            f'compressed="{str(compress).lower()}">',
            "<directory_tree>",
            tree_str,
            "</directory_tree>",
            "<files>",
        ]
        for pf in included:
            parts.append(f'<file path="{pf.rel_path}" tokens="{pf.tokens}">')
            parts.append(pf.content)
            parts.append("</file>")
        parts.append("</files>")
        parts.append("</repository>")
        rendered = "\n".join(parts)
    else:
        parts = [
            f"# Repository Pack: `{root.name}`",
            f"- Archivos incluidos: **{len(included)}** (omitidos: {skipped})"
            + (" · **Modo comprimido (solo estructura/firmas)**" if compress else ""),
            "",
            "## Estructura",
            "```text",
            tree_str,
            "```",
            "",
            "## Top archivos por tokens estimados",
        ]
        for pf in top_files:
            parts.append(f"- `{pf.rel_path}` (~{pf.tokens} tokens)")
        parts.append("")
        parts.append("## Contenido")
        for pf in included:
            lang = Path(pf.rel_path).suffix.lstrip(".")
            parts.append(f"\n### `{pf.rel_path}` (~{pf.tokens} tokens)")
            parts.append(f"```{lang}")
            parts.append(pf.content)
            parts.append("```")
        rendered = "\n".join(parts)

    total_toks = estimate_tokens(rendered)
    return PackResult(
        root=str(root),
        format=clean_fmt,
        compressed=compress,
        files=included,
        skipped_count=skipped,
        truncated_by_budget=truncated,
        total_tokens=total_toks,
        output=rendered,
    )
