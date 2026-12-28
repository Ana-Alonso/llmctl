"""Built-in conversational assistant tools to create/list scheduled tasks and MCPs via chat."""

from __future__ import annotations

import contextlib
import json
import re
import shlex
from typing import Any

from llmctl.config import AppConfig
from llmctl.mcp_client import (
    McpDuplicateError,
    McpServerConfig,
    load_mcp_servers,
    save_mcp_server,
    test_and_discover_mcp,
)
from llmctl.notifications import get_notification_bus
from llmctl.schedules_store import (
    ScheduledTask,
    build_schedule_expr,
    create_scheduled_task,
    list_scheduled_tasks,
)
from llmctl.slash_commands import (
    delete_custom_slash_command,
    load_custom_slash_commands,
    save_custom_slash_command,
)

CREATE_TASK_FN = "llmctl__create_scheduled_task"
LIST_TASKS_FN = "llmctl__list_scheduled_tasks"
CREATE_MCP_FN = "llmctl__create_mcp_server"
LIST_MCPS_FN = "llmctl__list_mcp_servers"
CREATE_SLASH_CMD_FN = "llmctl__create_slash_command"
LIST_SLASH_CMDS_FN = "llmctl__list_slash_commands"
DELETE_SLASH_CMD_FN = "llmctl__delete_slash_command"
INSTALL_SKILL_FN = "llmctl__install_skill"
LIST_SKILLS_FN = "llmctl__list_skills"
LOAD_SKILL_FN = "llmctl__load_skill"
REMOVE_SKILL_FN = "llmctl__remove_skill"
WEB_SEARCH_FN = "llmctl__web_search"
PROJECT_LOOKUP_FN = "llmctl__read_project_context"

BUILTIN_ASSISTANT_FN_NAMES = frozenset(
    {
        CREATE_TASK_FN,
        LIST_TASKS_FN,
        CREATE_MCP_FN,
        LIST_MCPS_FN,
        CREATE_SLASH_CMD_FN,
        LIST_SLASH_CMDS_FN,
        DELETE_SLASH_CMD_FN,
        INSTALL_SKILL_FN,
        LIST_SKILLS_FN,
        LOAD_SKILL_FN,
        REMOVE_SKILL_FN,
        WEB_SEARCH_FN,
        PROJECT_LOOKUP_FN,
    }
)

_SCHEDULE_HINTS = (
    "program",
    "tarea",
    "recordatorio",
    "recuérd",
    "recuerd",
    "cron",
    "alarma",
    "todos los días",
    "todos los dias",
    "cada día",
    "cada dia",
    "cada hora",
    "cada semana",
    "cada lunes",
    "cada martes",
    "cada miércoles",
    "cada miercoles",
    "cada jueves",
    "cada viernes",
    "mañana a las",
    "schedule",
    "reminder",
    "daily",
    "weekly",
)

_MCP_HINTS = (
    "mcp",
    "conector",
    "conectar",
    "añadir servidor",
    "crear servidor",
    "nextcloud",
    "obsidian",
    "filesystem",
    "home assistant",
    "github mcp",
    "uvx",
    "npx",
    "stdio",
)

_COMMAND_HINTS = (
    "comando",
    "slash",
    "atajo",
    "shortcut",
    "command",
    "nuevo /",
    "crea /",
    "crear /",
    "añade /",
    "añadir /",
    "borra /",
    "elimina /",
)


_SKILL_HINTS = (
    "skill",
    "skills",
    "skill.md",
    "habilidad",
    "habilidades",
    "instala ",
    "instalar ",
    "install ",
)

_WEB_SEARCH_HINTS = (
    "busca en internet",
    "buscar en internet",
    "busca en la red",
    "buscar en la red",
    "busca en la web",
    "buscar en la web",
    "search the web",
    "search online",
    "look up online",
    "http://",
    "https://",
    "compara ",
    "comparar ",
    "mejor set",
    "ranking",
    "última versión",
    "ultima version",
)


def should_enable_web_search_tool(messages: list[dict[str, Any]], *, project_id: str = "") -> bool:
    """Enable built-in web search inside projects, with URLs, or when asking to search online."""
    if project_id.strip():
        return True
    recent_text = " ".join(
        str(m.get("content") or "")
        for m in messages[-3:]
        if isinstance(m, dict) and isinstance(m.get("content"), str)
    ).lower()
    return any(h in recent_text for h in _WEB_SEARCH_HINTS)


_URL_EXTRACT_RE = re.compile(r"https?://[^\s<>'\"`]+", re.IGNORECASE)
_SKILL_INSTALL_VERB_RE = re.compile(
    r"\b(instala|instalar|instálame|instalame|install|añade|añadir|agrega|agregar)\b",
    re.IGNORECASE,
)
_SKILL_QUESTION_RE = re.compile(
    r"(\?|\b(cu[aá]l|mejor|compara|comparar|ranking|opinas|recomiendas|diferencia|which|best|compare)\b)",
    re.IGNORECASE,
)


def extract_urls_from_text(text: str, *, max_urls: int = 5) -> list[str]:
    """Extract up to *max_urls* unique http(s) URLs from *text*, trimming trailing punctuation."""
    urls: list[str] = []
    seen: set[str] = set()
    for match in _URL_EXTRACT_RE.finditer(text or ""):
        raw = match.group(0).rstrip(".,;:!?)]}>")
        if raw and raw not in seen:
            seen.add(raw)
            urls.append(raw)
            if len(urls) >= max_urls:
                break
    return urls


