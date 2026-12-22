"""Regression & feature tests for v0.39.0 Round 4 improvements."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from unittest import mock

from llmctl.chat import run_chat
from llmctl.config import AppConfig
from llmctl.mcp_client import McpServerConfig, save_mcp_server
from llmctl.privacy import export_user_data_zip, import_user_data_zip
from llmctl.rag import (
    get_rag_stats,
    index_document,
    index_shared_spaces,
    load_rag_config,
    save_rag_config,
    search_rag,
)
from llmctl.rag_indexer import reindex_workspace_rag
from llmctl.scheduler import create_scheduled_task, execute_scheduled_task
from llmctl.skills import expand_skill_slash_command
from llmctl.ui import Console
from llmctl.user_context import add_user_fact
from llmctl.users import add_user_shared_space, config_for_user, create_user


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


def test_scheduler_chat_mode_injects_context_mcps_and_web_search(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    add_user_fact(cfg, "Ana vive en Madrid", category="perfil")
    save_mcp_server(
        cfg,
        McpServerConfig(
            id="cal1",
            name="Google Calendar",
            transport="http",
            url="http://127.0.0.1:9999/mcp",
            enabled=True,
            last_status="connected",
            cached_tools=[
                {
                    "name": "list_events",
                    "description": "Lista eventos del calendario",
                    "inputSchema": {"type": "object", "properties": {}},
                }
            ],
        ),
    )
    task = create_scheduled_task(
        cfg,
        title="Resumen diario",
        prompt="Dime mis eventos de hoy y busca el tiempo en Madrid",
        model="demo",
        schedule_expr="30 8 * * *",
        schedule_label="Cada día a las 08:30",
        mode="chat",
    )

    seen_payloads: list[dict[str, Any]] = []

    def _fake_req(_url: str, *, payload: dict[str, Any] | None = None, **_kw: Any) -> Any:
        if payload is None:
            return {}
        seen_payloads.append(payload)
        if len(seen_payloads) == 1:
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_ws",
                                    "type": "function",
                                    "function": {
                                        "name": "llmctl__web_search",
                                        "arguments": json.dumps({"query": "tiempo Madrid"}),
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
                        "role": "assistant",
                        "content": "Hoy en Madrid hace 21°C y tienes 1 reunión.",
                    }
                }
            ]
        }

    with (
        mock.patch("llmctl.scheduler.request_json", side_effect=_fake_req),
        mock.patch(
            "llmctl.assistant_tools.execute_builtin_assistant_tool",
            return_value='{"ok": true, "results": [{"title": "Tiempo Madrid", "snippet": "21°C"}]}',
        ) as m_tool,
    ):
        run = execute_scheduled_task(cfg, task.id, notify=False)

    assert run.status == "ok"
    assert "21°C" in run.output_md
    assert m_tool.call_count == 1
    first_msgs = seen_payloads[0]["messages"]
    assert first_msgs[0]["role"] == "system"
    assert "Madrid" in first_msgs[0]["content"]
    tool_names = [
        str((t.get("function") or {}).get("name") or "") for t in seen_payloads[0].get("tools", [])
    ]
    assert "llmctl__web_search" in tool_names
    assert any("list_events" in n for n in tool_names)


def test_expand_skill_slash_command_and_cli_chat_injection(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    sk_dir = cfg.skills_dir / "code-review"
    sk_dir.mkdir(parents=True, exist_ok=True)
    (sk_dir / "SKILL.md").write_text(
        "---\nname: code-review\ndescription: Revisa código paso a paso\n---\n"
        "Revisa seguridad, rendimiento y claridad.\n",
        encoding="utf-8",
    )

    entry1, sys1, prompt1 = expand_skill_slash_command(
        cfg.skills_dir, "/code-review revisa esta función"
    )
    assert entry1 is not None and entry1.name == "code-review"
    assert "Revisa seguridad, rendimiento y claridad" in sys1
    assert prompt1 == "revisa esta función"

    entry2, sys2, prompt2 = expand_skill_slash_command(
        cfg.skills_dir, "/skill code-review analiza main.py"
    )
    assert entry2 is not None and entry2.name == "code-review"
    assert "SKILL ACTIVA: code-review" in sys2
    assert prompt2 == "analiza main.py"

    none_entry, _, unchanged = expand_skill_slash_command(cfg.skills_dir, "/desconocida hola")
    assert none_entry is None
    assert unchanged == "/desconocida hola"

    captured_msgs: list[dict[str, Any]] = []

    def _fake_chat(_url: str, *, payload: dict[str, Any] | None = None, **_kw: Any) -> Any:
        if payload and isinstance(payload.get("messages"), list):
            captured_msgs.extend(payload["messages"])
        return {
            "choices": [{"message": {"role": "assistant", "content": "Revisión completada"}}],
            "usage": {"completion_tokens": 4},
        }

    with mock.patch("llmctl.chat.request_json", side_effect=_fake_chat):
        rc = run_chat(
            "demo",
            cfg,
            Console(json_mode=True),
            prompt="/code-review comprueba este módulo",
            stream=False,
        )
    assert rc == 0
    assert any("SKILL ACTIVA: code-review" in str(m.get("content") or "") for m in captured_msgs)
    assert any(
        m.get("role") == "user" and str(m.get("content") or "") == "comprueba este módulo"
        for m in captured_msgs
    )


def test_rag_level2_auto_embed_and_shared_space_index_and_sync(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path / "central")
    ana = create_user(cfg, username="ana", display_name="Ana")
    ana_cfg = config_for_user(cfg, ana.id)

    # 1) Configure Level 2 embeddings and verify index_document auto-embeds in background
    save_rag_config(ana_cfg, embed_model="nomic-embed", embeddings_enabled=True)

    def _fake_embed(_url: str, *, payload: dict[str, Any] | None = None, **_kw: Any) -> Any:
        n = len(payload.get("input", [])) if payload else 1
        return {"data": [{"index": i, "embedding": [0.1, 0.2, 0.3, 0.4]} for i in range(n)]}

    n_chunks = index_document(
        ana_cfg,
        project_id="",
        source_type="memory",
        source_id="fact_1",
        title="Memoria",
        text="Protocolo de despliegue con Tailscale y puente SSH persistente",
        requester=_fake_embed,
    )
    assert n_chunks >= 1
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        stats = get_rag_stats(ana_cfg)
        if stats["embeddings_total"] >= n_chunks:
            break
        time.sleep(0.05)
    assert get_rag_stats(ana_cfg)["embeddings_total"] >= n_chunks

    # 2) Create a custom SharedSpace assigned to @fedora and verify RAG indexing + ZIP sync
    docs_dir = tmp_path / "docs_ana"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "arquitectura.md").write_text(
        "# Arquitectura Ruta\nSistema de diseño accesible WCAG 2.2 AA para INVÍAS.\n",
        encoding="utf-8",
    )
    add_user_shared_space(
        cfg,
        ana.id,
        name="Docs TFM",
        location=str(docs_dir),
        node_ids=["fedora"],
        description="Documentación compartida con Fedora",
    )

    sp_chunks = index_shared_spaces(ana_cfg)
    assert sp_chunks >= 1
    hits = search_rag(ana_cfg, "accesible WCAG INVÍAS", top_k=5)
    assert any(h.source_type == "shared_space" for h in hits)

    re_stats = reindex_workspace_rag(ana_cfg, compute_embeddings=False)
    assert re_stats["shared_space_chunks"] >= 1

    # Sync bundle for `@fedora` includes the SharedSpace file & rag_config; `@other` excludes it
    zip_other = export_user_data_zip(ana_cfg, sync_node_ref="other-node")
    node_other_cfg = _make_cfg(tmp_path / "node_other")
    imp_other = import_user_data_zip(node_other_cfg, zip_other)
    assert imp_other["shared_space_files"] == 0

    zip_fedora = export_user_data_zip(ana_cfg, sync_node_ref="fedora")
    node_fed_cfg = _make_cfg(tmp_path / "node_fedora")
    imp_fed = import_user_data_zip(node_fed_cfg, zip_fedora)
    assert imp_fed["shared_space_files"] == 1
    assert load_rag_config(node_fed_cfg)["embed_model"] == "nomic-embed"
    assert load_rag_config(node_fed_cfg)["embeddings_enabled"] is True
    fed_hits = search_rag(node_fed_cfg, "accesible WCAG INVÍAS", top_k=5)
    assert any(h.source_type == "shared_space" for h in fed_hits)
