"""Centralized skills manager (native GitHub/local installer, import, list, rm, run)."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse

from llmctl.config import AppConfig
from llmctl.http_client import HttpError, download_bytes, request_json
from llmctl.ui import Console

OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/.*)?$")
_SAFE_GH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _validate_github_subpath(raw_subpath: str | None) -> str | None:
    """Validate and normalize a GitHub repository subpath, rejecting traversal segments."""
    if not raw_subpath:
        return None
    if "\\" in raw_subpath or "\x00" in raw_subpath:
        return None
    parts = [p for p in raw_subpath.split("/") if p]
    if not parts:
        return None
    for part in parts:
        if part in {".", ".."} or ":" in part or "\x00" in part:
            return None
    return "/".join(parts)


def _resolve_contained_path(base_dir: Path, target_path: Path) -> str:
    """Return canonical normalized *target_path* strictly inside *base_dir*, else raise."""
    base_norm = os.path.normpath(os.path.realpath(str(base_dir)))
    target_norm = os.path.normpath(os.path.realpath(str(target_path)))
    if target_norm == base_norm:
        return base_norm
    prefix = base_norm if base_norm.endswith(os.sep) else base_norm + os.sep
    if not target_norm.startswith(prefix):
        raise ValueError(f"Ruta fuera del directorio permitido: {target_path.name!r}")
    return target_norm


@dataclass
class SkillEntry:
    """Metadata for an installed SKILL.md bundle."""

    name: str
    path: Path
    description: str = ""

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["path"] = str(self.path)
        return data


def _extract_frontmatter_description(skill_md: Path) -> str:
    try:
        text = skill_md.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if not text.startswith("---"):
        return ""
    parts = text.split("---", 2)
    if len(parts) < 3:
        return ""
    for line in parts[1].splitlines():
        if line.strip().lower().startswith("description:"):
            return line.split(":", 1)[1].strip().strip('"').strip("'")
    return ""


def list_skills(skills_dir: Path) -> list[SkillEntry]:
    """List installed skills containing a SKILL.md file."""
    if not skills_dir.is_dir():
        return []
    found: list[SkillEntry] = []
    for entry in sorted(skills_dir.iterdir(), key=lambda p: p.name.lower()):
        skill_md = entry / "SKILL.md"
        if entry.is_dir() and skill_md.is_file():
            found.append(
                SkillEntry(
                    name=entry.name,
                    path=skill_md,
                    description=_extract_frontmatter_description(skill_md),
                )
            )
    return found


MAX_TARBALL_COMPRESSED_BYTES = 25 * 1024 * 1024
MAX_TARBALL_UNCOMPRESSED_BYTES = 50 * 1024 * 1024


def _safe_extract_tarball(data: bytes, dest: Path) -> None:
    """Extract a gzip/tar archive while blocking traversal, escaping links, and tar-bombs."""
    if len(data) > MAX_TARBALL_COMPRESSED_BYTES:
        raise ValueError("El archivo descargado supera el límite máximo permitido (25 MiB).")
    dest_resolved = dest.resolve()
    total_size = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tf:
        for member in tf.getmembers():
            member_path = (dest / member.name).resolve()
            if not member_path.is_relative_to(dest_resolved):
                raise ValueError(f"Ruta insegura en archivo descargado: {member.name!r}")
            if member.issym() or member.islnk():
                target_path = (member_path.parent / member.linkname).resolve()
                if not target_path.is_relative_to(dest_resolved):
                    raise ValueError(
                        f"Enlace simbólico inseguro: {member.name!r} -> {member.linkname!r}"
                    )
            total_size += max(0, int(member.size))
            if total_size > MAX_TARBALL_UNCOMPRESSED_BYTES:
                raise ValueError(
                    "Contenido descomprimido de la skill supera el límite de 50 MiB "
                    "(posible tar-bomb)."
                )
        tf.extractall(dest, filter="data")


def parse_github_source(source: str) -> tuple[str, str, str | None, str | None] | None:
    """Parse 'owner/repo[/subpath]' or GitHub URL into (owner, repo, ref, subpath)."""
    cleaned = source.strip().rstrip("/")
    if cleaned.startswith(("http://", "https://")):
        parsed = urlparse(cleaned)
        if parsed.netloc.lower() not in {"github.com", "www.github.com"}:
            return None
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if len(parts) < 2:
            return None
        owner, repo = parts[0], parts[1].removesuffix(".git")
        if (
            owner in {".", ".."}
            or repo in {".", ".."}
            or not _SAFE_GH_SEGMENT_RE.match(owner)
            or not _SAFE_GH_SEGMENT_RE.match(repo)
        ):
            return None
        ref: str | None = None
        raw_subpath: str | None = None
        if len(parts) >= 4 and parts[2] in {"tree", "blob"}:
            ref = parts[3]
            if ref in {".", ".."} or "\\" in ref or "\x00" in ref:
                return None
            raw_subpath = "/".join(parts[4:]) or None
        elif len(parts) > 2:
            raw_subpath = "/".join(parts[2:])
        if raw_subpath is not None:
            subpath = _validate_github_subpath(raw_subpath)
            if subpath is None:
                return None
        else:
            subpath = None
        return owner, repo, ref, subpath

    if OWNER_REPO_RE.match(cleaned):
        parts = cleaned.split("/")
        owner, repo = parts[0], parts[1].removesuffix(".git")
        if (
            owner in {".", ".."}
            or repo in {".", ".."}
            or not _SAFE_GH_SEGMENT_RE.match(owner)
            or not _SAFE_GH_SEGMENT_RE.match(repo)
        ):
            return None
        raw_subpath = "/".join(parts[2:]) or None
        if raw_subpath is not None:
            subpath = _validate_github_subpath(raw_subpath)
            if subpath is None:
                return None
        else:
            subpath = None
        return owner, repo, None, subpath

    return None


def _discover_skill_dirs(root: Path, *, allowed_root: Path | None = None) -> list[Path]:
    """Find every directory under *root* containing a SKILL.md file."""
    if allowed_root is not None:
        root_norm = _resolve_contained_path(allowed_root, root)
    else:
        root_norm = os.path.normpath(os.path.realpath(str(root)))

    if not os.path.exists(root_norm):
        return []
    if os.path.isfile(os.path.join(root_norm, "SKILL.md")):
        return [Path(root_norm)]

    discovered: list[Path] = []
    for current_root, dirnames, filenames in os.walk(root_norm):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        if "SKILL.md" in filenames:
            discovered.append(Path(current_root))
            dirnames[:] = []  # don't descend into nested skill dirs
    return discovered


def _install_skill_dir(
    src_dir: Path,
    skills_dir: Path,
    *,
    name_override: str | None = None,
    allowed_src_root: Path | None = None,
) -> str:
    skills_dir.mkdir(parents=True, exist_ok=True)
    skill_name = (name_override or src_dir.name).strip()
    if (
        not skill_name
        or "/" in skill_name
        or "\\" in skill_name
        or "\x00" in skill_name
        or skill_name in {".", ".."}
    ):
        raise ValueError(f"Nombre de skill inválido: {skill_name!r}")

    base_skills = os.path.normpath(os.path.realpath(str(skills_dir)))
    dst_norm = os.path.normpath(os.path.realpath(os.path.join(base_skills, skill_name)))
    skills_prefix = base_skills if base_skills.endswith(os.sep) else base_skills + os.sep
    if not dst_norm.startswith(skills_prefix):
        raise ValueError(f"Nombre de skill inválido: {skill_name!r}")

    if allowed_src_root is not None:
        src_norm = _resolve_contained_path(allowed_src_root, src_dir)
    else:
        src_norm = os.path.normpath(os.path.realpath(str(src_dir)))

    if os.path.exists(dst_norm):
        shutil.rmtree(dst_norm)
    shutil.copytree(src_norm, dst_norm, symlinks=False)
    return skill_name


def add_skill(
    source: str,
    skills_dir: Path,
    console: Console,
    *,
    skill_filter: str | None = None,
    install_all: bool = False,
    via_npx: bool = False,
    npx_extra_args: list[str] | None = None,
) -> int:
    """Install one or more skills from a local directory or GitHub repository (no npx needed)."""
    if via_npx:
        if not shutil.which("npx"):
            console.error("'npx' no está disponible en PATH.")
            return 1
        skills_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["npx", "--yes", "skills", "add", source, "-y", *(npx_extra_args or [])],
            check=False,
        )
        imported = import_local_skills(skills_dir)
        if console.json_mode:
            console.emit_json({"installed": imported, "skills_dir": str(skills_dir)})
        else:
            console.ok(f"Sincronizadas {len(imported)} skills en {skills_dir}.")
        return 0

    local_path = Path(source).expanduser()
    if local_path.exists():
        if local_path.is_file() and local_path.name == "SKILL.md":
            local_path = local_path.parent
        candidates = _discover_skill_dirs(local_path)
        return _finish_skill_install(
            candidates, skills_dir, console, skill_filter=skill_filter, install_all=install_all
        )

    gh = parse_github_source(source)
    if gh is None:
        console.error(
            f"Origen no reconocido: {source!r}. Usa 'owner/repo', URL de GitHub o una ruta local."
        )
        return 1

    owner, repo, ref, subpath = gh
    tar_url = (
        f"https://api.github.com/repos/{owner}/{repo}/tarball/{ref}"
        if ref
        else f"https://api.github.com/repos/{owner}/{repo}/tarball"
    )
    if not console.json_mode:
        console.line(f"Descargando {owner}/{repo} desde GitHub...")

    try:
        archive_bytes = download_bytes(
            tar_url,
            headers={"Accept": "application/vnd.github+json"},
            timeout=60.0,
        )
    except HttpError as exc:
        console.error(f"Error descargando {tar_url}: {exc}")
        return 1

    with tempfile.TemporaryDirectory(prefix="llmctl-skill-") as tmp:
        tmp_path = Path(tmp)
        try:
            _safe_extract_tarball(archive_bytes, tmp_path)
        except (tarfile.TarError, ValueError) as exc:
            console.error(f"Error extrayendo archivo de skills: {exc}")
            return 1

        top_dirs = [p for p in tmp_path.iterdir() if p.is_dir()]
        repo_root = Path(
            os.path.normpath(os.path.realpath(str(top_dirs[0] if len(top_dirs) == 1 else tmp_path)))
        )
        try:
            search_root = (
                Path(_resolve_contained_path(repo_root, repo_root / subpath))
                if subpath
                else repo_root
            )
            candidates = _discover_skill_dirs(search_root, allowed_root=repo_root)
        except ValueError as exc:
            console.error(str(exc))
            return 1

        # If root itself is a single skill, name it after the repo (or subpath leaf)
        name_map: dict[Path, str] = {}
        if len(candidates) == 1 and candidates[0] == repo_root:
            name_map[candidates[0]] = Path(subpath).name if subpath else repo

        return _finish_skill_install(
            candidates,
            skills_dir,
            console,
            skill_filter=skill_filter,
            install_all=install_all,
            name_map=name_map,
            allowed_src_root=repo_root,
        )


def _finish_skill_install(
    candidates: list[Path],
    skills_dir: Path,
    console: Console,
    *,
    skill_filter: str | None = None,
    install_all: bool = False,
    name_map: dict[Path, str] | None = None,
    allowed_src_root: Path | None = None,
) -> int:
    if not candidates:
        console.error("No se encontró ningún archivo SKILL.md en el origen indicado.")
        return 1

    names: dict[Path, str] = {
        c: (name_map[c] if name_map and c in name_map else c.name) for c in candidates
    }
    selected = candidates

    if skill_filter:
        selected = [c for c in candidates if names[c].lower() == skill_filter.lower()]
        if not selected:
            available = ", ".join(names[c] for c in candidates)
            console.error(f"No se encontró la skill '{skill_filter}'. Disponibles: {available}")
            return 1
    elif (
        len(candidates) > 1
        and not install_all
        and console.is_interactive()
        and not console.assume_yes
        and not console.json_mode
    ):
        console.line(f"Se encontraron {len(candidates)} skills:")
        for idx, cand in enumerate(candidates, 1):
            console.line(f"  [{idx}] {names[cand]}")
        console.line("  [a] Instalar todas")
        choice = console.prompt("Elige número o 'a' para todas", default="a").lower()
        if choice != "a":
            try:
                selected = [candidates[int(choice) - 1]]
            except (ValueError, IndexError):
                console.line("Cancelado.")
                return 0

    installed = [
        _install_skill_dir(
            cand,
            skills_dir,
            name_override=names[cand],
            allowed_src_root=allowed_src_root,
        )
        for cand in selected
    ]

    if console.json_mode:
        console.emit_json({"installed": installed, "skills_dir": str(skills_dir)})
    else:
        console.ok(f"Instaladas {len(installed)} skill(s) en {skills_dir}: {', '.join(installed)}")
    return 0


def install_skill_from_github(
    source: str,
    skills_dir: Path,
    *,
    skill_filter: str | None = None,
) -> list[str]:
    """Install skill(s) from a GitHub `owner/repo` or URL without reading local paths."""
    gh = parse_github_source(source)
    if gh is None:
        raise ValueError(
            f"Origen no válido: {source!r}. Usa 'owner/repo' o una URL de repositorio GitHub."
        )
    owner, repo, ref, subpath = gh
    tar_url = (
        f"https://api.github.com/repos/{owner}/{repo}/tarball/{ref}"
        if ref
        else f"https://api.github.com/repos/{owner}/{repo}/tarball"
    )
    try:
        archive_bytes = download_bytes(
            tar_url,
            headers={"Accept": "application/vnd.github+json"},
            timeout=60.0,
        )
    except HttpError as exc:
        raise RuntimeError(f"Error descargando {owner}/{repo} desde GitHub: {exc}") from exc

    with tempfile.TemporaryDirectory(prefix="llmctl-skill-") as tmp:
        tmp_path = Path(tmp)
        try:
            _safe_extract_tarball(archive_bytes, tmp_path)
        except (tarfile.TarError, ValueError) as exc:
            raise RuntimeError(f"Error extrayendo archivo de skills: {exc}") from exc

        top_dirs = [p for p in tmp_path.iterdir() if p.is_dir()]
        repo_root = Path(
            os.path.normpath(os.path.realpath(str(top_dirs[0] if len(top_dirs) == 1 else tmp_path)))
        )
        search_root = (
            Path(_resolve_contained_path(repo_root, repo_root / subpath)) if subpath else repo_root
        )
        candidates = _discover_skill_dirs(search_root, allowed_root=repo_root)
        if not candidates:
            raise ValueError(f"No se encontró ningún archivo SKILL.md en {owner}/{repo}.")

        name_map: dict[Path, str] = {}
        if len(candidates) == 1 and candidates[0] == repo_root:
            name_map[candidates[0]] = Path(subpath).name if subpath else repo

        if skill_filter:
            wanted = skill_filter.strip().lower()
            candidates = [
                c for c in candidates if (name_map.get(c) or c.name).strip().lower() == wanted
            ]
            if not candidates:
                raise ValueError(f"No se encontró la skill '{skill_filter}' en {owner}/{repo}.")

        return [
            _install_skill_dir(
                cand,
                skills_dir,
                name_override=name_map.get(cand),
                allowed_src_root=repo_root,
            )
            for cand in candidates
        ]


def import_local_skills(
    skills_dir: Path, *, cwd: Path | None = None, home: Path | None = None
) -> list[str]:
    """Import local skills from common agent directories into *skills_dir*."""
    user_home = Path.home() if home is None else home
    work_dir = Path.cwd() if cwd is None else cwd
    skills_dir.mkdir(parents=True, exist_ok=True)

    candidate_roots = [
        user_home / ".agents" / "skills",
        user_home / ".claude" / "skills",
        work_dir / "skills",
        work_dir / ".agents" / "skills",
    ]

    imported: list[str] = []
    seen: set[str] = set()

    for root in candidate_roots:
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_dir() and (entry / "SKILL.md").is_file() and entry.name not in seen:
                _install_skill_dir(entry, skills_dir)
                seen.add(entry.name)
                imported.append(entry.name)
    return imported


def remove_skill(skills_dir: Path, name: str) -> bool:
    """Remove an installed skill directory by name (strictly contained in *skills_dir*)."""
    clean = name.strip()
    if not clean or clean in {".", ".."} or "/" in clean or "\\" in clean or "\x00" in clean:
        return False
    root = skills_dir.resolve()
    target = (root / clean).resolve()
    if target == root or not target.is_relative_to(root):
        return False
    if not target.is_dir() or not (target / "SKILL.md").is_file():
        return False
    shutil.rmtree(target)
    return True


def expand_skill_slash_command(
    skills_dir: Path,
    raw_text: str,
    *,
    max_chars: int = 16000,
) -> tuple[SkillEntry | None, str, str]:
    """Match `/skill <name> [prompt]` or `/<skill-name> [prompt]` against installed skills.

    Returns `(matched_entry, system_instructions_block, effective_user_prompt)`.
    """
    stripped = raw_text.strip()
    if not stripped.startswith("/"):
        return None, "", raw_text

    body = stripped[1:].strip()
    if not body:
        return None, "", raw_text
    parts = body.split(None, 1)
    head = parts[0].strip().lower()
    rest = parts[1].strip() if len(parts) > 1 else ""

    if head == "skill":
        if not rest:
            return None, "", raw_text
        sp = rest.split(None, 1)
        skill_ref = sp[0].strip().lower()
        user_rest = sp[1].strip() if len(sp) > 1 else ""
    else:
        skill_ref = head
        user_rest = rest

    entries = list_skills(skills_dir)
    matched: SkillEntry | None = None
    for entry in entries:
        if entry.name.strip().lower() == skill_ref:
            matched = entry
            break
    if matched is None:
        return None, "", raw_text

    try:
        skill_text = matched.path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None, "", raw_text

    if len(skill_text) > max_chars:
        skill_text = skill_text[:max_chars] + "\n...[skill truncada por longitud]"
    sys_block = (
        f"=== SKILL ACTIVA: {matched.name} ===\n"
        "Sigue las instrucciones de esta skill para responder al usuario:\n\n"
        f"{skill_text}\n"
        "=== FIN SKILL ==="
    )
    eff_prompt = user_rest or f"Aplica la skill '{matched.name}'."
    return matched, sys_block, eff_prompt


def resolve_skill_file(skill_ref: str, skills_dir: Path, *, cwd: Path | None = None) -> Path | None:
    """Locate SKILL.md given a skill name, folder path, or direct SKILL.md path."""
    work_dir = Path.cwd() if cwd is None else cwd
    ref_path = Path(skill_ref).expanduser()

    candidates: list[Path] = []
    if ref_path.is_file():
        candidates.append(ref_path)
    elif ref_path.is_dir():
        candidates.append(ref_path / "SKILL.md")
    else:
        candidates.append(skills_dir / skill_ref / "SKILL.md")
        candidates.append(work_dir / skill_ref / "SKILL.md")

    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def run_skill(
    skill_ref: str,
    alias: str,
    config: AppConfig,
    console: Console,
    *,
    prompt: str = "",
    file_ctx: str | None = None,
) -> int:
    """Execute a SKILL.md instruction against a configured model via llama-server."""
    skill_file = resolve_skill_file(skill_ref, config.skills_dir)
    if not skill_file:
        console.error(f"No se encontró SKILL.md para '{skill_ref}' en {config.skills_dir}.")
        console.info("Usa 'llmctl skill add <owner/repo>' o 'llmctl skill import' primero.")
        return 1

    skill_md = skill_file.read_text(encoding="utf-8", errors="replace")
    user_parts: list[str] = []
    if prompt:
        user_parts.append(prompt)
    if file_ctx:
        ctx_path = Path(file_ctx).expanduser()
        if not ctx_path.is_file():
            console.error(f"No se encontró el archivo de entrada: {file_ctx}")
            return 1
        ctx_text = ctx_path.read_text(encoding="utf-8", errors="replace")
        user_parts.append(f"Contenido de referencia ({file_ctx}):\n```\n{ctx_text}\n```")
    if not user_parts:
        user_parts.append("Aplica las instrucciones de esta skill y resume los pasos o resultados.")

    sys_prompt = f"Sigue estrictamente las siguientes instrucciones de skill:\n\n{skill_md}"
    payload = {
        "model": alias,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": "\n\n".join(user_parts)},
        ],
        "temperature": 0.2,
    }

    try:
        data = request_json(
            config.chat_completions_url,
            method="POST",
            payload=payload,
            token=config.api_key,
            timeout=300.0,
        )
    except HttpError as exc:
        console.error(str(exc))
        return 1

    choices = data.get("choices") if isinstance(data, dict) else None
    msg = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
    content_out = str(msg.get("content") or "").strip()
    reasoning_out = str(msg.get("reasoning_content") or "").strip()

    if console.json_mode:
        console.emit_json(
            {
                "skill": str(skill_file),
                "model": alias,
                "content": content_out,
                "reasoning_content": reasoning_out,
            }
        )
        return 0

    if reasoning_out:
        console.line(f"[Thinking]\n{reasoning_out}\n")
    console.line(content_out or "(Sin contenido en 'content')")
    return 0