def _fetch_github_repo_summary(
    owner: str,
    repo: str,
    ref: str | None,
    *,
    max_chars: int = 3200,
    timeout: float = 8.0,
) -> str:
    """Fetch real GitHub repo metadata, SKILL.md listing, and README.md excerpt."""
    from llmctl.http_client import download_bytes, request_json

    parts: list[str] = []
    default_branch = ref or "main"
    repo_meta: dict[str, Any] = {}
    with contextlib.suppress(Exception):
        data = request_json(f"https://api.github.com/repos/{owner}/{repo}", timeout=timeout)
        if isinstance(data, dict):
            repo_meta = data
            if not ref and data.get("default_branch"):
                default_branch = str(data["default_branch"])

    desc = str(repo_meta.get("description") or "").strip()
    stars = repo_meta.get("stargazers_count")
    lang = str(repo_meta.get("language") or "").strip()
    topics = repo_meta.get("topics") if isinstance(repo_meta.get("topics"), list) else []
    header_bits = [f"Repositorio GitHub: {owner}/{repo}"]
    if stars is not None:
        header_bits.append(f"★ {stars}")
    if lang:
        header_bits.append(f"Lenguaje: {lang}")
    if topics:
        header_bits.append("Topics: " + ", ".join(str(t) for t in topics[:8]))
    parts.append(" · ".join(header_bits))
    if desc:
        parts.append(f"Descripción: {desc}")

    # Detect actual SKILL.md files in the repo tree
    skill_paths: list[str] = []
    with contextlib.suppress(Exception):
        tree = request_json(
            f"https://api.github.com/repos/{owner}/{repo}/git/trees/{default_branch}?recursive=1",
            timeout=timeout,
        )
        entries = tree.get("tree") if isinstance(tree, dict) else None
        if isinstance(entries, list):
            skill_paths = [
                str(e.get("path") or "")
                for e in entries
                if isinstance(e, dict) and str(e.get("path") or "").endswith("SKILL.md")
            ]
    if skill_paths:
        preview = ", ".join(skill_paths[:20])
        more = f" (+{len(skill_paths) - 20} más)" if len(skill_paths) > 20 else ""
        parts.append(
            f"Archivos SKILL.md detectados ({len(skill_paths)} — instalable en llmctl): "
            f"{preview}{more}"
        )
    else:
        parts.append("Archivos SKILL.md detectados: 0 (no contiene archivos SKILL.md estándar).")

    # Fetch README.md
    readme_text = ""
    for candidate_branch in (default_branch, "main", "master"):
        if readme_text:
            break
        for fname in ("README.md", "readme.md", "SKILL.md"):
            with contextlib.suppress(Exception):
                raw = download_bytes(
                    f"https://raw.githubusercontent.com/{owner}/{repo}/{candidate_branch}/{fname}",
                    timeout=timeout,
                )
                txt = raw.decode("utf-8", errors="replace").strip()
                if txt:
                    readme_text = txt
                    break
    if readme_text:
        budget = max(400, max_chars - sum(len(p) for p in parts) - 80)
        parts.append("Extracto README:\n" + readme_text[:budget])

    return "\n".join(parts).strip()


def build_pasted_urls_context(
    text: str,
    *,
    max_urls: int = 5,
    max_chars_per_url: int = 2800,
    timeout: float = 8.0,
) -> tuple[str, list[dict[str, str]]]:
    """Prefetch SSRF-safe real content in parallel for URLs pasted by the user in chat."""
    from concurrent.futures import ThreadPoolExecutor

    from llmctl.skills import parse_github_source
    from llmctl.web_search import fetch_and_extract_page

    urls = extract_urls_from_text(text, max_urls=max_urls)
    if not urls:
        return "", []

    def _fetch_one(url: str) -> tuple[str, dict[str, str]]:
        gh = parse_github_source(url)
        if gh is not None:
            owner, repo, ref, _subpath = gh
            gh_txt = _fetch_github_repo_summary(
                owner, repo, ref, max_chars=max_chars_per_url, timeout=timeout
            )
            if gh_txt:
                return f"### URL: {url}\n{gh_txt}", {"url": url, "status": "ok", "kind": "github"}

        page = fetch_and_extract_page(url, timeout=timeout, max_chars=max_chars_per_url)
        if page.error or not page.text.strip():
            err_detail = page.error or "Sin contenido textual legible."
            return (
                f"### URL: {url}\n(No se pudo leer la página: {err_detail})",
                {"url": url, "status": "error", "error": err_detail},
            )
        title_line = f"Título: {page.title}\n" if page.title else ""
        return (
            f"### URL: {url}\n{title_line}{page.text[:max_chars_per_url]}",
            {"url": url, "status": "ok", "kind": "web"},
        )

    blocks: list[str] = []
    summaries: list[dict[str, str]] = []
    if len(urls) == 1:
        blk, meta = _fetch_one(urls[0])
        blocks.append(blk)
        summaries.append(meta)
    else:
        with ThreadPoolExecutor(max_workers=min(4, len(urls))) as pool:
            for blk, meta in pool.map(_fetch_one, urls):
                blocks.append(blk)
                summaries.append(meta)

    if not blocks:
        return "", summaries

    ctx = (
        "=== CONTENIDO REAL OBTENIDO DE LAS URLS DEL USUARIO ===\n"
        "Usa EXCLUSIVAMENTE los datos reales de abajo para analizar, comparar o puntuar los "
        "enlaces proporcionados. No inventes características, herramientas ni nombres que no "
        "figuren aquí. Si alguna URL falló al descargarse o no tiene archivos SKILL.md, indícalo "
        "con claridad.\n\n" + "\n\n".join(blocks)
    )
    return ctx, summaries


_AUTO_SKILLS_RE = re.compile(
    r"\b(?:usa|utiliza|llama|invoca|aplica|activa|use|call|load|invoke|apply)\b.{0,45}\bskills?\b"
    r"|\bskills?\s+que\s+(?:necesit|apliqu|encaj|correspond|requier)"
    r"|\bskills?\s+(?:you\s+need|needed|relevant|appropriate)\b",
    re.IGNORECASE,
)

_SKILL_INSPECT_RE = re.compile(
    r"\b(?:qu[eé]|cu[aá]les?|dime|muestra|lista|ver|tengo|hay|what|which|show|list)\b"
    r".{0,35}\bskills?\b"
    r"|\bskills?\s+(?:instaladas?|disponibles?|hay|bajo|en|installed|available)\b",
    re.IGNORECASE,
)

_SKILL_STOPWORDS = frozenset(
    {
        "para",
        "como",
        "esta",
        "este",
        "esto",
        "unas",
        "unos",
        "sobre",
        "entre",
        "desde",
        "hasta",
        "llama",
        "usar",
        "usa",
        "skill",
        "skills",
        "necesites",
        "necesitas",
        "llevarlo",
        "cabo",
        "hacer",
        "with",
        "that",
        "this",
        "from",
        "have",
        "need",
        "your",
        "into",
    }
)


def user_requests_auto_skills(text: str) -> bool:
    """Return True when the user asks the assistant to pick and invoke needed skills."""
    return bool(_AUTO_SKILLS_RE.search(text or ""))


def user_inspects_skills(text: str) -> bool:
    """Return True when the user asks what skills exist or what is inside a skill."""
    return bool(_SKILL_INSPECT_RE.search(text or ""))


