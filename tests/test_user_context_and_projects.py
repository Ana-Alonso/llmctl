"""Offline tests for User Memory, Isolated Projects, MCP Catalog, and Scheduled Run deletion."""

from __future__ import annotations

import json
import os
import stat
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from llmctl import history, mcp_client, scheduler, user_context, web_ui
from llmctl.config import load_config
from llmctl.presets import add_preset


def _make_config(tmp_path: Path) -> Any:
    ini = tmp_path / "models.ini"
    add_preset(ini, "gemma-4", "google/gemma-4:Q4_K_M")
    return load_config(
        config_path=tmp_path / "config.toml",
        ini_override=ini,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )


def test_user_memory_crud_dedup_and_learning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_config(tmp_path)
    assert user_context.load_user_memory(cfg).facts == []
    assert user_context.build_user_context_prompt(cfg) == ""

    f1 = user_context.add_user_fact(cfg, "Usa Linux en escritorio", category="tecnologia")
    assert f1 is not None
    # Duplicate or substring must be ignored
    assert user_context.add_user_fact(cfg, "usa linux en escritorio", category="tecnologia") is None

    mem_path = user_context.user_memory_path(cfg)
    assert mem_path.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(mem_path.stat().st_mode) == 0o600

    prompt_blk = user_context.build_user_context_prompt(cfg)
    assert "Usa Linux en escritorio" in prompt_blk

    # Disabled memory produces empty context prompt and skips learning
    user_context.set_user_memory_enabled(cfg, False)
    assert user_context.build_user_context_prompt(cfg) == ""
    assert (
        user_context.learn_from_exchange(
            cfg, model="gemma-4", user_message="Vivo en Madrid y programo en Rust"
        )
        == []
    )
    user_context.set_user_memory_enabled(cfg, True)

    # Learning strips <think>...</think> and saves extracted JSON facts
    monkeypatch.setattr(
        user_context,
        "request_json",
        lambda *_a, **_k: {
            "choices": [
                {
                    "message": {
                        "content": (
                            "<think>analizando</think>"
                            '{"facts": [{"text": "Vive en Miranda de Ebro", "category": "perfil"},'
                            ' {"text": "Prefiere respuestas concisas", "category": "preferencia"}]}'
                        )
                    }
                }
            ]
        },
    )
    learned = user_context.learn_from_exchange(
        cfg,
        model="gemma-4",
        user_message="Vivo en Miranda de Ebro y prefiero respuestas concisas",
        assistant_message="¡Anotado!",
        conv_id="conv-1",
    )
    assert len(learned) == 2
    assert len(user_context.load_user_memory(cfg).facts) == 3

    assert user_context.delete_user_fact(cfg, f1.id) is True
    assert user_context.delete_user_fact(cfg, "nonexistent") is False
    assert user_context.clear_user_memory(cfg) == 2
    assert user_context.load_user_memory(cfg).facts == []


