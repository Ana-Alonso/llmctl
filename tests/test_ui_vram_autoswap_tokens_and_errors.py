"""Tests for VRAM live sync, auto-swap on model limit, exact tokenization, and simplified UI."""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig, load_config
from llmctl.context_budget import (
    count_messages_tokens,
    fit_messages_to_context,
    resolve_model_ctx_size,
)
from llmctl.http_client import HttpError
from llmctl.presets import add_preset
from llmctl.service.base import load_model_via_api, unload_model_via_api
from llmctl.tester import list_deep_research_models
from llmctl.troubleshoot import diagnose_error, simplify_error_message
from llmctl.web_spa import FAVICON_SVG, SPA_HTML
from llmctl.web_ui import WebUIState, _make_handler


def _make_config(tmp_path: Path) -> AppConfig:
    ini = tmp_path / "models.ini"
    ini.write_text("[*]\nctx-size = 32768\n", encoding="utf-8")
    cfg = load_config(
        config_path=tmp_path / "config.toml",
        ini_override=ini,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )
    cfg.api_root = "http://127.0.0.1:18081"
    return cfg


def test_simplify_error_message_and_model_limit_diagnosis() -> None:
    raw_json = (
        'HTTP 400: {"error":{"code":400,"message":"model limit reached, try again later",'
        '"type":"server_error"}}'
    )
    clean = simplify_error_message(raw_json)
    assert "HTTP 400" not in clean
    assert "{" not in clean
    assert "límite" in clean.lower() or "limit" in clean.lower()

    conn = (
        "Error de conexión con http://127.0.0.1:8080/models/load: "
        "[Errno 111] Connection refused\n\nCómo solucionarlo: ejecuta llmctl on."
    )
    clean_conn = simplify_error_message(conn)
    assert "127.0.0.1" not in clean_conn
    assert "Errno 111" not in clean_conn
    assert "Cómo solucionarlo" not in clean_conn

    hint = diagnose_error("model limit reached, try again later")
    assert "models_max" in hint


