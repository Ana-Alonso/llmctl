"""Natural-language shell command assistant (`llmctl cmd`) powered by your local llama-server."""

from __future__ import annotations

import os
import re
import subprocess

from llmctl.config import AppConfig
from llmctl.http_client import HttpError, request_json
from llmctl.i18n import tr
from llmctl.ui import Console

_CODE_BLOCK_RE = re.compile(r"```(?:[a-zA-Z0-9_-]*)\n(.*?)```", re.DOTALL)


def detect_shell_context(sys_platform: str) -> tuple[str, str]:
    """Return `(os_label, shell_name)` for tailoring generated commands."""
    if sys_platform == "win32":
        return "Windows", "PowerShell"
    os_lbl = "macOS" if sys_platform == "darwin" else "Linux"
    shell_env = os.environ.get("SHELL", "").lower()
    for cand in ("zsh", "fish", "bash"):
        if cand in shell_env:
            return os_lbl, cand
    return os_lbl, "sh"


def extract_shell_command(raw_response: str) -> str:
    """Extract a clean single command string from an LLM response (fenced or plain)."""
    text = raw_response.strip()
    match = _CODE_BLOCK_RE.search(text)
    if match:
        text = match.group(1).strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    first = lines[0]
    if first.startswith("$ "):
        first = first[2:].strip()
    return first


def run_shell_cmd_assistant(
    alias: str,
    task: str,
    config: AppConfig,
    console: Console,
    *,
    execute: bool = False,
    explain: bool = False,
) -> int:
    """Translate a natural-language task into an OS/shell command with safe confirmation."""
    clean_task = task.strip()
    if not clean_task:
        console.error(
            tr(
                'Indica la tarea. Ejemplo: llmctl cmd "buscar archivos >100MB"',
                'Provide a task. Example: llmctl cmd "find files larger than 100MB"',
            )
        )
        return 1

    from llmctl.nodes import resolve_inference_target

    infer_cfg, infer_model, _ = resolve_inference_target(config, alias)
    os_lbl, shell_name = detect_shell_context(config.sys_platform)
    system_msg = (
        f"You are a concise {os_lbl} {shell_name} CLI expert. "
        "Reply ONLY with the exact single shell command to accomplish the user's task. "
        "No markdown prose, no explanations unless asked, no leading '$ '."
    )
    payload = {
        "model": infer_model,
        "messages": [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": clean_task},
        ],
        "temperature": 0.1,
        "max_tokens": 256,
        "stream": False,
    }

    try:
        with console.spinner(
            tr(
                "Generando comando ({sh}) con [{alias}]...",
                "Generating {sh} command with [{alias}]...",
                sh=shell_name,
                alias=alias,
            )
        ):
            data = request_json(
                infer_cfg.chat_completions_url,
                method="POST",
                payload=payload,
                token=infer_cfg.api_key,
                timeout=120.0,
            )
    except HttpError as exc:
        console.error(str(exc))
        return 1

    choices = data.get("choices") if isinstance(data, dict) else None
    msg = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
    raw = str(msg.get("content") or "")
    command = extract_shell_command(raw)
    if not command:
        console.error(
            tr(
                "El modelo no devolvió ningún comando ejecutable.",
                "Model returned an empty command.",
            )
        )
        return 1

    explanation = ""
    if explain:
        try:
            exp_data = request_json(
                config.chat_completions_url,
                method="POST",
                payload={
                    "model": alias,
                    "messages": [
                        {
                            "role": "user",
                            "content": f"Briefly explain what this {shell_name} command does "
                            f"and flag any destructive effect: `{command}`",
                        }
                    ],
                    "temperature": 0.2,
                    "max_tokens": 256,
                    "stream": False,
                },
                token=config.api_key,
                timeout=120.0,
            )
            exp_choices = exp_data.get("choices") if isinstance(exp_data, dict) else None
            if isinstance(exp_choices, list) and exp_choices:
                explanation = str(exp_choices[0].get("message", {}).get("content") or "").strip()
        except HttpError:
            explanation = ""

    if console.json_mode:
        console.emit_json(
            {
                "alias": alias,
                "os": os_lbl,
                "shell": shell_name,
                "command": command,
                "explanation": explanation,
                "executed": False,
            }
        )
        return 0

    console.line(console.bold(console.cyan(command)))
    if explanation:
        console.line("")
        console.line(console.dim(explanation))

    should_run = False
    if execute:
        should_run = console.assume_yes or console.confirm(
            tr("¿Ejecutar este comando ahora?", "Execute this command now?"),
            default=False,
        )
    elif console.is_interactive():
        should_run = console.confirm(
            tr("¿Ejecutar este comando ahora?", "Execute this command now?"),
            default=False,
        )

    if not should_run:
        return 0

    runner = (
        ["powershell", "-NoProfile", "-Command", command]
        if config.sys_platform == "win32"
        else ["sh", "-c", command]
    )
    proc = subprocess.run(runner, check=False)
    return int(proc.returncode)
