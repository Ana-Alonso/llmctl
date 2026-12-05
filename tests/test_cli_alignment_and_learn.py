"""Tests for v0.13.0: UI <-> CLI alignment (memory, project, mcp, schedule, notify) and /learn."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from llmctl import chat, cli, cli_workspace, history, scheduler, user_context, web_ui
from llmctl.config import AppConfig, load_config


def _setup_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppConfig:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "state"))
    cfg = load_config()
    cfg.models_ini.parent.mkdir(parents=True, exist_ok=True)
    cfg.models_ini.write_text(
        "[demo-model]\nmodel = /tmp/demo.gguf\nctx-size = 8192\n",
        encoding="utf-8",
    )
    return load_config()


def test_parse_learn_command_variants() -> None:
    assert user_context.parse_learn_command("/learn prefiero listas") == (
        True,
        "contexto",
        "prefiero listas",
    )
    assert user_context.parse_learn_command("/learn [preferencia] sistema métrico") == (
        True,
        "preferencia",
        "sistema métrico",
    )
    assert user_context.parse_learn_command("/learn") == (True, "contexto", "")
    assert user_context.parse_learn_command("hola mundo") == (False, "", "hola mundo")


def test_cli_learn_and_memory_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _setup_env(tmp_path, monkeypatch)

    assert cli.main(["--json", "learn", "-c", "preferencia", "Usa", "sistema", "métrico"]) == 0
    out_l = json.loads(capsys.readouterr().out)
    assert out_l["ok"] is True
    assert out_l["fact"]["category"] == "preferencia"
    fact_id = out_l["fact"]["id"]

    assert cli.main(["--json", "memory", "ls"]) == 0
    out_ls = json.loads(capsys.readouterr().out)
    assert len(out_ls["facts"]) == 1

    assert cli.main(["--json", "memory", "off"]) == 0
    assert json.loads(capsys.readouterr().out)["enabled"] is False
    assert cli.main(["--json", "memory", "on"]) == 0
    assert json.loads(capsys.readouterr().out)["enabled"] is True

    assert cli.main(["--json", "memory", "rm", fact_id]) == 0
    assert json.loads(capsys.readouterr().out)["deleted"] is True

    assert cli.main(["--json", "memory", "add", "Prefiere", "respuestas", "breves"]) == 0
    capsys.readouterr()
    assert cli.main(["--json", "-y", "memory", "clear"]) == 0
    assert json.loads(capsys.readouterr().out)["cleared"] == 1


def test_cli_project_mcp_schedule_and_notify_alignment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _setup_env(tmp_path, monkeypatch)

    # 1. Project CRUD + loading instructions from file
    inst_file = tmp_path / "rules.md"
    inst_file.write_text("Usa siempre formato tabla Markdown.", encoding="utf-8")
    assert (
        cli.main(
            [
                "--json",
                "project",
                "create",
                "Investigación",
                "--desc",
                "Notas generales",
                "--color",
                "#34d399",
                "--file",
                str(inst_file),
            ]
        )
        == 0
    )
    p_data = json.loads(capsys.readouterr().out)
    assert p_data["ok"] is True
    assert "formato tabla Markdown" in p_data["project"]["instructions"]

    assert cli.main(["--json", "project", "ls"]) == 0
    assert len(json.loads(capsys.readouterr().out)["projects"]) == 1

    assert (
        cli.main(
            [
                "--json",
                "project",
                "edit",
                "Investigación",
                "--desc",
                "Descripción actualizada",
            ]
        )
        == 0
    )
    assert (
        json.loads(capsys.readouterr().out)["project"]["description"] == "Descripción actualizada"
    )

    assert cli.main(["--json", "project", "show", "Investigación"]) == 0
    assert json.loads(capsys.readouterr().out)["project"]["name"] == "Investigación"

    assert cli.main(["--json", "-y", "project", "rm", "Investigación"]) == 0
    assert json.loads(capsys.readouterr().out)["deleted"] is True

    # 2. MCP CLI commands
    assert cli.main(["--json", "mcp", "catalog"]) == 0
    cat_out = json.loads(capsys.readouterr().out)["catalog"]
    assert any(c["name"] == "Nextcloud" for c in cat_out)

    assert (
        cli.main(
            [
                "--json",
                "mcp",
                "add",
                "Nextcloud",
                "--url",
                "http://127.0.0.1:8000/mcp",
                "--no-connect",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert cli.main(["--json", "mcp", "ls"]) == 0
    assert len(json.loads(capsys.readouterr().out)["servers"]) == 1
    assert cli.main(["--json", "mcp", "off", "nextcloud"]) == 0
    assert json.loads(capsys.readouterr().out)["server"]["enabled"] is False
    assert cli.main(["--json", "mcp", "on", "nextcloud"]) == 0
    assert json.loads(capsys.readouterr().out)["server"]["enabled"] is True
    assert cli.main(["--json", "mcp", "rm", "nextcloud"]) == 0
    assert json.loads(capsys.readouterr().out)["deleted"] is True

    # 3. Schedule CLI commands
    assert (
        cli.main(
            [
                "--json",
                "schedule",
                "add",
                "--title",
                "Resumen mañana",
                "--prompt",
                "Prepara agenda",
                "--preset",
                "daily",
                "--time",
                "08:30",
                "--model",
                "demo-model",
            ]
        )
        == 0
    )
    task_id = json.loads(capsys.readouterr().out)["task"]["id"]
    assert cli.main(["--json", "schedule", "ls"]) == 0
    assert len(json.loads(capsys.readouterr().out)["tasks"]) == 1

    monkeypatch.setattr(
        scheduler,
        "request_json",
        lambda *_a, **_k: {"choices": [{"message": {"content": "Agenda lista"}}]},
    )
    assert cli.main(["--json", "schedule", "run", str(task_id), "--no-notify"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    assert cli.main(["--json", "schedule", "runs", str(task_id)]) == 0
    assert len(json.loads(capsys.readouterr().out)["runs"]) == 1
    assert cli.main(["--json", "schedule", "clear-runs", str(task_id)]) == 0
    assert json.loads(capsys.readouterr().out)["deleted_count"] == 1
    assert cli.main(["--json", "schedule", "off", str(task_id)]) == 0
    assert json.loads(capsys.readouterr().out)["task"]["enabled"] is False
    assert cli.main(["--json", "schedule", "rm", str(task_id)]) == 0
    assert json.loads(capsys.readouterr().out)["deleted"] is True

    # 4. Notify CLI commands
    assert (
        cli.main(
            [
                "--json",
                "notify",
                "set",
                "--telegram-on",
                "--telegram-token",
                "123456:fake-token",
                "--telegram-chat-id",
                "999999",
            ]
        )
        == 0
    )
    n_out = json.loads(capsys.readouterr().out)
    assert n_out["notifications"]["telegram_enabled"] is True
    assert n_out["notifications"]["telegram_has_token"] is True

    assert cli.main(["--json", "notify", "show"]) == 0
    assert json.loads(capsys.readouterr().out)["notifications"]["telegram_chat_id"] == "999999"

    monkeypatch.setattr(
        cli_workspace, "send_telegram_notification", lambda *_a, **_k: (True, "Enviado OK")
    )
    assert cli.main(["--json", "notify", "test", "telegram"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    # 5. Human-readable (non-JSON) CLI views render cleanly without errors
    assert cli.main(["learn", "Prefiere ejemplos breves"]) == 0
    assert cli.main(["memory", "ls"]) == 0
    assert cli.main(["memory", "off"]) == 0
    assert cli.main(["memory", "on"]) == 0
    assert cli.main(["project", "create", "Demo", "--desc", "Desc"]) == 0
    assert cli.main(["project", "ls"]) == 0
    assert cli.main(["project", "show", "Demo"]) == 0
    assert cli.main(["project", "edit", "Demo", "--desc", "Desc 2"]) == 0
    assert cli.main(["-y", "project", "rm", "Demo"]) == 0
    assert cli.main(["mcp", "catalog"]) == 0
    assert (
        cli.main(
            [
                "mcp",
                "add",
                "Fetch Web",
                "--command",
                "uvx",
                "--args",
                "mcp-server-fetch",
                "--no-connect",
            ]
        )
        == 0
    )
    assert cli.main(["mcp", "ls"]) == 0
    assert cli.main(["mcp", "off", "fetch-web"]) == 0
    assert cli.main(["mcp", "on", "fetch-web"]) == 0
    assert cli.main(["mcp", "rm", "fetch-web"]) == 0
    assert (
        cli.main(
            ["schedule", "add", "--title", "Diario", "--prompt", "Hola", "--model", "demo-model"]
        )
        == 0
    )
    assert cli.main(["schedule", "ls"]) == 0
    assert cli.main(["notify", "show"]) == 0
    capsys.readouterr()


def test_chat_cli_learn_project_and_ephemeral(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _setup_env(tmp_path, monkeypatch)

    # One-shot `/learn` inside `llmctl chat` saves directly without calling llama-server
    rc = cli.main(["chat", "demo-model", "/learn [preferencia] usa unidades métricas"])
    assert rc == 0
    capsys.readouterr()
    facts = user_context.load_user_memory(cfg).facts
    assert len(facts) == 1 and facts[0].category == "preferencia"

    # Project + non-ephemeral chat injects both project & user memory; --ephemeral skips memory
    history.create_project(cfg, name="Trabajo", instructions="Responde en esquema.")
    captured: list[dict[str, Any]] = []

    def _fake_req(_url: str, *, payload: dict[str, Any] | None = None, **_k: Any) -> Any:
        if payload is not None:
            captured.append(payload)
        return {"choices": [{"message": {"content": "OK"}}]}

    monkeypatch.setattr(chat, "request_json", _fake_req)
    assert (
        cli.main(["--json", "chat", "--project", "Trabajo", "--no-stream", "demo-model", "Hola"])
        == 0
    )
    capsys.readouterr()
    sys_content = str(captured[-1]["messages"][0]["content"])
    assert "Responde en esquema." in sys_content
    assert "unidades métricas" in sys_content

    assert (
        cli.main(["--json", "chat", "--ephemeral", "--no-stream", "demo-model", "Hola temp"]) == 0
    )
    capsys.readouterr()
    assert captured[-1]["messages"][0]["role"] == "user"

    # CLI `/<mcp>` slash invocation scopes tools and dispatches tool call
    from llmctl import mcp_client

    mcp_client.save_mcp_server(
        cfg,
        mcp_client.McpServerConfig(
            id="srv_nc_cli",
            name="Nextcloud",
            transport="http",
            url="http://127.0.0.1:8000/mcp",
            enabled=True,
            last_status="connected",
            cached_tools=[{"name": "list_events", "description": "Lista eventos"}],
        ),
    )
    tool_calls_seen: list[str] = []
    call_idx = {"n": 0}

    def _fake_mcp_req(_url: str, *, payload: dict[str, Any] | None = None, **_k: Any) -> Any:
        call_idx["n"] += 1
        if call_idx["n"] == 1:
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "mcp_srv_nc_cli_list_events",
                                        "arguments": "{}",
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        return {"choices": [{"message": {"role": "assistant", "content": "Tienes 1 evento."}}]}

    monkeypatch.setattr(chat, "request_json", _fake_mcp_req)
    monkeypatch.setattr(
        chat,
        "call_mcp_tool",
        lambda _srv, name, _args: (tool_calls_seen.append(name), "Reunión 10:00")[1],
    )
    assert cli.main(["chat", "--no-stream", "demo-model", "/nextcloud ¿qué eventos tengo?"]) == 0
    assert tool_calls_seen == ["list_events"]
    assert "Tienes 1 evento." in capsys.readouterr().out


def test_web_ui_slash_learn_command_and_spa_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _setup_env(tmp_path, monkeypatch)
    cfg.api_root = "http://127.0.0.1:18081"
    monkeypatch.setattr(web_ui, "check_json_endpoint", lambda *_a, **_k: (True, {"status": "ok"}))

    srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo-model")
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    try:
        with urllib.request.urlopen(f"{base}/", timeout=5.0) as resp:
            html_out = resp.read().decode("utf-8")
            assert "'/learn'" in html_out

        # Direct `/learn [preferencia] ...` saves immediately without touching llama-server
        req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "demo-model",
                    "messages": [
                        {"role": "user", "content": "/learn [preferencia] respuestas concisas"}
                    ],
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            sse_out = resp.read().decode("utf-8")
        assert "Guardado en tu memoria personal" in sse_out
        assert any(
            "respuestas concisas" in f.text for f in user_context.load_user_memory(cfg).facts
        )

        # Bare `/learn` extracts from prior conversation turn
        monkeypatch.setattr(
            web_ui,
            "learn_from_exchange",
            lambda *_a, **_k: [
                user_context.MemoryFact(id="f_auto", text="Habla español", category="perfil")
            ],
        )
        req_bare = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "demo-model",
                    "messages": [
                        {"role": "user", "content": "Hablo español"},
                        {"role": "assistant", "content": "Perfecto"},
                        {"role": "user", "content": "/learn"},
                    ],
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_bare, timeout=5.0) as resp:
            sse_bare = resp.read().decode("utf-8")
        assert "Habla español" in sse_bare
    finally:
        srv.shutdown()
        srv.server_close()