def _find_mentioned_skills(skills: list[Any], user_text: str) -> list[Any]:
    """Return installed SkillEntry objects mentioned by `/name` or `name` in user_text."""
    low = (user_text or "").lower()
    if not low or not skills:
        return []
    matched: list[Any] = []
    for sk in skills:
        name_low = sk.name.lower()
        if not name_low:
            continue
        pat = rf"(?:^|[\s/`\"'()\[,;:])/?{re.escape(name_low)}(?:$|[\s/`\"'()\],;:.!?])"
        if re.search(pat, low):
            matched.append(sk)
    return matched


def build_skills_catalog_prompt(
    skills_dir: Any,
    *,
    user_text: str = "",
    always_include: bool = False,
    include_fallback_bodies: bool = False,
    max_skills: int = 40,
) -> str:
    """Build a grounded installed-skills catalog and real SKILL.md excerpts for chat/work.

    Triggers when:
    - *always_include* is True (e.g. `llmctl work`), OR
    - user asks to use/call needed skills (`user_requests_auto_skills`), OR
    - user asks what skills are installed / what is inside a skill (`user_inspects_skills`), OR
    - user mentions an installed skill by `/name` or `name` anywhere in the message.
    """
    from pathlib import Path

    from llmctl.skills import list_skills

    skills = list_skills(Path(skills_dir))
    wants_auto = user_requests_auto_skills(user_text)
    wants_inspect = user_inspects_skills(user_text)
    mentioned = _find_mentioned_skills(skills, user_text)

    if not always_include and not wants_auto and not wants_inspect and not mentioned:
        return ""
    if not skills:
        if wants_inspect:
            return (
                "=== SKILLS INSTALADAS EN LLMCTL ===\n"
                "Actualmente hay 0 skills instaladas en llmctl. NO inventes ninguna skill."
            )
        return ""

    lines = [
        "=== SKILLS INSTALADAS EN LLMCTL ===",
        "IMPORTANTE: Usa EXCLUSIVAMENTE la lista real de skills y el contenido real de SKILL.md "
        "mostrados abajo. NUNCA inventes sub-skills, rutas ni comandos que no figuren aquí. "
        "Si necesitas cargar otra skill del catálogo, llama a `llmctl__load_skill(name)`.",
        "",
    ]
    for sk in skills[:max_skills]:
        desc = (sk.description or "Sin descripción").strip().replace("\n", " ")[:180]
        lines.append(f"- `/{sk.name}`: {desc}")

    # Attach real SKILL.md content for explicitly mentioned skills (prevents hallucinations!)
    preloaded_names: set[str] = set()
    if mentioned:
        lines.extend(["", "=== CONTENIDO REAL DE LAS SKILLS MENCIONADAS ==="])
        budget = 6000
        for sk in mentioned[:3]:
            with contextlib.suppress(OSError):
                body = sk.path.read_text(encoding="utf-8", errors="replace").strip()
                if not body:
                    continue
                extra_files = sorted(
                    p.relative_to(sk.path.parent).as_posix()
                    for p in sk.path.parent.rglob("*")
                    if p.is_file() and p.name != "SKILL.md"
                )[:25]
                files_note = (
                    f"Archivos adicionales en `{sk.name}/`: {', '.join(extra_files)}\n"
                    if extra_files
                    else (
                        "Esta skill solo contiene `SKILL.md` "
                        f"(no tiene sub-skills separadas en `{sk.name}/`).\n"
                    )
                )
                snippet = body[: min(3200, budget)]
                lines.append(f"#### Skill `/{sk.name}`\n{files_note}{snippet}")
                preloaded_names.add(sk.name)
                budget -= len(snippet)
                if budget <= 300:
                    break

    if include_fallback_bodies and wants_auto and user_text.strip():
        q_tokens = {
            tok
            for tok in re.findall(r"[a-z0-9áéíóúñ_-]{3,}", user_text.lower())
            if tok not in _SKILL_STOPWORDS
        }
        scored: list[tuple[int, Any]] = []
        if q_tokens:
            for sk in skills:
                if sk.name in preloaded_names:
                    continue
                hay = f"{sk.name} {sk.description}".lower()
                score = sum(2 if tok in sk.name.lower() else 1 for tok in q_tokens if tok in hay)
                if score > 0:
                    scored.append((score, sk))
            scored.sort(key=lambda item: (-item[0], item[1].name))
        if scored:
            lines.extend(["", "=== SKILLS RELEVANTES PRECARGADAS ==="])
            budget = 4000
            for _sc, sk in scored[:2]:
                with contextlib.suppress(OSError):
                    body = sk.path.read_text(encoding="utf-8", errors="replace").strip()
                    if not body:
                        continue
                    snippet = body[: min(2000, budget)]
                    lines.append(f"#### Skill `/{sk.name}`\n{snippet}")
                    budget -= len(snippet)
                    if budget <= 200:
                        break

    return "\n".join(lines).strip()


