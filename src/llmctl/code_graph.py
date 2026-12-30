"""Zero-dependency lightweight code symbol graph (TokenSave-lite) for `llmctl work`.

Provides fast, low-token structural inspection (`outline_file`, `find_symbol_references`)
using Python's stdlib `ast` for `.py` files and clean regex parsers for JS/TS/Go/Rust/C,
dramatically reducing full-file reads during coding agent sessions.
"""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path
from typing import Any

from llmctl.repo_packer import BINARY_EXTENSIONS, DEFAULT_IGNORE_DIRS

_MAX_SCAN_BYTES = 256 * 1024

_REGEX_SYMBOL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "class",
        re.compile(
            r"^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?(?:class|struct|interface|trait|enum)\s+(\w+)"
        ),
    ),
    (
        "function",
        re.compile(
            r"^\s*(?:export\s+(?:default\s+)?)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:function|fn|func)\s+(\w+)"
        ),
    ),
    (
        "const",
        re.compile(
            r"^\s*(?:export\s+)?(?:const|type)\s+(\w+)\s*(?:=|:)\s*(?:async\s*)?(?:\(|[A-Za-z{])"
        ),
    ),
)


def _safe_resolve(workspace_root: Path, rel_path: str) -> Path:
    root = workspace_root.expanduser().resolve()
    candidate = (root / rel_path.lstrip("/")).resolve()
    if candidate != root and not str(candidate).startswith(str(root) + os.sep):
        raise ValueError(f"Ruta fuera del workspace: {rel_path}")
    return candidate


def outline_file(workspace_root: Path, rel_path: str) -> dict[str, Any]:
    """Return a compact structural outline of symbols and line ranges in *rel_path*."""
    full = _safe_resolve(workspace_root, rel_path)
    if not full.is_file():
        raise FileNotFoundError(f"Archivo no encontrado: {rel_path}")
    text = full.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    ext = full.suffix.lower()
    symbols: list[dict[str, Any]] = []
    imports: list[str] = []

    if ext == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            return {
                "path": rel_path,
                "lines": len(lines),
                "parse_error": f"SyntaxError L{exc.lineno}: {exc.msg}",
                "symbols": [],
            }
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imports.append(lines[node.lineno - 1].strip())
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                symbols.append(
                    {
                        "kind": "async_def" if isinstance(node, ast.AsyncFunctionDef) else "def",
                        "name": node.name,
                        "line_start": node.lineno,
                        "line_end": node.end_lineno or node.lineno,
                        "signature": lines[node.lineno - 1].strip(),
                    }
                )
            elif isinstance(node, ast.ClassDef):
                methods = [
                    {
                        "name": item.name,
                        "line_start": item.lineno,
                        "line_end": item.end_lineno or item.lineno,
                    }
                    for item in node.body
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                ]
                symbols.append(
                    {
                        "kind": "class",
                        "name": node.name,
                        "line_start": node.lineno,
                        "line_end": node.end_lineno or node.lineno,
                        "methods": methods[:30],
                    }
                )
    else:
        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped.startswith(("import ", "from ", "use ", "package ")):
                imports.append(stripped[:120])
                continue
            for kind, pat in _REGEX_SYMBOL_PATTERNS:
                m = pat.match(line)
                if m:
                    symbols.append(
                        {
                            "kind": kind,
                            "name": m.group(1),
                            "line_start": idx,
                            "signature": stripped[:120],
                        }
                    )
                    break

    return {
        "path": rel_path,
        "lines": len(lines),
        "imports_count": len(imports),
        "imports": imports[:20],
        "symbols": symbols[:80],
    }


def find_symbol_references(
    workspace_root: Path,
    symbol: str,
    *,
    max_hits: int = 40,
) -> dict[str, Any]:
    """Find definitions and call/reference sites of *symbol* across *workspace_root*."""
    sym = (symbol or "").strip()
    if not sym or len(sym) < 2:
        raise ValueError("El símbolo debe tener al menos 2 caracteres.")
    root = workspace_root.expanduser().resolve()
    word_re = re.compile(rf"\b{re.escape(sym)}\b")
    def_re = re.compile(
        rf"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:def|class|function|fn|func|interface|type|struct|enum)\s+{re.escape(sym)}\b"
    )

    definitions: list[dict[str, Any]] = []
    references: list[dict[str, Any]] = []
    files_scanned = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in sorted(dirnames) if d not in DEFAULT_IGNORE_DIRS and not d.startswith(".")
        ]
        for fn in sorted(filenames):
            ext = Path(fn).suffix.lower()
            if ext in BINARY_EXTENSIONS:
                continue
            full = Path(dirpath) / fn
            try:
                if full.stat().st_size > _MAX_SCAN_BYTES:
                    continue
                text = full.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            files_scanned += 1
            if sym not in text:
                continue
            rel = full.relative_to(root).as_posix()
            for lineno, line in enumerate(text.splitlines(), start=1):
                if not word_re.search(line):
                    continue
                entry = {"path": rel, "line": lineno, "text": line.strip()[:140]}
                if def_re.match(line):
                    definitions.append(entry)
                elif len(references) < max_hits:
                    references.append(entry)
            if len(references) >= max_hits and len(definitions) >= 10:
                break

    return {
        "symbol": sym,
        "files_scanned": files_scanned,
        "definitions": definitions[:15],
        "references": references[:max_hits],
    }
