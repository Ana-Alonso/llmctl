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
from llmctl.node_sync import sync_node_with_central
from llmctl.nodes import (
    NodeLinkConfig,
    load_nodes,
    register_node_with_central,
    save_node_link,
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


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=25.0) as resp:
        return int(resp.status), json.loads(resp.read().decode("utf-8"))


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
        assert "users/ana" in by_id[u2.id]["storage_scope"].replace("\\", "/")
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


# ---------------------------------------------------------------------------
# 6. Round 2 deep audit fixes: CLI user scoping, auto-RAG, Telegram multi-user
#    + /project, WebUIState/SSE isolation, scheduler/research ctx overflow,
#    conversation move, doctor/SSH/RAG config endpoints
# ---------------------------------------------------------------------------


def test_round2_cli_user_scoping_and_import_auto_rag_reindex(tmp_path: Path) -> None:
    from llmctl.cli import _cli_user_config
    from llmctl.history import add_project_file, create_project, list_projects
    from llmctl.privacy import export_user_data_zip, import_user_data_zip
    from llmctl.rag import search_rag
    from llmctl.users import create_user, set_active_cli_user_id

    base_cfg = _make_cfg(tmp_path / "cli_base")
    u_carlos = create_user(base_cfg, username="carlos", display_name="Carlos", role="member")
    set_active_cli_user_id(base_cfg, u_carlos.id)

    scoped = _cli_user_config(base_cfg)
    assert scoped.state_dir != base_cfg.state_dir
    assert u_carlos.id in str(scoped.state_dir)

    # Create project + file, export ZIP, import into fresh config -> RAG auto-reindexed
    proj = create_project(scoped, name="TFM Ruta", description="Accesibilidad WCAG 2.2")
    add_project_file(
        scoped,
        proj.id,
        filename="tokens.md",
        content="Los tokens de contraste alto usan color #0F766E y tipografía Atkinson.",
    )
    zbytes = export_user_data_zip(scoped)
    fresh = _make_cfg(tmp_path / "fresh_import")
    imp = import_user_data_zip(fresh, zbytes)
    assert imp["projects"] == 1
    assert imp["project_files"] == 1

    imported_projs = list_projects(fresh)
    assert len(imported_projs) == 1
    hits = search_rag(fresh, "Atkinson contraste", project_id=imported_projs[0].id)
    assert any("Atkinson" in h.content for h in hits)


def test_round2_web_ui_state_and_sse_user_isolation(tmp_path: Path) -> None:
    from llmctl.attachments import Attachment
    from llmctl.notifications import dispatch_task_notifications, get_notification_bus
    from llmctl.research import ResearchPlan
    from llmctl.scheduler import create_scheduled_task
    from llmctl.users import config_for_user, create_user
    from llmctl.web_ui import WebUIState

    base_cfg = _make_cfg(tmp_path / "iso_state")
    u2 = create_user(base_cfg, username="marta", display_name="Marta", role="member")
    u2_cfg = config_for_user(base_cfg, u2.id)
    state = WebUIState(base_cfg)

    att = Attachment(
        name="privado.txt",
        kind="text",
        mime_type="text/plain",
        size_bytes=13,
        text="secreto marta",
    )
    att_id = state.store_attachment(att, user_id=u2.id)
    assert len(state.get_attachments([att_id], user_id=u2.id)) == 1
    assert state.get_attachments([att_id], user_id="default") == []
    assert state.delete_attachment(att_id, user_id="default") is False
    assert state.delete_attachment(att_id, user_id=u2.id) is True

    plan = ResearchPlan(
        topic="Privado", title="Plan Privado", objective="Objetivo", sections=[], queries=[]
    )
    plan_id = state.store_plan(plan, [], [], user_id=u2.id)
    assert state.get_plan(plan_id, user_id="default") is None
    assert state.get_plan(plan_id, user_id=u2.id) is not None

    job = state.create_job(user_id=u2.id)
    assert state.get_job(job.job_id, user_id="default") is None
    assert state.get_job(job.job_id, user_id=u2.id) is job

    # SSE scheduled_done carries inferred user_id from u2_cfg
    bus = get_notification_bus()
    q = bus.subscribe()
    try:
        task = create_scheduled_task(
            u2_cfg,
            title="Informe Marta",
            prompt="Resume estado",
            schedule_expr="0 9 * * *",
            schedule_label="Diario 09:00",
        )
        dispatch_task_notifications(
            u2_cfg,
            task_id=task.id,
            title=task.title,
            output_md="Todo listo",
            status="ok",
            ran_at="2026-12-13 09:00",
        )
        ev = q.get(timeout=1.0)
        assert ev["event"] == "scheduled_done"
        assert ev["user_id"] == u2.id
    finally:
        bus.unsubscribe(q)


