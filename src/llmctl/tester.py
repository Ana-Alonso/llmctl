"""Model capability detection and live benchmark/smoke test runner."""

from __future__ import annotations

import base64
import struct
import time
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.hardware import detect_hardware
from llmctl.http_client import HttpError, request_json
from llmctl.presets import get_preset
from llmctl.ui import Console

ALL_TEST_MODES = ("text", "vision", "tools", "embed", "fim")


@dataclass
class TestCaseResult:
    """Outcome of a single capability probe against llama-server."""

    mode: str
    ok: bool
    status: str
    elapsed_s: float
    gen_tps: float = 0.0
    prompt_tps: float = 0.0
    detail: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def make_red_png_b64(size: int = 16) -> str:
    """Generate a tiny solid-red PNG encoded as base64 using only stdlib zlib/struct."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * size for _ in range(size))
    ihdr = struct.pack("!IIBBBBB", size, size, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    return base64.b64encode(png).decode("ascii")


def detect_test_suite(
    alias: str,
    ini_path: Path,
    *,
    hf_token: str | None = None,
) -> tuple[list[str], list[str], str | None]:
    """Infer relevant test modes from models.ini + optional Hugging Face metadata."""
    preset = get_preset(ini_path, alias)
    if preset is None:
        return ["text"], [], None

    hf_repo = preset.repo_id
    has_vision = preset.has_vision_config
    has_tools = False
    has_embed = False
    has_reasoning = False
    has_chat = True
    warning: str | None = None

    if hf_repo:
        try:
            meta = request_json(
                f"https://huggingface.co/api/models/{hf_repo}",
                token=hf_token,
                timeout=15.0,
            )
            tree = request_json(
                f"https://huggingface.co/api/models/{hf_repo}/tree/main",
                token=hf_token,
                timeout=15.0,
            )
            if isinstance(meta, dict):
                pipeline = str(meta.get("pipeline_tag") or "").lower()
                raw_tags = [str(t).lower() for t in meta.get("tags", [])]
                blob = " ".join([*raw_tags, pipeline, hf_repo.lower()])

                if pipeline == "feature-extraction" or any(
                    k in blob for k in ("embed", "bge-", "e5-", "nomic-embed")
                ):
                    has_embed = True
                    if (
                        pipeline == "feature-extraction"
                        and "text-generation" not in blob
                        and "conversational" not in blob
                    ):
                        has_chat = False
                if (
                    (
                        isinstance(tree, list)
                        and any("mmproj" in str(f.get("path", "")).lower() for f in tree)
                    )
                    or pipeline == "image-text-to-text"
                    or any(k in blob for k in ("vision", "multimodal", "-vl-", "vlm"))
                ):
                    has_vision = True
                if any(
                    k in blob for k in ("tool", "function-calling", "function_calling", "agent")
                ):
                    has_tools = True
                if any(k in blob for k in ("thinking", "reasoning", "deepseek-r1", "qwq")):
                    has_reasoning = True
        except HttpError as exc:
            warning = f"No se pudieron leer metadatos de HF ({exc}); ejecutando test local."

    suite: list[str] = []
    detected: list[str] = []

    if has_embed:
        detected.append("Embeddings")
        suite.append("embed")
    if has_reasoning:
        detected.append("Razonamiento/Thinking")
        if "text" not in suite:
            suite.append("text")
    elif has_chat:
        detected.append("Chat/Texto")
        if "text" not in suite:
            suite.append("text")
    if has_vision:
        detected.append("Visión")
        if "vision" not in suite:
            suite.append("vision")
    if has_tools:
        detected.append("Tools")
        if "tools" not in suite:
            suite.append("tools")

    return (suite or ["text"]), detected, warning


def _build_payload(alias: str, config: AppConfig, test_mode: str) -> tuple[str, dict[str, Any]]:
    if test_mode == "embed":
        return config.embeddings_url, {
            "model": alias,
            "input": "Prueba de embeddings en llama-server",
        }
    if test_mode == "fim":
        return config.infill_url, {
            "model": alias,
            "input_prefix": "def suma(a: int, b: int) -> int:\n    ",
            "input_suffix": "\n    return res",
            "n_predict": 32,
            "temperature": 0.1,
        }
    if test_mode == "vision":
        img_b64 = make_red_png_b64()
        return config.chat_completions_url, {
            "model": alias,
            "max_tokens": 128,
            "temperature": 0.1,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "¿De qué color es esta imagen? Responde en una palabra.",
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{img_b64}"},
                        },
                    ],
                }
            ],
        }
    if test_mode == "tools":
        return config.chat_completions_url, {
            "model": alias,
            "max_tokens": 128,
            "temperature": 0.1,
            "messages": [{"role": "user", "content": "¿Qué tiempo hace en Madrid?"}],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "get_weather",
                        "description": "Obtiene el tiempo actual de una ciudad",
                        "parameters": {
                            "type": "object",
                            "properties": {"city": {"type": "string"}},
                            "required": ["city"],
                        },
                    },
                }
            ],
            "tool_choice": "auto",
        }

    return config.chat_completions_url, {
        "model": alias,
        "max_tokens": 128,
        "temperature": 0.1,
        "messages": [{"role": "user", "content": "Responde en una sola frase corta: ¿funciona?"}],
    }


def run_single_test(
    alias: str,
    config: AppConfig,
    test_mode: str,
    *,
    timeout: float = 300.0,
) -> TestCaseResult:
    """Execute one test mode against llama-server and return structured metrics."""
    target_url, body = _build_payload(alias, config, test_mode)
    t0 = time.monotonic()
    try:
        data = request_json(
            target_url,
            method="POST",
            payload=body,
            token=config.api_key,
            timeout=timeout,
        )
    except HttpError as exc:
        return TestCaseResult(
            mode=test_mode,
            ok=False,
            status="ERROR",
            elapsed_s=round(time.monotonic() - t0, 3),
            detail=str(exc),
        )

    elapsed = round(time.monotonic() - t0, 3)
    timings = data.get("timings", {}) if isinstance(data, dict) else {}
    gen_tps = float(timings.get("predicted_per_second", 0.0) or 0.0)
    prompt_tps = float(timings.get("prompt_per_second", 0.0) or 0.0)

    if test_mode == "embed":
        emb_list = data.get("data") if isinstance(data, dict) else None
        vec = emb_list[0].get("embedding") if isinstance(emb_list, list) and emb_list else None
        if isinstance(vec, list) and vec:
            sample = [round(float(x), 4) for x in vec[:4]]
            return TestCaseResult(
                mode="embed",
                ok=True,
                status=f"OK ({len(vec)}d)",
                elapsed_s=elapsed,
                detail=f"Vector {len(vec)}d | Muestra: {sample}",
            )
        return TestCaseResult(
            mode="embed",
            ok=False,
            status="ERROR",
            elapsed_s=elapsed,
            detail="Respuesta sin vector de embeddings válido.",
        )

    if test_mode == "fim":
        content_out = str(data.get("content") or "").strip() if isinstance(data, dict) else ""
        if not content_out and isinstance(data, dict) and data.get("choices"):
            ch0 = data["choices"][0]
            content_out = str(
                ch0.get("text") or ch0.get("message", {}).get("content") or ""
            ).strip()
        if content_out:
            return TestCaseResult(
                mode="fim",
                ok=True,
                status="OK",
                elapsed_s=elapsed,
                gen_tps=round(gen_tps, 2),
                prompt_tps=round(prompt_tps, 2),
                detail=content_out,
            )
        return TestCaseResult(
            mode="fim",
            ok=False,
            status="VACÍO",
            elapsed_s=elapsed,
            detail="/infill respondió vacío.",
        )

    choices = data.get("choices") if isinstance(data, dict) else None
    msg_obj = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
    text = str(msg_obj.get("content") or "").strip()
    reasoning = str(msg_obj.get("reasoning_content") or "").strip()
    tool_calls = msg_obj.get("tool_calls") or []

    if test_mode == "tools":
        if isinstance(tool_calls, list) and tool_calls:
            calls_desc = ", ".join(
                f"{tc.get('function', {}).get('name')}({tc.get('function', {}).get('arguments')})"
                for tc in tool_calls
                if isinstance(tc, dict)
            )
            return TestCaseResult(
                mode="tools",
                ok=True,
                status="OK",
                elapsed_s=elapsed,
                gen_tps=round(gen_tps, 2),
                prompt_tps=round(prompt_tps, 2),
                detail=f"Tool calls: {calls_desc}",
            )
        return TestCaseResult(
            mode="tools",
            ok=False,
            status="SIN TOOL_CALLS",
            elapsed_s=elapsed,
            gen_tps=round(gen_tps, 2),
            prompt_tps=round(prompt_tps, 2),
            detail=text or reasoning or "Sin invocaciones de herramientas.",
        )

    status = "OK (Thinking)" if (test_mode == "text" and reasoning) else "OK"
    preview = text or (f"[Thinking] {reasoning}" if reasoning else "(vacío)")
    return TestCaseResult(
        mode=test_mode,
        ok=bool(text or reasoning),
        status=status if (text or reasoning) else "VACÍO",
        elapsed_s=elapsed,
        gen_tps=round(gen_tps, 2),
        prompt_tps=round(prompt_tps, 2),
        detail=preview,
    )


def run_test_suite(
    alias: str,
    config: AppConfig,
    console: Console,
    *,
    mode: str = "auto",
) -> int:
    """Run one or more capability tests for *alias* and display results."""
    detected: list[str] = []
    warning: str | None = None
    if mode == "auto":
        suite, detected, warning = detect_test_suite(
            alias, config.models_ini, hf_token=config.hf_token
        )
    elif mode == "all":
        suite = list(ALL_TEST_MODES)
    else:
        suite = [mode]

    if not console.json_mode:
        if warning:
            console.warn(warning)
        if mode == "auto":
            caps_str = ", ".join(detected) if detected else "Estándar"
            console.line(f"Capacidades detectadas para [{alias}]: {caps_str}")
            console.line(f"Tests a ejecutar: {', '.join(suite)}")

    results: list[TestCaseResult] = []
    for test_mode in suite:
        res = run_single_test(alias, config, test_mode)
        results.append(res)
        if not console.json_mode:
            console.line(f"\n=== [{alias}] Test: {test_mode.upper()} ===")
            if res.ok:
                console.ok(f"{res.status}: {res.detail}")
            else:
                console.error(f"{res.status}: {res.detail}")
            if test_mode != "embed":
                console.line(
                    f"Tiempo: {res.elapsed_s:.2f}s | Gen: {res.gen_tps:.1f} tok/s | "
                    f"Prompt: {res.prompt_tps:.1f} tok/s"
                )
            else:
                console.line(f"Tiempo: {res.elapsed_s:.2f}s")

    hw = detect_hardware(sys_platform=config.sys_platform)
    vram_summary = (
        f"{hw.vram_used_gb:.2f} / {hw.vram_total_gb:.2f} GiB"
        if hw.vram_used_gb is not None
        else (
            f"{hw.vram_total_gb:.2f} GiB ({'unificada' if hw.unified_memory else 'total'})"
            if hw.vram_total_gb > 0
            else "N/A"
        )
    )
    all_ok = all(r.ok for r in results)

    if console.json_mode:
        console.emit_json(
            {
                "alias": alias,
                "mode": mode,
                "detected_capabilities": detected,
                "ok": all_ok,
                "results": [r.to_dict() for r in results],
                "vram": vram_summary,
            }
        )
    else:
        console.line(f"\n--- Resumen [{alias}] ---")
        console.line(" | ".join(f"{r.mode}: {r.status}" for r in results))
        console.line(f"VRAM actual: {vram_summary}")

    return 0 if all_ok else 1
