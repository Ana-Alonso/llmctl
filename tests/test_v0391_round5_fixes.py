"""Regression tests for v0.39.1 Round 5 fixes (SSE isolation, research cancel, CLI @node)."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from llmctl.bench import BenchResult, run_benchmark
from llmctl.config import AppConfig
from llmctl.history import create_project
from llmctl.live_sync import StateWatcherDaemon
from llmctl.nodes import InferenceNode, save_node
from llmctl.notifications import get_notification_bus
from llmctl.rag import save_rag_config
from llmctl.research import (
    ResearchCancelledError,
    ResearchPlan,
    run_deep_research,
    run_research_cli,
)
from llmctl.shell_cmd import run_shell_cmd_assistant
from llmctl.tester import TestCaseResult as _TestCaseResult
from llmctl.tester import run_test_suite
from llmctl.ui import Console
from llmctl.users import config_for_user, create_user
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    ini = cfg_dir / "models.ini"
    ini.write_text("[demo]\nmodel = demo.gguf\n", encoding="utf-8")
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=ini,
        hf_cache=tmp_path / "hf",
        log_dir=tmp_path / "logs",
        state_dir=state_dir,
        skills_dir=state_dir / "skills",
    )


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        return err.code, json.loads(raw)


def test_sse_events_include_user_id_and_project_file_upload_emits_event(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana")
    ana_cfg = config_for_user(cfg, ana.id)
    proj = create_project(ana_cfg, name="Privado Ana", description="Solo Ana")

    srv = create_web_server(cfg, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    bus = get_notification_bus()
    sub_q = bus.subscribe()
    try:
        base = f"http://127.0.0.1:{port}"
        hdrs = {"X-LLMCTL-User": ana.id}

        st, _ = _http_json(
            f"{base}/api/projects/{proj.id}/files",
            method="POST",
            payload={"filename": "doc.md", "text": "Documento privado"},
            headers=hdrs,
        )
        assert st == 201

        st2, _ = _http_json(
            f"{base}/api/memory/facts",
            method="POST",
            payload={"text": "Recuerdo privado de Ana", "category": "perfil"},
            headers=hdrs,
        )
        assert st2 == 201

        seen: list[dict[str, Any]] = []
        while not sub_q.empty():
            seen.append(sub_q.get_nowait())
        proj_evs = [e for e in seen if e.get("event") == "projects_updated"]
        mem_evs = [e for e in seen if e.get("event") == "memory_updated"]
        assert proj_evs and all(e.get("user_id") == ana.id for e in proj_evs)
        assert mem_evs and all(e.get("user_id") == ana.id for e in mem_evs)
    finally:
        bus.unsubscribe(sub_q)
        srv.shutdown()
        srv.server_close()


def test_deep_research_cancel_event_and_http_cancel_endpoint(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    cancel_ev = threading.Event()
    cancel_ev.set()
    plan = ResearchPlan(
        topic="Tema cancelado",
        title="Tema cancelado",
        objective="Probar cancelación",
        sections=["Intro"],
        queries=["q1"],
        local_only=True,
    )
    with pytest.raises(ResearchCancelledError):
        run_deep_research(
            "demo",
            "Tema cancelado",
            cfg,
            approved_plan=plan,
            local_only=True,
            ignore_capabilities=True,
            check_hf=False,
            cancel_event=cancel_ev,
        )

    srv = create_web_server(cfg, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        started = threading.Event()
        blocked = threading.Event()

        def _slow_research(*_a: Any, cancel_event: threading.Event | None = None, **_kw: Any):
            started.set()
            assert cancel_event is not None
            assert cancel_event.wait(timeout=5.0)
            blocked.set()
            raise ResearchCancelledError("cancelled")

        with (
            mock.patch(
                "llmctl.web_handlers_domains.ensure_deep_research_eligible",
                return_value=(mock.Mock(ctx_size=32768), []),
            ),
            mock.patch("llmctl.web_handlers_domains.run_deep_research", side_effect=_slow_research),
        ):
            st, data = _http_json(
                f"{base}/api/research/start",
                method="POST",
                payload={"model": "demo", "plan": plan.to_dict(), "local_only": True},
            )
            assert st == 202
            job_id = data["job_id"]
            assert started.wait(timeout=3.0)

            st_c, data_c = _http_json(f"{base}/api/research/{job_id}/cancel", method="POST")
            assert st_c == 200 and data_c["cancelled"] is True
            assert blocked.wait(timeout=3.0)
    finally:
        srv.shutdown()
        srv.server_close()


def test_state_watcher_detects_skills_dir_and_rag_config_changes(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    watcher = StateWatcherDaemon(cfg)
    watcher._file_sigs = watcher._snapshot_files()

    sk = cfg.skills_dir / "mi-skill"
    sk.mkdir(parents=True, exist_ok=True)
    (sk / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    ev1 = watcher.poll_once(check_router=False)
    assert "commands_updated" in ev1

    save_rag_config(cfg, embed_model="nomic-embed", embeddings_enabled=True)
    ev2 = watcher.poll_once(check_router=False)
    assert "commands_updated" in ev2


def test_cli_bench_test_cmd_and_research_resolve_hybrid_node(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana")
    ana_cfg = config_for_user(cfg, ana.id)
    save_node(
        ana_cfg,
        InferenceNode(
            id="n_fed",
            name="fedora",
            api_url="http://127.0.0.1:19292",
            enabled=True,
        ),
    )
    console = Console(json_mode=True)

    # 1) bench
    seen_bench: list[tuple[str, str]] = []
    with mock.patch(
        "llmctl.bench.benchmark_alias",
        side_effect=lambda m, c, **_kw: (
            seen_bench.append((m, c.api_root))
            or BenchResult(
                alias=m,
                runs=1,
                ok=True,
                ttft_s=0.1,
                prompt_tps=50.0,
                gen_tps=30.0,
                elapsed_s=1.0,
                tokens_generated=30,
            )
        ),
    ):
        assert run_benchmark(["qwen3@fedora"], ana_cfg, console, runs=1) == 0
    assert seen_bench == [("qwen3", "http://127.0.0.1:19292")]

    # 2) test
    seen_test: list[tuple[str, str]] = []
    with mock.patch(
        "llmctl.tester.run_single_test",
        side_effect=lambda m, c, mode: (
            seen_test.append((m, c.api_root))
            or _TestCaseResult(mode=mode, ok=True, status="PASS", detail="ok", elapsed_s=0.1)
        ),
    ):
        assert run_test_suite("qwen3@fedora", ana_cfg, console, mode="text") == 0
    assert seen_test == [("qwen3", "http://127.0.0.1:19292")]

    # 3) shell cmd
    seen_cmd: list[tuple[str, str]] = []

    def _fake_cmd(url: str, *, payload: dict[str, Any] | None = None, **_kw: Any) -> Any:
        seen_cmd.append((str((payload or {}).get("model") or ""), url))
        return {"choices": [{"message": {"content": "ls -la"}}]}

    with mock.patch("llmctl.shell_cmd.request_json", side_effect=_fake_cmd):
        assert run_shell_cmd_assistant("qwen3@fedora", "listar archivos", ana_cfg, console) == 0
    assert seen_cmd == [("qwen3", "http://127.0.0.1:19292/v1/chat/completions")]

    # 4) research CLI
    seen_res: list[tuple[str, str, bool]] = []
    plan = ResearchPlan(
        topic="Tema remoto",
        title="Tema remoto",
        objective="Objetivo remoto",
        sections=["S1"],
        queries=["q1"],
        local_only=True,
    )
    with (
        mock.patch(
            "llmctl.research.generate_research_plan",
            return_value=(plan, [], []),
        ),
        mock.patch(
            "llmctl.research.run_deep_research",
            side_effect=lambda m, _t, c, **kw: (
                seen_res.append((m, c.api_root, bool(kw.get("ignore_capabilities"))))
                or mock.Mock(
                    to_dict=lambda: {"topic": "Tema remoto"},
                    sources=[],
                    elapsed_s=0.2,
                    markdown="# ok",
                )
            ),
        ),
    ):
        rep = run_research_cli("qwen3@fedora", "Tema remoto", ana_cfg, console, local_only=True)
    assert rep is not None
    assert seen_res == [("qwen3", "http://127.0.0.1:19292", True)]


def test_fit_tools_to_context_and_friendly_context_overflow_errors(tmp_path: Path) -> None:
    from llmctl.context_budget import (
        estimate_tools_tokens,
        fit_tools_to_context,
        max_tool_result_chars,
    )
    from llmctl.http_client import HttpError
    from llmctl.mcp_client import McpServerConfig, save_mcp_server
    from llmctl.scheduler import create_scheduled_task, execute_scheduled_task
    from llmctl.troubleshoot import simplify_error_message

    # 1) 16 verbose Nextcloud-style MCP tool schemas must shrink cleanly inside a 4096 ctx model
    bulky_tools = [
        {
            "type": "function",
            "function": {
                "name": f"nextcloud__tool_{i}",
                "description": f"Herramienta extensa de Nextcloud #{i} " + ("detalle " * 40),
                "parameters": {
                    "type": "object",
                    "properties": {
                        f"param_{j}": {
                            "type": "string",
                            "description": "Descripción larga del parámetro " + ("texto " * 25),
                        }
                        for j in range(6)
                    },
                    "required": ["param_0"],
                },
            },
        }
        for i in range(16)
    ]
    assert estimate_tools_tokens(bulky_tools) > 4096
    fitted = fit_tools_to_context(bulky_tools, 4096)
    assert len(fitted) >= 1
    assert estimate_tools_tokens(fitted) <= int(4096 * 0.36)
    assert max_tool_result_chars(4096) < 4000

    # 2) Raw nested HTTP 400 exceed_context_size_error must simplify to clean Spanish
    raw_err = (
        '**Error ejecutando tarea:** HTTP 400: {"error":{"code":400,'
        '"message":"request (7834 tokens) exceeds the available context size (4096 tokens), '
        'try increasing it","type":"exceed_context_size_error",'
        '"n_prompt_tokens":7834,"n_ctx":4096}}'
    )
    clean = simplify_error_message(raw_err)
    assert "HTTP 400" not in clean
    assert '"error"' not in clean
    assert "7834" in clean and "4096" in clean

    # 3) Scheduler recovers from live context overflow by compacting tools instead of failing
    cfg = _make_cfg(tmp_path)
    save_mcp_server(
        cfg,
        McpServerConfig(
            id="nc1",
            name="Nextcloud",
            transport="http",
            url="http://127.0.0.1:9998/mcp",
            enabled=True,
            last_status="connected",
            cached_tools=[
                {
                    "name": f"calendar_op_{i}",
                    "description": f"Operación de calendario Nextcloud #{i} " + ("info " * 30),
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "date": {"type": "string", "description": "Fecha " + ("x " * 30)}
                        },
                    },
                }
                for i in range(12)
            ],
        ),
    )
    task = create_scheduled_task(
        cfg,
        title="Calendario",
        prompt="Resumen de calendario Nextcloud",
        model="demo",
        schedule_expr="30 8 * * *",
        schedule_label="Diario · 08:30",
        mode="chat",
    )

    calls = 0

    def _overflow_then_ok(_url: str, *, payload: dict[str, Any] | None = None, **_kw: Any) -> Any:
        nonlocal calls
        if payload is None:
            return {}
        calls += 1
        if calls == 1:
            raise HttpError(
                'HTTP 400: {"error":{"code":400,"message":"request (7834 tokens) exceeds '
                'the available context size (4096 tokens), try increasing it",'
                '"type":"exceed_context_size_error"}}',
                url=_url,
                status=400,
            )
        assert estimate_tools_tokens(payload.get("tools")) <= int(4096 * 0.30)
        return {"choices": [{"message": {"role": "assistant", "content": "Tienes 2 eventos hoy."}}]}

    with mock.patch("llmctl.scheduler.request_json", side_effect=_overflow_then_ok):
        run = execute_scheduled_task(cfg, task.id, notify=False)
    assert run.status == "ok"
    assert "2 eventos" in run.output_md
