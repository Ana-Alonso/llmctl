"""Regression tests for auto-reloading llama-server presets when loading a newly added model."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from llmctl import web_models, web_ui
from llmctl.config import AppConfig
from llmctl.presets import add_preset
from llmctl.service.base import ServiceActionResult
from llmctl.service.systemd import SystemdBackend


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg = AppConfig(
        config_file=tmp_path / "cfg" / "config.toml",
        models_ini=tmp_path / "cfg" / "models.ini",
        hf_cache=tmp_path / "hf_cache",
        log_dir=tmp_path / "logs",
        state_dir=tmp_path / "state",
        skills_dir=tmp_path / "skills",
    )
    for d in (cfg.config_file.parent, cfg.hf_cache, cfg.log_dir, cfg.state_dir, cfg.skills_dir):
        d.mkdir(parents=True, exist_ok=True)
    return cfg


def test_systemd_restart_llama_router_only_restarts_llama_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SystemdBackend.restart_llama_router restarts only llama-server, never llmctl-web."""
    cfg = _make_cfg(tmp_path)
    cfg.web_proxy = True
    backend = SystemdBackend(cfg, unit_dir=tmp_path / "systemd")
    backend.unit_path.parent.mkdir(parents=True, exist_ok=True)
    backend.unit_path.write_text("[Unit]\nDescription=test\n", encoding="utf-8")

    calls: list[tuple[str, ...]] = []

    class _FakeProc:
        returncode = 0
        stderr = ""

    def _fake_systemctl(*args: str) -> _FakeProc:
        calls.append(args)
        return _FakeProc()

    monkeypatch.setattr(backend, "_run_systemctl", _fake_systemctl)
    monkeypatch.setattr(backend, "_wait_until_ready", lambda: (True, ""))

    res = backend.restart_llama_router()
    assert res.ok is True
    assert calls == [("restart", "llama-server")]


def test_api_models_load_reloads_router_and_retries_on_not_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/models/load auto-reloads llama-server when a preset in models.ini is not found."""
    cfg = _make_cfg(tmp_path)
    add_preset(
        cfg.models_ini,
        "muse-glimmer-1.5-30b-uncensored",
        hf_repo="AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF",
    )

    attempts = {"load": 0, "reload": 0}

    def _fake_load(_cfg: Any, alias: str, **_kw: Any) -> tuple[bool, str]:
        attempts["load"] += 1
        if attempts["load"] == 1:
            return False, f"model '{alias}' not found"
        return True, f"Modelo {alias} cargado en VRAM."

    def _fake_reload(_cfg: Any, *, expected_alias: str = "", **_kw: Any) -> tuple[bool, str]:
        attempts["reload"] += 1
        assert expected_alias == "muse-glimmer-1.5-30b-uncensored"
        return True, "reloaded"

    monkeypatch.setattr(web_ui, "load_model_via_api", _fake_load)
    monkeypatch.setattr(web_ui, "reload_llama_router_presets", _fake_reload)
    monkeypatch.setattr(
        web_ui,
        "list_router_models",
        lambda *_a, **_kw: (
            True,
            [{"id": "muse-glimmer-1.5-30b-uncensored", "status": "loaded"}],
        ),
    )

    srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        req = urllib.request.Request(
            f"{base}/api/models/load",
            data=json.dumps({"model": "muse-glimmer-1.5-30b-uncensored"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Origin": base},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as r:
            body = json.loads(r.read().decode("utf-8"))
        assert body["ok"] is True
        assert attempts["reload"] == 1
        assert attempts["load"] == 2
    finally:
        srv.shutdown()
        srv.server_close()


def test_reload_llama_router_presets_polls_until_alias_visible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """reload_llama_router_presets waits until llama-server reports the new alias."""
    cfg = _make_cfg(tmp_path)

    class _FakeBackend:
        def restart_llama_router(self) -> ServiceActionResult:
            return ServiceActionResult(ok=True, message="ok", backend="fake")

    polls = {"n": 0}

    def _fake_list_router(_cfg: Any, **_kw: Any) -> tuple[bool, list[dict[str, str]]]:
        polls["n"] += 1
        if polls["n"] == 1:
            return True, [{"id": "old-model", "status": "unloaded"}]
        return True, [
            {"id": "old-model", "status": "unloaded"},
            {"id": "new-model", "status": "unloaded"},
        ]

    monkeypatch.setattr("llmctl.service.select_backend", lambda _c: _FakeBackend())
    monkeypatch.setattr("llmctl.service.base.list_router_models", _fake_list_router)

    ok, _msg = web_models.reload_llama_router_presets(
        cfg, expected_alias="new-model", wait_timeout_s=3.0
    )
    assert ok is True
    assert polls["n"] == 2