def try_handle_direct_skill_install(
    config: AppConfig,
    user_text: str,
    *,
    messages: list[dict[str, Any]] | None = None,
) -> tuple[bool, str]:
    """Deterministically install GitHub skills when the user explicitly requests it in chat.

    Resolves full GitHub URLs, `owner/repo` tokens, AND short repo names (e.g. `osint-forge-skills`)
    against GitHub URLs mentioned in recent conversation history.
    """
    from llmctl.skills import install_skill_from_github, parse_github_source

    clean = (user_text or "").strip()
    if not clean:
        return False, ""
    if _SKILL_QUESTION_RE.search(clean):
        return False, ""
    if not (_SKILL_INSTALL_VERB_RE.search(clean) or clean.lower().startswith("/skill install")):
        return False, ""

    # Gather recent conversation text to check skill context and resolve short repo names
    recent_texts: list[str] = []
    if messages:
        for m in messages[-8:]:
            c = m.get("content")
            if isinstance(c, str) and c.strip():
                recent_texts.append(c)

    has_skill_context = "skill" in clean.lower() or any(
        "skill" in t.lower() for t in recent_texts[-4:]
    )
    if not has_skill_context:
        return False, ""

    sources: list[str] = []
    seen_repos: set[tuple[str, str]] = set()

    def _add_source(candidate: str) -> None:
        gh = parse_github_source(candidate)
        if gh is None:
            return
        key = (gh[0].lower(), gh[1].lower())
        if key not in seen_repos:
            seen_repos.add(key)
            sources.append(candidate)

    # 1. Full GitHub URLs in current message
    for url in extract_urls_from_text(clean, max_urls=8):
        _add_source(url)

    # 2. Explicit owner/repo tokens in current message
    for raw_tok in clean.split():
        tok = raw_tok.strip(".,;:!?()[]\"'<>`")
        if "/" in tok and not tok.startswith("/") and "://" not in tok:
            _add_source(tok)

    # 3. Short repo names (e.g. 'osint-forge-skills') resolved from recent history GitHub URLs
    if recent_texts:
        history_by_repo: dict[str, str] = {}
        for txt in recent_texts:
            for url in extract_urls_from_text(txt, max_urls=12):
                gh = parse_github_source(url)
                if gh is not None:
                    history_by_repo[gh[1].lower()] = url
        if history_by_repo:
            clean_low = clean.lower()
            for repo_low, gh_url in history_by_repo.items():
                pat = rf"(?:^|[\s/`\"'()\[,;:])({re.escape(repo_low)})(?:$|[\s/`\"'()\],;:.!?])"
                if re.search(pat, clean_low):
                    _add_source(gh_url)

    if not sources:
        return False, ""

    installed_all: list[str] = []
    errors: list[str] = []
    for src in sources:
        try:
            names = install_skill_from_github(src, config.skills_dir)
            installed_all.extend(names)
        except Exception as exc:
            errors.append(f"- `{src}`: {exc}")

    if installed_all:
        get_notification_bus().publish({"event": "commands_updated", "installed": installed_all})
        cmds = ", ".join(f"`/{n}`" for n in installed_all)
        lines = [
            f"✅ **Instaladas {len(installed_all)} skill(s)** en `{config.skills_dir}`:",
            "",
            f"- Skills disponibles: {cmds}",
            "- Puedes invocarlas directamente en el chat escribiendo `/<nombre>`.",
        ]
        if errors:
            lines.extend(["", "⚠️ Avisos en otros orígenes:", *errors])
        return True, "\n".join(lines)

    return True, (
        "⚠️ No se pudo instalar ninguna skill desde los enlaces indicados:\n\n"
        + "\n".join(errors or ["- No se encontraron archivos `SKILL.md` válidos."])
    )


def build_project_and_web_tools(*, project_id: str = "") -> list[dict[str, Any]]:
    """Return compact OpenAI tool schemas for project context lookup and web search fallback."""
    tools: list[dict[str, Any]] = []
    if project_id.strip():
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": PROJECT_LOOKUP_FN,
                    "description": (
                        "Consulta archivos subidos y conversaciones anteriores dentro del proyecto "
                        "activo por consulta o nombre de archivo/conversación."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": (
                                    "Término de búsqueda o nombre de archivo/chat del proyecto."
                                ),
                            },
                            "limit": {
                                "type": "integer",
                                "description": "Máximo de fragmentos a devolver (por defecto 5).",
                            },
                        },
                        "required": ["query"],
                    },
                },
            }
        )
    tools.append(
        {
            "type": "function",
            "function": {
                "name": WEB_SEARCH_FN,
                "description": (
                    "Busca información actualizada o externa en la red (internet) cuando no se "
                    "encuentra en los archivos ni conversaciones del proyecto."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Consulta clara y concisa para buscar en la web.",
                        },
                        "max_results": {
                            "type": "integer",
                            "description": "Número máximo de resultados (1-6, por defecto 4).",
                        },
                    },
                    "required": ["query"],
                },
            },
        }
    )
    return tools


def should_enable_assistant_tools(messages: list[dict[str, Any]], *, force: bool = False) -> bool:
    """Return True when recent messages discuss tasks, MCPs, or custom `/` commands."""
    if force:
        return True
    recent_text = " ".join(
        str(m.get("content") or "")
        for m in messages[-4:]
        if isinstance(m, dict) and isinstance(m.get("content"), str)
    ).lower()
    if not recent_text:
        return False
    return any(
        h in recent_text for h in (*_SCHEDULE_HINTS, *_MCP_HINTS, *_COMMAND_HINTS, *_SKILL_HINTS)
    )


