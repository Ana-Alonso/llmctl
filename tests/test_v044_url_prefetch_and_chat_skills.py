"""Regression tests for Issue #180: auto-prefetch pasted URLs and chat skill installation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from llmctl.assistant_tools import (
    INSTALL_SKILL_FN,
    LIST_SKILLS_FN,
    REMOVE_SKILL_FN,
    assistant_tools_system_hint,
    build_builtin_assistant_tools,
    build_pasted_urls_context,
    execute_builtin_assistant_tool,
    extract_urls_from_text,
    should_enable_assistant_tools,
    should_enable_web_search_tool,
    try_handle_direct_skill_install,
)
from llmctl.config import AppConfig
from llmctl.web_search import FetchedPage


def _make_cfg(tmp_path: Path) -> AppConfig:
    return AppConfig(
        config_file=tmp_path / "config.toml",
        models_ini=tmp_path / "models.ini",
        hf_cache=tmp_path / "hf",
        state_dir=tmp_path,
        skills_dir=tmp_path / "skills",
        log_dir=tmp_path / "logs",
    )


def test_extract_urls_from_text_dedups_and_strips_punctuation() -> None:
    text = (
        "Mira (https://github.com/owner/repo), https://openosint.tech/. "
        "Y repetido: https://github.com/owner/repo;"
    )
    urls = extract_urls_from_text(text)
    assert urls == [
        "https://github.com/owner/repo",
        "https://openosint.tech/",
    ]


def test_web_search_and_assistant_tool_triggers() -> None:
    url_msg = [{"role": "user", "content": "https://openosint.tech/ Cual es mejor?"}]
    assert should_enable_web_search_tool(url_msg) is True

    cmp_msg = [{"role": "user", "content": "Cual es mejor set de skills para instalar?"}]
    assert should_enable_web_search_tool(cmp_msg) is True

    plain_msg = [{"role": "user", "content": "Explícame qué es una función pura en Python."}]
    assert should_enable_web_search_tool(plain_msg) is False

    install_msg = [
        {
            "role": "user",
            "content": "Instala estas skills: https://github.com/dkyazzentwatwa/osint-ai",
        }
    ]
    assert should_enable_assistant_tools(install_msg) is True


def test_build_pasted_urls_context_github_and_web(monkeypatch: pytest.MonkeyPatch) -> None:
    import llmctl.http_client as http_client
    import llmctl.web_search as web_search

    def _fake_request_json(url: str, **_kwargs: Any) -> dict[str, Any]:
        if url.endswith("/repos/alice/osint-pack"):
            return {
                "description": "Real OSINT skills pack",
                "stargazers_count": 42,
                "language": "Python",
                "default_branch": "main",
                "pushed_at": "2026-12-01T10:00:00Z",
                "topics": ["osint", "skills"],
            }
        if "/git/trees/main?recursive=1" in url:
            return {
                "tree": [
                    {"type": "blob", "path": "README.md"},
                    {"type": "blob", "path": "skills/domain-recon/SKILL.md"},
                    {"type": "blob", "path": "skills/whois-check/SKILL.md"},
                ]
            }
        return {}

    def _fake_download_bytes(url: str, **_kwargs: Any) -> bytes:
        if "README.md" in url:
            return b"# OSINT Pack\nContains real domain-recon and whois-check skills."
        raise http_client.HttpError("not found", url=url, status=404)

    def _fake_fetch_page(url: str, **_kwargs: Any) -> FetchedPage:
        if "openosint.tech" in url:
            return FetchedPage(
                url=url,
                title="OpenOSINT Hub",
                text="OpenOSINT provides verified intelligence modules.",
            )
        return FetchedPage(url=url, error="HTTP 404")

    monkeypatch.setattr(http_client, "request_json", _fake_request_json)
    monkeypatch.setattr(http_client, "download_bytes", _fake_download_bytes)
    monkeypatch.setattr(web_search, "fetch_and_extract_page", _fake_fetch_page)

    prompt = (
        "https://github.com/alice/osint-pack\n"
        "https://openosint.tech/\n"
        "https://broken.example.com/404\n"
        "¿Cuál es mejor set de skills?"
    )
    ctx, meta = build_pasted_urls_context(prompt)

    assert len(meta) == 3
    assert meta[0]["kind"] == "github"
    assert meta[1]["kind"] == "web"
    assert meta[2]["status"] == "error"
    assert "Real OSINT skills pack" in ctx
    assert "Archivos SKILL.md detectados (2" in ctx
    assert "skills/domain-recon/SKILL.md" in ctx
    assert "OpenOSINT Hub" in ctx
    assert "HTTP 404" in ctx


def test_try_handle_direct_skill_install_skips_comparison_question(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    handled, reply = try_handle_direct_skill_install(
        cfg,
        "https://github.com/dkyazzentwatwa/osint-ai\nCual es mejor set de skills para instalar?",
    )
    assert handled is False
    assert reply == ""


def test_try_handle_direct_skill_install_installs_github_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import llmctl.skills as skills_mod

    cfg = _make_cfg(tmp_path)
    called_with: list[tuple[str, Path]] = []

    def _fake_install(source: str, skills_dir: Path, **_kwargs: Any) -> list[str]:
        called_with.append((source, skills_dir))
        return ["osint-recon", "osint-social"]

    monkeypatch.setattr(skills_mod, "install_skill_from_github", _fake_install)

    handled, reply = try_handle_direct_skill_install(
        cfg,
        "Instala estas skills : https://github.com/dkyazzentwatwa/osint-ai",
    )
    assert handled is True
    assert called_with == [("https://github.com/dkyazzentwatwa/osint-ai", cfg.skills_dir)]
    assert "Instaladas 2 skill(s)" in reply
    assert "`/osint-recon`" in reply
    assert "`/osint-social`" in reply


def test_builtin_skill_tools_install_list_remove(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import llmctl.skills as skills_mod

    cfg = _make_cfg(tmp_path)

    tool_names = {
        str((t.get("function") or {}).get("name") or "") for t in build_builtin_assistant_tools()
    }
    assert {INSTALL_SKILL_FN, LIST_SKILLS_FN, REMOVE_SKILL_FN}.issubset(tool_names)
    assert INSTALL_SKILL_FN in assistant_tools_system_hint()

    def _fake_install(source: str, skills_dir: Path, **_kwargs: Any) -> list[str]:
        dest = skills_dir / "demo-skill"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "SKILL.md").write_text(
            "---\nname: demo-skill\ndescription: Demo skill for tests\n---\nBody\n",
            encoding="utf-8",
        )
        return ["demo-skill"]

    monkeypatch.setattr(skills_mod, "install_skill_from_github", _fake_install)

    res_install = execute_builtin_assistant_tool(
        cfg,
        INSTALL_SKILL_FN,
        {"source": "https://github.com/owner/demo-skill"},
    )
    assert "demo-skill" in res_install

    res_list = execute_builtin_assistant_tool(cfg, LIST_SKILLS_FN, {})
    assert '"demo-skill"' in res_list
    assert "Demo skill for tests" in res_list

    res_remove = execute_builtin_assistant_tool(cfg, REMOVE_SKILL_FN, {"name": "demo-skill"})
    assert '"ok": true' in res_remove.lower()
    assert not (cfg.skills_dir / "demo-skill").exists()


def test_direct_skill_install_resolves_short_repo_names_from_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import llmctl.skills as skills_mod

    cfg = _make_cfg(tmp_path)
    installed_sources: list[str] = []

    def _fake_install(source: str, skills_dir: Path, **_kwargs: Any) -> list[str]:
        installed_sources.append(source)
        if "osint-forge-skills" in source:
            return ["forge-1", "forge-2"]
        return ["osint-ai"]

    monkeypatch.setattr(skills_mod, "install_skill_from_github", _fake_install)

    history = [
        {
            "role": "user",
            "content": (
                "https://github.com/OSINT-Forge-Community/osint-forge-skills\n"
                "https://github.com/dkyazzentwatwa/osint-ai\n"
                "Cual es mejor set de skills?"
            ),
        },
        {
            "role": "assistant",
            "content": "Recomiendo osint-forge-skills y dkyazzentwatwa/osint-ai.",
        },
    ]
    handled, reply = try_handle_direct_skill_install(
        cfg,
        "pues instala osint-forge-skills y dkyazzentwatwa/osint-ai",
        messages=history,
    )
    assert handled is True
    assert len(installed_sources) == 2
    assert "dkyazzentwatwa/osint-ai" in installed_sources
    assert "https://github.com/OSINT-Forge-Community/osint-forge-skills" in installed_sources
    assert "Instaladas 3 skill(s)" in reply
    assert "`/forge-1`" in reply and "`/osint-ai`" in reply


def test_build_skills_catalog_grounds_inspection_and_mentioned_skill(tmp_path: Path) -> None:
    from llmctl.assistant_tools import build_skills_catalog_prompt

    cfg = _make_cfg(tmp_path)
    sk_dir = cfg.skills_dir / "osint-ai"
    sk_dir.mkdir(parents=True, exist_ok=True)
    (sk_dir / "SKILL.md").write_text(
        "---\nname: osint-ai\ndescription: OSINT recon helper\n---\n"
        "# OSINT AI\nCommands: domain-lookup, email-check.\n",
        encoding="utf-8",
    )

    ctx = build_skills_catalog_prompt(
        cfg.skills_dir,
        user_text="dime que skills hay bajo /osint-ai",
    )
    assert "SKILLS INSTALADAS EN LLMCTL" in ctx
    assert "CONTENIDO REAL DE LAS SKILLS MENCIONADAS" in ctx
    assert "domain-lookup, email-check" in ctx
    assert "no tiene sub-skills separadas" in ctx
