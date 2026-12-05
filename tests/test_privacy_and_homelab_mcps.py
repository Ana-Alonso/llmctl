"""Tests for v0.11.0: Homelab MCPs, Read-more tools, Cascade DB deletes, Privacy & general /mcp."""

from __future__ import annotations

import base64
import io
import json
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest

from llmctl import cli, history, mcp_client, privacy, scheduler, user_context, web_ui
from llmctl.config import AppConfig, load_config


def _make_config(tmp_path: Path) -> AppConfig:
    ini = tmp_path / "models.ini"
    ini.write_text("[gemma-4]\nmodel = /tmp/gemma.gguf\nctx-size = 32768\n", encoding="utf-8")
    cfg = load_config(
        config_path=tmp_path / "config.toml",
        ini_override=ini,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )
    cfg.api_root = "http://127.0.0.1:18081"
    return cfg


def test_homelab_mcp_catalog_includes_nextcloud_and_paperless() -> None:
    cat = mcp_client.list_popular_mcp_catalog()
    by_name = {str(c["name"]): c for c in cat}
    assert "Nextcloud" in by_name
    assert "Home Assistant" in by_name
    assert "Paperless-ngx" in by_name
    assert by_name["Nextcloud"]["category"] == "Homelab"
    assert by_name["Nextcloud"]["transport"] == "stdio"
    assert by_name["Nextcloud"]["command"] == "uvx"
    assert by_name["Nextcloud"]["args"] == [
        "--quiet",
        "nextcloud-mcp-server",
        "run",
        "--transport",
        "stdio",
        "--no-oauth",
    ]
    assert "ts.net" not in str(by_name["Nextcloud"]["input_placeholder"])
    nc_fields = by_name["Nextcloud"]["fields"]
    assert isinstance(nc_fields, list)
    assert [f["key"] for f in nc_fields] == [
        "NEXTCLOUD_HOST",
        "NEXTCLOUD_USERNAME",
        "NEXTCLOUD_PASSWORD",
    ]
    for name in ("Home Assistant", "Paperless-ngx"):
        assert by_name[name]["category"] == "Homelab"
        assert by_name[name]["transport"] == "http"
        assert by_name[name]["input_kind"] == "url"
        http_fields = by_name[name]["fields"]
        assert isinstance(http_fields, list)
        assert [f["kind"] for f in http_fields] == ["url", "bearer"]


def test_cascade_deletion_removes_db_rows_and_memory_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_config(tmp_path)

    # 1. Conversation + learned fact linked to that conversation
    c1 = history.save_web_conversation(
        cfg,
        conv_id="conv_del_1",
        title="Charla privada",
        model="gemma-4",
        messages=[{"role": "user", "content": "Vivo en Bilbao"}],
    )
    assert c1 is not None
    user_context.add_user_fact(
        cfg, "Vive en Bilbao", category="perfil", source_conv_id="conv_del_1"
    )
    user_context.add_user_fact(
        cfg, "Usa Linux en escritorio", category="tecnologia", source_conv_id="keep"
    )
    assert "Bilbao" in user_context.build_user_context_prompt(cfg)

    assert history.delete_web_conversation(cfg, "conv_del_1") is True
    assert history.get_web_conversation(cfg, "conv_del_1") is None
    mem_prompt = user_context.build_user_context_prompt(cfg)
    assert "Bilbao" not in mem_prompt
    assert "Linux en escritorio" in mem_prompt

    # 2. Project + its conversations + learned facts linked to those conversations
    proj = history.create_project(cfg, name="Proyecto Secreto", instructions="Contexto secreto.")
    c_p = history.save_web_conversation(
        cfg,
        conv_id="conv_proj_1",
        title="Plan secreto",
        model="gemma-4",
        messages=[{"role": "user", "content": "Presupuesto 5000 EUR"}],
        project_id=proj.id,
    )
    assert c_p is not None
    user_context.add_user_fact(
        cfg, "Tiene presupuesto de 5000 EUR", category="proyecto", source_conv_id="conv_proj_1"
    )
    assert "Proyecto Secreto" in history.build_project_context_prompt(cfg, proj.id)
    assert "5000 EUR" in user_context.build_user_context_prompt(cfg)

    assert history.delete_project(cfg, proj.id) is True
    assert history.get_project(cfg, proj.id) is None
    assert history.get_web_conversation(cfg, "conv_proj_1") is None
    assert history.build_project_context_prompt(cfg, proj.id) == ""
    assert "5000 EUR" not in user_context.build_user_context_prompt(cfg)

    # 3. Scheduled task deletion cascades to scheduled_runs
    task = scheduler.create_scheduled_task(
        cfg,
        title="Resumen diario",
        prompt="Resume mi día",
        schedule_expr="0 9 * * *",
        schedule_label="Diario · 09:00",
        model="gemma-4",
    )
    monkeypatch.setattr(
        scheduler,
        "request_json",
        lambda *_a, **_k: {"choices": [{"message": {"content": "Todo listo"}}]},
    )
    scheduler.execute_scheduled_task(cfg, task.id, notify=False)
    assert len(scheduler.list_scheduled_runs(cfg, task.id)) == 1
    assert scheduler.delete_scheduled_task(cfg, task.id) is True
    assert scheduler.get_scheduled_task(cfg, task.id) is None
    assert scheduler.list_scheduled_runs(cfg, task.id) == []