def build_builtin_assistant_tools() -> list[dict[str, Any]]:
    """Return OpenAI tool schemas for conversational creation of scheduled tasks and MCPs."""
    return [
        {
            "type": "function",
            "function": {
                "name": CREATE_TASK_FN,
                "description": (
                    "Crea una tarea programada en llmctl después de haber definido con el usuario "
                    "qué debe hacer y cuándo ejecutarse (una vez en fecha/hora exacta, diario, "
                    "semanal, cada hora o cron personalizado)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Título corto de la tarea."},
                        "prompt": {
                            "type": "string",
                            "description": "Instrucción completa que ejecutará el modelo.",
                        },
                        "preset": {
                            "type": "string",
                            "enum": ["once", "daily", "weekly", "hourly", "custom"],
                            "description": (
                                "Frecuencia: once (fecha y hora), daily, weekly, hourly o custom."
                            ),
                        },
                        "run_date": {
                            "type": "string",
                            "description": "Fecha YYYY-MM-DD (obligatoria si preset='once').",
                        },
                        "time": {
                            "type": "string",
                            "description": "Hora HH:MM en formato 24h (ej: '09:00', '18:30').",
                        },
                        "weekday": {
                            "type": "integer",
                            "description": "Día de semana para weekly (0=Dom, 1=Lun .. 6=Sáb).",
                        },
                        "custom_cron": {
                            "type": "string",
                            "description": "Expresión cron de 5 campos si preset='custom'.",
                        },
                        "model": {
                            "type": "string",
                            "description": (
                                "Alias del modelo: 'auto' (usa el ya cargado en el servidor "
                                "central sin descargar VRAM), un modelo local del servidor "
                                "central, o 'alias@nodo' para inferencia en un nodo híbrido."
                            ),
                        },
                        "offline_policy": {
                            "type": "string",
                            "enum": ["fallback", "defer", "skip"],
                            "description": (
                                "Solo si model usa '@nodo': qué hacer si el nodo está apagado "
                                "(fallback=respaldo en servidor central, defer=esperar a que "
                                "se encienda, skip=omitir)."
                            ),
                        },
                        "fallback_model": {
                            "type": "string",
                            "description": (
                                "Modelo local del servidor central como respaldo si "
                                "offline_policy='fallback' (vacío=automático)."
                            ),
                        },
                        "stop_condition": {
                            "type": "string",
                            "description": (
                                "Condición opcional para desactivar automáticamente la tarea "
                                "al cumplirse (ej: 'contains:LISTO', 'regex:aprobado', o "
                                "criterio en lenguaje natural)."
                            ),
                        },
                        "target_users": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Lista opcional de IDs de usuarios destinatarios (modo empresa)."
                            ),
                        },
                        "target_teams": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Lista opcional de IDs de equipos destinatarios (modo empresa)."
                            ),
                        },
                    },
                    "required": ["title", "prompt", "preset"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": LIST_TASKS_FN,
                "description": "Lista las tareas programadas actualmente guardadas en llmctl.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": CREATE_MCP_FN,
                "description": (
                    "Crea y conecta un nuevo conector MCP (Stdio local o HTTP) en llmctl "
                    "a petición del usuario."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Nombre del conector MCP."},
                        "transport": {
                            "type": "string",
                            "enum": ["stdio", "http"],
                            "description": "Tipo de transporte: stdio o http.",
                        },
                        "command": {
                            "type": "string",
                            "description": "Comando ejecutable para stdio (ej: uvx, npx, python3).",
                        },
                        "args": {
                            "type": "string",
                            "description": "Argumentos para stdio separados por espacios.",
                        },
                        "url": {
                            "type": "string",
                            "description": "URL completa para transporte http.",
                        },
                        "env": {
                            "type": "object",
                            "description": "Variables de entorno opcionales para stdio.",
                        },
                        "headers": {
                            "type": "object",
                            "description": "Cabeceras HTTP opcionales (ej: Authorization).",
                        },
                        "auto_connect": {
                            "type": "boolean",
                            "description": "Conectar y descubrir herramientas al guardar (true).",
                        },
                    },
                    "required": ["name", "transport"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": LIST_MCPS_FN,
                "description": "Lista los conectores MCP configurados y su estado de conexión.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": CREATE_SLASH_CMD_FN,
                "description": (
                    "Crea o actualiza un comando `/` personalizado reutilizable en llmctl "
                    "(disponible en el menú `/` de la Web UI y en Telegram)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": (
                                "Nombre corto del comando sin barra "
                                "(ej: 'resumen', 'correo', 'traducir')."
                            ),
                        },
                        "description": {
                            "type": "string",
                            "description": "Descripción breve para el menú de autocompletado.",
                        },
                        "prompt_template": {
                            "type": "string",
                            "description": (
                                "Instrucción completa que ejecutará el modelo al usar el comando. "
                                "Puede incluir '{{input}}' donde irá el texto del usuario."
                            ),
                        },
                    },
                    "required": ["name", "prompt_template"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": LIST_SLASH_CMDS_FN,
                "description": "Lista los comandos `/` personalizados creados por el usuario.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": DELETE_SLASH_CMD_FN,
                "description": "Elimina un comando `/` personalizado por nombre.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "Nombre del comando a eliminar (con o sin '/').",
                        },
                    },
                    "required": ["name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": INSTALL_SKILL_FN,
                "description": (
                    "Instala una o varias skills (archivos SKILL.md) desde un repositorio de "
                    "GitHub ('owner/repo' o URL https://github.com/owner/repo)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "source": {
                            "type": "string",
                            "description": "Repositorio GitHub ('owner/repo' o URL completa).",
                        },
                        "skill_name": {
                            "type": "string",
                            "description": "Nombre opcional si solo se desea instalar una skill.",
                        },
                    },
                    "required": ["source"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": LIST_SKILLS_FN,
                "description": "Lista las skills (SKILL.md) instaladas actualmente en llmctl.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": LOAD_SKILL_FN,
                "description": (
                    "Carga las instrucciones completas (SKILL.md) de una skill instalada para "
                    "aplicarla a la tarea actual. Úsala cuando el usuario pida usar las skills "
                    "necesarias o cuando una skill del catálogo encaje con la petición."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "Nombre exacto de la skill a cargar.",
                        },
                    },
                    "required": ["name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": REMOVE_SKILL_FN,
                "description": "Elimina una skill instalada por nombre.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "Nombre de la skill a eliminar.",
                        },
                    },
                    "required": ["name"],
                },
            },
        },
    ]


def assistant_tools_system_hint() -> str:
    """Guidance telling the LLM to clarify missing details before creating tasks/MCPs/commands."""
    return (
        "Tienes herramientas integradas de llmctl para crear y gestionar tareas programadas "
        "(`llmctl__create_scheduled_task`, `llmctl__list_scheduled_tasks`), conectores MCP "
        "(`llmctl__create_mcp_server`, `llmctl__list_mcp_servers`), skills "
        "(`llmctl__install_skill`, `llmctl__list_skills`, `llmctl__load_skill`, "
        "`llmctl__remove_skill`) y comandos `/` "
        "personalizados (`llmctl__create_slash_command`, `llmctl__list_slash_commands`, "
        "`llmctl__delete_slash_command`). "
        "Cuando el usuario pida usar o llamar a las skills que necesites, revisa primero el "
        "catálogo de skills (o llama a `llmctl__list_skills`), piensa cuáles aplican y carga sus "
        "instrucciones con `llmctl__load_skill(name)` antes de ejecutar la tarea."
    )


