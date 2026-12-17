"""Tests for v0.36.0: Usuario hub, multi-user isolation, node hierarchy & sharing,
main-chat schedule builder with guaranteed creation, and CLI chat reliability diagnostics.
"""

from __future__ import annotations

import io
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl.assistant_tools import fallback_create_scheduled_task_from_text
from llmctl.chat import _send_turn
from llmctl.config import AppConfig
from llmctl.http_client import HttpError
from llmctl.nodes import InferenceNode, build_node_hierarchy, load_nodes, save_node, update_node
from llmctl.scheduler import list_scheduled_tasks
from llmctl.ui import Console
from llmctl.user_context import add_user_fact, load_user_memory
from llmctl.users import (
    DEFAULT_USER_ID,
    add_user_shared_space,
    config_for_user,
    create_user,
    delete_user,
    delete_user_shared_space,
    list_users,
    update_user_sharing_policy,
)
from llmctl.web_ui import SPA_HTML, SPA_JS, WebUIState, _make_handler


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf_cache",
        api_root="http://127.0.0.1:8080",
        state_dir=state_dir,
        skills_dir=cfg_dir / "skills",
        log_dir=tmp_path / "logs",
    )


def _start_web(cfg: AppConfig) -> tuple[ThreadingHTTPServer, str]:
    state = WebUIState(config=cfg, default_model="demo-model", upstream_url="http://127.0.0.1:8081")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}"


def _req_json(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}, dict(resp.headers.items())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw) if raw else {}, dict(exc.headers.items())


# ---------------------------------------------------------------------------
# 1. CLI Chat guaranteed feedback (connection cut, timeout, empty, reasoning-only)
# ---------------------------------------------------------------------------


def test_cli_chat_reports_connection_cut_mid_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    out = io.StringIO()
    err = io.StringIO()
    con = Console(stdout=out, stderr=err)

    def _broken_stream(*_a: Any, **_kw: Any) -> Any:
        yield {"choices": [{"delta": {"content": "Parte inicial "}}]}
        raise HttpError("connection reset by peer", url="http://127.0.0.1:8080/v1/chat/completions")

    monkeypatch.setattr("llmctl.chat.stream_sse_json", _broken_stream)
    res = _send_turn(
        "demo",
        [{"role": "user", "content": "hola"}],
        cfg,
        con,
    )
    assert res is None
    assert "Parte inicial" in out.getvalue()
    combined = (out.getvalue() + err.getvalue()).lower()
    assert "cortó" in combined or "interrupted" in combined


def test_cli_chat_reports_timeout_before_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    out = io.StringIO()
    err = io.StringIO()
    con = Console(stdout=out, stderr=err)

    def _timeout_stream(*_a: Any, **_kw: Any) -> Any:
        raise TimeoutError("timed out")
        yield  # pragma: no cover

    monkeypatch.setattr("llmctl.chat.stream_sse_json", _timeout_stream)
    res = _send_turn(
        "demo",
        [{"role": "user", "content": "hola"}],
        cfg,
        con,
    )
    assert res is None
    combined = (out.getvalue() + err.getvalue()).lower()
    assert "cortó" in combined or "connection" in combined


def test_cli_chat_reports_reasoning_only_empty_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    out = io.StringIO()
    err = io.StringIO()
    con = Console(stdout=out, stderr=err)

    def _reasoning_only(*_a: Any, **_kw: Any) -> Any:
        yield {"choices": [{"delta": {"reasoning_content": "pensando internamente..."}}]}

    monkeypatch.setattr("llmctl.chat.stream_sse_json", _reasoning_only)
    res = _send_turn(
        "demo",
        [{"role": "user", "content": "hola"}],
        cfg,
        con,
    )
    assert res is not None
    combined = (out.getvalue() + err.getvalue()).lower()
    assert "razonamiento" in combined or "reasoning" in combined


def test_cli_chat_reports_completely_empty_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    out = io.StringIO()
    err = io.StringIO()
    con = Console(stdout=out, stderr=err)

    def _empty_stream(*_a: Any, **_kw: Any) -> Any:
        if False:
            yield {}

    monkeypatch.setattr("llmctl.chat.stream_sse_json", _empty_stream)
    res = _send_turn(
        "demo",
        [{"role": "user", "content": "hola"}],
        cfg,
        con,
    )
    assert res is None
    assert "no se recibió respuesta" in err.getvalue().lower() or "empty" in err.getvalue().lower()


# ---------------------------------------------------------------------------
# 2. Scheduled task creation fallback + /api/chat schedule_builder guarantee
# ---------------------------------------------------------------------------


