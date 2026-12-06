"""Tests for v0.21.1: collapsed thinking formats, language/grammar system guidance, New Chat CTA."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

from llmctl.config import AppConfig
from llmctl.telegram_bot import _strip_think_tags
from llmctl.web_spa import SPA_CSS, SPA_HTML, SPA_JS
from llmctl.web_ui import _CHAT_QUALITY_SYSTEM_PROMPT, _clean_visible_reply, create_web_server


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf",
        skills_dir=tmp_path / "skills",
        state_dir=state_dir,
        log_dir=tmp_path / "logs",
        api_root="http://127.0.0.1:18081",
    )


def test_clean_visible_reply_strips_all_thinking_formats() -> None:
    assert _clean_visible_reply("<think>english thoughts</think>\nHola mundo") == "Hola mundo"
    assert _clean_visible_reply("<thought>plan</thought>Respuesta clara") == "Respuesta clara"
    assert (
        _clean_visible_reply("<|channel>thought\nstep 1\n<channel|>Resultado final")
        == "Resultado final"
    )
    # Orphan closing tag when template already opened <think> in prompt
    assert (
        _clean_visible_reply("The user wants Spanish...\n</think>\n\n¡Hola! Todo listo.")
        == "¡Hola! Todo listo."
    )
    assert _strip_think_tags("reasoning...\n</think>\nListo") == "Listo"


def test_chat_stream_injects_language_guidance_and_routes_all_reasoning_deltas(
    tmp_path: Path,
) -> None:
    cfg = _make_cfg(tmp_path)
    server = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo")
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    captured_payloads: list[dict[str, Any]] = []

    def _fake_sse(_url: str, *, payload: dict[str, Any], **_kw: Any):
        captured_payloads.append(payload)
        yield {"choices": [{"delta": {"reasoning_content": "Paso 1. "}}]}
        yield {"choices": [{"delta": {"reasoning": "Paso 2. "}}]}
        yield {"choices": [{"delta": {"thinking": "Paso 3."}}]}
        yield {"choices": [{"delta": {"content": "¡Hola! Esta es la respuesta final."}}]}

    try:
        with (
            patch("llmctl.web_ui.stream_sse_json", side_effect=_fake_sse),
            patch("llmctl.web_ui.resolve_model_ctx_size", return_value=8192),
            patch(
                "llmctl.web_ui.fit_messages_to_context",
                side_effect=lambda _c, **kw: (kw["messages"], {}),
            ),
            patch("llmctl.web_ui.learn_from_exchange", return_value=[]),
        ):
            req = urllib.request.Request(
                f"{base}/api/chat",
                data=json.dumps(
                    {
                        "model": "demo",
                        "ephemeral": False,
                        "messages": [{"role": "user", "content": "Explícame qué es DNS"}],
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                sse_raw = resp.read().decode("utf-8")

        assert captured_payloads
        sys_msg = captured_payloads[0]["messages"][0]
        assert sys_msg["role"] == "system"
        assert _CHAT_QUALITY_SYSTEM_PROMPT in sys_msg["content"]
        # All 3 reasoning delta keys emitted as `event: thinking` and never in `event: token`
        assert 'event: thinking\ndata: {"text": "Paso 1. "}' in sse_raw
        assert 'event: thinking\ndata: {"text": "Paso 2. "}' in sse_raw
        assert 'event: thinking\ndata: {"text": "Paso 3."}' in sse_raw
        assert 'event: token\ndata: {"text": "¡Hola! Esta es la respuesta final."}' in sse_raw
    finally:
        server.shutdown()
        server.server_close()


def test_frontend_collapsed_thinking_and_new_chat_cta() -> None:
    # Prominent New Chat CTA button
    assert 'class="nav-btn nav-btn-new active" id="navChat"' in SPA_HTML
    assert ".nav-btn-new {" in SPA_CSS
    assert ".nav-btn-new .new-chat-icon" in SPA_CSS

    # Thinking details must NEVER be open by default
    assert '<details class="thinking" open' not in SPA_JS
    assert '<details class="thinking"><summary>' in SPA_JS

    # Runtime JS verification of splitThinkBlocks when Node.js is available
    node_bin = shutil.which("node")
    if node_bin:
        start = SPA_JS.index("function splitThinkBlocks(raw)")
        end = SPA_JS.index("function renderInline(text)")
        fn_src = SPA_JS[start:end]
        script = (
            fn_src
            + """
const c1 = splitThinkBlocks('<think>eng thought</think>\\nRespuesta en español');
if (c1.thinking !== 'eng thought' || c1.body !== 'Respuesta en español') process.exit(2);
const c2 = splitThinkBlocks('Okay let me think in English...\\n</think>\\n\\n¡Hola!');
if (!c2.thinking.includes('English') || c2.body !== '¡Hola!') process.exit(3);
const c3 = splitThinkBlocks('<|channel>thought\\nstep a\\n<channel|>Resultado');
if (c3.thinking !== 'step a' || c3.body !== 'Resultado') process.exit(4);
const c4 = splitThinkBlocks('<think>still thinking without close');
if (c4.thinking !== 'still thinking without close' || c4.body !== '') process.exit(5);
"""
        )
        res = subprocess.run([node_bin, "-e", script], check=False, capture_output=True, text=True)
        assert res.returncode == 0, f"splitThinkBlocks failed ({res.returncode}): {res.stderr}"
