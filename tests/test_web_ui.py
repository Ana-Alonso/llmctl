"""Offline HTTP integration tests for the local Gemini-style Web UI (`llmctl.web_ui`)."""

from __future__ import annotations

import base64
import json
import threading
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl import research, web_ui
from llmctl.config import load_config
from llmctl.exporter import build_docx_bytes
from llmctl.presets import add_preset
from llmctl.ui import Console
from llmctl.web_search import FetchedPage, SearchProvider, SearchResult


def _setup_web_server(tmp_path: Path) -> tuple[Any, str, Any]:
    cfg_file = tmp_path / "config.toml"
    ini_file = tmp_path / "models.ini"
    cfg_file.write_text(
        '[server]\napi_key = "top-secret-llm"\n'
        '[search]\nprovider = "duckduckgo"\napi_key = "top-secret-search"\nresearch_rigor = 4\n',
        encoding="utf-8",
    )
    add_preset(ini_file, "plain", "org/plain:Q4_K_M")
    add_preset(
        ini_file,
        "research-ready",
        "Qwen/Qwen3-VL-Thinking:Q4_K_M",
        extra_options={
            "mmproj": "/tmp/mm.gguf",
            "jinja": "true",
            "reasoning-format": "deepseek",
            "ctx-size": "32768",
        },
    )
    cfg = load_config(
        config_path=cfg_file,
        ini_override=ini_file,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )
    srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0, default_model="research-ready")
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, f"http://127.0.0.1:{port}", cfg


def _http_json(
    url: str, *, method: str = "GET", body: dict[str, Any] | None = None
) -> tuple[int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_web_ui_config_security_and_capability_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web_ui, "check_json_endpoint", lambda *_a, **_k: (True, {"status": "ok"}))
    srv, base, _ = _setup_web_server(tmp_path)
    try:
        # Root SPA HTML
        with urllib.request.urlopen(f"{base}/", timeout=5.0) as resp:
            html_body = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "Deep Research" in html_body
            assert "Baremo académico" in html_body

        # /api/config returns capabilities and never leaks secrets
        status, cfg_data = _http_json(f"{base}/api/config")
        assert status == 200
        raw_dump = json.dumps(cfg_data)
        assert "top-secret-llm" not in raw_dump
        assert "top-secret-search" not in raw_dump
        by_alias = {m["alias"]: m for m in cfg_data["models"]}
        assert by_alias["plain"]["deep_research_eligible"] is False
        assert by_alias["research-ready"]["deep_research_eligible"] is True

        # Ineligible model must be blocked with HTTP 400
        st_bad, err_body = _http_json(
            f"{base}/api/research/plan",
            method="POST",
            body={"model": "plain", "topic": "test"},
        )
        assert st_bad == 400
        assert err_body["error"] == "capability_gate"
    finally:
        srv.shutdown()
        srv.server_close()


