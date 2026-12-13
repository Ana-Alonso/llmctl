"""Tests for v0.39.5 Round 8 fixes: Homelab auth session guard, timestamp-preserving
non-regressive ZIP/sync conversation merge, rolling summary invalidation on rewind,
hybrid `@node` RAG embeddings routing, and MCP secret preservation on blank edits.
"""

from __future__ import annotations

import io
import json
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig, hash_web_password
from llmctl.history import (
    get_conversation_summary,
    get_web_conversation,
    list_project_files,
    save_conversation_summary,
    save_web_conversation,
)
from llmctl.mcp_client import McpServerConfig, load_mcp_servers, save_mcp_server
from llmctl.nodes import InferenceNode, save_node
from llmctl.privacy import export_user_data_zip, import_user_data_zip
from llmctl.rag import detect_embedding_model, fetch_embeddings
from llmctl.web_ui import create_web_server


def _cfg(tmp_path: Path, *, homelab_pw: str = "") -> AppConfig:
    tmp_path.mkdir(parents=True, exist_ok=True)
    cfg = AppConfig(
        config_file=tmp_path / "config.toml",
        models_ini=tmp_path / "models.ini",
        hf_cache=tmp_path / "hf_cache",
        skills_dir=tmp_path / "skills",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
        backend="local",
        port=18080,
        homelab_enabled=bool(homelab_pw),
        homelab_require_login=bool(homelab_pw),
        homelab_password_hash=hash_web_password(homelab_pw) if homelab_pw else "",
    )
    cfg.models_ini.write_text("[demo]\nmodel = /tmp/demo.gguf\n", encoding="utf-8")
    return cfg


def _http_req(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    cookie: str = "",
) -> tuple[int, dict[str, Any], dict[str, str]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers: dict[str, str] = {}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, json.loads(resp.read().decode("utf-8")), hdrs
    except urllib.error.HTTPError as exc:
        hdrs = {k.lower(): v for k, v in exc.headers.items()}
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"raw": body}
        return exc.code, parsed, hdrs


# ---------------------------------------------------------------------------
# 1. Homelab auth bypass fix on /api/auth/sessions*
# ---------------------------------------------------------------------------


def test_homelab_auth_sessions_endpoints_require_authentication(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, homelab_pw="s3cr3t-pass!")
    srv = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        # Unauthenticated calls MUST be rejected with 401
        code_list, data_list, _ = _http_req(f"http://127.0.0.1:{port}/api/auth/sessions")
        assert code_list == 401
        assert data_list["error"] == "auth_required"

        code_rev, data_rev, _ = _http_req(
            f"http://127.0.0.1:{port}/api/auth/sessions/revoke-others",
            method="POST",
            payload={},
        )
        assert code_rev == 401
        assert data_rev["error"] == "auth_required"

        # /api/auth/status and /api/auth/login stay accessible
        code_st, data_st, _ = _http_req(f"http://127.0.0.1:{port}/api/auth/status")
        assert code_st == 200
        assert data_st["authenticated"] is False

        code_in, data_in, hdrs_in = _http_req(
            f"http://127.0.0.1:{port}/api/auth/login",
            method="POST",
            payload={"password": "s3cr3t-pass!"},
        )
        assert code_in == 200
        assert data_in["authenticated"] is True
        cookie = hdrs_in.get("set-cookie", "").split(";", 1)[0]
        assert cookie.startswith("llmctl_session=")

        # Authenticated session can now list sessions and revoke others
        code_ok, data_ok, _ = _http_req(f"http://127.0.0.1:{port}/api/auth/sessions", cookie=cookie)
        assert code_ok == 200
        assert data_ok["count"] >= 1

        code_ok2, data_ok2, _ = _http_req(
            f"http://127.0.0.1:{port}/api/auth/sessions/revoke-others",
            method="POST",
            payload={},
            cookie=cookie,
        )
        assert code_ok2 == 200
        assert data_ok2["ok"] is True
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------------------
# 2. Preserving conversation dates & preventing older sync/ZIP overwrite
# ---------------------------------------------------------------------------


def test_import_preserves_original_timestamps_and_skips_older_overwrites(tmp_path: Path) -> None:
    node_cfg = _cfg(tmp_path / "node")
    central_cfg = _cfg(tmp_path / "central")

    # Conversation created on Dec 6 and updated on Dec 9 on child node
    save_web_conversation(
        node_cfg,
        conv_id="conv-old",
        title="Rutina fitness",
        model="qwen3-fit",
        messages=[
            {"role": "user", "content": "Crea una rutina"},
            {"role": "assistant", "content": "Aquí tienes tu rutina base."},
        ],
        created_at="2026-12-06T09:15:00+00:00",
        updated_at="2026-12-09T14:30:00+00:00",
    )
    bundle_v1 = export_user_data_zip(node_cfg)

    # Import into central -> must preserve original created_at and updated_at
    res1 = import_user_data_zip(central_cfg, bundle_v1, reindex_rag=False)
    assert res1["conversations"] == 1
    synced = get_web_conversation(central_cfg, "conv-old")
    assert synced is not None
    assert synced.created_at == "2026-12-06T09:15:00+00:00"
    assert synced.updated_at == "2026-12-09T14:30:00+00:00"

    # Central continues the conversation on Dec 13 with 2 extra messages
    save_web_conversation(
        central_cfg,
        conv_id="conv-old",
        title="Rutina fitness",
        model="qwen3-fit",
        messages=[
            {"role": "user", "content": "Crea una rutina"},
            {"role": "assistant", "content": "Aquí tienes tu rutina base."},
            {"role": "user", "content": "Añade estiramientos"},
            {"role": "assistant", "content": "Incluidos 10 minutos de estiramientos."},
        ],
        updated_at="2026-12-13T20:00:00+00:00",
    )

    # Re-importing the older bundle_v1 MUST NOT overwrite the newer central version
    res2 = import_user_data_zip(central_cfg, bundle_v1, reindex_rag=False)
    assert res2["conversations"] == 0
    after = get_web_conversation(central_cfg, "conv-old")
    assert after is not None
    assert len(after.messages) == 4
    assert after.updated_at == "2026-12-13T20:00:00+00:00"


