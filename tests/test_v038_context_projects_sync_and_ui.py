"""Tests for adaptive context recovery, project context+web tools, central-node auto-sync,
multi-user vault stats, and refined dated conversations UI."""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import patch

from llmctl.assistant_tools import (
    PROJECT_LOOKUP_FN,
    WEB_SEARCH_FN,
    build_project_and_web_tools,
    execute_builtin_assistant_tool,
    should_enable_web_search_tool,
)
from llmctl.config import AppConfig
from llmctl.context_budget import (
    compute_context_budget,
    estimate_messages_tokens,
    fit_messages_to_context,
    get_runtime_ctx_size,
    parse_ctx_overflow_error,
    record_runtime_ctx_size,
)
from llmctl.history import (
    add_project_file,
    build_project_context_prompt,
    create_project,
    list_web_conversations,
    save_web_conversation,
)
from llmctl.http_client import HttpError
from llmctl.live_sync import NodeSyncDaemon
from llmctl.nodes import (
    NodeLinkConfig,
    load_nodes,
    register_node_with_central,
    save_node_link,
    sync_node_with_central,
)
from llmctl.users import config_for_user, create_user
from llmctl.web_spa import SPA_CSS, SPA_HTML, SPA_JS
from llmctl.web_ui import WebUIState, _make_handler


def _make_cfg(base: Path, *, port: int = 8081) -> AppConfig:
    cfg_dir = base / "config"
    st_dir = base / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    st_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=base / "hf_cache",
        state_dir=st_dir,
        skills_dir=cfg_dir / "skills",
        log_dir=base / "logs",
        api_root=f"http://127.0.0.1:{port}",
    )


def _start_server(cfg: AppConfig) -> tuple[ThreadingHTTPServer, str]:
    st = WebUIState(config=cfg, default_model="demo-model")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(st))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    host, port = srv.server_address
    return srv, f"http://{host}:{port}"


def test_context_overflow_parser_and_hard_budget_compaction(tmp_path: Path) -> None:
    parsed = parse_ctx_overflow_error(
        "request (9760 tokens) exceeds the available context size (8192 tokens), try increasing it"
    )
    assert parsed == (9760, 8192)
    assert parse_ctx_overflow_error("connection refused") is None

    cfg = _make_cfg(tmp_path)
    huge_sys = "Instrucción del proyecto. " + ("detalle importante " * 1800)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": huge_sys},
        {"role": "user", "content": "Turno 1 " + ("texto previo " * 600)},
        {"role": "assistant", "content": "Respuesta 1 " + ("análisis largo " * 600)},
        {"role": "user", "content": "Turno 2 " + ("más contexto " * 600)},
        {"role": "assistant", "content": "Respuesta 2 " + ("más detalles " * 600)},
        {"role": "user", "content": "La propuesta final para revisar ahora mismo."},
    ]
    fitted, info = fit_messages_to_context(
        cfg,
        model="qwen3.6-35b-vision",
        messages=messages,
        ctx_size=8192,
        force_compact=True,
    )
    budget = compute_context_budget(8192)
    assert info["chunked"] is True
    assert estimate_messages_tokens(fitted) <= budget.max_input_tokens
    assert "La propuesta final" in str(fitted[-1]["content"])


