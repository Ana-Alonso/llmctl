"""Interactive and piped terminal chat client with SSE streaming for llama-server."""

from __future__ import annotations

import sys
from typing import Any

from llmctl.config import AppConfig
from llmctl.http_client import HttpError, request_json, stream_sse_json
from llmctl.ui import Console


def _send_turn(
    alias: str,
    messages: list[dict[str, str]],
    config: AppConfig,
    console: Console,
    *,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    stream: bool = True,
) -> tuple[str, str] | None:
    """Send one chat turn and print streaming (or complete) output; return (content, reasoning)."""
    payload: dict[str, Any] = {
        "model": alias,
        "messages": messages,
        "temperature": temperature,
        "stream": stream and (not console.json_mode),
    }
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    if not payload["stream"]:
        try:
            data = request_json(
                config.chat_completions_url,
                method="POST",
                payload=payload,
                token=config.api_key,
                timeout=300.0,
            )
        except HttpError as exc:
            console.error(str(exc))
            return None
        choices = data.get("choices") if isinstance(data, dict) else None
        msg = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
        content = str(msg.get("content") or "")
        reasoning = str(msg.get("reasoning_content") or "")
        if console.json_mode:
            console.emit_json(
                {
                    "model": alias,
                    "content": content,
                    "reasoning_content": reasoning,
                    "timings": data.get("timings", {}) if isinstance(data, dict) else {},
                }
            )
        else:
            if reasoning.strip():
                console.line(console.dim(f"[Thinking]\n{reasoning.strip()}\n"))
            console.line(content)
        return content, reasoning

    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    in_thinking = False
    try:
        for chunk in stream_sse_json(
            config.chat_completions_url,
            payload=payload,
            token=config.api_key,
            timeout=300.0,
        ):
            choices = chunk.get("choices")
            if not isinstance(choices, list) or not choices:
                continue
            delta = choices[0].get("delta")
            if not isinstance(delta, dict):
                continue

            r_tok = delta.get("reasoning_content")
            if isinstance(r_tok, str) and r_tok:
                if not in_thinking:
                    console.stdout.write(console.dim("[Thinking] "))
                    in_thinking = True
                reasoning_parts.append(r_tok)
                console.stdout.write(console.dim(r_tok))
                console.stdout.flush()

            c_tok = delta.get("content")
            if isinstance(c_tok, str) and c_tok:
                if in_thinking:
                    console.stdout.write("\n\n")
                    in_thinking = False
                content_parts.append(c_tok)
                console.stdout.write(c_tok)
                console.stdout.flush()
    except HttpError as exc:
        console.error(str(exc))
        return None
    except KeyboardInterrupt:
        console.stdout.write("\n")
        console.stdout.flush()
        return "".join(content_parts), "".join(reasoning_parts)

    console.stdout.write("\n")
    console.stdout.flush()
    return "".join(content_parts), "".join(reasoning_parts)


def run_chat(
    alias: str,
    config: AppConfig,
    console: Console,
    *,
    prompt: str = "",
    system_prompt: str = "",
    temperature: float = 0.7,
    max_tokens: int | None = None,
    stream: bool = True,
    stdin_text: str | None = None,
) -> int:
    """Run one-shot (prompt/pipe) or interactive multi-turn chat against *alias*."""
    piped = stdin_text
    if piped is None and not console.is_interactive():
        try:
            piped = sys.stdin.read()
        except OSError:
            piped = ""

    messages: list[dict[str, str]] = []
    if system_prompt.strip():
        messages.append({"role": "system", "content": system_prompt.strip()})

    # One-shot mode: prompt argument and/or piped stdin
    if prompt.strip() or (piped is not None and piped.strip()):
        parts: list[str] = []
        if prompt.strip():
            parts.append(prompt.strip())
        if piped and piped.strip():
            parts.append(f"```\n{piped.rstrip()}\n```")
        messages.append({"role": "user", "content": "\n\n".join(parts)})
        result = _send_turn(
            alias,
            messages,
            config,
            console,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
        )
        return 0 if result is not None else 1

    if not console.is_interactive():
        console.error("Proporciona un prompt o entrada por pipe cuando no haya TTY.")
        return 1

    console.header(f"Chat con [{alias}] ({config.api_root})")
    console.info("Comandos: /clear (reiniciar historial), /system <texto>, /exit")

    while True:
        try:
            user_input = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            console.line("")
            return 0

        if not user_input:
            continue
        if user_input in {"/exit", "/quit", ":q"}:
            return 0
        if user_input == "/clear":
            messages = [m for m in messages if m["role"] == "system"]
            console.info("Historial limpiado.")
            continue
        if user_input.startswith("/system "):
            new_sys = user_input[len("/system ") :].strip()
            messages = [m for m in messages if m["role"] != "system"]
            if new_sys:
                messages.insert(0, {"role": "system", "content": new_sys})
            console.info("Prompt de sistema actualizado.")
            continue

        messages.append({"role": "user", "content": user_input})
        result = _send_turn(
            alias,
            messages,
            config,
            console,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
        )
        if result is None:
            messages.pop()
            continue
        content, _ = result
        if content:
            messages.append({"role": "assistant", "content": content})
