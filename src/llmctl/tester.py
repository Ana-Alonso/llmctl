"""Model capability detection and live benchmark/smoke test runner."""

from __future__ import annotations

import base64
import re
import struct
import time
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.gguf import GgufError, parse_gguf_header, resolve_preset_gguf
from llmctl.hardware import detect_hardware
from llmctl.http_client import HttpError, request_json
from llmctl.i18n import tr
from llmctl.presets import Preset, get_preset, list_presets
from llmctl.ui import Console

ALL_TEST_MODES = ("text", "vision", "tools", "embed", "fim")

_TOOLS_MODEL_HINTS = (
    "tool",
    "function-calling",
    "function_calling",
    "agent",
    "qwen3",
    "qwen2.5",
    "qwen-2.5",
    "gemma-3",
    "gemma3",
    "gemma-4",
    "gemma4",
    "llama-3",
    "llama3",
    "mistral",
    "ministral",
    "glm-4",
    "glm4",
    "deepseek",
    "kimi",
    "command-r",
    "hermes",
    "nemotron",
    "gpt-oss",
)

_THINKING_MODEL_HINTS = (
    "thinking",
    "reasoning",
    "deepseek-r1",
    "qwq",
    "qwen3",
    "qwen-3",
    "magistral",
    "kimi-vl-a3b-thinking",
    "kimi-k2-thinking",
    "glm-4.5",
    "glm-4.6",
    "nemotron",
    "gpt-oss",
    "o1",
    "o3",
    "r1-",
    "-r1",
    "gemma-4",
    "gemma4",
)


_CODE_MODEL_HINTS = (
    "coder",
    "codestral",
    "devstral",
    "starcoder",
    "codeqwen",
    "codellama",
    "code-llama",
    "qwen-coder",
)

_EMBED_MODEL_HINTS = (
    "embed",
    "bge-",
    "e5-",
    "nomic-embed",
    "rerank",
)

_AUDIO_MODEL_HINTS = (
    "omni",
    "-audio",
    "whisper",
)

_MOE_NAME_RE = re.compile(r"(?:^|[-_])(?:a\d+b|\d+x\d+b|moe)(?:$|[-_.])", re.I)
_QUANT_LABEL_RE = re.compile(
    r"(?:^|[:/._-])((?:UD-)?(?:I?Q[1-8]_[01KMNLXS]+(?:_[A-Z0-9]+)?|BF16|F16|F32|MXFP4_MOE))"
    r"(?:$|[._-])",
    re.I,
)


@dataclass
class ModelCapabilities:
    """Detected capabilities of a model preset for Deep Research gating and UI badges."""

    alias: str
    vision: bool
    tools: bool
    thinking: bool
    audio: bool = False
    code: bool = False
    embed: bool = False
    is_moe: bool = False
    quant: str = ""
    ctx_size: int | None = None
    router_status: str = ""
    evidence: dict[str, str] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def long_context(self) -> bool:
        return bool(self.ctx_size is not None and self.ctx_size >= 32768)

    @property
    def deep_research_eligible(self) -> bool:
        return self.vision and self.tools and self.thinking

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["long_context"] = self.long_context
        data["deep_research_eligible"] = self.deep_research_eligible
        return data


def _parse_explicit_capabilities(preset: Preset) -> set[str]:
    raw = str(preset.options.get("capabilities") or "").strip().lower()
    if not raw:
        return set()
    tokens = [tok.strip() for tok in raw.replace(";", ",").split(",") if tok.strip()]
    normalized: set[str] = set()
    for tok in tokens:
        if tok in {"vision", "vlm", "multimodal", "image"}:
            normalized.add("vision")
        elif tok in {"tools", "tool", "function-calling", "functions"}:
            normalized.add("tools")
        elif tok in {"thinking", "reasoning", "think"}:
            normalized.add("thinking")
        elif tok in {"audio", "speech", "omni"}:
            normalized.add("audio")
        elif tok in {"code", "coder", "fim"}:
            normalized.add("code")
        elif tok in {"embed", "embeddings"}:
            normalized.add("embed")
    return normalized


def _fetch_router_models_map(
    config: AppConfig, *, timeout: float = 1.5
) -> dict[str, dict[str, Any]]:
    """Fetch live router `/models` (fallback `/v1/models`) keyed by id and aliases."""
    data: Any = None
    for url in (config.router_models_url, config.models_url):
        try:
            data = request_json(url, token=config.api_key, timeout=timeout)
            if isinstance(data, dict) and isinstance(data.get("data"), list):
                break
        except (HttpError, ValueError):
            continue
    items = data.get("data", []) if isinstance(data, dict) else []
    mapping: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if mid:
            mapping[mid] = item
            mapping.setdefault(mid.lower(), item)
        aliases = item.get("aliases")
        if isinstance(aliases, list):
            for al in aliases:
                al_str = str(al or "").strip()
                if al_str:
                    mapping.setdefault(al_str, item)
                    mapping.setdefault(al_str.lower(), item)
    return mapping