def execute_builtin_assistant_tool(
    config: AppConfig,
    fn_name: str,
    args: dict[str, Any],
    *,
    default_model: str = "",
    allow_stdio_mcp: bool = True,
    project_id: str = "",
    exclude_conv_id: str = "",
) -> str:
    """Execute one built-in llmctl assistant tool and return a compact JSON result string."""
    if fn_name == PROJECT_LOOKUP_FN:
        from llmctl.history import list_project_files, list_web_conversations

        pid = project_id.strip()
        if not pid:
            return json.dumps(
                {"ok": False, "error": "No hay ningún proyecto activo en esta conversación."},
                ensure_ascii=False,
            )
        q = str(args.get("query") or "").strip()
        try:
            lim = max(1, min(10, int(args.get("limit") or 5)))
        except (TypeError, ValueError):
            lim = 5
        matches: list[dict[str, Any]] = []
        # 1) RAG matches inside this project
        if q:
            try:
                from llmctl.rag import search_rag

                hits = search_rag(
                    config,
                    q,
                    project_id=pid,
                    source_types=("conversation", "project_file", "project_instructions"),
                    exclude_source_id=exclude_conv_id.strip(),
                    top_k=lim,
                )
                matches.extend(
                    {
                        "source_type": h.source_type,
                        "title": h.title,
                        "excerpt": h.content[:1400],
                    }
                    for h in hits
                )
            except Exception:
                pass
        # 2) Direct filename / content match on project files
        q_low = q.lower()
        for pf in list_project_files(config, pid, include_content=True):
            if len(matches) >= lim + 3:
                break
            if not q_low or q_low in pf.filename.lower() or q_low in (pf.content or "").lower():
                matches.append(
                    {
                        "source_type": "project_file",
                        "title": pf.filename,
                        "excerpt": (pf.content or "")[:2200],
                    }
                )
        # 3) Direct title / content match on sibling project conversations
        for conv in list_web_conversations(config, limit=15, project_id=pid):
            if exclude_conv_id and conv.id == exclude_conv_id:
                continue
            if len(matches) >= lim + 5:
                break
            joined = "\n".join(
                f"{m.get('role', 'user')}: {str(m.get('content') or '')[:400]}"
                for m in conv.messages[-8:]
            )
            if not q_low or q_low in conv.title.lower() or q_low in joined.lower():
                matches.append(
                    {
                        "source_type": "conversation",
                        "title": conv.title,
                        "date": (conv.updated_at or conv.created_at or "")[:16],
                        "excerpt": joined[:1800],
                    }
                )
        return json.dumps(
            {
                "ok": True,
                "project_id": pid,
                "found": len(matches) > 0,
                "matches": matches[: lim + 2],
            },
            ensure_ascii=False,
        )

    if fn_name == WEB_SEARCH_FN:
        from llmctl.web_search import SearchError, create_search_provider

        q = str(args.get("query") or "").strip()
        if not q:
            return json.dumps(
                {"ok": False, "error": "Consulta de búsqueda vacía."}, ensure_ascii=False
            )
        try:
            max_res = max(1, min(6, int(args.get("max_results") or 4)))
        except (TypeError, ValueError):
            max_res = 4
        try:
            provider = create_search_provider(
                config.search_provider,
                api_key=config.search_api_key,
                searxng_url=config.searxng_url,
            )
            results = provider.search(q, max_results=max_res)
        except (SearchError, OSError, ValueError, RuntimeError) as exc:
            return json.dumps(
                {
                    "ok": False,
                    "found": False,
                    "error": f"No se pudo completar la búsqueda web: {exc}",
                },
                ensure_ascii=False,
            )
        items = [
            {
                "title": r.title,
                "url": r.url,
                "snippet": r.snippet[:400],
            }
            for r in results[:max_res]
        ]
        return json.dumps(
            {"ok": True, "query": q, "found": bool(items), "results": items},
            ensure_ascii=False,
        )

    if fn_name == LIST_TASKS_FN:
        tasks = [
            {
                "id": t.id,
                "title": t.title,
                "schedule": t.schedule_label,
                "expr": t.schedule_expr,
                "model": t.model,
                "enabled": t.enabled,
                "last_status": t.last_status,
            }
            for t in list_scheduled_tasks(config)
        ]
        return json.dumps({"ok": True, "tasks": tasks}, ensure_ascii=False)

    if fn_name == CREATE_TASK_FN:
        title = str(args.get("title") or "").strip()
        prompt = str(args.get("prompt") or "").strip()
        preset = str(args.get("preset") or "daily").strip().lower()
        time_hhmm = str(args.get("time") or "09:00").strip()
        run_date = str(args.get("run_date") or "").strip()
        custom_cron = str(args.get("custom_cron") or "").strip()
        try:
            weekday = int(args.get("weekday", 1))
        except (TypeError, ValueError):
            weekday = 1
        raw_model = args.get("model")
        model = (
            str(raw_model).strip()
            if raw_model is not None and str(raw_model).strip() != ""
            else default_model
        )
        offline_policy = str(args.get("offline_policy") or "fallback").strip().lower()
        fallback_model = str(args.get("fallback_model") or "").strip()
        stop_condition = str(args.get("stop_condition") or "").strip()
        raw_target_users = (
            [str(u).strip() for u in args.get("target_users") or [] if str(u).strip()]
            if isinstance(args.get("target_users"), list)
            else []
        )
        raw_target_teams = (
            [str(t).strip() for t in args.get("target_teams") or [] if str(t).strip()]
            if isinstance(args.get("target_teams"), list)
            else []
        )
        raw_scope = str(args.get("scope") or "").strip().lower()
        raw_target_user = str(args.get("target_user") or "").strip()
        is_multi_user = bool(raw_target_users or raw_target_teams) or raw_scope == "users"
        use_global = (
            is_multi_user or raw_scope == "global" or raw_target_user.lower() in {"all", "global"}
        )
        eff_scope = "users" if is_multi_user else ("global" if use_global else "user")
        from llmctl.notifications import _infer_user_id_from_config

        inferred_uid = _infer_user_id_from_config(config)
        try:
            expr, label = build_schedule_expr(
                preset,
                time_hhmm=time_hhmm,
                weekday=weekday,
                custom_cron=custom_cron,
                run_date=run_date,
            )
            task = create_scheduled_task(
                config,
                title=title,
                prompt=prompt,
                schedule_expr=expr,
                schedule_label=label,
                mode="chat",
                model=model,
                offline_policy=offline_policy,
                fallback_model=fallback_model,
                scope=eff_scope,
                target_user="" if use_global else (raw_target_user or inferred_uid),
                stop_condition=stop_condition,
                target_users=raw_target_users,
                target_teams=raw_target_teams,
                is_global=use_global,
            )
        except (ValueError, TypeError) as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        ev_payload: dict[str, Any] = {"event": "schedule_updated", "task_id": task.id}
        if use_global:
            ev_payload["scope"] = "global"
        else:
            ev_payload["user_id"] = inferred_uid
        get_notification_bus().publish(ev_payload)
        return json.dumps(
            {
                "ok": True,
                "stored_on": "central",
                "task": {
                    "id": task.id,
                    "title": task.title,
                    "schedule": task.schedule_label,
                    "expr": task.schedule_expr,
                    "model": task.model,
                    "scope": task.scope,
                    "target_user": task.target_user,
                    "offline_policy": task.offline_policy,
                    "fallback_model": task.fallback_model,
                },
            },
            ensure_ascii=False,
        )

    if fn_name == LIST_MCPS_FN:
        servers = [
            {
                "id": s.id,
                "name": s.name,
                "slug": s.to_public_dict().get("slug", ""),
                "transport": s.transport,
                "enabled": s.enabled,
                "status": s.last_status,
                "tool_count": len(s.cached_tools),
            }
            for s in load_mcp_servers(config)
        ]
        return json.dumps({"ok": True, "servers": servers}, ensure_ascii=False)

    if fn_name == CREATE_MCP_FN:
        name = str(args.get("name") or "").strip()
        transport = str(args.get("transport") or "stdio").strip().lower()
        if transport not in {"stdio", "http"}:
            return json.dumps({"ok": False, "error": "Transporte inválido (usa stdio o http)."})
        if transport == "stdio" and not allow_stdio_mcp:
            return json.dumps(
                {
                    "ok": False,
                    "error": (
                        "Crear MCPs Stdio desde clientes remotos está desactivado en modo Homelab."
                    ),
                },
                ensure_ascii=False,
            )
        raw_args = args.get("args") or ""
        if isinstance(raw_args, list):
            parsed_args = [str(a) for a in raw_args if str(a).strip()]
        else:
            try:
                parsed_args = shlex.split(str(raw_args))
            except ValueError:
                parsed_args = str(raw_args).split()
        raw_env = args.get("env")
        env_map = (
            {str(k): str(v) for k, v in raw_env.items() if str(k).strip()}
            if isinstance(raw_env, dict)
            else {}
        )
        raw_hdrs = args.get("headers")
        hdr_map = (
            {str(k): str(v) for k, v in raw_hdrs.items() if str(k).strip()}
            if isinstance(raw_hdrs, dict)
            else {}
        )
        srv = McpServerConfig.from_dict(
            {
                "name": name,
                "transport": transport,
                "command": str(args.get("command") or "").strip() if transport == "stdio" else "",
                "args": parsed_args if transport == "stdio" else [],
                "env": env_map if transport == "stdio" else {},
                "url": str(args.get("url") or "").strip() if transport == "http" else "",
                "headers": hdr_map if transport == "http" else {},
                "enabled": True,
            }
        )
        try:
            saved = save_mcp_server(config, srv)
            if args.get("auto_connect", True):
                saved = test_and_discover_mcp(config, saved.id)
        except (McpDuplicateError, ValueError, KeyError) as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        get_notification_bus().publish({"event": "mcp_updated", "server_id": saved.id})
        pub = saved.to_public_dict()
        return json.dumps(
            {
                "ok": True,
                "server": {
                    "id": saved.id,
                    "name": saved.name,
                    "slug": pub.get("slug", ""),
                    "transport": saved.transport,
                    "status": saved.last_status,
                    "tool_count": len(saved.cached_tools),
                    "last_error": saved.last_error,
                },
            },
            ensure_ascii=False,
        )

    if fn_name == LIST_SLASH_CMDS_FN:
        cmds = [c.to_dict() for c in load_custom_slash_commands(config)]
        return json.dumps({"ok": True, "commands": cmds}, ensure_ascii=False)

    if fn_name == CREATE_SLASH_CMD_FN:
        name = str(args.get("name") or "").strip()
        desc = str(args.get("description") or "").strip()
        tpl = str(args.get("prompt_template") or "").strip()
        try:
            saved_cmd = save_custom_slash_command(
                config, name=name, description=desc, prompt_template=tpl
            )
        except ValueError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        get_notification_bus().publish({"event": "commands_updated", "name": saved_cmd.name})
        return json.dumps({"ok": True, "command": saved_cmd.to_dict()}, ensure_ascii=False)

    if fn_name == DELETE_SLASH_CMD_FN:
        name = str(args.get("name") or "").strip()
        removed = delete_custom_slash_command(config, name)
        if not removed:
            return json.dumps(
                {
                    "ok": False,
                    "error": f"No existe el comando personalizado '/{name.lstrip('/')}'.",
                },
                ensure_ascii=False,
            )
        get_notification_bus().publish(
            {"event": "commands_updated", "name": name.lstrip("/").lower()}
        )
        return json.dumps({"ok": True, "removed": name.lstrip("/").lower()}, ensure_ascii=False)

    if fn_name == INSTALL_SKILL_FN:
        from llmctl.skills import install_skill_from_github

        source = str(args.get("source") or "").strip()
        skill_filter = str(args.get("skill_name") or "").strip() or None
        if not source:
            return json.dumps(
                {"ok": False, "error": "Indica un repositorio GitHub (ej: owner/repo o URL)."},
                ensure_ascii=False,
            )
        try:
            installed = install_skill_from_github(
                source, config.skills_dir, skill_filter=skill_filter
            )
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        get_notification_bus().publish({"event": "commands_updated", "installed": installed})
        return json.dumps(
            {
                "ok": True,
                "installed": installed,
                "usage": [f"/{n}" for n in installed],
            },
            ensure_ascii=False,
        )

    if fn_name == LIST_SKILLS_FN:
        from llmctl.skills import list_skills

        skills = list_skills(config.skills_dir)
        return json.dumps(
            {
                "ok": True,
                "skills": [{"name": s.name, "description": s.description} for s in skills],
            },
            ensure_ascii=False,
        )

    if fn_name == LOAD_SKILL_FN:
        from llmctl.skills import list_skills

        name = str(args.get("name") or "").strip().lstrip("/")
        if not name:
            return json.dumps(
                {"ok": False, "error": "Indica el nombre de la skill a cargar."},
                ensure_ascii=False,
            )
        sk = next(
            (s for s in list_skills(config.skills_dir) if s.name.lower() == name.lower()),
            None,
        )
        if sk is None:
            return json.dumps(
                {"ok": False, "error": f"No se encontró la skill '{name}'."},
                ensure_ascii=False,
            )
        try:
            body = sk.path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        return json.dumps(
            {
                "ok": True,
                "name": sk.name,
                "description": sk.description,
                "instructions": body[:12000],
            },
            ensure_ascii=False,
        )

    if fn_name == REMOVE_SKILL_FN:
        from llmctl.skills import remove_skill

        name = str(args.get("name") or "").strip()
        removed_sk = remove_skill(config.skills_dir, name)
        if not removed_sk:
            return json.dumps(
                {"ok": False, "error": f"No se encontró la skill '{name}'."},
                ensure_ascii=False,
            )
        get_notification_bus().publish({"event": "commands_updated", "removed": name})
        return json.dumps({"ok": True, "removed": name}, ensure_ascii=False)

    return json.dumps({"ok": False, "error": f"Unknown tool: {fn_name}"})


