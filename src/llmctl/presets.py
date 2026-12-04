"""Atomic parser and editor for llama-server router models.ini files."""

from __future__ import annotations

import contextlib
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

SECTION_RE = re.compile(r"^\[([^\]]+)\]\s*$")

DEFAULT_INI_CONTENT = """[*]
# Configuración global del router llama-server
"""


@dataclass
class Preset:
    """Single model preset section from models.ini."""

    name: str
    hf_repo: str = ""
    hf_file: str = ""
    model_path: str = ""
    mmproj: str = ""
    options: dict[str, str] = field(default_factory=dict)
    raw_lines: list[str] = field(default_factory=list)

    @property
    def repo_id(self) -> str:
        """Return repo id without optional :quant suffix."""
        return self.hf_repo.split(":", 1)[0].strip()

    @property
    def mmproj_url(self) -> str:
        return self.options.get("mmproj-url", "")

    @property
    def has_vision_config(self) -> bool:
        return bool(self.mmproj or self.mmproj_url)

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "hf_repo": self.hf_repo,
            "hf_file": self.hf_file,
            "model_path": self.model_path,
            "mmproj": self.mmproj,
            "mmproj_url": self.mmproj_url,
            "options": dict(self.options),
        }


def atomic_write_text(path: Path, content: str) -> None:
    """Write *content* atomically via a temporary file in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


def ensure_ini(ini_path: Path) -> Path:
    """Create models.ini with a global [*] section if it does not exist."""
    if not ini_path.exists():
        atomic_write_text(ini_path, DEFAULT_INI_CONTENT)
    return ini_path


def parse_sections(text: str) -> list[tuple[str | None, list[str]]]:
    """Parse INI content preserving comments, blank lines, and ordering."""
    sections: list[tuple[str | None, list[str]]] = []
    current_name: str | None = None
    current_lines: list[str] = []

    for line in text.splitlines(keepends=True):
        match = SECTION_RE.match(line.strip())
        if match:
            if current_name is not None or current_lines:
                sections.append((current_name, current_lines))
            current_name = match.group(1).strip()
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_name is not None or current_lines:
        sections.append((current_name, current_lines))
    return sections


def _section_to_preset(name: str, lines: list[str]) -> Preset:
    options: dict[str, str] = {}
    for line in lines[1:]:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")) or "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        options[key.strip()] = val.strip()
    return Preset(
        name=name,
        hf_repo=options.get("hf-repo", ""),
        hf_file=options.get("hf-file", ""),
        model_path=options.get("model", ""),
        mmproj=options.get("mmproj", ""),
        options=options,
        raw_lines=list(lines),
    )


def list_presets(ini_path: Path) -> list[Preset]:
    """Return all non-global model presets configured in *ini_path*."""
    if not ini_path.is_file():
        return []
    text = ini_path.read_text(encoding="utf-8", errors="replace")
    presets: list[Preset] = []
    for name, lines in parse_sections(text):
        if name and name != "*":
            presets.append(_section_to_preset(name, lines))
    return presets


def get_preset(ini_path: Path, alias: str) -> Preset | None:
    """Return a single preset by alias, or None if not found."""
    for preset in list_presets(ini_path):
        if preset.name == alias:
            return preset
    return None


def add_preset(
    ini_path: Path,
    name: str,
    hf_repo: str = "",
    *,
    model_path: str | None = None,
    hf_file: str | None = None,
    cpu_moe: bool = False,
    n_cpu_moe: int | None = None,
    extra_options: dict[str, str] | None = None,
) -> Preset:
    """Append a new preset (Hugging Face or local GGUF) to *ini_path* atomically."""
    clean_name = name.strip()
    if not clean_name or clean_name == "*" or "[" in clean_name or "]" in clean_name:
        raise ValueError(f"Alias inválido: {name!r}")
    if not hf_repo.strip() and not (model_path and model_path.strip()):
        raise ValueError("Se requiere 'hf_repo' o 'model_path' para crear el preset.")

    ensure_ini(ini_path)
    existing_text = ini_path.read_text(encoding="utf-8", errors="replace")
    sections = parse_sections(existing_text)
    if any(sec_name == clean_name for sec_name, _ in sections):
        raise ValueError(f"El preset [{clean_name}] ya existe en {ini_path}.")

    block_lines = [f"[{clean_name}]\n"]
    if model_path and model_path.strip():
        block_lines.append(f"model = {model_path.strip()}\n")
    if hf_repo.strip():
        block_lines.append(f"hf-repo = {hf_repo.strip()}\n")
    if hf_file:
        block_lines.append(f"hf-file = {hf_file.strip()}\n")
    if n_cpu_moe is not None:
        block_lines.append(f"n-cpu-moe = {n_cpu_moe}\n")
    elif cpu_moe:
        block_lines.append("cpu-moe = true\n")
    if extra_options:
        for key, value in extra_options.items():
            block_lines.append(f"{key} = {value}\n")

    prefix = existing_text.rstrip("\n")
    new_text = f"{prefix}\n\n{''.join(block_lines)}" if prefix else "".join(block_lines)
    atomic_write_text(ini_path, new_text)
    return _section_to_preset(clean_name, block_lines)


def remove_preset(ini_path: Path, alias: str) -> Preset:
    """Remove *alias* from *ini_path* atomically. Raises KeyError if not found."""
    if not ini_path.is_file():
        raise FileNotFoundError(f"No existe {ini_path}")

    text = ini_path.read_text(encoding="utf-8", errors="replace")
    sections = parse_sections(text)

    removed: Preset | None = None
    kept: list[tuple[str | None, list[str]]] = []
    for name, lines in sections:
        if name == alias and removed is None:
            removed = _section_to_preset(name, lines)
        else:
            kept.append((name, lines))

    if removed is None:
        raise KeyError(f"No existe el alias [{alias}] en {ini_path}")

    rebuilt = "".join("".join(lines) for _, lines in kept).rstrip()
    atomic_write_text(ini_path, f"{rebuilt}\n" if rebuilt else "")
    return removed


def set_preset_options(
    ini_path: Path,
    alias: str,
    updates: dict[str, str | None],
) -> Preset:
    """Atomically set or unset keys in an existing preset section, preserving comments."""
    if not ini_path.is_file():
        raise FileNotFoundError(f"No existe {ini_path}")

    text = ini_path.read_text(encoding="utf-8", errors="replace")
    sections = parse_sections(text)

    updated_preset: Preset | None = None
    new_sections: list[tuple[str | None, list[str]]] = []

    for name, lines in sections:
        if name != alias:
            new_sections.append((name, lines))
            continue

        remaining = dict(updates)
        rebuilt_lines: list[str] = [lines[0]]
        trailing_blanks: list[str] = []

        body = lines[1:]
        while body and not body[-1].strip():
            trailing_blanks.insert(0, body.pop())

        for line in body:
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", ";")) or "=" not in stripped:
                rebuilt_lines.append(line)
                continue
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                new_val = remaining.pop(key)
                if new_val is not None:
                    rebuilt_lines.append(f"{key} = {new_val}\n")
                # None => unset (drop line)
            else:
                rebuilt_lines.append(line)

        for key, new_val in remaining.items():
            if new_val is not None:
                rebuilt_lines.append(f"{key} = {new_val}\n")

        rebuilt_lines.extend(trailing_blanks)
        updated_preset = _section_to_preset(name, rebuilt_lines)
        new_sections.append((name, rebuilt_lines))

    if updated_preset is None:
        raise KeyError(f"No existe el alias [{alias}] en {ini_path}")

    rebuilt = "".join("".join(lines) for _, lines in new_sections).rstrip()
    atomic_write_text(ini_path, f"{rebuilt}\n" if rebuilt else "")
    return updated_preset


def clone_preset(
    ini_path: Path,
    source_alias: str,
    target_alias: str,
    *,
    updates: dict[str, str | None] | None = None,
) -> Preset:
    """Duplicate *source_alias* under *target_alias* atomically, with optional key overrides."""
    clean_target = target_alias.strip()
    if not clean_target or clean_target == "*" or "[" in clean_target or "]" in clean_target:
        raise ValueError(f"Alias destino inválido: {target_alias!r}")
    if not ini_path.is_file():
        raise FileNotFoundError(f"No existe {ini_path}")

    text = ini_path.read_text(encoding="utf-8", errors="replace")
    sections = parse_sections(text)

    source_lines: list[str] | None = None
    for name, lines in sections:
        if name == clean_target:
            raise ValueError(f"El alias [{clean_target}] ya existe en {ini_path}")
        if name == source_alias and source_lines is None:
            source_lines = list(lines)

    if source_lines is None:
        raise KeyError(f"No existe el alias [{source_alias}] en {ini_path}")

    remaining = dict(updates) if updates else {}
    cloned_lines: list[str] = [f"[{clean_target}]\n"]
    body = source_lines[1:]
    while body and not body[-1].strip():
        body.pop()

    for line in body:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")) or "=" not in stripped:
            cloned_lines.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in remaining:
            new_val = remaining.pop(key)
            if new_val is not None:
                cloned_lines.append(f"{key} = {new_val}\n")
        else:
            cloned_lines.append(line)

    for key, new_val in remaining.items():
        if new_val is not None:
            cloned_lines.append(f"{key} = {new_val}\n")

    prefix = text.rstrip("\n")
    new_text = f"{prefix}\n\n{''.join(cloned_lines)}" if prefix else "".join(cloned_lines)
    atomic_write_text(ini_path, new_text)
    return _section_to_preset(clean_target, cloned_lines)


def repo_cache_dirname(hf_repo: str) -> str:
    """Convert an hf-repo spec (e.g. 'org/model:Q4_K_M') into its HF cache directory name."""
    repo_id = hf_repo.split(":", 1)[0].strip()
    if not repo_id:
        return ""
    return f"models--{repo_id.replace('/', '--')}".lower()


def active_repo_dirnames(ini_path: Path, *, exclude_alias: str | None = None) -> set[str]:
    """Return lowercase HF cache directory names referenced by presets in *ini_path*."""
    active: set[str] = set()
    for preset in list_presets(ini_path):
        if exclude_alias is not None and preset.name == exclude_alias:
            continue
        dirname = repo_cache_dirname(preset.hf_repo)
        if dirname:
            active.add(dirname)
    return active
