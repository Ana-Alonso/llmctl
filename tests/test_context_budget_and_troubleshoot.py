"""Tests for v0.12.0: auto context chunking (> ctx_size) and actionable error troubleshooting."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from llmctl import context_budget, mcp_client, troubleshoot, web_ui
from llmctl.config import AppConfig, load_config


def _make_config(tmp_path: Path, *, ctx_size: int = 1024) -> AppConfig:
    ini = tmp_path / "models.ini"
    ini.write_text(
        f"[mini-model]\nmodel = /tmp/mini.gguf\nctx-size = {ctx_size}\n",
        encoding="utf-8",
    )
    cfg = load_config(
        config_path=tmp_path / "config.toml",
        ini_override=ini,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )
    cfg.api_root = "http://127.0.0.1:18081"
    return cfg


def test_resolve_ctx_and_split_chunks(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, ctx_size=2048)
    assert context_budget.resolve_model_ctx_size(cfg, "mini-model") == 2048
    assert context_budget.resolve_model_ctx_size(cfg, "unknown-alias") == 8192

    long_doc = "\n\n".join(
        f"Párrafo {i}: " + ("contenido detallado de prueba sobre arquitectura local " * 12)
        for i in range(1, 25)
    )
    chunks = context_budget.split_text_into_chunks(
        long_doc, max_chunk_tokens=300, overlap_tokens=30
    )
    assert len(chunks) >= 4
    for ch in chunks:
        assert context_budget.estimate_tokens(ch) <= 360


def test_fit_messages_fast_path_and_auto_chunking_map_reduce(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, ctx_size=1024)

    # 1. Fast path: small prompt fits inside ctx_size -> zero extra LLM calls
    calls: list[dict[str, Any]] = []

    def _fake_req(_url: str, *, payload: dict[str, Any] | None = None, **_k: Any) -> Any:
        if payload is not None:
            calls.append(payload)
        return {"choices": [{"message": {"content": "Resumen clave de esta parte."}}]}

    small_msgs = [{"role": "user", "content": "Hola, ¿qué tal?"}]
    fitted, info = context_budget.fit_messages_to_context(
        cfg, model="mini-model", messages=small_msgs, requester=_fake_req
    )
    assert info["chunked"] is False
    assert fitted == small_msgs
    assert calls == []

    # 2. Oversized prompt (> 1024 ctx): automatically splits into mini-prompts + synthesis
    huge_doc = "Resume los hallazgos clave.\n\n[informe.txt]\n" + (
        "Hallazgo importante sobre energía solar y almacenamiento térmico en redes locales. " * 220
    )
    progress_events: list[tuple[int, int, str]] = []
    fitted_big, info_big = context_budget.fit_messages_to_context(
        cfg,
        model="mini-model",
        messages=[{"role": "user", "content": huge_doc}],
        on_progress=lambda s, t, m: progress_events.append((s, t, m)),
        requester=_fake_req,
    )
    assert info_big["chunked"] is True
    assert info_big["chunks"] >= 3
    assert len(calls) >= info_big["chunks"]
    assert len(progress_events) >= info_big["chunks"]
    # Final synthesis payload must fit safely inside the model's ctx_size without leaking jargon
    assert context_budget.estimate_messages_tokens(fitted_big) <= 1024
    assert "Notas extraídas" in str(fitted_big[-1]["content"])
    assert "mini-prompts" not in str(fitted_big[-1]["content"])

    # 3. Long conversation history gets compacted into a rolling summary
    calls.clear()
    long_history: list[dict[str, Any]] = []
    for i in range(14):
        long_history.append(
            {
                "role": "user",
                "content": f"Turno {i}: " + ("explicación larga del proyecto doméstico " * 25),
            }
        )
        long_history.append(
            {
                "role": "assistant",
                "content": f"Respuesta {i}: " + ("análisis técnico detallado " * 25),
            }
        )
    long_history.append({"role": "user", "content": "¿Cuál es la conclusión final?"})
    fitted_hist, info_hist = context_budget.fit_messages_to_context(
        cfg, model="mini-model", messages=long_history, requester=_fake_req
    )
    assert info_hist["chunked"] is True
    assert info_hist["summarized_turns"] > 0
    assert len(fitted_hist) < len(long_history)


def test_troubleshoot_actionable_hints_and_mcp_uvx_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uvx_err = "No se pudo arrancar el comando MCP 'uvx': [Errno 2] No such file or directory: 'uvx'"
    hint_uvx = troubleshoot.diagnose_error(uvx_err, context="mcp")
    assert "uv" in hint_uvx.lower()
    assert "llmctl restart" in hint_uvx

    npx_err = "Could not start MCP command 'npx': [Errno 2] No such file or directory: 'npx'"
    hint_npx = troubleshoot.diagnose_error(npx_err, context="mcp")
    assert "node" in hint_npx.lower()

    assert "Authorization=Bearer" in troubleshoot.diagnose_error(
        "HTTP 401 Unauthorized", context="mcp"
    )
    assert "llmctl on" in troubleshoot.diagnose_error("Connection refused [Errno 111]")
    assert "ctx-size" in troubleshoot.diagnose_error("request exceeds the available context size")
    assert "llmctl unload" in troubleshoot.diagnose_error("CUDA_ERROR_OUT_OF_MEMORY")
    assert "IP" in troubleshoot.diagnose_error("Name or service not known")

    # End-to-end MCP discovery error includes actionable fix
    cfg = _make_config(tmp_path)
    srv = mcp_client.save_mcp_server(
        cfg,
        mcp_client.McpServerConfig(
            id="srv_missing_uvx",
            name="Fetch Web",
            transport="stdio",
            command="uvx",
            args=["mcp-server-fetch"],
        ),
    )

    def _raise_enoent(*_a: Any, **_k: Any) -> Any:
        raise FileNotFoundError(2, "No such file or directory", "uvx")

    monkeypatch.setattr("subprocess.Popen", _raise_enoent)
    tested = mcp_client.test_and_discover_mcp(cfg, srv.id)
    assert tested.last_status == "error"
    assert "uvx" in tested.last_error
    assert "Cómo solucionarlo:" in tested.last_error or "How to fix:" in tested.last_error
    assert "astral.sh/uv" in tested.last_error or "brew install uv" in tested.last_error


def test_web_ui_chat_emits_chunk_status_sse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web_ui, "check_json_endpoint", lambda *_a, **_k: (True, {"status": "ok"}))
    cfg = _make_config(tmp_path, ctx_size=1024)
    srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0, default_model="mini-model")
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    monkeypatch.setattr(
        web_ui,
        "request_json",
        lambda *_a, **_k: {"choices": [{"message": {"content": "Nota parcial extraída."}}]},
    )
    monkeypatch.setattr(
        web_ui,
        "stream_sse_json",
        lambda *_a, **_k: iter([{"choices": [{"delta": {"content": "Síntesis final lista."}}]}]),
    )

    try:
        big_prompt = "Resume este texto:\n\n" + ("Datos extensos para dividir en partes. " * 260)
        req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "mini-model",
                    "messages": [{"role": "user", "content": big_prompt}],
                    "ephemeral": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            sse_out = resp.read().decode("utf-8")
        assert "mini-prompt" not in sse_out
        assert "event: token" in sse_out
        assert "Síntesis final lista." in sse_out
    finally:
        srv.shutdown()
        srv.server_close()