def test_api_chat_auto_recovers_from_llama_ctx_overflow(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    srv, base_url = _start_server(cfg)
    calls: list[dict[str, Any]] = []

    def fake_stream(_url: str, *, payload: dict[str, Any], **_kwargs: Any):
        calls.append(payload)
        if len(calls) == 1:
            raise HttpError(
                "HTTP 400: request (9760 tokens) exceeds the available context size (8192 tokens)",
                url=_url,
                status=400,
            )
        yield {"choices": [{"delta": {"content": "Respuesta fluida tras adaptar contexto."}}]}

    try:
        body = json.dumps(
            {
                "model": "qwen3.6-35b-vision",
                "messages": [
                    {"role": "user", "content": "Hola " + ("bloque " * 400)},
                    {"role": "assistant", "content": "Entendido " + ("detalle " * 400)},
                    {"role": "user", "content": "¿Qué opinas de mi propuesta?"},
                ],
                "ephemeral": True,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{base_url}/api/chat",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with (
            patch("llmctl.web_ui.stream_sse_json", side_effect=fake_stream),
            patch("llmctl.web_ui.ensure_model_loaded_for_chat", return_value={}),
            urllib.request.urlopen(req, timeout=10.0) as resp,
        ):
            sse_text = resp.read().decode("utf-8")
        assert len(calls) == 2
        assert "Respuesta fluida tras adaptar contexto." in sse_text
        assert get_runtime_ctx_size(cfg.api_root, "qwen3.6-35b-vision") == 8192
    finally:
        # Clean up cached entry so tests stay isolated
        record_runtime_ctx_size(cfg.api_root, "qwen3.6-35b-vision", 8192)
        srv.shutdown()
        srv.server_close()


def test_project_context_always_consults_files_siblings_and_enables_web_tool(
    tmp_path: Path,
) -> None:
    cfg = _make_cfg(tmp_path)
    proj = create_project(
        cfg,
        name="TFM Ruta INVÍAS",
        description="Sistema de diseño accesible",
        instructions="Prioriza WCAG 2.2 AA.",
    )
    add_project_file(
        cfg,
        proj.id,
        filename="plantilla_tfm.md",
        content="Tipo 3: Sistema de diseño con tokens, Storybook y pruebas WCAG 2.2 AA.",
    )
    save_web_conversation(
        cfg,
        title="Reunión inicial INVÍAS",
        model="demo-model",
        messages=[
            {"role": "user", "content": "El portal invias.gov.co usa Joomla."},
            {"role": "assistant", "content": "Anotado: requiere CSS compatible con Joomla."},
        ],
        project_id=proj.id,
    )

    prompt = build_project_context_prompt(
        cfg,
        proj.id,
        query="Joomla",
        max_tokens=1500,
    )
    assert "plantilla_tfm.md" in prompt
    assert "Reunión inicial INVÍAS" in prompt
    assert "llmctl__web_search" in prompt
    assert "pregunta claramente al usuario" in prompt

    assert should_enable_web_search_tool([{"role": "user", "content": "hola"}], project_id=proj.id)
    tool_names = [t["function"]["name"] for t in build_project_and_web_tools(project_id=proj.id)]
    assert PROJECT_LOOKUP_FN in tool_names
    assert WEB_SEARCH_FN in tool_names

    raw_lookup = execute_builtin_assistant_tool(
        cfg,
        PROJECT_LOOKUP_FN,
        {"query": "Storybook"},
        project_id=proj.id,
    )
    lookup_data = json.loads(raw_lookup)
    assert lookup_data["ok"] is True
    assert lookup_data["found"] is True
    assert any(m["title"] == "plantilla_tfm.md" for m in lookup_data["matches"])


def test_child_node_auto_appears_on_central_and_syncs_automatically(tmp_path: Path) -> None:
    central_cfg = _make_cfg(tmp_path / "central", port=18080)
    node_cfg = _make_cfg(tmp_path / "child_node", port=18081)
    (node_cfg.models_ini).write_text("[qwen-local]\nmodel = /tmp/q.gguf\n", encoding="utf-8")

    # Create a second isolated user on central to verify multi-user stats & isolation
    u2 = create_user(central_cfg, username="ana", display_name="Ana Privada", role="member")
    u2_cfg = config_for_user(central_cfg, u2.id)
    save_web_conversation(
        u2_cfg,
        title="Chat privado de Ana",
        model="demo-model",
        messages=[{"role": "user", "content": "Secreto de Ana"}],
    )

    # Seed one conversation on central (default user) and one on child node
    save_web_conversation(
        central_cfg,
        conv_id="conv_central_1",
        title="Conversación en central",
        model="demo-model",
        messages=[{"role": "user", "content": "Desde el servidor central"}],
    )
    save_web_conversation(
        node_cfg,
        conv_id="conv_node_1",
        title="Conversación en nodo hijo",
        model="qwen-local",
        messages=[{"role": "user", "content": "Desde el portátil"}],
    )

    srv, central_url = _start_server(central_cfg)
    try:
        link = save_node_link(
            node_cfg,
            NodeLinkConfig(
                node_name="Portátil GPU",
                central_url=central_url,
                central_user="default",
                auto_sync=True,
                node_api_url="http://127.0.0.1:18081",
            ),
        )
        reg = register_node_with_central(node_cfg, link)
        assert reg["ok"] is True

        # Central immediately sees the child node registered & online
        central_nodes = load_nodes(central_cfg)
        assert len(central_nodes) == 1
        assert central_nodes[0].name == "Portátil GPU"
        assert central_nodes[0].auto_registered is True
        assert central_nodes[0].last_status == "online"
        assert "qwen-local" in central_nodes[0].cached_models

        # Automatic bidirectional sync exchanges conversations cleanly
        sync_res = sync_node_with_central(node_cfg, link, force=True)
        assert sync_res["ok"] is True
        assert sync_res["pushed"] is True
        assert sync_res["pulled"] is True

        central_ids = {c.id for c in list_web_conversations(central_cfg, project_id=None)}
        node_ids = {c.id for c in list_web_conversations(node_cfg, project_id=None)}
        assert "conv_node_1" in central_ids
        assert "conv_central_1" in node_ids
        # Ana's private data must NEVER leak to default user or child node
        assert "Chat privado de Ana" not in {
            c.title for c in list_web_conversations(node_cfg, project_id=None)
        }

        # Daemon tick runs cleanly in child mode
        daemon = NodeSyncDaemon(node_cfg)
        d_res = daemon.sync_once(force=False)
        assert d_res["ok"] is True

        # GET /api/users exposes clear per-user private vault stats
        with urllib.request.urlopen(f"{central_url}/api/users", timeout=5.0) as resp:
            users_payload = json.loads(resp.read().decode("utf-8"))
        by_id = {u["id"]: u for u in users_payload["users"]}
        assert by_id["default"]["stats"]["nodes"] == 1
        assert by_id["default"]["stats"]["conversations"] >= 2
        assert by_id[u2.id]["stats"]["conversations"] == 1
        assert by_id[u2.id]["stats"]["nodes"] == 0
        assert "users/ana" in by_id[u2.id]["storage_scope"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_refined_ui_markers_dates_settings_and_autosync() -> None:
    for html_marker in (
        'id="convMetaBar"',
        'id="convMetaDate"',
        'id="syncNodesNowBtn"',
        'id="centralNodesOverviewBox"',
        'id="hubActiveUserChip"',
        'id="centralIsolationExplainer"',
        'id="authSessionsCard"',
        'id="revokeOtherSessionsBtn"',
        "Ajustes · Cuenta y usuarios",
    ):
        assert html_marker in SPA_HTML, f"Missing HTML marker: {html_marker}"

    for js_marker in (
        "formatConvShortTime",
        "formatConvFullDate",
        "getConvDateBucket",
        "renderConvMetaBar",
        "loadAuthSessions",
        "/api/auth/sessions",
        "/api/nodes/sync",
        "users_updated",
    ):
        assert js_marker in SPA_JS, f"Missing JS marker: {js_marker}"

    for css_marker in (
        ".conv-date-group",
        ".conv-time-tag",
        ".conv-meta-bar",
        ".user-stats-strip",
        ".collapsible-card",
    ):
        assert css_marker in SPA_CSS, f"Missing CSS marker: {css_marker}"
    assert "toggleNotifFormBtn" not in SPA_JS


def test_multiuser_isolation_for_project_files_commands_research_and_scheduler(
    tmp_path: Path,
) -> None:
    from datetime import datetime

    from llmctl.history import list_project_files, list_projects, record_research_report
    from llmctl.privacy import export_user_data_zip, import_user_data_zip
    from llmctl.scheduler import TaskSchedulerDaemon, create_scheduled_task

    base_cfg = _make_cfg(tmp_path / "central")
    u2 = create_user(base_cfg, username="carlos", display_name="Carlos", role="member")
    u2_cfg = config_for_user(base_cfg, u2.id)

    # Project + uploaded file strictly inside user 2
    p2 = create_project(u2_cfg, name="Proyecto Carlos")
    add_project_file(u2_cfg, p2.id, filename="spec.txt", content="Contenido privado de Carlos.")
    record_research_report(
        u2_cfg,
        topic="Informe secreto Carlos",
        alias="demo-model",
        depth="quick",
        rigor_level=3,
        provider="duckduckgo",
        attachments_json="[]",
        plan_json="{}",
        sources_json="[]",
        report_md="# Secreto de Carlos",
    )

    # Export/import preserves project_files idempotently & supports scopes
    dst_cfg = _make_cfg(tmp_path / "restored")
    zbytes = export_user_data_zip(u2_cfg, scopes=["projects"])
    imp1 = import_user_data_zip(dst_cfg, zbytes)
    assert imp1["projects"] == 1
    assert imp1["project_files"] == 1
    assert imp1["conversations"] == 0
    # Second import must be idempotent (zero duplicate project files)
    imp2 = import_user_data_zip(dst_cfg, zbytes)
    assert imp2["project_files"] == 0
    restored_pid = next(p.id for p in list_projects(dst_cfg))
    restored_projs = list_project_files(dst_cfg, restored_pid, include_content=True)
    assert len(restored_projs) == 1
    assert restored_projs[0].filename == "spec.txt"

    # Multi-user TaskSchedulerDaemon picks up due tasks for non-default users
    task_u2 = create_scheduled_task(
        u2_cfg,
        title="Resumen diario Carlos",
        prompt="Resume tareas",
        schedule_expr="0 9 * * *",
        schedule_label="Diario 09:00",
    )
    daemon = TaskSchedulerDaemon(base_cfg)
    ran_cfgs: list[Path] = []
    with patch("llmctl.scheduler.execute_scheduled_task") as exec_mock:
        exec_mock.side_effect = lambda c, _tid, **_kw: ran_cfgs.append(c.state_dir)
        triggered = daemon.tick(now=datetime(2026, 12, 13, 9, 0))
        if daemon._drain_thread is not None:
            daemon._drain_thread.join(timeout=3.0)
    assert task_u2.id in triggered
    assert u2_cfg.state_dir in ran_cfgs

    # HTTP isolation check for project files, slash commands, and research history
    srv, base_url = _start_server(base_cfg)
    try:
        # POST /api/commands as carlos
        req_cmd = urllib.request.Request(
            f"{base_url}/api/commands",
            data=json.dumps(
                {
                    "name": "resumen",
                    "description": "Mi resumen",
                    "prompt_template": "Resume {{input}}",
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-LLMCTL-User": u2.id},
            method="POST",
        )
        with urllib.request.urlopen(req_cmd, timeout=5.0) as resp:
            assert resp.status == 200

        # Default user must NOT see carlos's command, project files, or research report
        with urllib.request.urlopen(f"{base_url}/api/commands", timeout=5.0) as resp:
            assert json.loads(resp.read())["commands"] == []
        with urllib.request.urlopen(f"{base_url}/api/research/history", timeout=5.0) as resp:
            assert json.loads(resp.read())["reports"] == []

        # Carlos MUST see his own command, project files, and research report
        req_c = urllib.request.Request(f"{base_url}/api/commands", headers={"X-LLMCTL-User": u2.id})
        with urllib.request.urlopen(req_c, timeout=5.0) as resp:
            assert len(json.loads(resp.read())["commands"]) == 1

        req_pf = urllib.request.Request(
            f"{base_url}/api/projects/{p2.id}/files", headers={"X-LLMCTL-User": u2.id}
        )
        with urllib.request.urlopen(req_pf, timeout=5.0) as resp:
            pfiles = json.loads(resp.read())["files"]
            assert len(pfiles) == 1
            assert pfiles[0]["filename"] == "spec.txt"

        req_rh = urllib.request.Request(
            f"{base_url}/api/research/history", headers={"X-LLMCTL-User": u2.id}
        )
        with urllib.request.urlopen(req_rh, timeout=5.0) as resp:
            reports = json.loads(resp.read())["reports"]
            assert len(reports) == 1
            assert reports[0]["topic"] == "Informe secreto Carlos"
    finally:
        srv.shutdown()
        srv.server_close()


def test_homelab_auth_node_sync_can_host_subnodes_shared_space_and_skills(
    tmp_path: Path,
) -> None:
    import pytest

    from llmctl.config import hash_web_password
    from llmctl.history import list_research_reports, record_research_report
    from llmctl.live_sync import StateWatcherDaemon
    from llmctl.nodes import InferenceNode, save_node
    from llmctl.privacy import export_user_data_zip, import_user_data_zip
    from llmctl.users import add_user_shared_space, user_shared_space_roots

    # 1. Central server protected by Homelab password + Bearer API key
    base_central = _make_cfg(tmp_path / "homelab_central", port=18090)
    central_cfg = AppConfig(
        config_file=base_central.config_file,
        models_ini=base_central.models_ini,
        hf_cache=base_central.hf_cache,
        state_dir=base_central.state_dir,
        skills_dir=base_central.skills_dir,
        log_dir=base_central.log_dir,
        api_root=base_central.api_root,
        api_key="super-secret-node-token",
        homelab_enabled=True,
        homelab_require_login=True,
        homelab_password_hash=hash_web_password("homelab-pass"),
    )
    node_cfg = _make_cfg(tmp_path / "homelab_child", port=18091)

    srv, central_url = _start_server(central_cfg)
    try:
        # Without central_api_key -> 401 rejected
        bad_link = save_node_link(
            node_cfg,
            NodeLinkConfig(
                node_name="Nodo Seguro",
                central_url=central_url,
                node_api_url="http://127.0.0.1:18091",
            ),
        )
        res_unauth = register_node_with_central(node_cfg, bad_link)
        assert res_unauth["ok"] is False
        assert res_unauth.get("status_code") == 401

        # With central_api_key -> succeeds & to_dict() never leaks raw key
        good_link = save_node_link(
            node_cfg,
            NodeLinkConfig(
                node_name="Nodo Seguro",
                central_url=central_url,
                node_api_url="http://127.0.0.1:18091",
                central_api_key="super-secret-node-token",
            ),
        )
        pub_link = good_link.to_dict()
        assert pub_link["has_central_api_key"] is True
        assert "central_api_key" not in pub_link

        res_auth = register_node_with_central(node_cfg, good_link)
        assert res_auth["ok"] is True
        sync_auth = sync_node_with_central(node_cfg, good_link, force=True)
        assert sync_auth["ok"] is True
    finally:
        srv.shutdown()
        srv.server_close()

    # 2. can_host_subnodes=False prevents attaching child nodes
    leaf_parent = save_node(
        base_central,
        InferenceNode(
            id="n_leaf_only",
            name="Leaf Only",
            api_url="http://127.0.0.1:18099",
            can_host_subnodes=False,
        ),
    )
    with pytest.raises(ValueError, match="no permite alojar sub-nodos"):
        save_node(
            base_central,
            InferenceNode(
                id="n_sub_bad",
                name="Sub Bad",
                api_url="http://127.0.0.1:18100",
                parent_node_id=leaf_parent.id,
            ),
        )

    # 3. SharedSpace materializes directory on disk & exposes root
    sp_dir = tmp_path / "shared_docs_team"
    add_user_shared_space(base_central, "default", name="Docs", location=str(sp_dir))
    assert sp_dir.is_dir()
    assert sp_dir in user_shared_space_roots(base_central, "default")

    # 4. Research reports + skills round-trip cleanly in privacy export/import
    sk_dir = base_central.skills_dir / "mi-skill"
    sk_dir.mkdir(parents=True, exist_ok=True)
    (sk_dir / "SKILL.md").write_text("---\nname: mi-skill\ndescription: Demo\n---\nHola", "utf-8")
    record_research_report(
        base_central,
        topic="Informe backup completo",
        alias="demo-model",
        depth="quick",
        rigor_level=3,
        provider="duckduckgo",
        attachments_json="[]",
        plan_json="{}",
        sources_json="[]",
        report_md="# Contenido informe",
    )
    zbytes = export_user_data_zip(base_central)
    restored = _make_cfg(tmp_path / "restored_full")
    imp = import_user_data_zip(restored, zbytes)
    assert imp["research_reports"] == 1
    assert imp["skills"] == 1
    assert (restored.skills_dir / "mi-skill" / "SKILL.md").is_file()
    assert len(list_research_reports(restored)) == 1

    # 5. StateWatcherDaemon watches secondary users & tags user_id
    u2 = create_user(base_central, username="elena", display_name="Elena", role="member")
    u2_cfg = config_for_user(base_central, u2.id)
    watcher = StateWatcherDaemon(base_central)
    watcher.poll_once(check_router=False)
    u2_cfg.state_dir.mkdir(parents=True, exist_ok=True)
    (u2_cfg.state_dir / "user_memory.json").write_text('{"enabled":true,"facts":[]}', "utf-8")
    emitted = watcher.poll_once(check_router=False)
    assert "memory_updated" in emitted

    # 6. UI markers for new settings & controls
    for m in (
        'id="customCommandsCard"',
        'id="skillsAndRagCard"',
        'id="nodeLinkCentralKeyInput"',
        'id="nodeEditCentralKeyInput"',
    ):
        assert m in SPA_HTML
    assert "node-ed-subnodes" in SPA_JS
    assert "/api/skills" in SPA_JS
    assert "/api/rag/stats" in SPA_JS