def test_web_ui_attachments_research_sse_and_docx_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(web_ui, "check_json_endpoint", lambda *_a, **_k: (True, {}))

    class _StubProvider(SearchProvider):
        name = "stub"

        def search(self, query: str, *, max_results: int = 8) -> list[SearchResult]:
            return [SearchResult("Official Spec", "https://ieee.org/spec", "Verified data")]

    from llmctl import web_search

    monkeypatch.setattr(research, "create_search_provider", lambda *_a, **_k: _StubProvider())
    monkeypatch.setattr(
        research,
        "fetch_and_extract_page",
        lambda u, **_k: FetchedPage(url=u, title="Official Spec", text="IEEE data.", word_count=2),
    )
    monkeypatch.setattr(
        web_search,
        "fetch_and_extract_page",
        lambda u, **_k: FetchedPage(url=u, title="Official Spec", text="IEEE data.", word_count=2),
    )

    def fake_req_json(_url: str, **kwargs: Any) -> dict[str, Any]:
        payload = kwargs.get("payload") or {}
        if payload.get("tools"):
            return {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "t1",
                                    "type": "function",
                                    "function": {
                                        "name": "finish_research",
                                        "arguments": '{"summary":"done"}',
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
                        "content": json.dumps(
                            {
                                "title": "Informe Web UI",
                                "objective": "Probar flujo completo",
                                "sections": ["Resumen"],
                                "queries": ["ieee llm spec"],
                            }
                        )
                    }
                }
            ]
        }

    monkeypatch.setattr(research, "request_json", fake_req_json)
    monkeypatch.setattr(
        research,
        "stream_sse_json",
        lambda *_a, **_k: iter(
            [{"choices": [{"delta": {"content": "# Informe Web UI\n\nEvidencia [1] y [D1].\n"}}]}]
        ),
    )

    srv, base, _ = _setup_web_server(tmp_path)
    try:
        # 1. Upload a DOCX attachment
        docx_raw = build_docx_bytes("# Anexo\n\nDatos de prueba.")
        st_up, up_data = _http_json(
            f"{base}/api/attachments/extract",
            method="POST",
            body={
                "filename": "anexo.docx",
                "content_b64": base64.b64encode(docx_raw).decode("ascii"),
            },
        )
        assert st_up == 200
        att_id = up_data["attachments"][0]["id"]

        # 2. Generate editable plan
        st_pl, pl_data = _http_json(
            f"{base}/api/research/plan",
            method="POST",
            body={
                "model": "research-ready",
                "topic": "Análisis IEEE",
                "attachment_ids": [att_id],
                "depth": "quick",
                "rigor_level": 3,
            },
        )
        assert st_pl == 200
        assert pl_data["plan"]["title"] == "Informe Web UI"

        # 3. Start background job and read SSE events
        st_go, go_data = _http_json(
            f"{base}/api/research/start",
            method="POST",
            body={
                "plan_id": pl_data["plan_id"],
                "model": "research-ready",
                "plan": pl_data["plan"],
                "depth": "quick",
                "rigor_level": 3,
            },
        )
        assert st_go == 202
        job_id = go_data["job_id"]

        with urllib.request.urlopen(f"{base}/api/research/{job_id}/events", timeout=10.0) as resp:
            sse_raw = resp.read().decode("utf-8")
        assert "event: done" in sse_raw
        assert "Informe Web UI" in sse_raw

        # 4. Fetch history and download .docx & .md
        st_h, hist = _http_json(f"{base}/api/research/history")
        assert st_h == 200
        report_id = hist["reports"][0]["id"]

        with urllib.request.urlopen(
            f"{base}/api/research/export/{report_id}?format=docx", timeout=5.0
        ) as resp:
            docx_out = resp.read()
            assert resp.status == 200
            assert docx_out[:2] == b"PK"

        with urllib.request.urlopen(
            f"{base}/api/research/export/{report_id}?format=md", timeout=5.0
        ) as resp:
            md_out = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "# Informe Web UI" in md_out

        # 5. Direct /api/export and /api/chat SSE + DELETE attachment
        req_exp = urllib.request.Request(
            f"{base}/api/export",
            data=json.dumps(
                {"markdown": "# Quick\n\nBody.", "title": "Quick", "format": "docx"}
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_exp, timeout=5.0) as resp:
            assert resp.status == 200
            assert resp.read()[:2] == b"PK"

        monkeypatch.setattr(
            web_ui,
            "stream_sse_json",
            lambda *_a, **_k: iter(
                [
                    {"choices": [{"delta": {"reasoning_content": "pensando"}}]},
                    {"choices": [{"delta": {"content": "Hola desde chat!"}}]},
                ]
            ),
        )
        req_chat = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "research-ready",
                    "messages": [{"role": "user", "content": "Hola"}],
                    "attachment_ids": [att_id],
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_chat, timeout=5.0) as resp:
            chat_sse = resp.read().decode("utf-8")
            assert "event: thinking" in chat_sse
            assert "Hola desde chat!" in chat_sse

        st_del, del_body = _http_json(f"{base}/api/attachments/{att_id}", method="DELETE")
        assert st_del == 200
        assert del_body["deleted"] is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_web_ui_transparent_reverse_proxy_and_port_loop_guard(tmp_path: Path) -> None:
    class _MockLlamaHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/health":
                body = b'{"status":"ok"}'
            elif self.path == "/v1/models":
                body = b'{"object":"list","data":[{"id":"gemma-4"}]}'
            elif self.path == "/slots":
                body = b'[{"id":0,"state":0}]'
            else:
                self.send_response(HTTPStatus.NOT_FOUND)
                self.end_headers()
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            payload = json.loads(raw.decode("utf-8"))
            if self.path == "/v1/chat/completions" and payload.get("stream"):
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.end_headers()
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"Hola "}}]}\n\n')
                self.wfile.flush()
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"Proxy!"}}]}\n\n')
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                return
            err = b'{"error":"bad_request"}'
            self.send_response(HTTPStatus.BAD_REQUEST)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err)))
            self.end_headers()
            self.wfile.write(err)

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), _MockLlamaHandler)
    up_port = upstream.server_address[1]
    threading.Thread(target=upstream.serve_forever, daemon=True).start()

    cfg = load_config(
        config_path=tmp_path / "config.toml",
        ini_override=tmp_path / "models.ini",
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state")},
    )
    proxy_srv = web_ui.create_web_server(
        cfg,
        host="127.0.0.1",
        port=0,
        upstream_url=f"http://127.0.0.1:{up_port}",
        proxy_enabled=True,
    )
    proxy_port = proxy_srv.server_address[1]
    threading.Thread(target=proxy_srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{proxy_port}"

    try:
        st_h, health = _http_json(f"{base}/health")
        assert st_h == 200
        assert health["status"] == "ok"

        st_m, models = _http_json(f"{base}/v1/models")
        assert st_m == 200
        assert models["data"][0]["id"] == "gemma-4"

        st_s, slots = _http_json(f"{base}/slots")
        assert st_s == 200
        assert slots[0]["id"] == 0

        # Streaming SSE pass-through on /v1/chat/completions
        req = urllib.request.Request(
            f"{base}/v1/chat/completions",
            data=json.dumps({"model": "gemma-4", "stream": True, "messages": []}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            sse_out = resp.read().decode("utf-8")
            assert "Hola " in sse_out
            assert "Proxy!" in sse_out
            assert "[DONE]" in sse_out

        # Upstream 400 error forwarded cleanly
        st_err, err_json = _http_json(
            f"{base}/v1/chat/completions",
            method="POST",
            body={"model": "gemma-4", "stream": False},
        )
        assert st_err == 400
        assert err_json["error"] == "bad_request"

        # Loop guard blocks binding same port as upstream without --start-server
        rc_loop = web_ui.run_web_server(
            cfg,
            Console(color_mode="never"),
            host="127.0.0.1",
            port=8080,
            upstream_url="http://127.0.0.1:8080",
            open_browser=False,
        )
        assert rc_loop == 1
    finally:
        proxy_srv.shutdown()
        proxy_srv.server_close()
        upstream.shutdown()
        upstream.server_close()


def test_resolve_managed_server_argv_reuses_systemd_exec_start_and_captures_stderr(
    tmp_path: Path,
) -> None:
    import os

    fake_bin = tmp_path / "llama-server"
    fake_bin.write_text(
        "#!/bin/sh\necho 'missing --models-preset flag' >&2\nexit 1\n", encoding="utf-8"
    )
    fake_bin.chmod(0o755)

    unit = tmp_path / "llama-server.service"
    unit.write_text(
        "[Service]\n"
        f"ExecStart={fake_bin.as_posix()} --models-preset /tmp/m.ini "
        "--host 0.0.0.0 --port 8080 --jinja\n",
        encoding="utf-8",
    )

    from dataclasses import replace

    cfg = replace(
        load_config(
            config_path=tmp_path / "config.toml",
            ini_override=tmp_path / "models.ini",
            home=tmp_path,
            env={"XDG_STATE_HOME": str(tmp_path / "state")},
        ),
        sys_platform="linux",
    )
    argv = web_ui.resolve_managed_server_argv(cfg, "127.0.0.1", 8081, systemd_unit_path=unit)
    assert argv[0] == fake_bin.as_posix()
    assert "--jinja" in argv
    assert argv[argv.index("--host") + 1] == "127.0.0.1"
    assert argv[argv.index("--port") + 1] == "8081"

    if os.name != "nt":
        # When spawned binary fails, stderr tail must be surfaced in RuntimeError
        bad_cfg = replace(cfg, server_binary=fake_bin)
        with pytest.raises(RuntimeError) as exc_info:
            web_ui._spawn_managed_llama_server(
                bad_cfg, "127.0.0.1", 8081, Console(color_mode="never")
            )
        assert "missing --models-preset flag" in str(exc_info.value)


def test_web_ui_favicon_schedules_mcps_and_chat_mcp_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    from llmctl import scheduler

    monkeypatch.setattr(web_ui, "check_json_endpoint", lambda *_a, **_k: (True, {"status": "ok"}))
    monkeypatch.setattr(
        scheduler,
        "request_json",
        lambda *_a, **_k: {"choices": [{"message": {"content": "Resultado programado OK"}}]},
    )

    mock_mcp = tmp_path / "echo_mcp.py"
    mock_mcp.write_text(
        "import json, sys\n"
        "for ln in sys.stdin:\n"
        "  ln = ln.strip()\n"
        "  if not ln: continue\n"
        "  m = json.loads(ln)\n"
        "  if m.get('method') == 'initialize':\n"
        "    r = {'jsonrpc':'2.0','id':m['id'],'result':{'protocolVersion':'2024-11-05'}}\n"
        "  elif m.get('method') == 'tools/list':\n"
        "    t = {'name':'ping_tool','description':'Ping MCP',"
        "'inputSchema':{'type':'object','properties':{'msg':{'type':'string'}}}}\n"
        "    r = {'jsonrpc':'2.0','id':m['id'],'result':{'tools':[t]}}\n"
        "  elif m.get('method') == 'tools/call':\n"
        "    a = (m.get('params') or {}).get('arguments') or {}\n"
        "    c = [{'type':'text','text':f'PONG:{a.get(\"msg\",\"\")}'}]\n"
        "    r = {'jsonrpc':'2.0','id':m['id'],'result':{'content':c}}\n"
        "  else: continue\n"
        "  sys.stdout.write(json.dumps(r)+'\\n'); sys.stdout.flush()\n",
        encoding="utf-8",
    )

    srv, base, _ = _setup_web_server(tmp_path)
    try:
        # 1. Favicon SVG & ICO endpoints
        for fav_path in ("/favicon.svg", "/favicon.ico"):
            with urllib.request.urlopen(f"{base}{fav_path}", timeout=5.0) as resp:
                svg = resp.read().decode("utf-8")
                assert resp.status == 200
                assert "image/svg+xml" in (resp.headers.get("Content-Type") or "")
                assert "<svg" in svg

        # 2. Scheduled tasks API: GET suggestions, POST create, toggle, run, runs, DELETE
        st_l, list_data = _http_json(f"{base}/api/schedules")
        assert st_l == 200
        assert len(list_data["suggestions"]) >= 3

        st_c, created = _http_json(
            f"{base}/api/schedules",
            method="POST",
            body={
                "title": "Resumen Tech",
                "prompt": "Resume noticias de IA",
                "preset": "daily",
                "time": "08:30",
                "mode": "chat",
                "model": "research-ready",
            },
        )
        assert st_c == 201
        tid = created["task"]["id"]

        st_t, toggled = _http_json(
            f"{base}/api/schedules/{tid}/toggle", method="POST", body={"enabled": False}
        )
        assert st_t == 200 and toggled["task"]["enabled"] is False

        st_r, ran = _http_json(f"{base}/api/schedules/{tid}/run", method="POST", body={})
        assert st_r == 200 and ran["run"]["status"] == "ok"
        assert "Resultado programado OK" in ran["run"]["output_md"]

        st_runs, runs_data = _http_json(f"{base}/api/schedules/{tid}/runs")
        assert st_runs == 200 and len(runs_data["runs"]) == 1

        st_d, del_task = _http_json(f"{base}/api/schedules/{tid}", method="DELETE")
        assert st_d == 200 and del_task["deleted"] is True

        # 3. MCP connectors API: create, redact secrets, test, toggle, chat tool call, delete
        st_m, mcp_created = _http_json(
            f"{base}/api/mcps",
            method="POST",
            body={
                "name": "Local Echo MCP",
                "transport": "stdio",
                "command": sys.executable,
                "args": [str(mock_mcp)],
                "env": {"SECRET_KEY": "do-not-leak-mcp"},
                "auto_test": True,
            },
        )
        assert st_m == 201
        assert "do-not-leak-mcp" not in json.dumps(mcp_created)
        mcp_id = mcp_created["server"]["id"]
        assert mcp_created["server"]["last_status"] == "connected"
        assert mcp_created["server"]["tool_count"] == 1

        st_ml, mcp_list = _http_json(f"{base}/api/mcps")
        assert st_ml == 200 and len(mcp_list["servers"]) == 1

        # Trigger /api/chat with MCP tool call -> stream delta.tool_calls + final answer
        stream_round = {"n": 0}

        def _fake_stream_sse(_url: str, **kwargs: Any) -> Any:
            payload = kwargs.get("payload") or {}
            stream_round["n"] += 1
            if stream_round["n"] == 1:
                tools = payload.get("tools") or []
                fn_name = tools[0]["function"]["name"]
                return iter(
                    [
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "id": "call_1",
                                                "type": "function",
                                                "function": {
                                                    "name": fn_name,
                                                    "arguments": '{"msg":',
                                                },
                                            }
                                        ]
                                    }
                                }
                            ]
                        },
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "function": {"arguments": '"hola-mcp"}'},
                                            }
                                        ]
                                    }
                                }
                            ]
                        },
                    ]
                )
            return iter([{"choices": [{"delta": {"content": "Respuesta tras usar MCP."}}]}])

        monkeypatch.setattr(web_ui, "stream_sse_json", _fake_stream_sse)
        req_chat = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "research-ready",
                    "messages": [{"role": "user", "content": "Usa ping_tool"}],
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_chat, timeout=10.0) as resp:
            chat_sse = resp.read().decode("utf-8")
        assert "event: tool" in chat_sse
        assert "PONG:hola-mcp" in chat_sse
        assert "Respuesta tras usar MCP." in chat_sse

        st_mt, mcp_toggled = _http_json(
            f"{base}/api/mcps/{mcp_id}/toggle", method="POST", body={"enabled": False}
        )
        assert st_mt == 200 and mcp_toggled["server"]["enabled"] is False

        st_mtest, mcp_retested = _http_json(
            f"{base}/api/mcps/{mcp_id}/test", method="POST", body={}
        )
        assert st_mtest == 200 and mcp_retested["server"]["last_status"] == "connected"

        st_md, mcp_del = _http_json(f"{base}/api/mcps/{mcp_id}", method="DELETE")
        assert st_md == 200 and mcp_del["deleted"] is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_web_ui_sw_killswitch_title_vram_and_pagination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llmctl import history
    from llmctl.http_client import HttpError

    monkeypatch.setattr(web_ui, "check_json_endpoint", lambda *_a, **_k: (True, {"status": "ok"}))
    srv, base, cfg = _setup_web_server(tmp_path)
    try:
        # 1. Exact tab title & anti-stale-cache headers + SW cleanup + temp chat + warn dot
        with urllib.request.urlopen(f"{base}/", timeout=5.0) as resp:
            html_body = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "<title>llmctl</title>" in html_body
            assert resp.headers.get("Clear-Site-Data") == '"cache"'
            assert "no-store" in (resp.headers.get("Cache-Control") or "")
            assert "navigator.serviceWorker" in html_body
            assert "tempChatBtn" in html_body
            assert "modelSuitability" in html_body
            assert ".status-dot.warn" in html_body

        # 2. Service Worker kill-switch endpoints
        for sw_path in ("/sw.js", "/service-worker.js", "/registerSW.js"):
            with urllib.request.urlopen(f"{base}{sw_path}", timeout=5.0) as resp:
                js = resp.read().decode("utf-8")
                assert resp.status == 200
                assert "javascript" in (resp.headers.get("Content-Type") or "")
                assert resp.headers.get("Service-Worker-Allowed") == "/"
                assert "unregister()" in js

        # 3. /api/config hardware telemetry & /api/schedules storage_path
        st_c, cfg_data = _http_json(f"{base}/api/config")
        assert st_c == 200
        assert "hardware" in cfg_data
        assert "vram_total_gb" in cfg_data["hardware"]

        st_s, sched_data = _http_json(f"{base}/api/schedules")
        assert st_s == 200
        assert sched_data["storage_path"].endswith("schedules.db")

        # 4. VRAM load & unload endpoints (direct, 404 fallback, single unload, unload all)
        st_bad, _ = _http_json(f"{base}/api/models/load", method="POST", body={})
        assert st_bad == 400

        calls: list[tuple[str, dict[str, Any]]] = []

        def _fake_load_ok(url: str, **kwargs: Any) -> dict[str, Any]:
            calls.append((url, kwargs.get("payload") or {}))
            return {"status": "loaded"}

        monkeypatch.setattr(web_ui, "request_json", _fake_load_ok)
        st_ld, ld_body = _http_json(
            f"{base}/api/models/load", method="POST", body={"model": "research-ready"}
        )
        assert st_ld == 200 and ld_body["ok"] is True
        assert calls[-1][0].endswith("/models/load")

        # Fallback to /v1/chat/completions on HTTP 404 from /models/load
        def _fake_load_fallback(url: str, **kwargs: Any) -> dict[str, Any]:
            calls.append((url, kwargs.get("payload") or {}))
            if url.endswith("/models/load"):
                raise HttpError("not found", url=url, status=404)
            return {"choices": [{"message": {"content": "ok"}}]}

        monkeypatch.setattr(web_ui, "request_json", _fake_load_fallback)
        st_fb, fb_body = _http_json(
            f"{base}/api/models/load", method="POST", body={"model": "plain"}
        )
        assert st_fb == 200 and fb_body["ok"] is True
        assert calls[-1][0].endswith("/v1/chat/completions")

        # Single model unload
        monkeypatch.setattr(web_ui, "request_json", _fake_load_ok)
        st_ul, ul_body = _http_json(
            f"{base}/api/models/unload", method="POST", body={"model": "research-ready"}
        )
        assert st_ul == 200 and ul_body["ok"] is True
        assert calls[-1][0].endswith("/models/unload")

        # Unload all models
        monkeypatch.setattr(web_ui, "try_api_unload", lambda *_a, **_k: (True, "VRAM freed"))
        st_ua, ua_body = _http_json(f"{base}/api/models/unload", method="POST", body={"all": True})
        assert st_ua == 200 and ua_body["ok"] is True
        assert "VRAM freed" in ua_body["detail"]

        # 5. Pagination & server-side search for conversations and research reports
        for idx in range(5):
            history.save_web_conversation(
                cfg,
                title=f"Tema clima {idx}" if idx % 2 == 0 else f"Proyecto código {idx}",
                model="research-ready",
                messages=[{"role": "user", "content": f"hola {idx}"}],
            )
            history.record_research_report(
                cfg,
                topic=f"Informe energía {idx}" if idx < 3 else f"Informe historia {idx}",
                alias="research-ready",
                rigor_level=4,
                depth="standard",
                provider="duckduckgo",
                attachments_json="[]",
                plan_json="{}",
                sources_json="[]",
                elapsed_s=1.0,
                report_md=f"# Informe {idx}",
            )

        st_cv1, cv1 = _http_json(f"{base}/api/conversations?limit=2&offset=0")
        assert st_cv1 == 200
        assert len(cv1["conversations"]) == 2
        assert cv1["total"] == 5
        assert cv1["has_more"] is True

        st_cvq, cvq = _http_json(f"{base}/api/conversations?limit=10&q=clima")
        assert st_cvq == 200
        assert cvq["total"] == 3
        assert cvq["has_more"] is False

        st_rh1, rh1 = _http_json(f"{base}/api/research/history?limit=2&offset=0")
        assert st_rh1 == 200
        assert len(rh1["reports"]) == 2
        assert rh1["total"] == 5
        assert rh1["has_more"] is True

        st_rhq, rhq = _http_json(f"{base}/api/research/history?limit=10&q=energ")
        assert st_rhq == 200
        assert rhq["total"] == 3
        assert rhq["has_more"] is False
    finally:
        srv.shutdown()
        srv.server_close()
