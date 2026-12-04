"""1-command env exports (`llmctl env`) and editor/agent integrations (`llmctl integrate`)."""

from __future__ import annotations

import json
import shlex
from pathlib import Path

from llmctl.config import AppConfig
from llmctl.i18n import tr
from llmctl.presets import list_presets
from llmctl.ui import Console

SUPPORTED_INTEGRATIONS = (
    "opencode",
    "continue",
    "cline",
    "aider",
    "zed",
    "claude-code",
    "llama-swap",
)


def render_shell_env(
    config: AppConfig,
    *,
    shell: str = "bash",
    model: str | None = None,
) -> str:
    """Render shell export lines for OpenAI-compatible tools pointing to llama-server."""
    base_url = f"{config.api_root.rstrip('/')}/v1"
    api_key = config.api_key or "not-needed"
    presets = list_presets(config.models_ini)
    default_model = model or (presets[0].name if presets else "")

    pairs = [
        ("OPENAI_BASE_URL", base_url),
        ("OPENAI_API_KEY", api_key),
    ]
    if default_model:
        pairs.append(("LLMCTL_MODEL", default_model))

    sh = shell.lower()
    if sh == "fish":
        return "\n".join(f"set -gx {k} {shlex.quote(v)}" for k, v in pairs) + "\n"
    if sh == "powershell":
        lines = []
        for k, v in pairs:
            escaped = v.replace("'", "''")
            lines.append(f"$env:{k} = '{escaped}'")
        return "\n".join(lines) + "\n"
    return "\n".join(f"export {k}={shlex.quote(v)}" for k, v in pairs) + "\n"


def render_tool_integration(
    tool: str,
    config: AppConfig,
    *,
    alias: str | None = None,
) -> tuple[str, str, str]:
    """Return `(target_hint_path, format_name, config_content)` for *tool*."""
    presets = list_presets(config.models_ini)
    model_names = [p.name for p in presets]
    if alias and alias not in model_names:
        model_names.insert(0, alias)
    primary = alias or (model_names[0] if model_names else "default")
    if not model_names:
        model_names = [primary]

    base_v1 = f"{config.api_root.rstrip('/')}/v1"
    api_key = config.api_key or "not-needed"
    key_ref = "{env:LLMCTL_API_KEY}" if config.api_key else "not-needed"

    name = tool.lower().strip()
    if name == "opencode":
        payload = {
            "$schema": "https://opencode.ai/config.json",
            "provider": {
                "llmctl": {
                    "npm": "@ai-sdk/openai-compatible",
                    "name": "llama-server (llmctl)",
                    "options": {"baseURL": base_v1, "apiKey": key_ref},
                    "models": {m: {"name": m} for m in model_names},
                }
            },
            "model": f"llmctl/{primary}",
        }
        return "opencode.json", "json", json.dumps(payload, indent=2) + "\n"

    if name == "continue":
        lines = ["name: llmctl-local", "version: 1.0.0", "schema: v1", "models:"]
        for m in model_names:
            lines.extend(
                [
                    f"  - name: {m}",
                    "    provider: openai",
                    f"    model: {m}",
                    f"    apiBase: {base_v1}",
                    f"    apiKey: {api_key}",
                    "    roles: [chat, edit, apply]",
                ]
            )
        return "~/.continue/config.yaml", "yaml", "\n".join(lines) + "\n"

    if name == "cline":
        payload = {
            "apiProvider": "openai",
            "openAiBaseUrl": base_v1,
            "openAiApiKey": api_key,
            "openAiModelId": primary,
            "availableModels": model_names,
        }
        return "Cline OpenAI-Compatible Settings", "json", json.dumps(payload, indent=2) + "\n"

    if name == "aider":
        lines = [
            f"openai-api-base: {base_v1}",
            f"openai-api-key: {api_key}",
            f"model: openai/{primary}",
        ]
        return ".aider.conf.yml", "yaml", "\n".join(lines) + "\n"

    if name == "zed":
        payload = {
            "language_models": {
                "openai_compatible": {
                    "llama-server (llmctl)": {
                        "api_url": base_v1,
                        "available_models": [
                            {"name": m, "display_name": m, "max_tokens": 32768} for m in model_names
                        ],
                    }
                }
            }
        }
        return "~/.config/zed/settings.json", "json", json.dumps(payload, indent=2) + "\n"

    if name == "claude-code":
        lines = [
            f"export ANTHROPIC_BASE_URL={shlex.quote(config.api_root.rstrip('/'))}",
            f"export ANTHROPIC_AUTH_TOKEN={shlex.quote(api_key)}",
            f"export ANTHROPIC_MODEL={shlex.quote(primary)}",
            "claude",
        ]
        return "shell environment (llama-server Anthropic endpoint)", "sh", "\n".join(lines) + "\n"

    if name == "llama-swap":
        srv_bin = str(config.server_binary) if config.server_binary else "llama-server"
        lines = ["healthCheckTimeout: 120", "models:"]
        for p in presets:
            cmd_parts = [srv_bin, "--port", "${PORT}"]
            if p.model_path:
                cmd_parts.extend(["-m", p.model_path])
            elif p.hf_repo:
                cmd_parts.extend(["-hf", p.hf_repo])
            if p.hf_file:
                cmd_parts.extend(["--hf-file", p.hf_file])
            for opt_k, opt_v in p.options.items():
                if opt_k in {"model", "hf-repo", "hf-file"}:
                    continue
                if opt_v.lower() == "true":
                    cmd_parts.append(f"--{opt_k}")
                else:
                    cmd_parts.extend([f"--{opt_k}", opt_v])
            cmd_str = " ".join(shlex.quote(tok) if " " in tok else tok for tok in cmd_parts)
            lines.extend([f"  {p.name}:", f"    cmd: {cmd_str}"])
        if not presets:
            lines.extend([f"  {primary}:", f"    cmd: {srv_bin} --port ${{PORT}}"])
        return "config.yaml (llama-swap)", "yaml", "\n".join(lines) + "\n"

    raise ValueError(
        tr(
            "Herramienta no soportada: '{tool}'. Soportadas: {all}",
            "Unsupported tool: '{tool}'. Supported: {all}",
            tool=tool,
            all=", ".join(SUPPORTED_INTEGRATIONS),
        )
    )


def run_integrate(
    tool: str,
    config: AppConfig,
    console: Console,
    *,
    alias: str | None = None,
    write_path: Path | None = None,
) -> int:
    """Print or write an integration config snippet for an external editor/coding agent."""
    try:
        hint_path, fmt, content = render_tool_integration(tool, config, alias=alias)
    except ValueError as exc:
        console.error(str(exc))
        return 1

    written: str | None = None
    if write_path is not None:
        dest = write_path.expanduser()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        written = str(dest)

    if console.json_mode:
        console.emit_json(
            {
                "tool": tool,
                "format": fmt,
                "target_hint": hint_path,
                "written_to": written,
                "content": content,
            }
        )
        return 0

    if written:
        console.ok(
            tr(
                "Configuración de {tool} guardada en {path}.",
                "Wrote {tool} integration config to {path}.",
                tool=tool,
                path=written,
            )
        )
        return 0

    console.header(
        tr(
            "Integración con {tool} → {target}",
            "{tool} integration → {target}",
            tool=tool,
            target=hint_path,
        )
    )
    console.raw_line(content.rstrip("\n"))
    return 0
