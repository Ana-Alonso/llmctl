"""Tests for v0.16.0: Hybrid RAG, Context Budget Manager, Lazy MCP Routing, and Scheduler Queue."""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl import (
    cli,
    context_budget,
    history,
    mcp_client,
    privacy,
    rag,
    scheduler,
    user_context,
    web_ui,
)
from llmctl.config import load_config
from llmctl.presets import add_preset


def _isolate_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cache_dir = tmp_path / "cache"
    for d in (home, cfg_dir, state_dir, cache_dir):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg_dir))
    monkeypatch.setenv("XDG_STATE_HOME", str(state_dir))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_dir))
    monkeypatch.setenv("APPDATA", str(cfg_dir))
    monkeypatch.setenv("LOCALAPPDATA", str(state_dir))
    return tmp_path


# ── 1. Local Hybrid RAG (SQLite FTS5 BM25 + optional embeddings RRF) ─────────


def test_rag_level1_fts5_strict_project_isolation_and_cascade_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    cfg = load_config()

    proj_a = history.create_project(
        cfg,
        name="Proyecto Solar",
        instructions="Usamos paneles fotovoltaicos monocristalinos con inversor hibrido.",
    )
    proj_b = history.create_project(
        cfg,
        name="Proyecto Cocina",
        instructions="Receta tradicional de gazpacho andaluz con tomate maduro.",
    )

    history.save_web_conversation(
        cfg,
        conv_id="conv_solar_1",
        title="Baterias Litio",
        model="demo",
        project_id=proj_a.id,
        messages=[
            {"role": "user", "content": "¿Qué batería LiFePO4 conviene para el inversor solar?"},
            {
                "role": "assistant",
                "content": "Una batería LiFePO4 de 48V y 10kWh maximiza el autoconsumo.",
            },
        ],
    )
    history.save_web_conversation(
        cfg,
        conv_id="conv_cocina_1",
        title="Sopa Fria",
        model="demo",
        project_id=proj_b.id,
        messages=[
            {"role": "user", "content": "Ingredientes para gazpacho"},
            {"role": "assistant", "content": "Tomate, pepino, pimiento, aceite de oliva y ajo."},
        ],
    )

    # Query inside Project A finds solar/LiFePO4 and NEVER leaks Project B's gazpacho
    hits_a = rag.search_rag(
        cfg, "bateria LiFePO4 inversor solar", project_id=proj_a.id, use_embeddings=False
    )
    assert hits_a
    assert all(h.project_id == proj_a.id for h in hits_a)
    assert any("LiFePO4" in h.content for h in hits_a)
    assert not any("gazpacho" in h.content.lower() for h in hits_a)

    # build_project_context_prompt uses RAG strictly scoped to proj_a
    ctx_prompt = history.build_project_context_prompt(
        cfg, proj_a.id, query="bateria LiFePO4", max_tokens=600
    )
    assert "LiFePO4" in ctx_prompt
    assert "gazpacho" not in ctx_prompt.lower()

    # User memory fact indexed & retrieved via RAG, then cascade-deleted
    fact = user_context.add_user_fact(cfg, "Prefiere usar Python puro sin dependencias")
    assert fact is not None
    mem_hits = rag.search_rag(
        cfg, "Python dependencias", project_id="", source_types=("memory",), use_embeddings=False
    )
    assert mem_hits and mem_hits[0].source_id == fact.id

    # CLI `llmctl --json rag stats`, `reindex`, `search`
    assert cli.main(["--json", "rag", "stats"]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["chunks_total"] >= 4

    assert cli.main(["--json", "rag", "search", "-p", "Proyecto Solar", "LiFePO4"]) == 0
    sr_out = json.loads(capsys.readouterr().out)
    assert len(sr_out["hits"]) >= 1

    assert cli.main(["--json", "rag", "reindex"]) == 0
    re_out = json.loads(capsys.readouterr().out)
    assert re_out["ok"] is True
    assert re_out["total_chunks"] >= 4

    # Deleting project A physically removes all its chunks from rag.db
    assert history.delete_project(cfg, proj_a.id) is True
    after_del = rag.search_rag(
        cfg, "LiFePO4 fotovoltaicos", project_id=proj_a.id, use_embeddings=False
    )
    assert after_del == []

    # Privacy inventory includes rag_db and purge all removes it
    inv = privacy.get_data_inventory(cfg)
    assert any(f["id"] == "rag_db" for f in inv["files"])
    privacy.purge_user_data(cfg, ["all"])
    assert not rag.rag_db_path(cfg).exists()


def test_rag_level2_embeddings_and_rrf_fusion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    cfg = load_config()
    add_preset(
        cfg.models_ini,
        "nomic-embed",
        "nomic-ai/nomic-embed-text-v1.5-GGUF",
        extra_options={"embeddings": "true"},
    )
    assert rag.detect_embedding_model(cfg) == "nomic-embed"

    def _fake_embed(url: str, *, payload: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        inputs = payload["input"]
        data = []
        for idx, txt in enumerate(inputs):
            low = str(txt).lower()
            if "astronomia" in low or "estrellas" in low or "telescopio" in low:
                vec = [0.95, 0.05, 0.0]
            else:
                vec = [0.05, 0.95, 0.0]
            data.append({"index": idx, "embedding": vec})
        return {"data": data}

    rag.index_document(
        cfg,
        project_id="p_astro",
        source_type="project_file",
        source_id="doc_1",
        title="Observatorio",
        text="Guía práctica para calibrar un telescopio nocturno.",
        embed_model="nomic-embed",
        requester=_fake_embed,
    )
    rag.index_document(
        cfg,
        project_id="p_astro",
        source_type="project_file",
        source_id="doc_2",
        title="Jardineria",
        text="Cómo regar plantas de interior en invierno.",
        embed_model="nomic-embed",
        requester=_fake_embed,
    )

    # Query uses synonym "astronomia estrellas" (0 BM25 overlap) -> Vector RRF wins!
    hits = rag.search_rag(
        cfg,
        "astronomia y estrellas",
        project_id="p_astro",
        use_embeddings=True,
        embed_model="nomic-embed",
        requester=_fake_embed,
    )
    assert hits
    assert hits[0].method == "hybrid_rrf"
    assert hits[0].source_id == "doc_1"


# ── 2. Dynamic Context Budget Manager + SQLite Rolling Summary ───────────────


def test_dynamic_context_budget_and_persistent_rolling_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    cfg = load_config()

    budget = context_budget.compute_context_budget(8192)
    assert budget.system_tokens == int(8192 * 0.15)
    assert budget.rag_tokens == int(8192 * 0.25)
    assert budget.history_tokens == int(8192 * 0.45)
    assert (
        budget.system_tokens + budget.rag_tokens + budget.history_tokens + budget.response_tokens
        == 8192
    )

    llm_calls: list[str] = []

    def _fake_summary(url: str, *, payload: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        llm_calls.append(str(payload["messages"][-1]["content"]))
        return {"choices": [{"message": {"content": "Resumen acumulado de decisiones clave."}}]}

    long_history = [
        {"role": "user", "content": f"Turno {i}: " + ("detalle técnico importante " * 30)}
        for i in range(1, 9)
    ]
    long_history.append({"role": "user", "content": "¿Cuál fue la decisión final?"})

    _fitted1, meta1 = context_budget.fit_messages_to_context(
        cfg,
        model="demo",
        messages=long_history,
        ctx_size=1500,
        conv_id="conv_roll_42",
        requester=_fake_summary,
    )
    assert meta1["chunked"] is True
    assert meta1["rolling_summary_saved"] is True
    assert meta1["summarized_turns"] == 6
    assert len(llm_calls) >= 1

    # Verify rolling summary persisted in SQLite
    compacted_n, summary_txt = history.get_conversation_summary(cfg, "conv_roll_42")
    assert compacted_n == 6
    assert "Resumen acumulado" in summary_txt

    # Next call with same conv_id reuses persisted rolling summary (0 new summary calls!)
    calls_before = len(llm_calls)
    fitted2, _meta2 = context_budget.fit_messages_to_context(
        cfg,
        model="demo",
        messages=long_history,
        ctx_size=1500,
        conv_id="conv_roll_42",
        requester=_fake_summary,
    )
    assert len(llm_calls) == calls_before
    assert any("Resumen rodante" in str(m.get("content")) for m in fitted2)

    # Deleting the conversation also deletes its rolling summary
    history.save_web_conversation(
        cfg,
        conv_id="conv_roll_42",
        title="Chat largo",
        model="demo",
        messages=long_history,
    )
    assert history.delete_web_conversation(cfg, "conv_roll_42") is True
    assert history.get_conversation_summary(cfg, "conv_roll_42") == (0, "")


# ── 3. Lazy MCP Tool Routing & search_tools Meta-Tool ────────────────────────


def test_lazy_mcp_tool_routing_and_web_ui_search_tools_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    cfg = load_config()

    # Small MCP (<= 10 tools): passed directly without search_tools meta-tool
    small_srv = mcp_client.McpServerConfig(
        id="srv_small",
        name="Small",
        transport="stdio",
        command="uvx",
        cached_tools=[{"name": f"tool_{i}", "description": f"Accion {i}"} for i in range(4)],
    )
    direct_tools, _, _, hint_small = mcp_client.route_mcp_tools([small_srv], "hola")
    assert len(direct_tools) == 4
    assert hint_small == ""

    # Large MCP (> 10 tools, e.g. 24 tools): routed to top-K + llmctl__search_tools
    big_tools = [
        {"name": f"deck_card_{i}", "description": f"Gestiona tarjetas del tablero {i}"}
        for i in range(18)
    ] + [
        {"name": "calendar_list_events", "description": "Lista eventos y reuniones del calendario"},
        {"name": "notes_create", "description": "Crea una nota nueva en Markdown"},
        {"name": "contacts_search", "description": "Busca contactos y teléfonos"},
        {"name": "mail_send", "description": "Envía correos electrónicos"},
    ]
    big_srv = mcp_client.save_mcp_server(
        cfg,
        mcp_client.McpServerConfig(
            id="srv_nc",
            name="Nextcloud",
            transport="stdio",
            command="uvx",
            cached_tools=big_tools,
        ),
    )

    routed, _dispatch, all_by_name, hint_big = mcp_client.route_mcp_tools(
        [big_srv], "¿qué reuniones tengo en el calendario?", direct_limit=10, top_k=6
    )
    assert len(routed) == 7  # top 6 + llmctl__search_tools
    routed_names = [str(t["function"]["name"]) for t in routed]
    assert mcp_client.SEARCH_TOOLS_FN_NAME in routed_names
    assert any("calendar_list_events" in n for n in routed_names)
    assert "Nextcloud" in hint_big

    # Calling execute_search_tools_call dynamically injects matching tools into active_tools
    active_subset = [routed[-1]]  # only search_tools active initially
    res_json = mcp_client.execute_search_tools_call(
        "correo mail", all_by_name, active_subset, limit=3
    )
    res_obj = json.loads(res_json)
    assert res_obj["ok"] is True
    assert any("mail_send" in str(t["function"]["name"]) for t in active_subset)

    # End-to-end Web UI /api/chat test exercising llmctl__search_tools -> dynamic tool call
    step = {"n": 0}

    class FakeToolLlama(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            step["n"] += 1
            if step["n"] == 1:
                # Ask llmctl__search_tools for contacts tool
                resp = {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "tc_1",
                                        "type": "function",
                                        "function": {
                                            "name": mcp_client.SEARCH_TOOLS_FN_NAME,
                                            "arguments": json.dumps({"query": "contactos"}),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
                raw = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            # Turn 2: verify contacts_search was dynamically injected into `tools`!
            tool_names = [str(t["function"]["name"]) for t in (body.get("tools") or [])]
            assert any("contacts_search" in tn for tn in tool_names)
            resp2 = {
                "choices": [
                    {"message": {"role": "assistant", "content": "Herramienta de contactos lista."}}
                ]
            }
            raw2 = json.dumps(resp2).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw2)))
            self.end_headers()
            self.wfile.write(raw2)

    llama_srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeToolLlama)
    cfg.api_root = f"http://127.0.0.1:{llama_srv.server_address[1]}"
    threading.Thread(target=llama_srv.serve_forever, daemon=True).start()

    web_srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0, proxy_enabled=False)
    web_port = web_srv.server_address[1]
    threading.Thread(target=web_srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{web_port}/api/chat",
            data=json.dumps(
                {
                    "model": "demo",
                    "messages": [{"role": "user", "content": "ayudame con tableros"}],
                    "use_mcps": True,
                    "ephemeral": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            out = resp.read().decode("utf-8")
        assert "Herramienta de contactos lista." in out
    finally:
        web_srv.shutdown()
        web_srv.server_close()
        llama_srv.shutdown()
        llama_srv.server_close()


# ── 4. Model-Ordered Scheduler Queue, Concurrency Limit & Retention ──────────


def test_scheduler_model_grouped_queue_concurrency_and_retention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    cfg = load_config()

    # Create 4 due tasks interleaved across models A and B (B currently loaded in VRAM!)
    t1 = scheduler.create_scheduled_task(
        cfg,
        title="A1",
        prompt="p1",
        schedule_expr="* * * * *",
        schedule_label="min",
        model="model-a",
        max_runs=3,
    )
    t2 = scheduler.create_scheduled_task(
        cfg,
        title="B1",
        prompt="p2",
        schedule_expr="* * * * *",
        schedule_label="min",
        model="model-b",
        max_runs=3,
    )
    t3 = scheduler.create_scheduled_task(
        cfg,
        title="A2",
        prompt="p3",
        schedule_expr="* * * * *",
        schedule_label="min",
        model="model-a",
        max_runs=3,
    )
    t4 = scheduler.create_scheduled_task(
        cfg,
        title="B2",
        prompt="p4",
        schedule_expr="* * * * *",
        schedule_label="min",
        model="model-b",
        max_runs=3,
    )

    ordered = scheduler.order_tasks_by_model([t1, t2, t3, t4], loaded_models={"model-b"})
    assert [t.id for t in ordered] == [t2.id, t4.id, t1.id, t3.id]

    # Daemon with max_concurrent=1 runs tasks strictly in grouped order without overlap
    exec_order: list[int] = []
    active_count = {"now": 0, "peak": 0}
    lock = threading.Lock()
    done_ev = threading.Event()

    def _fake_exec(c: Any, tid: int, **kw: Any) -> Any:
        with lock:
            active_count["now"] += 1
            active_count["peak"] = max(active_count["peak"], active_count["now"])
            exec_order.append(tid)
        time.sleep(0.02)
        with lock:
            active_count["now"] -= 1
            if len(exec_order) == 4:
                done_ev.set()

    monkeypatch.setattr(scheduler, "detect_loaded_router_models", lambda c: {"model-b"})
    monkeypatch.setattr(scheduler, "execute_scheduled_task", _fake_exec)

    daemon = scheduler.TaskSchedulerDaemon(cfg, max_concurrent=1)
    triggered = daemon.tick(now=datetime(2026, 12, 6, 12, 0))
    assert triggered == [t2.id, t4.id, t1.id, t3.id]
    assert done_ev.wait(timeout=3.0)
    assert exec_order == [t2.id, t4.id, t1.id, t3.id]
    assert active_count["peak"] == 1
    daemon.stop()

    # Retention: running t1 (max_runs=3) 5 times keeps strictly the latest 3 runs
    monkeypatch.undo()
    _isolate_env(tmp_path, monkeypatch)
    monkeypatch.setattr(
        scheduler,
        "request_json",
        lambda *a, **k: {"choices": [{"message": {"content": "ok"}}]},
    )
    for _ in range(5):
        scheduler.execute_scheduled_task(cfg, t1.id, notify=False)
    runs = scheduler.list_scheduled_runs(cfg, t1.id, limit=20)
    assert len(runs) == 3