def inspect_model_capabilities(
    alias: str,
    config: AppConfig,
    *,
    check_hf: bool = True,
    router_model_info: dict[str, Any] | None = None,
) -> ModelCapabilities:
    """Inspect whether *alias* satisfies Deep Research requirements (vision + tools + thinking)."""
    preset = get_preset(config.models_ini, alias)
    if preset is None:
        return ModelCapabilities(
            alias=alias,
            vision=False,
            tools=False,
            thinking=False,
            missing=["vision", "tools", "thinking"],
            notes=[
                tr(
                    "El preset [{alias}] no existe en models.ini.",
                    "Preset [{alias}] not found in models.ini.",
                    alias=alias,
                )
            ],
        )

    explicit = _parse_explicit_capabilities(preset)
    evidence: dict[str, str] = {}
    notes: list[str] = []

    vision = False
    tools = False
    thinking = False
    audio = "audio" in explicit
    code = "code" in explicit
    embed = "embed" in explicit
    is_moe = bool(preset.options.get("n-cpu-moe") or preset.options.get("cpu-moe"))
    quant = ""
    ctx_size: int | None = None
    router_status = ""

    raw_ctx = str(preset.options.get("ctx-size") or "").strip()
    if raw_ctx.isdigit():
        ctx_size = int(raw_ctx)

    # 1. Explicit models.ini overrides (`capabilities = vision,tools,thinking`)
    if "vision" in explicit:
        vision = True
        evidence["vision"] = "models.ini (capabilities)"
    if "tools" in explicit:
        tools = True
        evidence["tools"] = "models.ini (capabilities)"
    if "thinking" in explicit:
        thinking = True
        evidence["thinking"] = "models.ini (capabilities)"

    # 2. Direct llama-server preset flags in models.ini + live router sidecars
    if preset.has_vision_config and not vision:
        vision = True
        evidence["vision"] = "models.ini (mmproj)"

    if isinstance(router_model_info, dict):
        arch = router_model_info.get("architecture") or {}
        modalities = (
            [str(m).lower() for m in arch.get("input_modalities", [])]
            if isinstance(arch, dict)
            else []
        )
        sidecars = [str(s).lower() for s in router_model_info.get("sidecars", [])]
        if ("image" in modalities or any("mmproj" in s for s in sidecars)) and not vision:
            vision = True
            evidence["vision"] = "llama-server (mmproj sidecar)"
        if "audio" in modalities:
            audio = True
            evidence["audio"] = "llama-server (modalities)"
        status_obj = router_model_info.get("status")
        if isinstance(status_obj, dict):
            router_status = str(status_obj.get("value") or "").strip().lower()
            args_list = status_obj.get("args")
            if isinstance(args_list, list):
                for idx, tok in enumerate(args_list):
                    if tok == "--n-cpu-moe" or tok == "--cpu-moe":
                        is_moe = True
                    if ctx_size is None and tok == "--ctx-size" and idx + 1 < len(args_list):
                        nxt = str(args_list[idx + 1]).strip()
                        if nxt.isdigit():
                            ctx_size = int(nxt)
        elif isinstance(status_obj, str):
            router_status = status_obj.strip().lower()
        if ctx_size is None:
            raw_rctx = router_model_info.get("context_length")
            if isinstance(raw_rctx, int) and raw_rctx > 0:
                ctx_size = raw_rctx

    jinja_opt = str(preset.options.get("jinja") or "").strip().lower()
    if jinja_opt in {"1", "true", "yes", "on"} and not tools:
        tools = True
        evidence["tools"] = "models.ini (jinja=true)"

    reasoning_fmt = str(preset.options.get("reasoning-format") or "").strip().lower()
    reasoning_budget = str(preset.options.get("reasoning-budget") or "").strip().lower()
    if reasoning_budget == "0" or reasoning_fmt == "none":
        if "thinking" not in explicit:
            thinking = False
            notes.append(
                tr(
                    "El razonamiento está desactivado en models.ini (reasoning-budget=0 / none).",
                    "Reasoning is disabled in models.ini (reasoning-budget=0 / none).",
                )
            )
    elif reasoning_fmt and not thinking:
        thinking = True
        evidence["thinking"] = f"models.ini (reasoning-format={reasoning_fmt})"

    # 3. Local cached GGUF header inspection (chat template markers + context length)
    gguf_path = resolve_preset_gguf(preset, config.hf_cache)
    if gguf_path is not None:
        try:
            ginfo = parse_gguf_header(gguf_path)
            if ctx_size is None and ginfo.context_length > 0:
                ctx_size = ginfo.context_length
            if ginfo.is_moe:
                is_moe = True
            if ginfo.quantization and ginfo.quantization != "unknown":
                quant = ginfo.quantization
            if ginfo.supports_tools_template and not tools:
                tools = True
                evidence["tools"] = "GGUF chat_template"
            if (
                ginfo.supports_thinking_template
                and not thinking
                and reasoning_budget != "0"
                and reasoning_fmt != "none"
            ):
                thinking = True
                evidence["thinking"] = "GGUF chat_template"
        except (GgufError, OSError):
            pass

    # 4. Name/repo heuristics (always offline-safe)
    blob_parts = [
        preset.name.lower(),
        preset.repo_id.lower(),
        preset.hf_file.lower(),
        Path(preset.model_path).name.lower() if preset.model_path else "",
    ]
    hf_vision_hint = False
    if check_hf and preset.repo_id:
        try:
            meta = request_json(
                f"https://huggingface.co/api/models/{preset.repo_id}",
                token=config.hf_token,
                timeout=8.0,
            )
            if isinstance(meta, dict):
                pipeline = str(meta.get("pipeline_tag") or "").lower()
                raw_tags = [str(t).lower() for t in meta.get("tags", [])]
                blob_parts.extend([pipeline, *raw_tags])
                if pipeline == "image-text-to-text" or any(
                    k in " ".join(raw_tags) for k in ("vision", "multimodal", "vlm")
                ):
                    hf_vision_hint = True
        except HttpError:
            pass

    blob = " ".join(p for p in blob_parts if p)
    if any(k in blob for k in ("-vl-", "vlm", "vision", "multimodal")) and not vision:
        hf_vision_hint = True

    if hf_vision_hint and not vision:
        notes.append(
            tr(
                "El modelo parece multimodal, pero falta `mmproj` o `mmproj-url` en models.ini.",
                "Model looks multimodal, but `mmproj` or `mmproj-url` is missing in models.ini.",
            )
        )

    if not tools and any(hint in blob for hint in _TOOLS_MODEL_HINTS):
        tools = True
        evidence["tools"] = "model metadata"

    if (
        not thinking
        and reasoning_budget != "0"
        and reasoning_fmt != "none"
        and any(hint in blob for hint in _THINKING_MODEL_HINTS)
    ):
        thinking = True
        evidence["thinking"] = "model metadata"

    if not code and any(hint in blob for hint in _CODE_MODEL_HINTS):
        code = True
    if not embed and any(hint in blob for hint in _EMBED_MODEL_HINTS):
        embed = True
    if not audio and any(hint in blob for hint in _AUDIO_MODEL_HINTS):
        audio = True
    if not is_moe and _MOE_NAME_RE.search(blob):
        is_moe = True
    if not quant:
        for cand in (preset.hf_repo, preset.hf_file, preset.model_path, preset.name):
            qm = _QUANT_LABEL_RE.search(cand)
            if qm:
                quant = qm.group(1).upper()
                break

    if vision and tools and thinking and ctx_size is not None and ctx_size < 16384:
        notes.append(
            tr(
                "Contexto configurado ({ctx}) por debajo de 16k: se recomienda >= 16k "
                "para Deep Research.",
                "Configured context ({ctx}) is below 16k: >= 16k is recommended for Deep Research.",
                ctx=ctx_size,
            )
        )

    missing = [
        cap for cap, ok in (("vision", vision), ("tools", tools), ("thinking", thinking)) if not ok
    ]
    return ModelCapabilities(
        alias=alias,
        vision=vision,
        tools=tools,
        thinking=thinking,
        audio=audio,
        code=code,
        embed=embed,
        is_moe=is_moe,
        quant=quant,
        ctx_size=ctx_size,
        router_status=router_status,
        evidence=evidence,
        missing=missing,
        notes=notes,
    )


def list_deep_research_models(
    config: AppConfig,
    *,
    check_hf: bool = False,
    check_router: bool = False,
) -> list[ModelCapabilities]:
    """Inspect all presets in models.ini and return their Deep Research capability profiles."""
    router_map = _fetch_router_models_map(config) if check_router else {}
    return [
        inspect_model_capabilities(
            p.name,
            config,
            check_hf=check_hf,
            router_model_info=(
                router_map.get(p.name)
                or router_map.get(p.name.lower())
                or (router_map.get(p.hf_repo) if p.hf_repo else None)
            ),
        )
        for p in list_presets(config.models_ini)
    ]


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
    from llmctl.nodes import resolve_inference_target

    infer_cfg, infer_model, infer_node = resolve_inference_target(config, alias)
    detected: list[str] = []
    warning: str | None = None
    if mode == "auto":
        if infer_node is not None:
            suite, detected, warning = ["text", "tools"], ["remote-node"], None
        else:
            suite, detected, warning = detect_test_suite(
                infer_model, config.models_ini, hf_token=config.hf_token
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
        res = run_single_test(infer_model, infer_cfg, test_mode)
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