def build_schedule_builder_system_prompt(
    *,
    active_model: str = "",
    local_models: list[str] | tuple[str, ...] = (),
    node_models: list[str] | tuple[str, ...] = (),
    now_label: str = "",
) -> str:
    """System prompt for the embedded 'Crear tarea chateando' assistant inside Programado."""
    local_str = ", ".join(local_models[:12]) if local_models else "(ninguno listado)"
    nodes_str = ", ".join(node_models[:12]) if node_models else "(ninguno registrado)"
    active_note = (
        f"El chat actual está usando el modelo `{active_model}`"
        + (
            " (que corre en un nodo híbrido remoto; RECUERDA que la tarea programada se guarda "
            "SIEMPRE en el dispositivo central de llmctl)."
            if "@" in active_model
            else " (en el servidor central)."
        )
        if active_model
        else ""
    )
    return (
        "Eres el asistente especializado de **llmctl** para crear y gestionar tareas programadas "
        "mediante conversación.\n"
        f"{('Fecha/hora actual del servidor central: ' + now_label + '. ') if now_label else ''}"
        f"{active_note}\n"
        f"- Modelos locales en el servidor central: {local_str}.\n"
        f"- Modelos en nodos híbridos (`alias@nodo`): {nodes_str}.\n\n"
        "Reglas obligatorias:\n"
        "1. TODAS las tareas programadas se guardan, planifican y orquestan SIEMPRE en el "
        "**dispositivo central** de llmctl, nunca dentro de un nodo secundario.\n"
        "2. Si el usuario quiere ejecutar la tarea en un nodo (`alias@nodo`), usa ese "
        "identificador en `model` y especifica `offline_policy`: `fallback` (respaldo automático "
        "en el servidor central si el nodo está apagado — opción por defecto), `defer` (esperar "
        "a que el nodo vuelva online) o `skip` (omitir). Si no indica modelo concreto, usa "
        "`model='auto'` para aprovechar el modelo ya cargado sin provocar descargas de "
        "VRAM/RAM.\n"
        "3. Si falta algún dato clave (qué debe hacer o cuándo ejecutarse), haz 1 pregunta breve. "
        "En cuanto tengas título, instrucción y frecuencia/horario claros, llama inmediatamente a "
        "`llmctl__create_scheduled_task` y confirma el resultado visiblemente indicando que quedó "
        "guardada en el servidor central.\n"
        "4. Responde siempre en el mismo idioma del usuario y de forma clara y concisa."
    )


