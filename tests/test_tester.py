"""Tests for capability detection and model test suite runner."""

from __future__ import annotations

import base64
import io
import json

import pytest

from llmctl import tester
from llmctl.config import AppConfig
from llmctl.http_client import HttpError
from llmctl.presets import add_preset
from llmctl.ui import Console


def test_make_red_png_b64_valid_png_signature() -> None:
    raw = base64.b64decode(tester.make_red_png_b64(8))
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    assert b"IHDR" in raw
    assert b"IEND" in raw


def test_detect_test_suite_from_hf(tmp_config: AppConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    add_preset(tmp_config.models_ini, "vlm", "unsloth/Qwen2.5-VL-7B-GGUF")

    def fake_request(url: str, **kw: object) -> object:
        if url.endswith("/tree/main"):
            return [{"path": "mmproj-F16.gguf"}]
        return {
            "pipeline_tag": "image-text-to-text",
            "tags": ["vision", "function-calling"],
        }

    monkeypatch.setattr(tester, "request_json", fake_request)
    suite, detected, warning = tester.detect_test_suite("vlm", tmp_config.models_ini)
    assert warning is None
    assert "text" in suite
    assert "vision" in suite
    assert "tools" in suite
    assert "Visión" in detected


def test_run_single_test_modes(tmp_config: AppConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_post(url: str, **kw: object) -> dict[str, object]:
        if url.endswith("/v1/embeddings"):
            return {"data": [{"embedding": [0.1, 0.2, 0.3, 0.4]}]}
        if url.endswith("/infill"):
            return {"content": "res = a + b", "timings": {"predicted_per_second": 42.0}}
        payload = kw.get("payload") or {}
        if isinstance(payload, dict) and "tools" in payload:
            return {
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "get_weather",
                                        "arguments": '{"city":"Madrid"}',
                                    }
                                }
                            ]
                        }
                    }
                ],
                "timings": {"predicted_per_second": 30.0, "prompt_per_second": 120.0},
            }
        return {
            "choices": [{"message": {"content": "Sí, funciona.", "reasoning_content": "ok"}}],
            "timings": {"predicted_per_second": 50.0, "prompt_per_second": 200.0},
        }

    monkeypatch.setattr(tester, "request_json", fake_post)

    assert tester.run_single_test("m", tmp_config, "text").status == "OK (Thinking)"
    assert tester.run_single_test("m", tmp_config, "embed").status == "OK (4d)"
    assert tester.run_single_test("m", tmp_config, "fim").ok is True
    assert tester.run_single_test("m", tmp_config, "tools").ok is True
    assert tester.run_single_test("m", tmp_config, "vision").ok is True


def test_run_test_suite_error_returns_nonzero(
    tmp_config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_post(url: str, **kw: object) -> object:
        raise HttpError("HTTP 500: boom", url=url, status=500)

    monkeypatch.setattr(tester, "request_json", fail_post)
    out = io.StringIO()
    console = Console(json_mode=True, color_mode="never", stdout=out, stderr=io.StringIO())
    rc = tester.run_test_suite("m", tmp_config, console, mode="text")
    assert rc == 1
    parsed = json.loads(out.getvalue())
    assert parsed["ok"] is False
    assert parsed["results"][0]["status"] == "ERROR"
