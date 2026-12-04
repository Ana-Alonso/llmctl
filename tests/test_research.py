"""Offline tests for Deep Research capability gate, tool loop, multimodal inputs, and CLI."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from llmctl import chat, cli, history, research, tester
from llmctl.config import load_config
from llmctl.exporter import build_docx_bytes
from llmctl.presets import add_preset
from llmctl.ui import Console
from llmctl.web_search import FetchedPage, SearchProvider, SearchResult


def _make_config(tmp_path: Path) -> Any:
    cfg_file = tmp_path / "config.toml"
    ini_file = tmp_path / "models.ini"
    cfg_file.write_text(
        '[server]\napi_key = "secret-server-token"\n'
        '[search]\nprovider = "duckduckgo"\napi_key = "secret-search-token"\nresearch_rigor = 4\n',
        encoding="utf-8",
    )
    add_preset(
        ini_file,
        "text-only",
        "org/plain-model:Q4_K_M",
        extra_options={"ctx-size": "8192"},
    )
    add_preset(
        ini_file,
        "research-pro",
        "Qwen/Qwen3-VL-30B-Thinking-GGUF:Q4_K_M",
        extra_options={
            "mmproj": "/tmp/mmproj.gguf",
            "jinja": "true",
            "reasoning-format": "deepseek",
            "ctx-size": "32768",
        },
    )
    add_preset(
        ini_file,
        "local-custom",
        model_path="/tmp/custom.gguf",
        extra_options={"capabilities": "vision,tools,thinking", "ctx-size": "16384"},
    )
    return load_config(
        config_path=cfg_file,
        ini_override=ini_file,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )


def test_capability_gate_blocks_incomplete_model_and_allows_full_model(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)

    # Secrets must never leak in to_dict()
    d = cfg.to_dict()
    assert d["has_api_key"] is True
    assert d["has_search_api_key"] is True
    assert "secret-server-token" not in json.dumps(d)
    assert "secret-search-token" not in json.dumps(d)

    caps_plain = tester.inspect_model_capabilities("text-only", cfg, check_hf=False)
    assert caps_plain.deep_research_eligible is False
    assert set(caps_plain.missing) == {"vision", "tools", "thinking"}

    with pytest.raises(research.CapabilityGateError) as exc_info:
        research.ensure_deep_research_eligible("text-only", cfg, check_hf=False)
    assert "research-pro" in str(exc_info.value)

    # --ignore-capabilities overrides with warning
    _, warns = research.ensure_deep_research_eligible(
        "text-only", cfg, ignore_capabilities=True, check_hf=False
    )
    assert warns and "--ignore-capabilities" in warns[0]

    # Full preset passes
    caps_ok, warns_ok = research.ensure_deep_research_eligible("research-pro", cfg, check_hf=False)
    assert caps_ok.deep_research_eligible is True
    assert warns_ok == []

    # Explicit models.ini capabilities override passes
    caps_custom, _ = research.ensure_deep_research_eligible("local-custom", cfg, check_hf=False)
    assert caps_custom.deep_research_eligible is True

    # Live router sidecar mmproj + status.args --ctx-size upgrades vision & ctx_size
    caps_router = tester.inspect_model_capabilities(
        "text-only",
        cfg,
        check_hf=False,
        router_model_info={
            "id": "text-only",
            "architecture": {"input_modalities": ["text", "image"]},
            "sidecars": ["mmproj"],
            "status": {
                "value": "loaded",
                "args": ["llama-server", "--ctx-size", "65536"],
            },
            "context_length": 262144,
        },
    )
    assert caps_router.vision is True
    assert caps_router.router_status == "loaded"
    assert caps_router.ctx_size == 8192  # explicit preset ctx-size preserved

    add_preset(cfg.models_ini, "no-ctx-preset", "org/model:Q4_K_M")
    caps_ctx = tester.inspect_model_capabilities(
        "no-ctx-preset",
        cfg,
        check_hf=False,
        router_model_info={
            "id": "no-ctx-preset",
            "architecture": {"input_modalities": ["text", "audio"]},
            "status": {
                "value": "unloaded",
                "args": ["llama-server", "--ctx-size", "65536", "--n-cpu-moe", "32"],
            },
        },
    )
    assert caps_ctx.ctx_size == 65536
    assert caps_ctx.long_context is True
    assert caps_ctx.audio is True
    assert caps_ctx.is_moe is True
    assert caps_ctx.quant == "Q4_K_M"
    assert caps_ctx.router_status == "unloaded"

    add_preset(cfg.models_ini, "qwen3-coder-30b", "unsloth/Qwen3-Coder-30B-A3B-GGUF:UD-Q4_K_XL")
    caps_coder = tester.inspect_model_capabilities("qwen3-coder-30b", cfg, check_hf=False)
    assert caps_coder.code is True
    assert caps_coder.is_moe is True
    assert caps_coder.quant == "UD-Q4_K_XL"


def test_verify_and_link_citations_links_real_sources_and_drops_hallucinated() -> None:
    sources = [
        research.ResearchSource(
            cite_id="1",
            origin="scholarly",
            title="KV Quantization Study",
            url="https://doi.org/10.1000/kv2026",
            authors="A. Smith",
            year="2026",
            venue="ICML",
            doi="https://doi.org/10.1000/kv2026",
            rigor_tier="peer_reviewed",
            rigor_score=0.98,
        ),
        research.ResearchSource(
            cite_id="D1",
            origin="document",
            title="propuesta.docx",
        ),
    ]
    draft = (
        "<think>razonamiento interno</think>\n"
        "# Informe\n\n"
        "La cuantización reduce VRAM un 50% [1] según nuestro doc [D1] y algo inventado [99].\n\n"
        "```python\narr = [1, 99]\n```\n\n"
        "## Referencias\n- [1] https://fake-hallucinated.example\n"
    )
    verified = research.verify_and_link_citations(draft, sources)
    assert "<think>" not in verified
    assert "[[1]](https://doi.org/10.1000/kv2026)" in verified
    assert "[D1]" in verified
    assert "[99]" not in verified.split("```")[0]
    assert "arr = [1, 99]" in verified
    assert "fake-hallucinated.example" not in verified
    assert "KV Quantization Study" in verified
    assert "propuesta.docx" in verified


def test_citation_machine_gun_cap_and_style_polish_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_config(tmp_path)
    sources = [
        research.ResearchSource(
            cite_id=str(i),
            origin="scholarly",
            title=f"Paper {i}",
            url=f"https://doi.org/10.1000/p{i}",
            rigor_tier="peer_reviewed" if i <= 3 else "preprint",
            rigor_score=0.98 - (i * 0.03),
            cited_by_count=500 // i,
        )
        for i in range(1, 7)
    ]
    draft = (
        "# Calentamiento global\n\n"
        "Los forclimáticos alteran la próxima ciclo [1][2][3][4][5][6]. "
        "Además existen hallazgos agrupados [1, 2, 4, 5].\n"
    )
    verified = research.verify_and_link_citations(draft, sources)
    first_para = verified.split("## ")[0]
    # Machine-gun clusters of 6 or 4 citations must be capped to at most 3
    assert "[[1]](https://doi.org/10.1000/p1)" in first_para
    assert "[[6]](https://doi.org/10.1000/p6)" not in first_para
    assert "[[5]](https://doi.org/10.1000/p5)" not in first_para
    assert "500 citas" in verified
    assert "[Working paper / Preprint" in verified

    # Phase 4 polish pass: accepts clean editorial fix preserving citations
    long_draft = (
        "# Calentamiento global\n\n"
        + ("Los forclimáticos alteran la próxima ciclo en los océanos [1]. " * 6)
        + "El equilibrio radiativo depende de las emisiones globales [2].\n"
    )
    monkeypatch.setattr(
        research,
        "request_json",
        lambda *_a, **_k: {
            "choices": [
                {
                    "message": {
                        "content": long_draft.replace(
                            "forclimáticos", "forzamientos climáticos"
                        ).replace("la próxima ciclo", "el próximo ciclo")
                    }
                }
            ]
        },
    )
    polished = research.polish_report_markdown("research-pro", long_draft, sources, cfg)
    assert "forzamientos climáticos" in polished
    assert "el próximo ciclo" in polished
    assert "[1]" in polished and "[2]" in polished

    # Safety guard: if LLM truncates or strips citations, keep original draft intact
    monkeypatch.setattr(
        research,
        "request_json",
        lambda *_a, **_k: {"choices": [{"message": {"content": "Texto muy corto sin citas."}}]},
    )
    safe = research.polish_report_markdown("research-pro", long_draft, sources, cfg)
    assert safe == long_draft.strip()


def test_end_to_end_multimodal_deep_research_with_tool_calling_and_export(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _make_config(tmp_path)

    # Create real DOCX + PNG attachments
    docx_file = tmp_path / "propuesta.docx"
    docx_file.write_bytes(build_docx_bytes("# Propuesta Interna\n\nObjetivo: bajar VRAM a 8 GB."))
    img_file = tmp_path / "arquitectura.png"
    img_file.write_bytes(base64.b64decode(tester.make_red_png_b64()))

    saw_vision_payload = False
    call_counter = {"n": 0}

    def fake_request_json(url: str, **kwargs: Any) -> dict[str, Any]:
        nonlocal saw_vision_payload
        payload = kwargs.get("payload") or {}
        messages = payload.get("messages") or []
        tools = payload.get("tools")

        # Detect vision analysis call
        for m in messages:
            if isinstance(m.get("content"), list) and any(
                c.get("type") == "image_url" for c in m["content"] if isinstance(c, dict)
            ):
                saw_vision_payload = True
                return {
                    "choices": [
                        {"message": {"content": "Diagrama mostrando router + llama-server + GPU."}}
                    ]
                }

        # Stage 1 plan call
        if not tools and any(
            "arquitecto de Deep Research" in str(m.get("content")) for m in messages
        ):
            return {
                "choices": [
                    {
                        "message": {
                            "content": "<think>planificando</think>"
                            + json.dumps(
                                {
                                    "title": "Estudio KV-Cache 2026",
                                    "objective": "Evaluar técnicas académicas de compresión KV.",
                                    "sections": ["Resumen", "Evidencia científica", "Conclusiones"],
                                    "queries": ["kv cache quantization llm"],
                                }
                            )
                        }
                    }
                ]
            }

        # Stage 2 agentic tool-calling turns (include malformed + valid + finish)
        if tools:
            call_counter["n"] += 1
            if call_counter["n"] == 1:
                return {
                    "choices": [
                        {
                            "message": {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "tc1",
                                        "type": "function",
                                        "function": {
                                            "name": "web_search",
                                            "arguments": '{"query": "kv cache quantization"}',
                                        },
                                    },
                                    {
                                        "id": "tc_bad",
                                        "type": "function",
                                        "function": {
                                            "name": "read_webpage",
                                            "arguments": "{malformed json",
                                        },
                                    },
                                ],
                            }
                        }
                    ]
                }
            if call_counter["n"] == 2:
                return {
                    "choices": [
                        {
                            "message": {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "tc2",
                                        "type": "function",
                                        "function": {
                                            "name": "read_webpage",
                                            "arguments": '{"url": "https://mit.edu/kv-paper"}',
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            return {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "tc3",
                                    "type": "function",
                                    "function": {
                                        "name": "finish_research",
                                        "arguments": '{"summary": "complete"}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            }

        # Fallback non-stream synthesis
        return {
            "choices": [
                {
                    "message": {
                        "content": (
                            "# Estudio KV-Cache 2026\n\n"
                            "La literatura demuestra mejoras [1] alineadas con [D1] y [I1].\n"
                        )
                    }
                }
            ]
        }

    def fake_stream_sse(*_args: Any, **_kwargs: Any):
        yield {"choices": [{"delta": {"reasoning_content": "Sintetizando..."}}]}
        yield {"choices": [{"delta": {"content": "# Estudio KV-Cache 2026\n\n"}}]}
        yield {
            "choices": [
                {
                    "delta": {
                        "content": (
                            "Los resultados de MIT [1] confirman [D1] y el diagrama [I1].\n"
                        )
                    }
                }
            ]
        }

    class _FakeWebProvider(SearchProvider):
        name = "fakeweb"

        def search(self, query: str, *, max_results: int = 8) -> list[SearchResult]:
            return [
                SearchResult("Reddit Noise", "https://reddit.com/r/llm/1", "unverified"),
                SearchResult("MIT KV Paper", "https://mit.edu/kv-paper", "Empirical KV results"),
            ]

    class _FakeScholarProvider(SearchProvider):
        name = "openalex"

        def search(self, query: str, *, max_results: int = 8) -> list[SearchResult]:
            return [
                SearchResult(
                    "Peer-Reviewed KV Study",
                    "https://doi.org/10.1000/kv2026",
                    "Rigorous benchmark",
                    full_text="Full abstract showing 4-bit KV preserves 99.2% accuracy.",
                    provider="openalex",
                    authors="Dr. Ada",
                    year="2026",
                    venue="NeurIPS",
                    doi="https://doi.org/10.1000/kv2026",
                )
            ]

    monkeypatch.setattr(research, "request_json", fake_request_json)
    monkeypatch.setattr(research, "stream_sse_json", fake_stream_sse)
    monkeypatch.setattr(
        research,
        "fetch_and_extract_page",
        lambda u, **_k: FetchedPage(
            url=u,
            title="MIT KV Paper",
            text="MIT empirical analysis of q8_0 and q4_0 KV cache.",
            word_count=9,
            rigor_tier="institutional",
            rigor_score=0.92,
        ),
    )

    events: list[str] = []
    report = research.run_deep_research(
        "research-pro",
        "Evalúa nuestra propuesta frente a la literatura académica",
        cfg,
        attachments=research.load_attachments([docx_file], [img_file]),
        depth="quick",
        rigor_level=5,
        provider_override=_FakeWebProvider(),
        scholarly_providers=[_FakeScholarProvider()],
        check_hf=False,
        stream=True,
        on_event=lambda ev: events.append(ev.stage),
    )

    assert saw_vision_payload is True
    assert "done" in events
    assert report.history_id is not None
    # Reddit must be filtered out at rigor 5
    assert all("reddit.com" not in s.url for s in report.sources)
    assert "[[1]](" in report.markdown
    assert "[D1]" in report.markdown
    assert "[I1]" in report.markdown
    assert "propuesta.docx" in report.markdown

    # CLI history list/show/export (ensure consistent DB path across Linux/macOS/Windows)
    db_file = history.history_db_path(cfg)
    monkeypatch.setattr(history, "history_db_path", lambda _cfg: db_file)
    out_docx = tmp_path / "reexport.docx"
    rc_list = cli.main(
        [
            "--config",
            str(cfg.config_file),
            "--ini",
            str(cfg.models_ini),
            "--json",
            "research",
            "--list",
        ]
    )
    assert rc_list == 0
    rc_show = cli.main(
        [
            "--config",
            str(cfg.config_file),
            "--ini",
            str(cfg.models_ini),
            "research",
            "--show",
            str(report.history_id),
        ]
    )
    assert rc_show == 0
    rc = cli.main(
        [
            "--config",
            str(cfg.config_file),
            "--ini",
            str(cfg.models_ini),
            "research",
            "--export",
            str(report.history_id),
            str(out_docx),
        ]
    )
    assert rc == 0
    assert out_docx.is_file()
    assert out_docx.read_bytes()[:2] == b"PK"

    # Saved report exists in SQLite
    saved = history.get_research_report(cfg, report.history_id)
    assert saved is not None
    assert saved.rigor_level == 5


def test_local_only_research_and_chat_repl_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _make_config(tmp_path)
    md_doc = tmp_path / "draft.md"
    md_doc.write_text("# Borrador\n\nHipótesis inicial de arquitectura.", encoding="utf-8")

    monkeypatch.setattr(
        research,
        "request_json",
        lambda *_a, **_k: {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "title": "Análisis Local",
                                "objective": "Revisar borrador",
                                "sections": ["Resumen"],
                                "queries": [],
                            }
                        )
                    }
                }
            ]
        },
    )
    monkeypatch.setattr(
        research,
        "stream_sse_json",
        lambda *_a, **_k: iter(
            [{"choices": [{"delta": {"content": "# Análisis Local\n\nBasado en [D1].\n"}}]}]
        ),
    )

    out_md = tmp_path / "local.md"
    out_docx = tmp_path / "local.docx"
    console = Console(color_mode="never", assume_yes=True)
    rep = research.run_research_cli(
        "research-pro",
        "",
        cfg,
        console,
        files=[md_doc],
        local_only=True,
        out_md=out_md,
        out_docx=out_docx,
        check_hf=False,
    )
    assert rep is not None
    assert out_md.is_file()
    assert out_docx.is_file()

    # Chat REPL: /save .docx works
    chat_docx = tmp_path / "transcript.docx"
    exported = chat.export_transcript_markdown(
        "research-pro",
        [{"role": "user", "content": "Hola"}, {"role": "assistant", "content": "Respuesta"}],
        chat_docx,
    )
    assert exported.is_file()
    assert exported.read_bytes()[:2] == b"PK"