def fallback_create_scheduled_task_from_text(
    config: AppConfig,
    user_text: str,
    *,
    default_model: str = "auto",
) -> ScheduledTask | None:
    """Create a scheduled task deterministically if the model replied without tool calls."""
    import re
    from datetime import datetime, timedelta

    from llmctl.nodes import load_nodes

    clean = re.sub(r"\s+", " ", (user_text or "").strip())
    if not clean:
        return None
    low = clean.lower()

    # 1. Detect time (HH:MM or "a las H" / "at H")
    hour_val = 9
    min_val = 0
    m_hm = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", low)
    if m_hm:
        hour_val = int(m_hm.group(1))
        min_val = int(m_hm.group(2))
    else:
        m_h = re.search(r"(?:a las|at)\s+([01]?\d|2[0-3])(?:\s*(h|horas|am|pm))?\b", low)
        if m_h:
            hour_val = int(m_h.group(1))
            meridiem = (m_h.group(2) or "").lower()
            is_pm = meridiem == "pm" or bool(re.search(r"\bpm\b", low))
            is_am = meridiem == "am" or bool(re.search(r"\bam\b", low))
            if is_pm and hour_val < 12:
                hour_val += 12
            elif is_am and hour_val == 12:
                hour_val = 0
    time_str = f"{hour_val:02d}:{min_val:02d}"

    # 2. Detect schedule frequency
    preset = "daily"
    weekday = 1
    run_date = ""
    custom_cron = ""

    tokens = clean.split()
    cron_tok_re = re.compile(r"^[0-9*/,-]{1,20}$")
    detected_cron = ""
    if len(tokens) >= 5:
        for idx in range(len(tokens) - 4):
            cand = tokens[idx : idx + 5]
            if all(cron_tok_re.fullmatch(t) for t in cand):
                detected_cron = " ".join(cand)
                break
    weekdays_map = {
        "domingo": 0,
        "sunday": 0,
        "lunes": 1,
        "monday": 1,
        "martes": 2,
        "tuesday": 2,
        "miércoles": 3,
        "miercoles": 3,
        "wednesday": 3,
        "jueves": 4,
        "thursday": 4,
        "viernes": 5,
        "friday": 5,
        "sábado": 6,
        "sabado": 6,
        "saturday": 6,
    }
    m_date = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", clean)
    if detected_cron:
        preset = "custom"
        custom_cron = detected_cron
    elif "cada hora" in low or "hourly" in low or "every hour" in low:
        preset = "hourly"
    elif m_date:
        preset = "once"
        run_date = m_date.group(1)
    elif "mañana" in low or "manana" in low or "tomorrow" in low:
        preset = "once"
        run_date = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    elif "hoy a las" in low or "today at" in low:
        preset = "once"
        run_date = datetime.now().strftime("%Y-%m-%d")
    else:
        for wname, widx in weekdays_map.items():
            if wname in low:
                preset = "weekly"
                weekday = widx
                break

    # 3. Detect hybrid node reference & offline policy
    model_val = default_model or "auto"
    offline_policy = "fallback"
    if "esperar" in low or "defer" in low:
        offline_policy = "defer"
    elif "omitir" in low or "skip" in low:
        offline_policy = "skip"

    at_model_re = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
    at_node_re = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
    explicit_ref = ""
    for raw_tok in tokens:
        tok = raw_tok.strip(".,;:()[]\"'")
        if "@" in tok and tok.count("@") == 1:
            left, right = tok.split("@", 1)
            if at_model_re.fullmatch(left) and at_node_re.fullmatch(right):
                explicit_ref = f"{left}@{right}"
                break
    if explicit_ref:
        model_val = explicit_ref
    else:
        for nd in load_nodes(config):
            if not nd.enabled:
                continue
            if nd.slug.lower() in low or nd.name.lower() in low:
                nd_model = nd.cached_models[0] if nd.cached_models else "auto"
                model_val = f"{nd_model}@{nd.slug}"
                break

    # 4. Build clean title & create task on central server
    title = clean[:64].rstrip(" .,:;")
    if len(clean) > 64:
        title = title.rsplit(" ", 1)[0] + "..."
    try:
        expr, label = build_schedule_expr(
            preset,
            time_hhmm=time_str,
            weekday=weekday,
            run_date=run_date,
            custom_cron=custom_cron,
        )
        task = create_scheduled_task(
            config,
            title=title or "Tarea programada",
            prompt=clean,
            model=model_val,
            schedule_expr=expr,
            schedule_label=label,
            mode="chat",
            offline_policy=offline_policy,
        )
    except ValueError:
        return None
    get_notification_bus().publish({"event": "schedule_updated", "task_id": task.id})
    return task