def test_privacy_export_purge_import_and_cli_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "state"))
    cfg = load_config()

    # Seed realistic user data across all stores
    proj = history.create_project(cfg, name="Hogar", instructions="Usa unidades métricas.")
    history.save_web_conversation(
        cfg,
        conv_id="conv_h1",
        title="Lista compra",
        model="gemma-4",
        messages=[{"role": "user", "content": "Compra leche y café"}],
        project_id=proj.id,
    )
    user_context.add_user_fact(cfg, "Prefiere café solo", category="preferencia")
    scheduler.create_scheduled_task(
        cfg,
        title="Agenda mañana",
        prompt="Revisa calendario",
        schedule_expr="0 8 * * *",
        schedule_label="Diario · 08:00",
        model="gemma-4",
    )
    mcp_client.save_mcp_server(
        cfg,
        mcp_client.McpServerConfig(
            id="srv_nc",
            name="Nextcloud",
            transport="http",
            url="http://127.0.0.1:8000/mcp",
            headers={"Authorization": "Bearer super-secret-token"},
        ),
    )

    # CLI `llmctl --json data info`
    assert cli.main(["--json", "data", "info"]) == 0
    inv = json.loads(capsys.readouterr().out)
    assert inv["local_only"] is True and inv["telemetry"] is False
    assert inv["counts"]["projects"] == 1
    assert inv["counts"]["conversations_total"] == 1
    assert inv["counts"]["memory_facts"] == 1
    assert inv["counts"]["scheduled_tasks"] == 1
    assert inv["counts"]["mcp_servers"] == 1

    # CLI `llmctl --json data export -o backup.zip` (secrets redacted by default)
    backup_zip = tmp_path / "backup.zip"
    assert cli.main(["--json", "data", "export", "-o", str(backup_zip)]) == 0
    exp_meta = json.loads(capsys.readouterr().out)
    assert exp_meta["ok"] is True and exp_meta["secrets_redacted"] is True
    assert backup_zip.is_file()

    with zipfile.ZipFile(io.BytesIO(backup_zip.read_bytes()), "r") as zf:
        assert "manifest.json" in zf.namelist()
        mcps_text = zf.read("mcp_servers.json").decode("utf-8")
        assert "super-secret-token" not in mcps_text

    # CLI `llmctl --json -y data purge all` wipes every DB/JSON physically
    assert cli.main(["--json", "-y", "data", "purge", "all"]) == 0
    capsys.readouterr()
    after_purge = privacy.get_data_inventory(cfg)
    assert after_purge["counts"]["projects"] == 0
    assert after_purge["counts"]["conversations_total"] == 0
    assert after_purge["counts"]["memory_facts"] == 0
    assert after_purge["counts"]["scheduled_tasks"] == 0
    assert after_purge["counts"]["mcp_servers"] == 0

    # CLI `llmctl --json data import backup.zip` restores user's own data
    assert cli.main(["--json", "data", "import", str(backup_zip)]) == 0
    imp_res = json.loads(capsys.readouterr().out)
    assert imp_res["imported"]["projects"] == 1
    assert imp_res["imported"]["conversations"] == 1
    assert imp_res["imported"]["memory_facts"] == 1
    assert imp_res["imported"]["schedules"] == 1