def test_import_ignores_orphan_project_files(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("projects.json", "[]")
        zf.writestr(
            "project_files.json",
            json.dumps(
                [
                    {
                        "project_id": "nonexistent-proj",
                        "filename": "orphan.txt",
                        "content": "should not be imported",
                    }
                ]
            ),
        )
    res = import_user_data_zip(cfg, buf.getvalue(), reindex_rag=False)
    assert res["project_files"] == 0
    assert list_project_files(cfg, "nonexistent-proj") == []


# ---------------------------------------------------------------------------
# 3. Rolling summary invalidation on rewind / edit
# ---------------------------------------------------------------------------


def test_save_web_conversation_invalidates_rolling_summary_on_rewind_or_edit(
    tmp_path: Path,
) -> None:
    cfg = _cfg(tmp_path)
    base_msgs = [
        {"role": "user", "content": "Hola"},
        {"role": "assistant", "content": "Hola, ¿en qué ayudo?"},
        {"role": "user", "content": "Tema A"},
        {"role": "assistant", "content": "Respuesta A"},
    ]
    save_web_conversation(cfg, conv_id="c-rew", title="Chat", model="demo", messages=base_msgs)
    save_conversation_summary(cfg, "c-rew", 2, "Resumen previo del tema A")
    assert get_conversation_summary(cfg, "c-rew") == (2, "Resumen previo del tema A")

    # Strict append preserves rolling summary
    save_web_conversation(
        cfg,
        conv_id="c-rew",
        title="Chat",
        model="demo",
        messages=[*base_msgs, {"role": "user", "content": "Sigue"}],
    )
    assert get_conversation_summary(cfg, "c-rew") == (2, "Resumen previo del tema A")

    # Rewind (shorter list) invalidates stale summary
    save_web_conversation(cfg, conv_id="c-rew", title="Chat", model="demo", messages=base_msgs[:2])
    assert get_conversation_summary(cfg, "c-rew") == (0, "")

    # Edit in place (same length, altered earlier message) also invalidates stale summary
    save_conversation_summary(cfg, "c-rew", 1, "Resumen viejo")
    save_web_conversation(
        cfg,
        conv_id="c-rew",
        title="Chat",
        model="demo",
        messages=[
            {"role": "user", "content": "Mensaje editado"},
            {"role": "assistant", "content": "Nueva respuesta"},
        ],
    )
    assert get_conversation_summary(cfg, "c-rew") == (0, "")


# ---------------------------------------------------------------------------
# 4. Hybrid `@node` RAG embeddings detection & routing
# ---------------------------------------------------------------------------


def test_rag_embeddings_detects_and_routes_to_hybrid_node(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    save_node(
        cfg,
        InferenceNode(
            id="node-fed",
            name="Fedora",
            api_url="http://127.0.0.1:18081",
            api_key="node-tok",
            enabled=True,
            last_status="online",
            cached_models=["qwen3.6-35b", "nomic-embed-text"],
        ),
    )

    detected = detect_embedding_model(cfg)
    assert detected == "nomic-embed-text@fedora"

    captured: list[tuple[str, str | None, dict[str, Any]]] = []

    def _fake_req(
        url: str,
        *,
        method: str = "POST",
        payload: dict[str, Any] | None = None,
        token: str | None = None,
        **_kw: Any,
    ) -> dict[str, Any]:
        captured.append((url, token, payload or {}))
        return {"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]}

    vecs = fetch_embeddings(
        cfg,
        ["hola mundo"],
        embed_model="nomic-embed-text@fedora",
        requester=_fake_req,
    )
    assert vecs == [[0.1, 0.2, 0.3]]
    assert len(captured) == 1
    url, tok, pl = captured[0]
    assert url == "http://127.0.0.1:18081/v1/embeddings"
    assert tok == "node-tok"
    assert pl["model"] == "nomic-embed-text"


# ---------------------------------------------------------------------------
# 5. MCP edit preserves existing secrets on blank values
# ---------------------------------------------------------------------------


def test_mcp_put_preserves_secrets_when_blank_values_sent(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    save_mcp_server(
        cfg,
        McpServerConfig(
            id="nc1",
            name="Nextcloud",
            transport="stdio",
            command="uvx",
            args=["nextcloud-mcp-server"],
            env={
                "NEXTCLOUD_HOST": "https://nc.local",
                "NEXTCLOUD_PASSWORD": "super-secret-password",
            },
        ),
    )
    srv = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        code, data, _ = _http_req(
            f"http://127.0.0.1:{port}/api/mcps/nc1",
            method="PUT",
            payload={
                "name": "Nextcloud Casa",
                "env": {
                    "NEXTCLOUD_HOST": "https://nc2.local",
                    "NEXTCLOUD_PASSWORD": "",
                },
                "auto_connect": False,
            },
        )
        assert code == 200
        assert data["server"]["name"] == "Nextcloud Casa"
    finally:
        srv.shutdown()
        srv.server_close()

    reloaded = next(s for s in load_mcp_servers(cfg) if s.id == "nc1")
    assert reloaded.env["NEXTCLOUD_HOST"] == "https://nc2.local"
    assert reloaded.env["NEXTCLOUD_PASSWORD"] == "super-secret-password"