def test_round2_telegram_project_command_and_multiuser_daemon(tmp_path: Path) -> None:
    from llmctl.history import add_project_file, create_project
    from llmctl.notifications import save_notification_settings
    from llmctl.telegram_bot import (
        TelegramAssistantDaemon,
        handle_telegram_command,
        load_active_telegram_project_id,
    )
    from llmctl.users import config_for_user, create_user

    base_cfg = _make_cfg(tmp_path / "tg_multi")
    u2 = create_user(base_cfg, username="sofia", display_name="Sofia", role="member")
    u2_cfg = config_for_user(base_cfg, u2.id)
    save_notification_settings(
        u2_cfg,
        {
            "telegram_enabled": True,
            "telegram_assistant_enabled": True,
            "telegram_bot_token": "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345",
            "telegram_chat_id": "777888",
        },
    )

    proj = create_project(u2_cfg, name="Proyecto INVÍAS", description="Sistema de diseño Ruta")
    add_project_file(u2_cfg, proj.id, filename="spec.txt", content="Norma WCAG 2.2 AA obligatoria.")

    def fake_health(_cfg: AppConfig) -> tuple[bool, dict[str, Any]]:
        return (
            True,
            {
                "active": True,
                "host": "test-host",
                "loaded_models": ["m1"],
                "available_models": ["m1"],
            },
        )

    reply_set = handle_telegram_command(u2_cfg, "/project INVÍAS", health_checker=fake_health)
    assert "Proyecto INVÍAS" in reply_set
    assert load_active_telegram_project_id(u2_cfg) == proj.id

    captured_payloads: list[dict[str, Any]] = []

    def fake_requester(_url: str, *, method: str = "POST", payload: Any = None, **_kw: Any) -> Any:
        captured_payloads.append(payload)
        return {"choices": [{"message": {"content": "Aplica WCAG 2.2 AA según spec.txt."}}]}

    ans = handle_telegram_command(
        u2_cfg,
        "¿Qué norma exige spec.txt?",
        requester=fake_requester,
        health_checker=fake_health,
    )
    assert "WCAG 2.2 AA" in ans
    sys_msg = captured_payloads[0]["messages"][0]["content"]
    assert "Proyecto INVÍAS" in sys_msg
    assert "spec.txt" in sys_msg

    # Multi-user daemon routes update to u2_cfg without colliding with default
    daemon = TelegramAssistantDaemon(base_cfg)
    sent: list[tuple[str, str]] = []
    ok = daemon.process_update(
        {"message": {"chat": {"id": 777888}, "text": "/project off"}},
        allowed_chat_id="777888",
        bot_token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345",
        user_config=u2_cfg,
        reply_fn=lambda _tok, cid, txt: (sent.append((cid, txt)), (True, "ok"))[1],
        command_fn=lambda cfg, txt, **_kw: handle_telegram_command(
            cfg, txt, health_checker=fake_health
        ),
    )
    assert ok is True
    assert load_active_telegram_project_id(u2_cfg) == ""
    snap_u2 = daemon.status_snapshot(u2_cfg)
    snap_def = daemon.status_snapshot(base_cfg)
    assert snap_u2["configured"] is True
    assert snap_u2["messages_handled"] == 1
    assert snap_def["messages_handled"] == 0