def test_fallback_create_scheduled_task_from_text_weekly(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    task = fallback_create_scheduled_task_from_text(
        cfg,
        "Cada lunes a las 8:30 resume mis tareas pendientes de la semana",
        default_model="demo-model",
    )
    assert task is not None
    assert task.schedule_expr == "30 8 * * 1"
    assert task.model == "demo-model"
    stored = list_scheduled_tasks(cfg)
    assert len(stored) == 1
    assert stored[0].id == task.id


def test_api_chat_schedule_builder_creates_task_even_without_tool_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    srv, base = _start_web(cfg)

    # Simulate a small local model that answers in prose without emitting tool_calls
    def _prose_stream(*_a: Any, **_kw: Any) -> Any:
        yield {"choices": [{"delta": {"content": "De acuerdo, lo preparo."}}]}

    monkeypatch.setattr("llmctl.web_ui.stream_sse_json", _prose_stream)
    monkeypatch.setattr(
        "llmctl.web_ui.ensure_model_loaded_for_chat",
        lambda *_a, **_kw: {"loaded_now": False},
    )

    try:
        req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "demo-model",
                    "messages": [
                        {
                            "role": "user",
                            "content": (
                                "Todos los días a las 09:15 genera un resumen de noticias técnicas"
                            ),
                        }
                    ],
                    "assistant_mode": "schedule_builder",
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            sse_body = resp.read().decode("utf-8")

        assert "event: tool" in sse_body
        assert "create_scheduled_task" in sse_body
        assert "Tarea programada creada" in sse_body

        tasks = list_scheduled_tasks(cfg)
        assert len(tasks) == 1
        assert tasks[0].schedule_expr == "15 9 * * *"
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------------------
# 3. Multi-user isolation, node hierarchy & node sharing policies
# ---------------------------------------------------------------------------


def test_multiuser_isolation_keeps_data_completely_separate(tmp_path: Path) -> None:
    base_cfg = _make_cfg(tmp_path)
    users = list_users(base_cfg)
    assert len(users) == 1
    assert users[0].id == DEFAULT_USER_ID

    u2 = create_user(base_cfg, username="usuario-b", display_name="Usuario B", role="member")
    assert u2.id == "usuario-b"

    cfg_default = config_for_user(base_cfg, DEFAULT_USER_ID)
    cfg_u2 = config_for_user(base_cfg, u2.id)
    assert cfg_default.state_dir != cfg_u2.state_dir
    assert cfg_default.config_file != cfg_u2.config_file

    add_user_fact(cfg_default, "Dato privado del usuario principal", category="perfil")
    add_user_fact(cfg_u2, "Dato privado del usuario B", category="perfil")

    mem_def = load_user_memory(cfg_default)
    mem_u2 = load_user_memory(cfg_u2)
    assert [f.text for f in mem_def.facts] == ["Dato privado del usuario principal"]
    assert [f.text for f in mem_u2.facts] == ["Dato privado del usuario B"]

    # Nodes are isolated per user too
    save_node(
        cfg_default,
        InferenceNode(id="n_def", name="nodo-principal", api_url="http://127.0.0.1:18081"),
    )
    save_node(
        cfg_u2,
        InferenceNode(id="n_u2", name="nodo-b", api_url="http://127.0.0.1:18082"),
    )
    assert [n.id for n in load_nodes(cfg_default)] == ["n_def"]
    assert [n.id for n in load_nodes(cfg_u2)] == ["n_u2"]

    # Default user cannot be deleted; secondary user can be deleted with purge
    with pytest.raises(ValueError):
        delete_user(base_cfg, DEFAULT_USER_ID)
    assert delete_user(base_cfg, u2.id, purge_data=True) is True
    assert not (base_cfg.state_dir / "users" / u2.id).exists()


def test_node_hierarchy_and_sharing_policy(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    root_node = save_node(
        cfg,
        InferenceNode(id="n_root", name="nodo-central-gpu", api_url="http://127.0.0.1:18081"),
    )
    sub_node = save_node(
        cfg,
        InferenceNode(
            id="n_sub",
            name="subnodo-portatil",
            api_url="http://127.0.0.1:18082",
            parent_node_id=root_node.id,
        ),
    )
    leaf_node = save_node(
        cfg,
        InferenceNode(
            id="n_leaf",
            name="subnodo-edge",
            api_url="http://127.0.0.1:18083",
            parent_node_id=sub_node.id,
        ),
    )

    tree = build_node_hierarchy(load_nodes(cfg))
    assert len(tree) == 1
    assert tree[0]["id"] == root_node.id
    assert tree[0]["children"][0]["id"] == sub_node.id
    assert tree[0]["children"][0]["children"][0]["id"] == leaf_node.id

    # Cannot set a node as its own parent
    with pytest.raises(ValueError):
        update_node(cfg, root_node.id, parent_node_id=root_node.id)

    # Node sharing policy & custom shared spaces
    updated = update_user_sharing_policy(
        cfg,
        DEFAULT_USER_ID,
        mode="selected",
        shared_scopes=["memory", "projects"],
        shared_root="/srv/shared/equipo",
        target_node_ids=[root_node.id, sub_node.id],
    )
    assert updated.node_sharing.mode == "selected"
    assert updated.node_sharing.target_node_ids == [root_node.id, sub_node.id]
    assert updated.node_sharing.shared_root == "/srv/shared/equipo"

    sp = add_user_shared_space(
        cfg,
        DEFAULT_USER_ID,
        name="Docs compartidos",
        location="/srv/shared/docs",
        node_ids=[sub_node.id, leaf_node.id],
        description="Contexto común",
    )
    assert sp.name == "Docs compartidos"
    assert delete_user_shared_space(cfg, DEFAULT_USER_ID, sp.id) is True


def test_web_api_multiuser_and_node_sharing_endpoints(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    srv, base = _start_web(cfg)
    try:
        st, d_users, _ = _req_json(f"{base}/api/users")
        assert st == 200
        assert d_users["active_user_id"] == DEFAULT_USER_ID

        # Create second isolated user
        st, d_new, _ = _req_json(
            f"{base}/api/users",
            method="POST",
            body={"username": "equipo-qa", "display_name": "Equipo QA"},
        )
        assert st == 201
        uid2 = d_new["user"]["id"]

        # Switch user sets cookie
        st, d_sw, hdrs = _req_json(
            f"{base}/api/users/switch",
            method="POST",
            body={"user_id": uid2},
        )
        assert st == 200
        assert d_sw["active_user_id"] == uid2
        assert "llmctl_user=equipo-qa" in hdrs.get("Set-Cookie", "")

        # Data written under X-LLMCTL-User: equipo-qa is invisible to default
        st, _, _ = _req_json(
            f"{base}/api/memory/facts",
            method="POST",
            body={"text": "Recuerdo aislado de QA", "category": "perfil"},
            headers={"X-LLMCTL-User": uid2},
        )
        assert st == 201
        _, mem_def, _ = _req_json(f"{base}/api/memory")
        _, mem_qa, _ = _req_json(f"{base}/api/memory", headers={"X-LLMCTL-User": uid2})
        assert mem_def["facts"] == []
        assert len(mem_qa["facts"]) == 1

        # Create hierarchical nodes + sharing policy + shared space for default user
        st, n1, _ = _req_json(
            f"{base}/api/nodes",
            method="POST",
            body={"name": "nodo-a", "api_url": "http://127.0.0.1:18081", "auto_test": False},
        )
        assert st == 201
        st, n2, _ = _req_json(
            f"{base}/api/nodes",
            method="POST",
            body={
                "name": "subnodo-b",
                "api_url": "http://127.0.0.1:18082",
                "parent_node_id": n1["node"]["id"],
                "auto_test": False,
            },
        )
        assert st == 201
        assert n2["node"]["parent_node_id"] == n1["node"]["id"]

        st, pol, _ = _req_json(
            f"{base}/api/users/sharing",
            method="PUT",
            body={
                "mode": "all",
                "shared_scopes": ["memory", "projects"],
                "shared_root": str(tmp_path / "shared-llmctl"),
            },
        )
        assert st == 200
        assert pol["node_sharing"]["mode"] == "all"

        st, sp, _ = _req_json(
            f"{base}/api/users/shared-spaces",
            method="POST",
            body={
                "name": "Base común",
                "location": str(tmp_path / "base"),
                "node_ids": [n1["node"]["id"]],
            },
        )
        assert st == 201
        assert sp["space"]["name"] == "Base común"

        st, d_nodes, _ = _req_json(f"{base}/api/nodes")
        assert st == 200
        assert len(d_nodes["node_hierarchy"]) == 1
        assert d_nodes["node_hierarchy"][0]["children"][0]["id"] == n2["node"]["id"]
        assert d_nodes["node_sharing"]["mode"] == "all"
    finally:
        srv.shutdown()
        srv.server_close()


def test_web_ui_decluttered_sidebar_user_hub_and_node_sharing_markers() -> None:
    for marker in (
        'id="navAccount"',
        'id="userHubBar"',
        'id="userHubSystemSubbar"',
        'id="accountView"',
        'id="usersList"',
        'id="createUserBtn"',
        'id="nodeParentSelect"',
        'id="nodeHierarchyBox"',
        'id="nodeSharingPolicyCard"',
        'id="nodeSharingModeSelect"',
        'id="createSharedSpaceBtn"',
    ):
        assert marker in SPA_HTML, f"Missing UI marker: {marker}"

    assert "pendingAssistantMode = 'schedule_builder'" in SPA_JS
    assert "USER_HUB_VIEWS" in SPA_JS
