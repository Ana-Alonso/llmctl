"""Tests for per-user auth & revocable node tokens, sync deletion tombstones, task reassignment,
central operational alerts, full central backups, and modular SPA JS/DOM integrity.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.history import (
    create_project,
    delete_project,
    delete_web_conversation,
    list_projects,
    list_web_conversations,
    save_web_conversation,
)
from llmctl.nodes import InferenceNode, NodeLinkConfig, save_node, save_node_link
from llmctl.privacy import (
    export_user_data_zip,
    import_user_data_zip,
    load_tombstones,
)
from llmctl.scheduler import (
    create_scheduled_task,
    delete_scheduled_task,
    list_scheduled_runs,
    list_scheduled_tasks,
)
from llmctl.user_context import add_user_fact, delete_user_fact, load_user_memory
from llmctl.users import config_for_user, create_user, set_user_password
from llmctl.web_central import collect_central_alerts
from llmctl.web_spa import SPA_JS, assemble_spa_js, list_js_module_names, render_spa_html
from llmctl.web_ui import WebUIState, _make_handler


def _make_cfg(tmp_path: Path, *, homelab_enabled: bool = False) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "models.ini").write_text("[demo-model]\nmodel = /tmp/demo.gguf\n", encoding="utf-8")
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf_cache",
        api_root="http://127.0.0.1:8080",
        state_dir=state_dir,
        skills_dir=cfg_dir / "skills",
        log_dir=tmp_path / "logs",
        homelab_enabled=homelab_enabled,
    )


def _start_web(cfg: AppConfig) -> tuple[ThreadingHTTPServer, str]:
    state = WebUIState(config=cfg, default_model="demo-model", upstream_url="http://127.0.0.1:8081")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}"


def _req(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes, list[tuple[str, str]]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, resp.read(), list(resp.headers.items())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), list(exc.headers.items())


def _extract_cookies(hdrs: list[tuple[str, str]]) -> str:
    pairs = []
    for k, v in hdrs:
        if k.lower() == "set-cookie":
            pairs.append(v.split(";", 1)[0].strip())
    return "; ".join(pairs)


def test_per_user_password_session_binding_and_anti_impersonation(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    create_user(cfg, username="ana", display_name="Ana", role="member")
    set_user_password(cfg, "default", "admin-pass-123")
    set_user_password(cfg, "ana", "ana-secret-456")

    srv, base = _start_web(cfg)
    try:
        # Unauthenticated API request is blocked once per-user passwords are set
        st, _, _ = _req(f"{base}/api/users")
        assert st == 401

        # Login as non-admin member 'ana'
        st, raw, hdrs = _req(
            f"{base}/api/auth/login",
            method="POST",
            body={"username": "ana", "password": "ana-secret-456"},
        )
        assert st == 200
        ana_cookie = _extract_cookies(hdrs)
        assert "llmctl_session=" in ana_cookie

        # Even if 'ana' spoofs X-LLMCTL-User: default, session locks her strictly to 'ana'
        st, raw, _ = _req(
            f"{base}/api/users",
            headers={"Cookie": ana_cookie, "X-LLMCTL-User": "default"},
        )
        assert st == 200
        data = json.loads(raw.decode("utf-8"))
        assert data["active_user_id"] == "ana"
        # Hashes are never leaked
        assert all("password_hash" not in u for u in data["users"])

        # Non-admin 'ana' cannot switch to 'default' (403)
        st, _, _ = _req(
            f"{base}/api/users/switch",
            method="POST",
            body={"user_id": "default"},
            headers={"Cookie": ana_cookie},
        )
        assert st == 403

        # Non-admin 'ana' cannot download full central server backup (403)
        st, _, _ = _req(f"{base}/api/central/backup", headers={"Cookie": ana_cookie})
        assert st == 403

        # Login as admin 'default' allows switching users and full server backup
        st, _, admin_hdrs = _req(
            f"{base}/api/auth/login",
            method="POST",
            body={"username": "principal", "password": "admin-pass-123"},
        )
        assert st == 200
        admin_cookie = _extract_cookies(admin_hdrs)

        st, _, _ = _req(
            f"{base}/api/users/switch",
            method="POST",
            body={"user_id": "ana"},
            headers={"Cookie": admin_cookie},
        )
        assert st == 200

        st, zip_bytes, _ = _req(f"{base}/api/central/backup", headers={"Cookie": admin_cookie})
        assert st == 200
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = set(zf.namelist())
            assert {"manifest.json", "users.json", "global_schedules.json", "models.ini"} <= names
            assert "users/default/export.zip" in names
            assert "users/ana/export.zip" in names
    finally:
        srv.shutdown()
        srv.server_close()


def test_revocable_per_node_token_locking_and_revocation(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    create_user(cfg, username="ana", display_name="Ana", role="member")
    set_user_password(cfg, "default", "admin-pass-123")

    srv, base = _start_web(cfg)
    try:
        st, _, admin_hdrs = _req(
            f"{base}/api/auth/login",
            method="POST",
            body={"username": "default", "password": "admin-pass-123"},
        )
        assert st == 200
        admin_cookie = _extract_cookies(admin_hdrs)

        # Create a revocable node token bound strictly to 'ana'
        st, raw, _ = _req(
            f"{base}/api/users/node-tokens",
            method="POST",
            body={"label": "Portátil Ana", "user_id": "ana"},
            headers={"Cookie": admin_cookie},
        )
        assert st == 201
        tok_resp = json.loads(raw.decode("utf-8"))
        raw_tok = tok_resp["token"]
        tok_id = tok_resp["record"]["id"]
        assert raw_tok.startswith("llmctl_nt_")

        # Node token authenticates /api/nodes/sync/bundle and locks strictly to 'ana'
        st, raw, _ = _req(
            f"{base}/api/nodes/sync/bundle?central_user=default",
            headers={"Authorization": f"Bearer {raw_tok}", "X-LLMCTL-User": "default"},
        )
        assert st == 200
        bundle = json.loads(raw.decode("utf-8"))
        assert bundle["user_id"] == "ana"

        # Revoke token as ana (or admin switched to ana)
        st, raw, _ = _req(
            f"{base}/api/users/node-tokens/{tok_id}",
            method="DELETE",
            headers={"Cookie": admin_cookie, "X-LLMCTL-User": "ana"},
        )
        assert st == 200
        assert json.loads(raw.decode("utf-8"))["deleted"] is True

        # Revoked token is rejected immediately
        st, _, _ = _req(
            f"{base}/api/nodes/sync/bundle",
            headers={"Authorization": f"Bearer {raw_tok}"},
        )
        assert st == 401
    finally:
        srv.shutdown()
        srv.server_close()


def test_sync_tombstones_prevent_deleted_item_resurrection_and_sync_global_tasks(
    tmp_path: Path,
) -> None:
    central_cfg = _make_cfg(tmp_path / "central")
    node_cfg = _make_cfg(tmp_path / "node")

    # Seed same conversation, project, memory fact, and task on both central & node
    p = create_project(central_cfg, name="Proyecto X", description="Desc")
    assert p is not None
    c = save_web_conversation(
        central_cfg,
        conv_id="conv_sync_1",
        title="Chat a borrar",
        model="demo-model",
        messages=[{"role": "user", "content": "hola"}],
    )
    assert c is not None
    f = add_user_fact(central_cfg, "Me gusta Python puro", category="tecnologia")
    assert f is not None
    t = create_scheduled_task(
        central_cfg,
        title="Tarea efímera",
        prompt="Test",
        schedule_expr="0 9 * * *",
        schedule_label="Diario · 09:00",
    )
    gt = create_scheduled_task(
        central_cfg,
        title="Tarea global del central",
        prompt="Chequeo",
        schedule_expr="0 8 * * *",
        schedule_label="Diario · 08:00",
        scope="global",
        is_global=True,
    )

    # Initial sync to node (including read-only global tasks)
    initial_zip = export_user_data_zip(
        central_cfg,
        central_global_schedules=[gt.to_dict()],
    )
    import_user_data_zip(node_cfg, initial_zip, reindex_rag=False, apply_tombstones=True)
    assert any(x.id == "conv_sync_1" for x in list_web_conversations(node_cfg))
    assert any(x.name == "Proyecto X" for x in list_projects(node_cfg))
    assert any("python puro" in x.text.lower() for x in load_user_memory(node_cfg).facts)
    assert any(x.title == "Tarea efímera" for x in list_scheduled_tasks(node_cfg))

    # Delete all four items on central -> tombstones recorded
    assert delete_web_conversation(central_cfg, "conv_sync_1") is True
    assert delete_project(central_cfg, p.id) is True
    assert delete_user_fact(central_cfg, f.id) is True
    assert delete_scheduled_task(central_cfg, t.id) is True

    tombs = load_tombstones(central_cfg)
    assert "conv_sync_1" in tombs["conversations"]
    assert p.id in tombs["projects"]
    assert "me gusta python puro" in tombs["memory_facts"]
    assert "tarea efímera" in tombs["schedules"]

    # Central pushes/exports again -> node applies tombstones and deletes them locally too
    after_del_zip = export_user_data_zip(
        central_cfg,
        central_global_schedules=[gt.to_dict()],
    )
    import_user_data_zip(node_cfg, after_del_zip, reindex_rag=False, apply_tombstones=True)
    assert not any(x.id == "conv_sync_1" for x in list_web_conversations(node_cfg))
    assert not any("python puro" in x.text.lower() for x in load_user_memory(node_cfg).facts)
    assert not any(x.title == "Tarea efímera" for x in list_scheduled_tasks(node_cfg))

    # Even if an older bundle containing the deleted items arrives, tombstones prevent resurrection
    import_user_data_zip(node_cfg, initial_zip, reindex_rag=False, apply_tombstones=True)
    assert not any(x.id == "conv_sync_1" for x in list_web_conversations(node_cfg))
    assert not any(x.title == "Tarea efímera" for x in list_scheduled_tasks(node_cfg))

    # Secondary node Web API surfaces synced central global tasks as read_only=True
    save_node_link(
        node_cfg,
        NodeLinkConfig(enabled=True, node_name="sec-node", central_url="http://10.0.0.1:8080"),
    )
    srv, base = _start_web(node_cfg)
    try:
        st, raw, _ = _req(f"{base}/api/schedules")
        assert st == 200
        sdata = json.loads(raw.decode("utf-8"))
        assert sdata["device_role"] == "node"
        assert len(sdata["global_tasks"]) == 1
        assert sdata["global_tasks"][0]["title"] == "Tarea global del central"
        assert sdata["global_tasks"][0]["read_only"] is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_task_reassignment_and_central_operational_alerts(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path, homelab_enabled=True)
    ana = create_user(cfg, username="ana", display_name="Ana")
    ana_cfg = config_for_user(cfg, ana.id)

    # Register an offline node to trigger operational alert
    save_node(
        ana_cfg,
        InferenceNode(
            id="n-off",
            name="pc-apagado",
            api_url="http://127.0.0.1:19999",
            last_status="offline",
            enabled=True,
        ),
    )

    srv, base = _start_web(cfg)
    try:
        # Create a user task for 'ana'
        st, raw, _ = _req(
            f"{base}/api/schedules",
            method="POST",
            body={
                "title": "Movible",
                "prompt": "Prompt original",
                "preset": "daily",
                "time": "09:00",
                "target_user": "ana",
            },
        )
        assert st == 201
        tid = json.loads(raw.decode("utf-8"))["task"]["id"]
        assert len(list_scheduled_tasks(ana_cfg)) == 1
        assert len(list_scheduled_tasks(cfg, is_global=True)) == 0

        # Reassign from 'ana' -> Global (unassigned / all nodes)
        st, raw, _ = _req(
            f"{base}/api/schedules/{tid}?user_id=ana",
            method="PUT",
            body={"title": "Movible Global", "user_id": "ana", "new_target_user": ""},
        )
        assert st == 200
        moved = json.loads(raw.decode("utf-8"))["task"]
        assert moved["scope"] == "global"
        assert moved["target_user"] == ""
        assert list_scheduled_tasks(ana_cfg) == []
        assert [t.title for t in list_scheduled_tasks(cfg, is_global=True)] == ["Movible Global"]

        # Reassign back from Global -> 'ana'
        st, raw, _ = _req(
            f"{base}/api/schedules/{moved['id']}?scope=global",
            method="PUT",
            body={"scope": "global", "new_target_user": "ana"},
        )
        assert st == 200
        moved_back = json.loads(raw.decode("utf-8"))["task"]
        assert moved_back["scope"] == "user"
        assert moved_back["target_user"] == "ana"
        assert list_scheduled_tasks(cfg, is_global=True) == []
        assert len(list_scheduled_tasks(ana_cfg)) == 1
        assert list_scheduled_runs(ana_cfg, moved_back["id"]) == []

        # Operational alerts surface in /api/central/overview
        st, raw, _ = _req(f"{base}/api/central/overview")
        assert st == 200
        ov = json.loads(raw.decode("utf-8"))
        alert_ids = {a["id"] for a in ov["alerts"]}
        assert "nodes_offline" in alert_ids
        assert "homelab_no_auth" in alert_ids

        # High VRAM alert helper unit check
        vram_alerts = collect_central_alerts(
            cfg,
            all_nodes=[],
            global_tasks=[],
            user_tasks=[],
            gpu_info={"vram_pct": 94.2},
        )
        assert any(a["id"] == "vram_high" for a in vram_alerts)
    finally:
        srv.shutdown()
        srv.server_close()


def test_modular_spa_js_syntax_and_dom_integrity() -> None:
    modules = list_js_module_names()
    assert "central_console.js" in modules
    assembled_js = assemble_spa_js()
    assert assembled_js == SPA_JS
    assert "Module: js/central_console.js" in assembled_js
    html = render_spa_html()
    assert 'id="centralAlertsBox"' in html
    assert 'id="nodeTokensCard"' in html
    assert 'id="loginUsername"' in html
    assert 'id="cdFullBackupBtn"' in html

    # Verify zero duplicate static id="..." attributes in index.html
    static_dir = Path(__file__).resolve().parent.parent / "src" / "llmctl" / "static"
    index_src = (static_dir / "index.html").read_text(encoding="utf-8")
    ids = re.findall(r'\bid="([^"]+)"', index_src)
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    assert dupes == [], f"Duplicate DOM IDs found in index.html: {dupes}"

    # Validate JS syntax with node --check when Node.js is available
    node_bin = shutil.which("node")
    if node_bin:
        for js_file in [static_dir / "app.js", *sorted((static_dir / "js").glob("*.js"))]:
            proc = subprocess.run(
                [node_bin, "--check", str(js_file)], capture_output=True, text=True
            )
            assert proc.returncode == 0, f"JS syntax error in {js_file.name}: {proc.stderr}"
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=True) as tmp:
            tmp.write(assembled_js)
            tmp.flush()
            proc = subprocess.run([node_bin, "--check", tmp.name], capture_output=True, text=True)
            assert proc.returncode == 0, f"Assembled SPA_JS syntax error: {proc.stderr}"
