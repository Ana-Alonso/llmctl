"""Regression tests for Phase 3.1 structural improvements."""

from __future__ import annotations

import ast
import io
import tarfile
import threading
import zipfile
from pathlib import Path

import pytest

from llmctl.config import AppConfig
from llmctl.privacy import export_user_data_zip, import_user_data_zip, purge_user_data
from llmctl.skills import MAX_TARBALL_COMPRESSED_BYTES, _safe_extract_tarball
from llmctl.web_spa import SPA_JS, list_js_module_names


def _make_cfg(tmp_path: Path) -> AppConfig:
    return AppConfig(
        config_file=tmp_path / "cfg" / "config.toml",
        models_ini=tmp_path / "cfg" / "models.ini",
        hf_cache=tmp_path / "cache",
        log_dir=tmp_path / "logs",
        state_dir=tmp_path / "state",
        skills_dir=tmp_path / "skills",
    )


def test_no_raw_urllib_urlopen_outside_http_client_and_web_search() -> None:
    """All outbound HTTP modules must route through http_client.safe_urlopen."""
    src_root = Path(__file__).resolve().parents[1] / "src" / "llmctl"
    allowed = {"http_client.py", "web_search.py"}
    offenders: list[str] = []
    for py_file in sorted(src_root.rglob("*.py")):
        if py_file.name in allowed:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute) and func.attr == "urlopen":
                    offenders.append(f"{py_file.relative_to(src_root)}:{node.lineno}")
    assert offenders == [], f"Raw urlopen() calls found outside http_client.py: {offenders}"


def test_privacy_import_export_and_purge_invalidates_sqlite_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decomposed import_user_data_zip restores data and purge invalidates SQLite cache."""
    cfg_a = _make_cfg(tmp_path / "a")
    cfg_b = _make_cfg(tmp_path / "b")
    for p in (cfg_a.config_file.parent, cfg_a.state_dir, cfg_a.skills_dir):
        p.mkdir(parents=True, exist_ok=True)
    for p in (cfg_b.config_file.parent, cfg_b.state_dir, cfg_b.skills_dir):
        p.mkdir(parents=True, exist_ok=True)

    from llmctl.history import create_project
    from llmctl.user_context import add_user_fact

    create_project(cfg_a, name="Phase3Proj", description="desc", instructions="inst")
    add_user_fact(cfg_a, "Prefiere respuestas concisas", category="preferencias")

    raw_zip = export_user_data_zip(cfg_a, include_secrets=False)
    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        assert "projects.json" in zf.namelist()

    res = import_user_data_zip(cfg_b, raw_zip, reindex_rag=False)
    assert res["projects"] == 1
    assert res["memory_facts"] == 1

    called = {"count": 0}

    def _fake_invalidate(_path: Path | None = None) -> None:
        called["count"] += 1

    monkeypatch.setattr("llmctl.sqlite_store.invalidate_all_sqlite_caches", _fake_invalidate)
    purge_user_data(cfg_b, ["all"])
    assert called["count"] >= 1


def test_skills_safe_extract_tarball_enforces_size_caps(tmp_path: Path) -> None:
    """_safe_extract_tarball rejects oversized compressed archives and tar-bombs."""
    dest = tmp_path / "out"
    dest.mkdir()

    with pytest.raises(ValueError, match="25 MiB"):
        _safe_extract_tarball(b"0" * (MAX_TARBALL_COMPRESSED_BYTES + 1), dest)

    # Build a small compressed gzip tarball whose single member declares >50 MiB uncompressed
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo(name="huge/SKILL.md")
        payload = b"\x00" * (51 * 1024 * 1024)
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))

    with pytest.raises(ValueError, match="50 MiB"):
        _safe_extract_tarball(buf.getvalue(), dest)


def test_research_streaming_passes_cancel_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_synthesize_report forwards cancel_check to stream_sse_json."""
    from llmctl import research

    cfg = _make_cfg(tmp_path)
    seen: dict[str, object] = {}

    def _fake_stream(_url: str, **kwargs: object):
        seen["cancel_check"] = kwargs.get("cancel_check")
        yield {"choices": [{"delta": {"content": "ok"}}]}

    monkeypatch.setattr(research, "stream_sse_json", _fake_stream)
    cancel_ev = threading.Event()
    plan = research.ResearchPlan(
        topic="topic",
        title="title",
        objective="obj",
        sections=["s1"],
        queries=["q1"],
    )
    out = research.synthesize_report(
        "test-model",
        plan,
        [],
        cfg,
        stream=True,
        polish=False,
        cancel_event=cancel_ev,
    )
    assert "ok" in out
    assert seen["cancel_check"] is not None
    assert callable(seen["cancel_check"])
    assert seen["cancel_check"]() is False
    cancel_ev.set()
    assert seen["cancel_check"]() is True


def test_spa_includes_api_client_module() -> None:
    """web_spa loads static/js/api_client.js and exposes apiFetch/apiJson."""
    assert "api_client.js" in list_js_module_names()
    assert "function apiFetch(" in SPA_JS
    assert "async function apiJson(" in SPA_JS