def test_round2_scheduler_and_research_ctx_overflow_recovery(tmp_path: Path) -> None:
    from llmctl.http_client import HttpError
    from llmctl.research import _chat_completion
    from llmctl.scheduler import create_scheduled_task, execute_scheduled_task

    cfg = _make_cfg(tmp_path / "ctx_sched_res")
    task = create_scheduled_task(
        cfg,
        title="Resumen diario",
        prompt="Analiza " + ("detalle importante " * 120),
        schedule_expr="0 8 * * *",
        schedule_label="Diario 08:00",
        model="local-8k",
    )

    sched_calls = 0

    def flaky_sched_req(_url: str, *, method: str = "POST", payload: Any = None, **_kw: Any) -> Any:
        nonlocal sched_calls
        if "/chat/completions" not in _url:
            return {}
        sched_calls += 1
        if sched_calls == 1:
            raise HttpError(
                "HTTP 400: request (9500 tokens) exceeds the available context size (4096 tokens)",
                url="http://127.0.0.1:8081/v1/chat/completions",
                status=400,
            )
        return {"choices": [{"message": {"content": "Resumen recuperado OK"}}]}

    with patch("llmctl.scheduler.request_json", side_effect=flaky_sched_req):
        out = execute_scheduled_task(cfg, task.id, notify=False)
    assert out.status == "ok"
    assert "Resumen recuperado OK" in out.output_md
    assert sched_calls == 2

    res_calls = 0

    def flaky_res_req(_url: str, *, method: str = "POST", payload: Any = None, **_kw: Any) -> Any:
        nonlocal res_calls
        res_calls += 1
        if res_calls == 1:
            raise HttpError(
                "HTTP 400: request (9000 tokens) exceeds the available context size (4096 tokens)",
                url="http://127.0.0.1:8081/v1/chat/completions",
                status=400,
            )
        return {"choices": [{"message": {"content": "Síntesis OK"}}]}

    with patch("llmctl.research.request_json", side_effect=flaky_res_req):
        res_obj = _chat_completion(
            "local-8k",
            [
                {"role": "system", "content": "Investigador"},
                {"role": "user", "content": "Texto largo " * 200},
            ],
            cfg,
        )
    assert res_obj["choices"][0]["message"]["content"] == "Síntesis OK"
    assert res_calls == 2


def test_round2_move_conversation_health_ssh_and_rag_endpoints(tmp_path: Path) -> None:
    from llmctl.history import create_project, get_web_conversation, save_web_conversation
    from llmctl.rag import search_rag
    from llmctl.web_ui import SPA_HTML, SPA_JS

    cfg = _make_cfg(tmp_path / "web_r2")
    p1 = create_project(cfg, name="Proyecto A")
    p2 = create_project(cfg, name="Proyecto B")
    conv = save_web_conversation(
        cfg,
        title="Chat móvil",
        model="demo",
        messages=[{"role": "user", "content": "Información clave sobre telescopios"}],
        project_id=p1.id,
    )

    srv, base_url = _start_server(cfg)
    try:
        # 1. Move conversation via PUT /api/conversations/<id>
        st_mv, body_mv = _http_json(
            f"{base_url}/api/conversations/{conv.id}",
            method="PUT",
            payload={"project_id": p2.id},
        )
        assert st_mv == 200
        assert body_mv["conversation"]["project_id"] == p2.id
        reloaded = get_web_conversation(cfg, conv.id)
        assert reloaded is not None and reloaded.project_id == p2.id
        # RAG updated to p2
        assert search_rag(cfg, "telescopios", project_id=p2.id)
        assert search_rag(cfg, "telescopios", project_id=p1.id) == []

        # 2. Health endpoint includes doctor checks + RAG stats
        st_h, body_h = _http_json(f"{base_url}/api/system/health?lines=20")
        assert st_h == 200
        assert isinstance(body_h.get("checks"), list) and len(body_h["checks"]) >= 4
        assert "rag" in body_h

        # 3. SSH sessions endpoint responds cleanly
        st_ssh, body_ssh = _http_json(f"{base_url}/api/ssh")
        assert st_ssh == 200
        assert isinstance(body_ssh.get("connections"), list)

        # 4. RAG reindex persists embed_model preference & returns fresh stats
        st_rag, body_rag = _http_json(
            f"{base_url}/api/rag/reindex",
            method="POST",
            payload={"embeddings": False, "embed_model": "nomic-embed-text"},
        )
        assert st_rag == 200
        assert body_rag["ok"] is True
        st_rs, body_rs = _http_json(f"{base_url}/api/rag/stats")
        assert st_rs == 200
        assert body_rs["configured_embed_model"] == "nomic-embed-text"
    finally:
        srv.shutdown()
        srv.server_close()

    for marker in (
        'id="convMetaProjectSelect"',
        'id="memRagEmbedInput"',
        'id="sshSessionsCard"',
        'id="memOwnerBadge"',
        'id="memShareScopeBadge"',
    ):
        assert marker in SPA_HTML
    assert "/api/ssh" in SPA_JS
    assert "convMetaProjectSelect" in SPA_JS


