"""Atomic parser and editor for llama-server router models.ini files."""

from __future__ import annotations

import os
import re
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
    """Write *content* atomically, preserving existing POSIX permissions when overwriting."""
    from llmctl.fs_atomic import atomic_write_text as _atomic_write

    _atomic_write(path, content, preserve_mode=True)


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


class PresetDuplicateError(ValueError):
    """Raised when attempting to add a model preset whose alias or source already exists."""

    def __init__(self, message: str, *, existing: Preset, reason: str) -> None:
        super().__init__(message)
        self.existing = existing
        self.reason = reason


def _normalize_hf_spec(hf_repo: str, hf_file: str = "") -> tuple[str, str, str]:
    clean = hf_repo.strip()
    if clean.lower().startswith("hf:"):
        clean = clean[3:].strip()
    if ":" in clean:
        base, tag = clean.split(":", 1)
    else:
        base, tag = clean, ""
    return base.strip().lower(), tag.strip().lower(), hf_file.strip().lower()


def _normalize_local_path(raw: str) -> str:
    clean = raw.strip()
    if not clean:
        return ""
    expanded = os.path.expanduser(clean)
    try:
        resolved = os.path.realpath(expanded)
    except OSError:
        resolved = expanded
    return os.path.normcase(os.path.normpath(resolved))


def find_duplicate_preset(
    ini_path: Path,
    *,
    name: str = "",
    hf_repo: str = "",
    hf_file: str | None = None,
    model_path: str | None = None,
) -> tuple[Preset, str] | None:
    """Return `(existing_preset, reason)` if alias, HF source, or local path is already added."""
    if not ini_path.is_file():
        return None
    clean_name = name.strip().lower()
    cand_base, cand_tag, cand_file = _normalize_hf_spec(hf_repo, hf_file or "")
    cand_local = _normalize_local_path(model_path or "")

    for existing in list_presets(ini_path):
        if clean_name and existing.name.strip().lower() == clean_name:
            return existing, "alias"

        if cand_base and existing.hf_repo.strip():
            ex_base, ex_tag, ex_file = _normalize_hf_spec(existing.hf_repo, existing.hf_file)
            if ex_base == cand_base:
                cand_has_qual = bool(cand_tag or cand_file)
                ex_has_qual = bool(ex_tag or ex_file)
                if not cand_has_qual or not ex_has_qual:
                    return existing, "hf_repo"
                if (cand_tag == ex_tag) and (cand_file == ex_file):
                    return existing, "hf_repo"
                # Same filename specified via :tag on one side and hf-file on the other
                if cand_file and ex_tag and cand_file == ex_tag:
                    return existing, "hf_repo"
                if ex_file and cand_tag and ex_file == cand_tag:
                    return existing, "hf_repo"

        if (
            cand_local
            and existing.model_path.strip()
            and _normalize_local_path(existing.model_path) == cand_local
        ):
            return existing, "model_path"

    return None


_SAFE_INI_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _validate_ini_single_line(value: str, *, label: str) -> str:
    clean = value.strip()
    if any(ch in clean for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"{label} no puede contener saltos de línea ni caracteres nulos.")
    return clean


def _validate_ini_key(key: str) -> str:
    clean = key.strip()
    if not clean or not _SAFE_INI_KEY_RE.match(clean):
        raise ValueError(f"Clave INI inválida: {key!r}")
    return clean


def add_preset(
    ini_path: Path,
    name: str,
    hf_repo: str = "",
    *,
    model_path: str | None = None,
    model_url: str | None = None,
    hf_file: str | None = None,
    cpu_moe: bool = False,
    n_cpu_moe: int | None = None,
    extra_options: dict[str, str] | None = None,
) -> Preset:
    """Append a new preset (Hugging Face, direct URL, or local GGUF) to *ini_path* atomically."""
    clean_name = _validate_ini_single_line(name, label="Alias")
    if not clean_name or clean_name == "*" or "[" in clean_name or "]" in clean_name:
        raise ValueError(f"Alias inválido: {name!r}")
    clean_repo = _validate_ini_single_line(hf_repo, label="hf_repo")
    clean_model_path = (
        _validate_ini_single_line(model_path, label="model_path") if model_path else ""
    )
    clean_model_url = _validate_ini_single_line(model_url, label="model_url") if model_url else ""
    clean_hf_file = _validate_ini_single_line(hf_file, label="hf_file") if hf_file else ""
    if not clean_repo and not clean_model_path and not clean_model_url:
        raise ValueError("Se requiere 'hf_repo', 'model_path' o 'model_url' para crear el preset.")
    validated_extra: dict[str, str] = {}
    if extra_options:
        for raw_k, raw_v in extra_options.items():
            k = _validate_ini_key(str(raw_k))
            v = _validate_ini_single_line(str(raw_v), label=f"Opción '{k}'")
            validated_extra[k] = v

    ensure_ini(ini_path)
    dup = find_duplicate_preset(
        ini_path,
        name=clean_name,
        hf_repo=clean_repo,
        hf_file=clean_hf_file or None,
        model_path=clean_model_path or None,
    )
    if dup is not None:
        existing, reason = dup
        if reason == "alias":
            raise PresetDuplicateError(
                f"El preset [{existing.name}] ya existe en {ini_path}.",
                existing=existing,
                reason=reason,
            )
        src_desc = existing.hf_repo or existing.model_path
        raise PresetDuplicateError(
            f"Este modelo ya está añadido como [{existing.name}] ({src_desc}).",
            existing=existing,
            reason=reason,
        )
    existing_text = ini_path.read_text(encoding="utf-8", errors="replace")

    block_lines = [f"[{clean_name}]\n"]
    if clean_model_path:
        block_lines.append(f"model = {clean_model_path}\n")
    if clean_model_url:
        block_lines.append(f"model-url = {clean_model_url}\n")
    if clean_repo:
        block_lines.append(f"hf-repo = {clean_repo}\n")
    if clean_hf_file:
        block_lines.append(f"hf-file = {clean_hf_file}\n")
    if n_cpu_moe is not None:
        block_lines.append(f"n-cpu-moe = {n_cpu_moe}\n")
    elif cpu_moe:
        block_lines.append("cpu-moe = true\n")
    for key, value in validated_extra.items():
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

        remaining: dict[str, str | None] = {}
        for raw_k, raw_v in updates.items():
            k = _validate_ini_key(str(raw_k))
            remaining[k] = (
                _validate_ini_single_line(str(raw_v), label=f"Opción '{k}'")
                if raw_v is not None
                else None
            )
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

        if remaining and rebuilt_lines and not rebuilt_lines[-1].endswith("\n"):
            rebuilt_lines[-1] = f"{rebuilt_lines[-1]}\n"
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

    if remaining and cloned_lines and not cloned_lines[-1].endswith("\n"):
        cloned_lines[-1] = f"{cloned_lines[-1]}\n"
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