def test_load_model_via_api_auto_swaps_on_model_limit(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    calls: list[tuple[str, str, Any]] = []
    state = {"loaded": ["old-model"]}

    def fake_requester(url: str, *, method: str = "GET", payload: Any = None, **_: Any) -> Any:
        calls.append((method, url, payload))
        if url.endswith("/models") and method == "GET":
            return {"data": [{"id": m, "status": {"value": "loaded"}} for m in state["loaded"]]}
        if url.endswith("/models/unload") and method == "POST":
            target = payload["model"]
            if target in state["loaded"]:
                state["loaded"].remove(target)
            return {"ok": True}
        if url.endswith("/models/load") and method == "POST":
            if len(state["loaded"]) >= 1:
                raise HttpError(
                    'HTTP 400: {"error":{"message":"model limit reached, try again later"}}',
                    url=url,
                    status=400,
                    body='{"error":{"message":"model limit reached, try again later"}}',
                )
            state["loaded"].append(payload["model"])
            return {"ok": True}
        raise AssertionError(f"Unexpected call: {method} {url}")

    ok, detail = load_model_via_api(cfg, "new-model", requester=fake_requester)
    assert ok is True
    assert "new-model" in detail
    assert state["loaded"] == ["new-model"]
    assert any(u.endswith("/models/unload") and p == {"model": "old-model"} for _, u, p in calls)


def test_load_and_unload_simplify_connection_refused(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)

    def refused_requester(url: str, **_: Any) -> Any:
        raise HttpError(
            f"Error de conexión con {url}: [Errno 111] Connection refused",
            url=url,
        )

    ok_l, msg_l = load_model_via_api(cfg, "demo", requester=refused_requester)
    assert ok_l is False
    assert "Errno 111" not in msg_l
    assert "http://" not in msg_l

    ok_u, msg_u = unload_model_via_api(cfg, "demo", requester=refused_requester)
    assert ok_u is False
    assert "Errno 111" not in msg_u


def test_list_deep_research_models_aligns_router_loaded_status(
    tmp_path: Path, monkeypatch: Any
) -> None:
    cfg = _make_config(tmp_path)
    add_preset(cfg.models_ini, "alpha-model", hf_repo="org/alpha:Q4_K_M")

    def fake_request_json(url: str, **_: Any) -> Any:
        if url.endswith("/models"):
            return {
                "data": [
                    {
                        "id": "org/alpha:Q4_K_M",
                        "aliases": ["alpha-model"],
                        "status": {"value": "loaded", "args": ["--ctx-size", "65536"]},
                    }
                ]
            }
        raise AssertionError(f"Unexpected URL {url}")

    monkeypatch.setattr("llmctl.tester.request_json", fake_request_json)
    models = list_deep_research_models(cfg, check_hf=False, check_router=True)
    assert len(models) == 1
    assert models[0].alias == "alpha-model"
    assert models[0].router_status == "loaded"
    assert models[0].ctx_size == 65536


def test_context_budget_global_ctx_exact_tokenize_and_cancel(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    add_preset(cfg.models_ini, "demo-model", hf_repo="org/demo:Q4_K_M")

    # Inherits global [*] ctx-size = 32768
    assert resolve_model_ctx_size(cfg, "demo-model") == 32768

    # Live router override when models.ini has no ctx-size
    cfg.models_ini.write_text("[demo-model]\nhf-repo = org/demo:Q4_K_M\n", encoding="utf-8")

    def live_requester(url: str, *, method: str = "GET", payload: Any = None, **_: Any) -> Any:
        if url.endswith("/models"):
            return {
                "data": [
                    {
                        "id": "demo-model",
                        "status": {"value": "loaded", "args": ["--ctx-size", "16384"]},
                    }
                ]
            }
        if url.endswith("/tokenize") and method == "POST":
            # Exact tokenizer reports message fits easily (1200 tokens)
            return {"tokens": list(range(1200))}
        raise AssertionError(f"Should not call LLM when tokenize fits: {url}")

    assert resolve_model_ctx_size(cfg, "demo-model", requester=live_requester) == 16384

    # Long message whose char heuristic > 1700 tokens, but /tokenize returns 1200 (<= max_input)
    msgs = [{"role": "user", "content": "palabra " * 1200}]
    cnt, src = count_messages_tokens(
        cfg, model="demo-model", messages=msgs, requester=live_requester
    )
    assert src == "tokenize"
    assert cnt == 1206

    fitted, meta = fit_messages_to_context(
        cfg, model="demo-model", messages=msgs, ctx_size=2048, requester=live_requester
    )
    assert meta["chunked"] is False
    assert meta["token_source"] == "tokenize"
    assert fitted == msgs

    # Cancel check stops chunking immediately without calling llama-server completions
    llm_calls = 0

    def fail_if_called(url: str, **_: Any) -> Any:
        nonlocal llm_calls
        if url.endswith("/tokenize"):
            return {"tokens": list(range(5000))}
        llm_calls += 1
        return {"choices": [{"message": {"content": "note"}}]}

    _, meta_cancel = fit_messages_to_context(
        cfg,
        model="demo-model",
        messages=[{"role": "user", "content": "bloque " * 3000}],
        ctx_size=2048,
        cancel_check=lambda: True,
        requester=fail_if_called,
    )
    assert meta_cancel["chunked"] is True
    assert llm_calls == 0


def test_web_api_vram_and_load_tracks_real_usage(tmp_path: Path, monkeypatch: Any) -> None:
    cfg = _make_config(tmp_path)
    add_preset(cfg.models_ini, "alpha", hf_repo="org/alpha:Q4_K_M")

    hw_samples = iter(
        [
            {"gpu_name": "TestGPU", "vram_total_gb": 24.0, "vram_used_gb": 2.0, "vram_pct": 8.3},
            {"gpu_name": "TestGPU", "vram_total_gb": 24.0, "vram_used_gb": 16.5, "vram_pct": 68.8},
            {"gpu_name": "TestGPU", "vram_total_gb": 24.0, "vram_used_gb": 16.5, "vram_pct": 68.8},
            {"gpu_name": "TestGPU", "vram_total_gb": 24.0, "vram_used_gb": 2.0, "vram_pct": 8.3},
        ]
    )
    loaded_flag = {"on": False}

    monkeypatch.setattr("llmctl.web_ui._compact_hardware_vram", lambda: next(hw_samples))
    monkeypatch.setattr(
        "llmctl.web_ui.load_model_via_api",
        lambda *_a, **_kw: (loaded_flag.__setitem__("on", True) or True, "Modelo alpha cargado."),
    )
    monkeypatch.setattr(
        "llmctl.web_ui.unload_model_via_api",
        lambda *_a, **_kw: (loaded_flag.__setitem__("on", False) or True, "Modelo alpha liberado."),
    )
    monkeypatch.setattr(
        "llmctl.web_ui.list_router_models",
        lambda *_a, **_kw: (
            True,
            [{"id": "alpha", "status": "loaded" if loaded_flag["on"] else "unloaded"}],
        ),
    )

    state = WebUIState(cfg, proxy_enabled=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/models/load",
            data=json.dumps({"model": "alpha"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            load_data = json.loads(resp.read().decode("utf-8"))
        assert load_data["ok"] is True
        assert load_data["model_vram_gb"] == 14.5
        assert load_data["loaded_models"] == ["alpha"]

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/vram", timeout=5) as resp:
            vram_data = json.loads(resp.read().decode("utf-8"))
        assert vram_data["loaded_models"] == ["alpha"]
        assert vram_data["model_vram_gb"]["alpha"] == 14.5

        req_u = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/models/unload",
            data=json.dumps({"model": "alpha"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_u, timeout=5) as resp:
            un_data = json.loads(resp.read().decode("utf-8"))
        assert un_data["ok"] is True
        assert un_data["loaded_models"] == []
    finally:
        srv.shutdown()
        srv.server_close()


def test_spa_contains_theme_logo_cancel_rewind_search_and_no_miniprompt() -> None:
    assert "llmctl-sig" in FAVICON_SVG and "#2DD4BF" in FAVICON_SVG
    assert "IBM Plex Sans" in SPA_HTML and "--cta-fg" in SPA_HTML
    assert "brand-ctl" in SPA_HTML
    assert 'html[data-theme="light"]' in SPA_HTML
    assert 'id="themeToggleBtn"' in SPA_HTML
    assert 'id="vramLivePill"' in SPA_HTML
    assert 'id="mcpSearchInput"' in SPA_HTML
    assert "cancelActiveGeneration" in SPA_HTML
    assert "rewindToTurn" in SPA_HTML
    assert "Volver aquí" in SPA_HTML
    assert "openNativeFilePicker" in SPA_HTML
    assert "cleanUiError" in SPA_HTML
    assert ">Liberar</button>" in SPA_HTML
    # Mini-prompt internal status pill must NOT be shown to the user
    assert "ctx_chunk_status" not in SPA_HTML