def test_round2_central_user_scoped_node_sync_and_users_nodes_list(tmp_path: Path) -> None:
    """Syncing a child node bound to a specific central_user isolates its memory & exposes
    the node directly under that user in GET /api/users."""
    from llmctl.user_context import add_user_fact, load_user_memory

    central_cfg = _make_cfg(tmp_path / "central_scoped", port=18110)
    node_cfg = _make_cfg(tmp_path / "node_fedora", port=18111)
    u_ana = create_user(central_cfg, username="ana", display_name="Ana", role="member")
    ana_cfg = config_for_user(central_cfg, u_ana.id)

    add_user_fact(node_cfg, "Trabajo en accesibilidad WCAG 2.2 para INVÍAS", category="proyecto")

    srv, central_url = _start_server(central_cfg)
    try:
        link = save_node_link(
            node_cfg,
            NodeLinkConfig(
                node_name="fedora",
                central_url=central_url,
                central_user=u_ana.id,
                node_api_url="http://127.0.0.1:18111",
            ),
        )
        reg = register_node_with_central(node_cfg, link)
        assert reg["ok"] is True
        assert any(n.slug == "fedora" for n in load_nodes(ana_cfg))
        assert load_nodes(central_cfg) == []

        sync_res = sync_node_with_central(node_cfg, link, force=True)
        assert sync_res["ok"] is True

        # Memory synced strictly into Ana's vault, NOT default!
        ana_facts = [f.text for f in load_user_memory(ana_cfg).facts]
        def_facts = [f.text for f in load_user_memory(central_cfg).facts]
        assert any("INVÍAS" in t for t in ana_facts)
        assert not any("INVÍAS" in t for t in def_facts)

        # GET /api/users exposes Ana's linked @fedora node directly under her profile
        st_u, body_u = _http_json(f"{central_url}/api/users")
        assert st_u == 200
        ana_row = next(u for u in body_u["users"] if u["id"] == u_ana.id)
        def_row = next(u for u in body_u["users"] if u["id"] == "default")
        assert any(n["slug"] == "fedora" for n in ana_row["nodes"])
        assert ana_row["stats"]["memory_facts"] >= 1
        assert def_row["nodes"] == []
    finally:
        srv.shutdown()
        srv.server_close()


