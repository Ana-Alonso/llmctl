"""Comparative model benchmark (`llmctl bench`) measuring TTFT and tokens/s."""

from __future__ import annotations

import statistics
import time
from dataclasses import asdict, dataclass
from typing import Any

from llmctl.config import AppConfig
from llmctl.hardware import detect_hardware
from llmctl.http_client import HttpError, stream_sse_json
from llmctl.ui import Console

DEFAULT_BENCH_PROMPT = (
    "Escribe una función en Python que implemente búsqueda binaria y explica brevemente "
    "su complejidad temporal."
)


@dataclass
class BenchResult:
    """Aggregated benchmark metrics for a single model alias."""

    alias: str
    ok: bool
    runs: int
    ttft_s: float
    elapsed_s: float
    prompt_tps: float
    gen_tps: float
    tokens_generated: int
    vram_used_gb: float | None = None
    error: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _run_single_bench(
    alias: str,
    config: AppConfig,
    *,
    prompt: str,
    max_tokens: int,
) -> tuple[float, float, float, float, int]:
    """Return (ttft_s, elapsed_s, prompt_tps, gen_tps, generated_tokens)."""
    payload: dict[str, Any] = {
        "model": alias,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.1,
        "stream": True,
    }
    t0 = time.monotonic()
    ttft: float | None = None
    gen_chunks = 0
    prompt_tps = 0.0
    gen_tps = 0.0
    predicted_n = 0

    for chunk in stream_sse_json(
        config.chat_completions_url,
        payload=payload,
        token=config.api_key,
        timeout=300.0,
    ):
        timings = chunk.get("timings")
        if isinstance(timings, dict):
            prompt_tps = float(timings.get("prompt_per_second") or prompt_tps)
            gen_tps = float(timings.get("predicted_per_second") or gen_tps)
            predicted_n = int(timings.get("predicted_n") or predicted_n)

        choices = chunk.get("choices")
        if isinstance(choices, list) and choices:
            delta = choices[0].get("delta")
            if isinstance(delta, dict) and (delta.get("content") or delta.get("reasoning_content")):
                if ttft is None:
                    ttft = time.monotonic() - t0
                gen_chunks += 1

    elapsed = max(0.001, time.monotonic() - t0)
    final_ttft = elapsed if ttft is None else ttft
    tokens = predicted_n if predicted_n > 0 else gen_chunks
    if gen_tps <= 0 and tokens > 0:
        gen_window = max(0.001, elapsed - final_ttft)
        gen_tps = tokens / gen_window
    return final_ttft, elapsed, prompt_tps, gen_tps, tokens


def benchmark_alias(
    alias: str,
    config: AppConfig,
    *,
    runs: int = 1,
    max_tokens: int = 128,
    prompt: str = DEFAULT_BENCH_PROMPT,
) -> BenchResult:
    """Run *runs* streaming iterations for *alias* and return median metrics."""
    ttfts: list[float] = []
    elapseds: list[float] = []
    prompt_rates: list[float] = []
    gen_rates: list[float] = []
    token_counts: list[int] = []

    for _ in range(max(1, runs)):
        try:
            ttft, elapsed, p_tps, g_tps, n_tok = _run_single_bench(
                alias, config, prompt=prompt, max_tokens=max_tokens
            )
        except HttpError as exc:
            return BenchResult(
                alias=alias,
                ok=False,
                runs=runs,
                ttft_s=0.0,
                elapsed_s=0.0,
                prompt_tps=0.0,
                gen_tps=0.0,
                tokens_generated=0,
                error=str(exc),
            )
        ttfts.append(ttft)
        elapseds.append(elapsed)
        prompt_rates.append(p_tps)
        gen_rates.append(g_tps)
        token_counts.append(n_tok)

    hw = detect_hardware(sys_platform=config.sys_platform)
    return BenchResult(
        alias=alias,
        ok=True,
        runs=len(ttfts),
        ttft_s=round(statistics.median(ttfts), 3),
        elapsed_s=round(statistics.median(elapseds), 3),
        prompt_tps=round(statistics.median(prompt_rates), 2),
        gen_tps=round(statistics.median(gen_rates), 2),
        tokens_generated=int(statistics.median(token_counts)),
        vram_used_gb=hw.vram_used_gb,
    )


def run_benchmark(
    aliases: list[str],
    config: AppConfig,
    console: Console,
    *,
    runs: int = 1,
    max_tokens: int = 128,
    prompt: str = DEFAULT_BENCH_PROMPT,
) -> int:
    """Benchmark one or more aliases and print a comparison table or JSON."""
    results: list[BenchResult] = []
    for alias in aliases:
        if not console.json_mode:
            console.info(f"Midendo [{alias}] ({runs} ejecución/es, max_tokens={max_tokens})...")
        results.append(
            benchmark_alias(alias, config, runs=runs, max_tokens=max_tokens, prompt=prompt)
        )

    all_ok = all(r.ok for r in results)
    if console.json_mode:
        console.emit_json(
            {
                "ok": all_ok,
                "runs": runs,
                "max_tokens": max_tokens,
                "results": [r.to_dict() for r in results],
            }
        )
        return 0 if all_ok else 1

    console.line("")
    console.header("Comparativa de rendimiento (mediana)")
    rows: list[list[str]] = []
    for r in results:
        if not r.ok:
            rows.append([r.alias, "ERROR", "-", "-", "-", r.error[:40]])
            continue
        vram_str = f"{r.vram_used_gb:.2f} GiB" if r.vram_used_gb is not None else "N/A"
        rows.append(
            [
                r.alias,
                f"{r.ttft_s:.2f}s",
                f"{r.prompt_tps:.1f} tok/s",
                f"{r.gen_tps:.1f} tok/s",
                f"{r.elapsed_s:.2f}s",
                vram_str,
            ]
        )
    console.print_table(["ALIAS", "TTFT", "PROMPT", "GEN", "TOTAL", "VRAM"], rows)
    return 0 if all_ok else 1