def test_isolated_projects_crud_and_cross_conversation_context(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    p_a = history.create_project(
        cfg,
        name="Tesis Clima",
        description="Investigación climática",
        instructions="Usa tono académico estricto.",
        color="#34d399",
    )
    p_b = history.create_project(
        cfg,
        name="Recetas Cocina",
        instructions="Solo recetas vegetarianas.",
        color="#fbbf24",
    )

    c_a1 = history.save_web_conversation(
        cfg,
        title="Modelos IPCC",
        model="gemma-4",
        project_id=p_a.id,
        messages=[
            {"role": "user", "content": "Analiza el escenario SSP2-4.5 del IPCC AR6"},
            {"role": "assistant", "content": "El escenario SSP2-4.5 proyecta 2.7C."},
        ],
    )
    c_a2 = history.save_web_conversation(
        cfg,
        title="Gráficas de temperatura",
        model="gemma-4",
        project_id=p_a.id,
        messages=[{"role": "user", "content": "Prepara las gráficas de anomalías"}],
    )
    history.save_web_conversation(
        cfg,
        title="Salsa de queso",
        model="gemma-4",
        project_id=p_b.id,
        messages=[{"role": "user", "content": "Receta secreta de queso cheddar"}],
    )
    history.save_web_conversation(
        cfg,
        title="Charla suelta",
        model="gemma-4",
        messages=[{"role": "user", "content": "Hola charla general independiente"}],
    )

    # Strict scoping of conversation lists
    assert len(history.list_web_conversations(cfg, project_id=p_a.id)) == 2
    assert len(history.list_web_conversations(cfg, project_id=p_b.id)) == 1
    assert len(history.list_web_conversations(cfg, project_id="")) == 1
    assert history.count_web_conversations(cfg, project_id=p_a.id) == 2

    # Isolated project context includes sibling chat in Project A, NEVER Project B or general chats
    ctx_a = history.build_project_context_prompt(cfg, p_a.id, exclude_conv_id=c_a2.id)
    assert "Tesis Clima" in ctx_a
    assert "tono académico estricto" in ctx_a
    assert "SSP2-4.5" in ctx_a
    assert "queso cheddar" not in ctx_a
    assert "charla general independiente" not in ctx_a

    # Update & delete project
    upd = history.update_project(cfg, p_a.id, instructions="Actualizado a APA 7.")
    assert upd is not None and upd.instructions == "Actualizado a APA 7."
    assert upd.conversation_count == 2
    assert c_a1.project_id == p_a.id

    assert history.delete_project(cfg, p_b.id) is True
    assert history.get_project(cfg, p_b.id) is None
    assert history.list_web_conversations(cfg, project_id=p_b.id) == []


def test_web_ui_v090_memory_projects_mcp_catalog_and_run_deletion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web_ui, "check_json_endpoint", lambda *_a, **_k: (True, {"status": "ok"}))
    cfg = _make_config(tmp_path)
    srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0, default_model="gemma-4")
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def _req(
        path: str, *, method: str = "GET", body: dict[str, Any] | None = None
    ) -> tuple[int, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        hdrs = {"Content-Type": "application/json"} if data is not None else {}
        r = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(r, timeout=5.0) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    try:
        # 1. SPA HTML contains all 4 new UI surfaces
        with urllib.request.urlopen(f"{base}/", timeout=5.0) as resp:
            html_out = resp.read().decode("utf-8")
            assert "memoryView" in html_out
            assert "projectView" in html_out
            assert "mcpCatalogGrid" in html_out
            assert "sched-runs-drawer" in html_out
            assert "run-item" in html_out

        # 2. Popular MCP catalog returned on GET /api/mcps
        st_m, mcp_data = _req("/api/mcps")
        assert st_m == 200
        assert len(mcp_data["catalog"]) == len(mcp_client.POPULAR_MCP_CATALOG)
        cat_names = {c["name"] for c in mcp_data["catalog"]}
        assert {
            "Fetch Web",
            "Filesystem",
            "Obsidian Vault",
            "Notion",
            "Todoist",
            "Home Assistant",
        }.issubset(cat_names)
        assert "GitHub" not in cat_names
        assert "Playwright Browser" not in cat_names

        # 3. User memory endpoints
        st_mf, mf = _req(
            "/api/memory/facts",
            method="POST",
            body={"text": "Usa GPU dedicada de 8 GB", "category": "tecnologia"},
        )
        assert st_mf == 201
        fact_id = mf["fact"]["id"]
        st_mg, mg = _req("/api/memory")
        assert st_mg == 200 and len(mg["facts"]) == 1

        # 4. Projects endpoints + isolated chat injection vs ephemeral chat
        st_p, p_created = _req(
            "/api/projects",
            method="POST",
            body={"name": "Proyecto Alpha", "instructions": "Responde en formato lista."},
        )
        assert st_p == 201
        pid = p_created["project"]["id"]

        st_pu, p_upd = _req(
            f"/api/projects/{pid}",
            method="POST",
            body={"description": "Desc Alpha"},
        )
        assert st_pu == 200 and p_upd["project"]["description"] == "Desc Alpha"

        captured_payloads: list[dict[str, Any]] = []

        def _fake_stream(_url: str, *, payload: dict[str, Any], **_k: Any) -> Any:
            captured_payloads.append(payload)
            return iter([{"choices": [{"delta": {"content": "Respuesta OK"}}]}])

        monkeypatch.setattr(web_ui, "stream_sse_json", _fake_stream)
        monkeypatch.setattr(web_ui, "learn_from_exchange", lambda *_a, **_k: [])

        # Non-ephemeral chat inside project -> injects BOTH project instructions & user memory
        req_chat = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "gemma-4",
                    "messages": [{"role": "user", "content": "Hola proyecto"}],
                    "project_id": pid,
                    "ephemeral": False,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_chat, timeout=5.0) as resp:
            assert "Respuesta OK" in resp.read().decode("utf-8")
        sys_msg = captured_payloads[-1]["messages"][0]
        assert sys_msg["role"] == "system"
        assert "Proyecto Alpha" in sys_msg["content"]
        assert "Usa GPU dedicada de 8 GB" in sys_msg["content"]

        # Ephemeral chat outside project -> does NOT inject user memory
        req_temp = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "gemma-4",
                    "messages": [{"role": "user", "content": "Pregunta temporal"}],
                    "ephemeral": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_temp, timeout=5.0) as resp:
            assert "Respuesta OK" in resp.read().decode("utf-8")
        assert captured_payloads[-1]["messages"][0]["role"] == "user"

        # Memory toggle & deletion endpoints
        st_mt, mt = _req("/api/memory/toggle", method="POST", body={"enabled": False})
        assert st_mt == 200 and mt["enabled"] is False
        st_md, md = _req(f"/api/memory/facts/{fact_id}", method="DELETE")
        assert st_md == 200 and md["deleted"] is True
        st_mc, mc = _req("/api/memory", method="DELETE")
        assert st_mc == 200 and mc["cleared"] == 0

        # Project detail & delete
        st_pg, pg = _req(f"/api/projects/{pid}")
        assert st_pg == 200 and pg["project"]["name"] == "Proyecto Alpha"
        st_pd, pd = _req(f"/api/projects/{pid}", method="DELETE")
        assert st_pd == 200 and pd["deleted"] is True

        # 5. Scheduled runs single delete & clear all runs
        task = scheduler.create_scheduled_task(
            cfg,
            title="Tarea prueba",
            prompt="Di hola",
            schedule_expr="0 9 * * *",
            schedule_label="Diario · 09:00",
            model="gemma-4",
        )
        monkeypatch.setattr(
            scheduler,
            "request_json",
            lambda *_a, **_k: {"choices": [{"message": {"content": "Salida de prueba"}}]},
        )
        r1 = scheduler.execute_scheduled_task(cfg, task.id, notify=False)
        r2 = scheduler.execute_scheduled_task(cfg, task.id, notify=False)
        r3 = scheduler.execute_scheduled_task(cfg, task.id, notify=False)

        st_d1, d1 = _req(f"/api/schedules/runs/{r1.id}", method="DELETE")
        assert st_d1 == 200 and d1["deleted"] is True
        assert len(scheduler.list_scheduled_runs(cfg, task.id)) == 2

        st_da, da = _req(f"/api/schedules/{task.id}/runs", method="DELETE")
        assert st_da == 200 and da["deleted_count"] == 2
        assert scheduler.list_scheduled_runs(cfg, task.id) == []
        assert r2.id != r3.id
        # Task itself must remain intact after clearing its run history
        assert scheduler.get_scheduled_task(cfg, task.id) is not None
    finally:
        srv.shutdown()
        srv.server_close()