def test_round2_edge_cases_security_telegram_ctx_and_endpoints(tmp_path: Path) -> None:
    """Cover security path guards, live ctx fallbacks, Telegram /project edges, and API errors."""
    import urllib.error

    import pytest

    from llmctl.context_budget import _live_props_ctx_size, _live_router_ctx_size
    from llmctl.telegram_bot import get_active_telegram_status, handle_telegram_command
    from llmctl.users import add_user_shared_space, update_user_sharing_policy

    cfg = _make_cfg(tmp_path / "edge_cases", port=19999)

    # 1. Path traversal rejected in shared spaces & shared root; default folder created safely
    with pytest.raises(ValueError):
        add_user_shared_space(cfg, "default", name="Bad", location="../../etc/passwd")
    with pytest.raises(ValueError):
        update_user_sharing_policy(cfg, "default", shared_root="/tmp/a/../b")
    sp_default = add_user_shared_space(cfg, "default", name="Equipo Docs", location="")
    assert Path(sp_default.location).is_dir()

    # 2. Live ctx size queries abort fast on network error and parse /props & /slots
    def _net_fail(_url: str, **_kw: Any) -> Any:
        raise HttpError("refused", url="http://127.0.0.1:9999/models", status=None)

    assert _live_router_ctx_size(cfg, "uncached-edge-model", requester=_net_fail) is None
    assert _live_props_ctx_size(cfg, requester=_net_fail) is None
    assert (
        _live_props_ctx_size(
            cfg,
            requester=lambda _u, **_k: {"default_generation_settings": {"n_ctx": 16384}},
        )
        == 16384
    )
    assert (
        _live_props_ctx_size(
            cfg,
            requester=lambda u, **_k: [{"n_ctx": 12288}] if u.endswith("/slots") else {},
        )
        == 12288
    )
    assert (
        _live_router_ctx_size(
            cfg,
            "qwen-test",
            requester=lambda _u, **_k: {
                "data": [
                    {
                        "id": "qwen-test",
                        "status": {"args": ["--ctx-size", "24576"]},
                    }
                ]
            },
        )
        == 24576
    )

    # 3. Telegram /project list empty, missing match, active /status, and idle status snapshot
    def fake_health(_cfg: AppConfig) -> tuple[bool, dict[str, Any]]:
        return (
            True,
            {
                "active": True,
                "host": "edge-host",
                "loaded_models": ["m1"],
                "available_models": ["m1"],
            },
        )

    assert "No hay proyectos" in handle_telegram_command(
        cfg, "/project", health_checker=fake_health
    )
    proj = create_project(cfg, name="Proyecto Edge")
    assert "Proyecto Edge" in handle_telegram_command(cfg, "/project", health_checker=fake_health)
    assert "No encontré" in handle_telegram_command(
        cfg, "/project inexistente", health_checker=fake_health
    )
    handle_telegram_command(cfg, f"/project {proj.id}", health_checker=fake_health)
    st_reply = handle_telegram_command(cfg, "/status", health_checker=fake_health)
    assert "Proyecto Edge" in st_reply
    idle_snap = get_active_telegram_status(cfg)
    assert idle_snap["running"] is False

    # 3b. TelegramAssistantDaemon._user_configs & start/stop lifecycle
    from llmctl.telegram_bot import TelegramAssistantDaemon

    create_user(cfg, username="luis", display_name="Luis", role="member")
    tg_daemon = TelegramAssistantDaemon(cfg, poll_timeout=2)
    assert len(tg_daemon._user_configs()) >= 2
    tg_daemon.start()
    try:
        active_snap = get_active_telegram_status(cfg)
        assert active_snap["running"] is True
    finally:
        tg_daemon.stop()

    # 3c. NodeSyncDaemon._resolve_sync_scopes & start/stop lifecycle
    sync_daemon = NodeSyncDaemon(cfg, interval_s=10.0)
    sync_daemon.start()
    sync_daemon.stop()

    # 4. API validation paths: PUT /api/conversations missing fields / 404, DELETE /api/ssh bad pid
    from llmctl.nodes import _format_central_http_error

    msg_404 = _format_central_http_error(404, '{"error": "Not found"}', "http://10.0.0.1:8090")
    assert "llmctl update" in msg_404 and "v0.38.0+" in msg_404
    msg_401 = _format_central_http_error(401, '{"error": "Unauthorized"}', "http://10.0.0.1:8090")
    assert "API Key" in msg_401
    assert (
        _format_central_http_error(500, '{"error": "Fallo interno"}', "http://x") == "Fallo interno"
    )
    assert 'id="accountOpenCentralBtn"' in SPA_HTML
    assert 'id="centralUsersCardTitle"' in SPA_HTML
    assert "conv-msg-count" in SPA_JS and "conv-msg-count" in SPA_CSS

    srv, base_url = _start_server(cfg)
    try:
        with pytest.raises(urllib.error.HTTPError) as exc_bad:
            _http_json(f"{base_url}/api/conversations/conv_missing", method="PUT", payload={})
        assert exc_bad.value.code == 400

        with pytest.raises(urllib.error.HTTPError) as exc_nf:
            _http_json(
                f"{base_url}/api/conversations/conv_missing",
                method="PUT",
                payload={"project_id": ""},
            )
        assert exc_nf.value.code == 404

        with pytest.raises(urllib.error.HTTPError) as exc_ssh:
            _http_json(f"{base_url}/api/ssh/99999999", method="DELETE")
        assert exc_ssh.value.code == 400
    finally:
        srv.shutdown()
        srv.server_close()


