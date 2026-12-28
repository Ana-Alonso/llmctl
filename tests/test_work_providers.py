"""Unit tests for isolated `llmctl work` cloud & local providers (Issue #182)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from llmctl import work_providers as wp
from llmctl.cli import main
from llmctl.config import AppConfig


def _make_cfg(tmp_path: Path) -> AppConfig:
    return AppConfig(
        config_file=tmp_path / "config.toml",
        models_ini=tmp_path / "models.ini",
        hf_cache=tmp_path / "hf",
        state_dir=tmp_path,
        skills_dir=tmp_path / "skills",
        log_dir=tmp_path / "logs",
    )


def test_isolation_standard_chat_and_web_do_not_import_work_providers() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "llmctl"
    for fname in ("web_ui.py", "chat.py", "assistant_tools.py"):
        src = (root / fname).read_text(encoding="utf-8")
        assert "work_providers" not in src, f"{fname} must remain strictly isolated from cloud mode"


def test_work_providers_crud_and_permissions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    initial = wp.load_work_providers(cfg)
    assert initial.active_profile == "local"
    assert "local" in initial.profiles

    updated = wp.upsert_work_provider(
        cfg,
        name="anthropic",
        kind="anthropic",
        model="claude-sonnet-4-5",
        api_key="sk-ant-secret-12345678",
        activate=True,
    )
    assert updated.active_profile == "anthropic"
    path = wp.work_providers_path(cfg)
    assert path.is_file()
    if os.name == "posix":
        mode = stat.S_IMODE(path.stat().st_mode)
        assert mode == 0o600

    pub = updated.profiles["anthropic"].to_public_dict(cfg)
    assert pub["api_key_masked"] == "sk-a...5678"
    assert "sk-ant-secret-12345678" not in json.dumps(pub)
    assert pub["has_credentials"] is True

    # Env var fallback when api_key is not stored
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-env-token-9999")
    wp.upsert_work_provider(cfg, name="gemini", kind="gemini")
    reloaded = wp.load_work_providers(cfg)
    assert reloaded.profiles["gemini"].model == "gemini-2.5-pro"
    assert reloaded.profiles["gemini"].resolve_api_key() == "AIza-env-token-9999"
    assert reloaded.profiles["gemini"].masked_api_key() == "env:GEMINI_API_KEY"

    # Cannot delete local profile
    with pytest.raises(wp.WorkProviderError):
        wp.remove_work_provider(cfg, "local")

    # Deleting active profile falls back to local
    assert wp.remove_work_provider(cfg, "anthropic") is True
    after_rm = wp.load_work_providers(cfg)
    assert after_rm.active_profile == "local"
    assert "anthropic" not in after_rm.profiles


def test_build_anthropic_payload_translates_system_and_tools() -> None:
    messages = [
        {"role": "system", "content": "Be concise."},
        {"role": "user", "content": "Read foo.py"},
        {
            "role": "assistant",
            "content": "Checking file.",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "ws__read_file", "arguments": '{"path": "foo.py"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "name": "ws__read_file", "content": "print(1)"},
    ]
    tools = [
        {
            "type": "function",
            "function": {
                "name": "ws__read_file",
                "description": "Read a workspace file",
                "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
            },
        }
    ]
    payload = wp.build_anthropic_payload(
        "claude-sonnet-4-5", messages, tools=tools, temperature=0.2
    )
    assert payload["system"] == "Be concise."
    assert payload["temperature"] == 0.2
    assert payload["tools"][0]["name"] == "ws__read_file"
    assert "input_schema" in payload["tools"][0]
    assert payload["messages"][1]["role"] == "assistant"
    assert payload["messages"][1]["content"][1]["type"] == "tool_use"
    assert payload["messages"][2]["role"] == "user"
    assert payload["messages"][2]["content"][0]["type"] == "tool_result"


def test_build_gemini_payload_translates_system_and_tools() -> None:
    messages = [
        {"role": "system", "content": "Act as coding agent."},
        {"role": "user", "content": "List dir"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_g1",
                    "type": "function",
                    "function": {"name": "ws__list_dir", "arguments": '{"path": "."}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_g1", "content": "README.md"},
    ]
    tools = [
        {
            "type": "function",
            "function": {
                "name": "ws__list_dir",
                "description": "List directory",
                "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
            },
        }
    ]
    payload = wp.build_gemini_payload(messages, tools=tools, max_tokens=2048)
    assert payload["systemInstruction"]["parts"][0]["text"] == "Act as coding agent."
    assert payload["generationConfig"]["maxOutputTokens"] == 2048
    assert payload["tools"][0]["functionDeclarations"][0]["name"] == "ws__list_dir"
    assert payload["contents"][1]["role"] == "model"
    assert payload["contents"][1]["parts"][0]["functionCall"]["name"] == "ws__list_dir"
    assert payload["contents"][2]["role"] == "user"
    assert payload["contents"][2]["parts"][0]["functionResponse"]["name"] == "ws__list_dir"


def test_stream_work_completion_anthropic_gemini_openai(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)

    # 1. Anthropic SSE
    anth_chunks = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 12}}},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "thinking_delta", "thinking": "Plan..."},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "Hello "},
        },
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {"type": "tool_use", "id": "tu_1", "name": "ws__read_file"},
        },
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "input_json_delta", "partial_json": '{"path":"a.py"}'},
        },
        {"type": "content_block_stop", "index": 1},
        {"type": "message_delta", "usage": {"output_tokens": 25}},
    ]
    monkeypatch.setattr(wp, "stream_sse_json", lambda *_a, **_kw: iter(anth_chunks))
    anth_prof = wp.WorkProviderProfile(
        name="anthropic", kind="anthropic", model="claude-sonnet-4-5", api_key="sk-ant-test"
    )
    anth_events = list(
        wp.stream_work_completion(cfg, anth_prof, [{"role": "user", "content": "hi"}])
    )
    assert [e.kind for e in anth_events] == ["thinking", "token", "tool_call", "usage", "done"]
    assert anth_events[2].tool_call is not None
    assert anth_events[2].tool_call["function"]["name"] == "ws__read_file"
    assert anth_events[3].usage == {"prompt_tokens": 12, "completion_tokens": 25}

    # 2. Gemini SSE
    gem_chunks = [
        {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "Thinking...", "thought": True},
                            {"text": "Done."},
                            {"functionCall": {"name": "ws__list_dir", "args": {"path": "."}}},
                        ]
                    }
                }
            ],
            "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 7},
        }
    ]
    monkeypatch.setattr(wp, "stream_sse_json", lambda *_a, **_kw: iter(gem_chunks))
    gem_prof = wp.WorkProviderProfile(
        name="gemini", kind="gemini", model="gemini-2.5-pro", api_key="AIza-test"
    )
    gem_events = list(wp.stream_work_completion(cfg, gem_prof, [{"role": "user", "content": "hi"}]))
    assert [e.kind for e in gem_events] == ["thinking", "token", "tool_call", "usage", "done"]
    assert gem_events[2].tool_call is not None
    assert gem_events[2].tool_call["function"]["name"] == "ws__list_dir"

    # 3. OpenAI / Codex SSE
    oai_chunks = [
        {
            "choices": [
                {
                    "delta": {
                        "content": "Patching",
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_oai_1",
                                "function": {"name": "ws__edit_file", "arguments": '{"path":'},
                            }
                        ],
                    }
                }
            ]
        },
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [{"index": 0, "function": {"arguments": '"x.py"}'}}],
                    }
                }
            ],
            "usage": {"prompt_tokens": 5, "completion_tokens": 8},
        },
    ]
    monkeypatch.setattr(wp, "stream_sse_json", lambda *_a, **_kw: iter(oai_chunks))
    oai_prof = wp.WorkProviderProfile(
        name="codex", kind="openai", model="gpt-5-codex", api_key="sk-oai-test"
    )
    oai_events = list(wp.stream_work_completion(cfg, oai_prof, [{"role": "user", "content": "hi"}]))
    assert [e.kind for e in oai_events] == ["token", "tool_call", "usage", "done"]
    assert oai_events[1].tool_call is not None
    assert oai_events[1].tool_call["function"]["arguments"] == '{"path":"x.py"}'


def test_work_providers_cli_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg_path = tmp_path / "config.toml"
    ini_path = tmp_path / "models.ini"
    ini_path.write_text("", encoding="utf-8")

    monkeypatch.setattr(
        wp,
        "request_json",
        lambda url, **_kw: {"data": [{"id": "gpt-5-codex"}]} if "openai" in url else {"models": []},
    )

    rc = main(
        [
            "--config",
            str(cfg_path),
            "--ini",
            str(ini_path),
            "--json",
            "work",
            "providers",
            "add",
            "codex",
            "--kind",
            "openai",
            "--model",
            "gpt-5-codex",
            "--key",
            "sk-codex-test-9876",
            "--use",
        ]
    )
    assert rc == 0
    out_add = json.loads(capsys.readouterr().out)
    assert out_add["ok"] is True
    assert out_add["active_profile"] == "codex"
    assert out_add["provider"]["api_key_masked"] == "sk-c...9876"

    rc = main(
        ["--config", str(cfg_path), "--ini", str(ini_path), "--json", "work", "providers", "test"]
    )
    assert rc == 0
    out_test = json.loads(capsys.readouterr().out)
    assert out_test["ok"] is True
    assert out_test["profile"] == "codex"

    rc = main(
        [
            "--config",
            str(cfg_path),
            "--ini",
            str(ini_path),
            "--json",
            "work",
            "providers",
            "rm",
            "codex",
        ]
    )
    assert rc == 0
    out_rm = json.loads(capsys.readouterr().out)
    assert out_rm["ok"] is True
