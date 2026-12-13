"""Regression tests for v0.39.2 Round 6 fixes (ctx cache invalidation, atomic tool pairs, CLI)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest import mock

from llmctl.chat import run_chat
from llmctl.config import AppConfig
from llmctl.context_budget import (
    clear_runtime_ctx_size,
    fit_messages_to_context,
    get_runtime_ctx_size,
    record_runtime_ctx_size,
    resolve_model_ctx_size,
)
from llmctl.http_client import HttpError
from llmctl.mcp_client import McpServerConfig, save_mcp_server
from llmctl.troubleshoot import diagnose_error
from llmctl.ui import Console
from llmctl.web_models import update_preset_options_from_web


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    ini = cfg_dir / "models.ini"
    ini.write_text(
        "[small-2b]\nmodel = small.gguf\n\n[big-32b]\nmodel = big.gguf\n",
        encoding="utf-8",
    )
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=ini,
        hf_cache=tmp_path / "hf",
        log_dir=tmp_path / "logs",
        state_dir=state_dir,
        skills_dir=state_dir / "skills",
    )


def test_runtime_ctx_cache_does_not_poison_other_models_and_clears_on_preset_edit(
    tmp_path: Path,
) -> None:
    cfg = _make_cfg(tmp_path)
    clear_runtime_ctx_size()

    record_runtime_ctx_size(cfg.api_root, "small-2b", 4096)
    assert get_runtime_ctx_size(cfg.api_root, "small-2b") == 4096
    # Other models on the same router must NOT inherit small-2b's 4096 limit
    assert get_runtime_ctx_size(cfg.api_root, "big-32b") is None

    # Updating ctx-size via Web UI preset editor invalidates cached 4096 immediately
    update_preset_options_from_web(cfg, "small-2b", {"ctx-size": "16384"}, reload_model=False)
    assert get_runtime_ctx_size(cfg.api_root, "small-2b") is None
    assert resolve_model_ctx_size(cfg, "small-2b", requester=lambda *_a, **_k: {}) == 16384


def test_context_compaction_preserves_atomic_tool_call_pairs(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    big_filler = "historial antiguo " * 250
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "Sistema base."},
        {"role": "user", "content": "Turno 1: " + big_filler},
        {"role": "assistant", "content": "Respuesta 1: " + big_filler},
        {"role": "user", "content": "Consulta calendario Nextcloud"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "nc__events", "arguments": "{}"},
                },
                {
                    "id": "call_2",
                    "type": "function",
                    "function": {"name": "nc__tasks", "arguments": "{}"},
                },
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "Evento A " + ("detalles " * 300)},
        {"role": "tool", "tool_call_id": "call_2", "content": "Tarea B " + ("detalles " * 300)},
    ]

    fitted, _meta = fit_messages_to_context(
        cfg,
        model="small-2b",
        messages=messages,
        ctx_size=2048,
        force_compact=True,
        requester=lambda *_a, **_k: {},
    )

    # Every `role == "tool"` must follow an `assistant` with `tool_calls` (zero orphans!)
    for idx, m in enumerate(fitted):
        if m.get("role") == "tool":
            prev_roles = [x.get("role") for x in fitted[:idx]]
            assert "assistant" in prev_roles
            # Walk back over consecutive tool messages to verify parent assistant has tool_calls
            j = idx - 1
            while j >= 0 and fitted[j].get("role") == "tool":
                j -= 1
            assert j >= 0 and fitted[j].get("role") == "assistant" and fitted[j].get("tool_calls")


def test_cli_chat_overflow_compacts_tools_and_diagnose_error_guides_ctx_size(
    tmp_path: Path,
) -> None:
    cfg = _make_cfg(tmp_path)
    save_mcp_server(
        cfg,
        McpServerConfig(
            id="nc1",
            name="Nextcloud",
            transport="http",
            url="http://127.0.0.1:9998/mcp",
            enabled=True,
            last_status="connected",
            cached_tools=[
                {
                    "name": f"cal_tool_{i}",
                    "description": f"Tool Nextcloud #{i} " + ("detalle " * 30),
                    "inputSchema": {
                        "type": "object",
                        "properties": {"q": {"type": "string", "description": "x " * 30}},
                    },
                }
                for i in range(10)
            ],
        ),
    )

    calls = 0

    def _fake_chat(url: str, *, payload: dict[str, Any] | None = None, **_kw: Any) -> Any:
        nonlocal calls
        if payload is None:
            return {}
        calls += 1
        if calls == 1:
            raise HttpError(
                'HTTP 400: {"error":{"code":400,"message":"request (7834 tokens) exceeds '
                'the available context size (4096 tokens), try increasing it",'
                '"type":"exceed_context_size_error"}}',
                url=url,
                status=400,
            )
        return {
            "choices": [{"message": {"role": "assistant", "content": "Recuperado sin overflow"}}],
            "usage": {"completion_tokens": 5},
        }

    with mock.patch("llmctl.chat.request_json", side_effect=_fake_chat):
        rc = run_chat(
            "small-2b",
            cfg,
            Console(json_mode=True),
            prompt="Revisa mi calendario",
            stream=False,
        )
    assert rc == 0
    assert calls == 2

    hint = diagnose_error("exceed_context_size_error: exceeds the available context size")
    assert "ctx-size" in hint
    clear_runtime_ctx_size()