def test_v0382_node_connected_no_tunnel_coherence_and_user_rename(tmp_path: Path) -> None:
    """Verify heartbeat-fresh nodes show 'connected' (not contradictory Online/Offline) across
    hierarchy, node list, and /api/users, and verify user rename via API and CLI."""
    import argparse

    import pytest

    from llmctl.cli_workspace import run_user_cmd
    from llmctl.nodes import (
        is_heartbeat_fresh,
        resolve_reachable_child_api_url,
        upsert_child_node_heartbeat,
    )
    from llmctl.ui import Console
    from llmctl.users import get_user, rename_user

    cfg = _make_cfg(tmp_path / "v0382_central", port=18130)

    # 1. Node with fresh heartbeat on unreachable loopback 127.0.0.1:19988 -> 'connected' everywhere
    reg = upsert_child_node_heartbeat(
        cfg,
        node_name="fedora",
        api_url="http://127.0.0.1:19988",
        models=["qwen3-fit"],
        node_version="0.38.2",
    )
    assert is_heartbeat_fresh(reg.last_seen_at) is True
    assert is_heartbeat_fresh("2020-01-01T00:00:00+00:00") is False
    assert is_heartbeat_fresh("not-a-date") is False

    # resolve_reachable_child_api_url preserves non-loopback and probes client_ip fallback
    assert (
        resolve_reachable_child_api_url("http://100.73.1.2:8080", client_ip="100.73.1.2")
        == "http://100.73.1.2:8080"
    )
    with patch(
        "llmctl.nodes.probe_node_models",
        side_effect=lambda n, **_k: (
            (True, ["m1"], "") if "100.64.0.5:8080" in n.api_url else (False, [], "refused")
        ),
    ):
        assert (
            resolve_reachable_child_api_url(
                "http://127.0.0.1:18081",
                client_ip="100.64.0.5",
                local_port=8081,
                web_port=8080,
            )
            == "http://100.64.0.5:8080"
        )

    srv, base_url = _start_server(cfg)
    try:
        st_n, body_n = _http_json(f"{base_url}/api/nodes")
        assert st_n == 200
        nd_row = next(n for n in body_n["nodes"] if n["slug"] == "fedora")
        tree_row = next(n for n in body_n["node_hierarchy"] if n["slug"] == "fedora")
        assert nd_row["last_status"] == "connected"
        assert tree_row["last_status"] == "connected"
        assert "puente SSH" in nd_row["last_error"]

        # 2. Rename default user & secondary user via PUT /api/users/<id>
        u2 = create_user(cfg, username="invitado", display_name="Invitado", role="member")
        st_ren, body_ren = _http_json(
            f"{base_url}/api/users/default",
            method="PUT",
            payload={"display_name": "Ana Alonso", "username": "ana"},
        )
        assert st_ren == 200
        assert body_ren["user"]["display_name"] == "Ana Alonso"
        assert body_ren["user"]["username"] == "ana"
        assert body_ren["user"]["id"] == "default"

        # Duplicate username rejected
        with pytest.raises(ValueError):
            rename_user(cfg, u2.id, display_name="Otro", username="ana")

        # CLI `llmctl user rename`
        rc = run_user_cmd(
            cfg,
            Console(json_mode=True),
            argparse.Namespace(
                user_cmd="rename",
                user_ref=u2.id,
                display_name="Equipo Diseño",
                username="diseno",
            ),
        )
        assert rc == 0
        u2_after = get_user(cfg, u2.id)
        assert u2_after is not None
        assert u2_after.display_name == "Equipo Diseño"
        assert u2_after.username == "diseno"
    finally:
        srv.shutdown()
        srv.server_close()

    assert "user-rename-btn" in SPA_JS
    assert "Conectado (sin túnel" in SPA_JS


