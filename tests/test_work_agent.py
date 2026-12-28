"""Tests for `llmctl work` agent engine, ApprovalGate, and autonomous skill loading (Issue #184)."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from llmctl import work_agent as wa
from llmctl.assistant_tools import (
    LOAD_SKILL_FN,
    build_skills_catalog_prompt,
    execute_builtin_assistant_tool,
    user_requests_auto_skills,
)
from llmctl.cli import main
from llmctl.config import AppConfig
from llmctl.work_providers import WorkProviderProfile, WorkStreamEvent, upsert_work_provider


def _make_cfg(tmp_path: Path) -> AppConfig:
    return AppConfig(
        config_file=tmp_path / "config.toml",
        models_ini=tmp_path / "models.ini",
        hf_cache=tmp_path / "hf",
        state_dir=tmp_path,
        skills_dir=tmp_path / "skills",
        log_dir=tmp_path / "logs",
    )


def _install_demo_skill(skills_dir: Path, name: str, desc: str, body: str) -> None:
    d = skills_dir / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {desc}\n---\n{body}\n",
        encoding="utf-8",
    )


def test_autonomous_skill_discovery_and_load_tool(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    _install_demo_skill(
        cfg.skills_dir,
        "security-audit",
        "Audits code for OWASP security vulnerabilities and injection bugs",
        "Step 1: Check SQL queries.\nStep 2: Check XSS.",
    )
    _install_demo_skill(
        cfg.skills_dir,
        "css-design",
        "Styles responsive frontend layouts",
        "Use flexbox and grid.",
    )

    assert user_requests_auto_skills("Llama a las skills que necesites para llevarlo a cabo.")
    assert user_requests_auto_skills("Audita la seguridad y usa las skills que necesites")
    assert not user_requests_auto_skills("¿Qué hora es?")

    # Compact catalog + keyword fallback matches security-audit
    cat = build_skills_catalog_prompt(
        cfg.skills_dir,
        user_text="Audita OWASP security y llama a las skills que necesites",
        include_fallback_bodies=True,
    )
    assert "security-audit" in cat
    assert "css-design" in cat
    assert "llmctl__load_skill(name)" in cat
    assert "Step 1: Check SQL queries." in cat

    # Tool execution loads full SKILL.md on demand
    loaded = json.loads(
        execute_builtin_assistant_tool(cfg, LOAD_SKILL_FN, {"name": "security-audit"})
    )
    assert loaded["ok"] is True
    assert loaded["name"] == "security-audit"
    assert "Step 1: Check SQL queries." in loaded["instructions"]

    missing = json.loads(
        execute_builtin_assistant_tool(cfg, LOAD_SKILL_FN, {"name": "does-not-exist"})
    )
    assert missing["ok"] is False


def test_safe_readonly_or_test_command_classifier() -> None:
    assert wa.is_safe_readonly_or_test_command("pytest -q") is True
    assert wa.is_safe_readonly_or_test_command(".venv/bin/pytest tests/test_cli.py") is True
    assert wa.is_safe_readonly_or_test_command("ruff check src/") is True
    assert wa.is_safe_readonly_or_test_command("ruff format --check .") is True
    assert wa.is_safe_readonly_or_test_command("git status --short") is True
    assert wa.is_safe_readonly_or_test_command("git diff HEAD") is True
    assert wa.is_safe_readonly_or_test_command("npm run test") is True

    # Mutating or chained commands MUST be rejected
    assert wa.is_safe_readonly_or_test_command("ruff format .") is False
    assert wa.is_safe_readonly_or_test_command("ruff check --fix .") is False
    assert wa.is_safe_readonly_or_test_command("pytest && rm -rf /") is False
    assert wa.is_safe_readonly_or_test_command("git status; whoami") is False
    assert wa.is_safe_readonly_or_test_command("cat a.txt > b.txt") is False
    assert wa.is_safe_readonly_or_test_command("rm -rf build") is False


def test_approval_gate_async_resolution_and_session_upgrade() -> None:
    seen_ids: list[str] = []

    def _on_req(req: wa.ApprovalRequest) -> None:
        seen_ids.append(req.action_id)
        threading.Timer(
            0.02,
            lambda: gate.resolve(req.action_id, approved=True, approve_session=True),
        ).start()

    gate = wa.ApprovalGate(policy="ask", on_request=_on_req, wait_timeout_s=5.0)
    dec1 = gate.request_approval(
        kind="file_edit",
        target="app.py",
        summary="Editar app.py",
        diff="+print('hi')",
    )
    assert dec1.approved is True
    assert len(seen_ids) == 1
    assert gate.policy == "auto_all"

    # Subsequent approval is automatic without calling _on_req
    dec2 = gate.request_approval(kind="command", target="echo hi", summary="echo hi")
    assert dec2.approved is True
    assert len(seen_ids) == 1


def test_approval_gate_cancel_all_and_cancellable_subprocess(tmp_path: Path) -> None:
    import time

    # 1. cancel_all immediately unblocks a waiting approval thread
    gate = wa.ApprovalGate(policy="ask", wait_timeout_s=30.0)
    t0 = time.monotonic()

    def _cancel_soon() -> None:
        time.sleep(0.05)
        gate.cancel_all("Detenido")

    threading.Thread(target=_cancel_soon, daemon=True).start()
    dec = gate.request_approval(kind="command", target="sleep 10", summary="sleep")
    assert dec.approved is False
    assert "Detenido" in dec.reason
    assert time.monotonic() - t0 < 2.0

    # 2. _run_workspace_subprocess terminates early when cancel_check flips True
    cancel_ev = threading.Event()
    threading.Timer(0.15, cancel_ev.set).start()
    t1 = time.monotonic()
    res = wa._run_workspace_subprocess(
        tmp_path,
        ["python3", "-c", "import time; time.sleep(10)"],
        timeout_s=15,
        cancel_check=cancel_ev.is_set,
    )
    assert res["ok"] is False
    assert res.get("cancelled") is True
    assert time.monotonic() - t1 < 3.0


def test_work_agent_runner_multi_round_skills_edit_and_reject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    ws_dir = tmp_path / "repo"
    ws_dir.mkdir()
    _install_demo_skill(
        cfg.skills_dir,
        "python-style",
        "Python coding standards",
        "Always include module docstrings.",
    )

    rounds: list[list[WorkStreamEvent]] = [
        # Round 1: load skill + write file + try shell command
        [
            WorkStreamEvent(
                kind="tool_call",
                tool_call={
                    "id": "tc_1",
                    "type": "function",
                    "function": {
                        "name": LOAD_SKILL_FN,
                        "arguments": json.dumps({"name": "python-style"}),
                    },
                },
            ),
            WorkStreamEvent(
                kind="tool_call",
                tool_call={
                    "id": "tc_2",
                    "type": "function",
                    "function": {
                        "name": "ws__write_file",
                        "arguments": json.dumps(
                            {"path": "hello.py", "content": '"""Demo."""\nprint("ok")\n'}
                        ),
                    },
                },
            ),
            WorkStreamEvent(
                kind="tool_call",
                tool_call={
                    "id": "tc_3",
                    "type": "function",
                    "function": {
                        "name": wa.WORK_RUN_CMD_FN,
                        "arguments": json.dumps({"command": "rm -rf ."}),
                    },
                },
            ),
            WorkStreamEvent(kind="usage", usage={"prompt_tokens": 100, "completion_tokens": 40}),
            WorkStreamEvent(kind="done"),
        ],
        # Round 2: final answer
        [
            WorkStreamEvent(
                kind="token", text="He aplicado la skill python-style y creado hello.py."
            ),
            WorkStreamEvent(kind="usage", usage={"prompt_tokens": 120, "completion_tokens": 20}),
            WorkStreamEvent(kind="done"),
        ],
    ]
    call_idx = {"n": 0}

    def _fake_stream(*_a: Any, **_kw: Any) -> Any:
        idx = call_idx["n"]
        call_idx["n"] += 1
        return iter(rounds[idx])

    monkeypatch.setattr(wa, "stream_work_completion", _fake_stream)

    def _prompt_cb(req: wa.ApprovalRequest) -> wa.ApprovalDecision:
        if req.kind == "file_edit":
            return wa.ApprovalDecision(approved=True)
        return wa.ApprovalDecision(approved=False, reason="No borres el workspace")

    gate = wa.ApprovalGate(policy="ask", prompt_cb=_prompt_cb)
    prof = WorkProviderProfile(name="anthropic", kind="anthropic", model="claude-sonnet-4-5")
    runner = wa.WorkAgentRunner(cfg, workspace_root=ws_dir, provider=prof, approval_gate=gate)

    events: list[str] = []
    res = runner.run_turn(
        [{"role": "user", "content": "Crea hello.py usando las skills que necesites"}],
        on_event=lambda ev: events.append(ev.kind),
    )

    assert "hello.py" in res.reply
    assert res.tool_calls_count == 3
    assert res.usage == {"prompt_tokens": 220, "completion_tokens": 60}
    assert (ws_dir / "hello.py").read_text(encoding="utf-8") == '"""Demo."""\nprint("ok")\n'
    assert "tool_start" in events and "tool_done" in events and "done" in events


def test_work_sessions_crud_and_cli_single_shot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    cfg_path = tmp_path / "config.toml"
    ini_path = tmp_path / "models.ini"
    ini_path.write_text("", encoding="utf-8")
    ws_dir = tmp_path / "project"
    ws_dir.mkdir()

    cfg = _make_cfg(tmp_path)
    upsert_work_provider(
        cfg,
        name="codex",
        kind="openai",
        model="gpt-5-codex",
        api_key="sk-test-codex",
        activate=True,
    )

    sess = wa.create_work_session(cfg, workspace_root=ws_dir, provider="codex", model="gpt-5-codex")
    assert len(wa.list_work_sessions(cfg)) == 1
    assert wa.load_work_session(cfg, sess.id) is not None
    assert wa.delete_work_session(cfg, sess.id) is True
    assert wa.load_work_session(cfg, sess.id) is None

    monkeypatch.setattr(
        wa,
        "stream_work_completion",
        lambda *_a, **_kw: iter(
            [
                WorkStreamEvent(kind="token", text="Workspace revisado correctamente."),
                WorkStreamEvent(kind="done"),
            ]
        ),
    )

    rc = main(
        [
            "--config",
            str(cfg_path),
            "--ini",
            str(ini_path),
            "--json",
            "work",
            "--dir",
            str(ws_dir),
            "--approval",
            "auto_tests",
            "-p",
            "Revisa",
            "el",
            "repositorio",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["provider"] == "codex"
    assert "Workspace revisado" in payload["reply"]


def test_work_cli_positional_dir_and_auto_cwd() -> None:
    from llmctl.cli import _build_parser, _normalize_work_argv

    parser = _build_parser()

    # 1. `llmctl work --web` auto-detects cwd (workspace_dir == "")
    ns1 = parser.parse_args(_normalize_work_argv(["work", "--web"]))
    assert ns1.command == "work"
    assert ns1.web is True
    assert ns1.workspace_dir == ""

    # 2. `llmctl work --web .` rewrites `.` into `--dir .`
    ns2 = parser.parse_args(_normalize_work_argv(["work", "--web", "."]))
    assert ns2.command == "work"
    assert ns2.web is True
    assert ns2.workspace_dir == "."

    # 3. `llmctl work providers list` stays intact
    ns3 = parser.parse_args(_normalize_work_argv(["work", "providers", "list"]))
    assert ns3.command == "work"
    assert ns3.work_cmd == "providers"
    assert ns3.work_providers_cmd == "list"
