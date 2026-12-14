"""Tests for the native cross-platform skills manager."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest

from llmctl import skills
from llmctl.config import AppConfig
from llmctl.ui import Console


def _build_tarball(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, content in entries.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            tf.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def test_parse_github_source() -> None:
    assert skills.parse_github_source("owner/repo") == ("owner", "repo", None, None)
    assert skills.parse_github_source("owner/repo/skills/my-skill") == (
        "owner",
        "repo",
        None,
        "skills/my-skill",
    )
    assert skills.parse_github_source("https://github.com/owner/repo/tree/main/skills/a") == (
        "owner",
        "repo",
        "main",
        "skills/a",
    )
    assert skills.parse_github_source("not-a-valid-source") is None


def test_safe_extract_blocks_path_traversal(tmp_path: Path) -> None:
    evil = _build_tarball({"../../escape.txt": b"pwn"})
    with pytest.raises(ValueError, match="Ruta insegura"):
        skills._safe_extract_tarball(evil, tmp_path)


def test_add_skill_from_github_tarball_and_remove(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _build_tarball(
        {
            "owner-repo-abc123/skills/code-review/SKILL.md": (
                b"---\nname: code-review\ndescription: Review code cleanly\n---\n# Body\n"
            ),
            "owner-repo-abc123/skills/tdd/SKILL.md": b"# TDD skill\n",
        }
    )
    monkeypatch.setattr(skills, "download_bytes", lambda url, **kw: archive)

    store = tmp_path / "skills"
    console = Console(
        assume_yes=True, color_mode="never", stdout=io.StringIO(), stderr=io.StringIO()
    )
    rc = skills.add_skill("owner/repo", store, console, install_all=True)
    assert rc == 0

    listed = skills.list_skills(store)
    assert [s.name for s in listed] == ["code-review", "tdd"]
    assert listed[0].description == "Review code cleanly"

    assert skills.remove_skill(store, "tdd") is True
    assert skills.remove_skill(store, "nonexistent") is False
    assert [s.name for s in skills.list_skills(store)] == ["code-review"]

    # Filter a specific skill + error when filter missing + invalid source
    assert skills.add_skill("owner/repo", store, console, skill_filter="tdd") == 0
    assert skills.add_skill("owner/repo", store, console, skill_filter="missing") == 1
    assert skills.add_skill("invalid-source", store, console) == 1


def test_import_local_and_run_skill(
    tmp_config: AppConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src_skill = tmp_path / "home" / ".agents" / "skills" / "demo-skill"
    src_skill.mkdir(parents=True)
    (src_skill / "SKILL.md").write_text("# Demo Skill\nAlways answer OK.\n", encoding="utf-8")

    imported = skills.import_local_skills(
        tmp_config.skills_dir, cwd=tmp_path / "work", home=tmp_path / "home"
    )
    assert imported == ["demo-skill"]

    monkeypatch.setattr(
        skills,
        "request_json",
        lambda url, **kw: {"choices": [{"message": {"content": "OK aplicado"}}]},
    )

    out = io.StringIO()
    console = Console(color_mode="never", stdout=out, stderr=io.StringIO())
    rc = skills.run_skill("demo-skill", "qwen", tmp_config, console, prompt="Hazlo")
    assert rc == 0
    assert "OK aplicado" in out.getvalue()


def test_github_skill_source_rejects_path_traversal(tmp_path: Path) -> None:
    bad_sources = [
        "owner/repo/../../etc",
        "https://github.com/owner/repo/tree/main/../../../etc",
        "https://github.com/owner/repo/../../secret",
        "../repo",
        "owner/..",
        "owner/repo/sub\\..\\escape",
    ]
    for src in bad_sources:
        assert skills.parse_github_source(src) is None
        with pytest.raises(ValueError):
            skills.install_skill_from_github(src, tmp_path / "skills")

    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "SKILL.md").write_text("# Escaped\n", encoding="utf-8")

    with pytest.raises(ValueError):
        skills._discover_skill_dirs(outside, allowed_root=repo_root)
    with pytest.raises(ValueError):
        skills._install_skill_dir(outside, tmp_path / "skills", allowed_src_root=repo_root)
    with pytest.raises(ValueError):
        skills._install_skill_dir(outside, tmp_path / "skills", name_override="../escape")