def test_v0383_persistent_ssh_bridge_autoreconnect_and_endpoint(tmp_path: Path) -> None:
    """Verify persistent SSH bridges survive reboots via ensure_persistent_ssh_bridge,
    auto-recover from busy remote ports, detect missing SSH keys, and expose API/UI controls."""
    from types import SimpleNamespace

    from llmctl.nodes import (
        build_node_bridge_command,
        ensure_persistent_ssh_bridge,
        get_local_bridge_status,
        load_node_link,
    )
    from llmctl.ssh_sessions import SshConnection

    cfg = _make_cfg(tmp_path / "persistent_bridge", port=18140)
    link = save_node_link(
        cfg,
        NodeLinkConfig(
            node_name="fedora",
            central_url="http://100.73.253.60:8090",
            central_ssh="pc@100.73.253.60",
            local_port=8081,
            remote_port=18081,
            auto_bridge=True,
        ),
    )

    # 1. Batch-mode command includes non-interactive options
    cmd = build_node_bridge_command(
        "pc@100.73.253.60",
        local_port=8081,
        remote_port=18081,
        ssh_bin="/usr/bin/ssh",
        background=True,
        batch_mode=True,
    )
    assert "-f" in cmd and "BatchMode=yes" in cmd and "ConnectTimeout=8" in cmd

    # 2. Already running bridge -> returns immediately without spawning
    fake_conn = SshConnection(
        pid=4242,
        ppid=1,
        user="ana",
        kind="bridge",
        target="pc@100.73.253.60",
        forwards=["-R 127.0.0.1:18081:127.0.0.1:8081"],
    )
    with patch("llmctl.nodes.find_active_local_bridge", return_value=fake_conn):
        res_running = ensure_persistent_ssh_bridge(cfg, link)
        assert res_running["ok"] is True
        assert res_running["already_running"] is True
        assert res_running["pid"] == 4242
        st = get_local_bridge_status(load_node_link(cfg))
        assert st["active"] is True and st["pid"] == 4242

    # 3. Missing bridge -> spawns cleanly & persists active state
    with (
        patch("llmctl.nodes.find_active_local_bridge", side_effect=[None, fake_conn]),
        patch("llmctl.nodes.sys.platform", "linux"),
        patch(
            "llmctl.nodes.subprocess.run",
            return_value=SimpleNamespace(returncode=0, stdout="", stderr=""),
        ),
    ):
        res_rec = ensure_persistent_ssh_bridge(cfg, link, ssh_bin="/usr/bin/ssh")
        assert res_rec["ok"] is True
        assert res_rec["reconnected"] is True
        assert res_rec["pid"] == 4242

    # 4. Port conflict on central -> auto-switches to next free port & persists remote_port
    calls = {"n": 0}

    def _port_busy_then_ok(*_a: Any, **_k: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            return SimpleNamespace(
                returncode=255, stdout="", stderr="Error: remote port forwarding failed"
            )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    with (
        patch("llmctl.nodes.find_active_local_bridge", return_value=None),
        patch("llmctl.nodes.sys.platform", "linux"),
        patch("llmctl.nodes.subprocess.run", side_effect=_port_busy_then_ok),
        patch(
            "llmctl.nodes.diagnose_remote_forward_failure",
            return_value={"reason": "port_in_use", "next_free_port": 18082},
        ),
    ):
        res_alt = ensure_persistent_ssh_bridge(cfg, link, ssh_bin="/usr/bin/ssh")
        assert res_alt["ok"] is True
        assert res_alt["remote_port"] == 18082
        reloaded_link = load_node_link(cfg)
        assert reloaded_link is not None and reloaded_link.remote_port == 18082

    # 5. Missing SSH key -> friendly ssh-copy-id guidance persisted
    with (
        patch("llmctl.nodes.find_active_local_bridge", return_value=None),
        patch("llmctl.nodes.sys.platform", "linux"),
        patch(
            "llmctl.nodes.subprocess.run",
            return_value=SimpleNamespace(
                returncode=255, stdout="", stderr="Permission denied (publickey,password)."
            ),
        ),
    ):
        res_auth = ensure_persistent_ssh_bridge(cfg, load_node_link(cfg), ssh_bin="/usr/bin/ssh")
        assert res_auth["ok"] is False
        assert res_auth.get("auth_required") is True
        assert "ssh-copy-id" in res_auth["error"]

    # 6. POST /api/node-link/bridge & UI markers
    srv, base_url = _start_server(cfg)
    try:
        with (
            patch(
                "llmctl.web_ui.ensure_persistent_ssh_bridge",
                return_value={
                    "ok": True,
                    "active": True,
                    "reconnected": True,
                    "remote_port": 18082,
                },
            ),
            patch("llmctl.web_ui.register_node_with_central", return_value={"ok": True}),
            patch("llmctl.nodes.find_active_local_bridge", return_value=fake_conn),
        ):
            st_b, body_b = _http_json(f"{base_url}/api/node-link/bridge", method="POST", payload={})
            assert st_b == 200
            assert body_b["ok"] is True
            assert body_b["bridge"]["remote_port"] == 18082
    finally:
        srv.shutdown()
        srv.server_close()

    for marker in (
        'id="nodeBridgeStatusLine"',
        'id="reconnectBridgeBtn"',
        'id="nodeEditAutoBridgeChk"',
        'id="nodeLinkAutoBridgeChk"',
    ):
        assert marker in SPA_HTML
    assert "/api/node-link/bridge" in SPA_JS