def test_web_ui_privacy_endpoints_general_slash_mcp_and_ui_markers(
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
        # 1. SPA HTML markers (Privacy view, Read more tools toggle, Homelab filter)
        with urllib.request.urlopen(f"{base}/", timeout=5.0) as resp:
            html_out = resp.read().decode("utf-8")
            assert "privacyView" in html_out
            assert "exportDataBtn" in html_out
            assert "importDataBtn" in html_out
            assert "purgeAllDataBtn" in html_out
            assert "mcp-tools-toggle" in html_out
            assert 'data-cat="Homelab"' in html_out

        # 2. General `/nextcloud` slash call gives the LLM ALL Nextcloud tools (hides other MCPs)
        nc_srv = mcp_client.McpServerConfig(
            id="srv_nc",
            name="Nextcloud",
            transport="http",
            url="http://127.0.0.1:8000/mcp",
            enabled=True,
            last_status="connected",
            cached_tools=[
                {"name": "list_calendar_events", "description": "Lista eventos del calendario"},
                {"name": "list_tasks", "description": "Lista tareas pendientes"},
                {"name": "search_contacts", "description": "Busca contactos"},
                {"name": "list_notes", "description": "Lista notas"},
            ],
        )
        other_srv = mcp_client.McpServerConfig(
            id="srv_ha",
            name="Home Assistant",
            transport="http",
            url="http://127.0.0.1:8123/mcp",
            enabled=True,
            last_status="connected",
            cached_tools=[{"name": "turn_on", "description": "Enciende luz"}],
        )
        monkeypatch.setattr(web_ui, "load_mcp_servers", lambda _c: [nc_srv, other_srv])

        captured_payloads: list[dict[str, Any]] = []

        def _fake_req_json(_url: str, *, payload: dict[str, Any] | None = None, **_k: Any) -> Any:
            if payload is not None:
                captured_payloads.append(payload)
            return {
                "choices": [{"message": {"role": "assistant", "content": "Tienes 2 reuniones."}}]
            }

        monkeypatch.setattr(web_ui, "request_json", _fake_req_json)

        chat_req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "gemma-4",
                    "messages": [{"role": "user", "content": "/nextcloud ¿qué reuniones tengo?"}],
                    "ephemeral": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(chat_req, timeout=5.0) as resp:
            assert "Tienes 2 reuniones." in resp.read().decode("utf-8")

        assert len(captured_payloads) == 1
        sent_tools = captured_payloads[0].get("tools") or []
        tool_names = [t["function"]["name"] for t in sent_tools]
        # LLM received all 4 Nextcloud tools so it can choose, and 0 Home Assistant tools
        assert len(tool_names) == 4
        assert all("srv_nc" in tn for tn in tool_names)
        assert captured_payloads[0]["messages"][-1]["content"] == "¿qué reuniones tengo?"

        # 3. Privacy HTTP endpoints: inventory -> export ZIP -> purge -> import ZIP
        user_context.add_user_fact(cfg, "Usa Nextcloud en homelab", category="tecnologia")
        st_inv, inv = _req("/api/privacy/inventory")
        assert st_inv == 200 and inv["counts"]["memory_facts"] == 1

        with urllib.request.urlopen(f"{base}/api/privacy/export", timeout=5.0) as resp:
            assert resp.status == 200
            exported_zip = resp.read()

        st_prg, prg = _req("/api/privacy/purge", method="POST", body={"scopes": ["memory"]})
        assert st_prg == 200 and prg["purged"]["memory_facts_deleted"] == 1
        assert user_context.load_user_memory(cfg).facts == []

        b64_zip = base64.b64encode(exported_zip).decode("ascii")
        st_imp, imp = _req("/api/privacy/import", method="POST", body={"content_b64": b64_zip})
        assert st_imp == 200 and imp["imported"]["memory_facts"] == 1
        assert len(user_context.load_user_memory(cfg).facts) == 1
    finally:
        srv.shutdown()
        srv.server_close()
