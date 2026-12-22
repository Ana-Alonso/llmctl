"""Tests for v0.39.6 Round 9 fixes: pre-redirect SSRF blocking, Homelab proxy auth guard,
cursor-based Deep Research SSE replay without duplicates/drops, streaming synthesis cancellation,
and clean error simplification on `/api/research/plan`.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from llmctl.config import AppConfig, hash_web_password
from llmctl.http_client import HttpError
from llmctl.research import (
    ResearchCancelledError,
    ResearchPlan,
    ResearchSource,
    synthesize_report,
)
from llmctl.web_search import _SafeRedirectHandler, fetch_and_extract_page
from llmctl.web_ui import WebUIState, _make_handler, create_web_server


def _cfg(tmp_path: Path, *, homelab_pw: str = "", api_key: str | None = None) -> AppConfig:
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
        api_key=api_key,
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
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = dict(headers or {})
    if data is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = {"raw": raw}
            return resp.status, parsed, hdrs
    except urllib.error.HTTPError as exc:
        hdrs = {k.lower(): v for k, v in exc.headers.items()}
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"raw": body}
        return exc.code, parsed, hdrs


# ---------------------------------------------------------------------------
# 1. Pre-redirect SSRF validation in web_search
# ---------------------------------------------------------------------------


def test_safe_redirect_handler_blocks_private_target_before_following() -> None:
    handler = _SafeRedirectHandler(allow_private=False)
    orig_req = urllib.request.Request("https://example.org/start")
    with pytest.raises(ValueError, match=r"privad|private|local|bloque"):
        handler.redirect_request(
            orig_req, None, 302, "Found", {}, "http://127.0.0.1:8081/models/unload"
        )
    with pytest.raises(ValueError, match=r"privad|private|local|bloque"):
        handler.redirect_request(
            orig_req, None, 302, "Found", {}, "http://169.254.169.254/latest/meta-data/"
        )


def test_fetch_and_extract_page_does_not_hit_private_redirect_target() -> None:
    hit_private = threading.Event()
    port_box = [0]

    class _PrivateHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/secret":
                hit_private.set()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"TOP_SECRET")
                return
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{port_box[0]}/secret")
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _PrivateHandler)
    port = srv.server_address[1]
    port_box[0] = port
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        # Allow the initial synthetic URL only to reach our test redirector, while
        # keeping _SafeRedirectHandler(allow_private=False) enforcing the block on 302.
        real_check = __import__(
            "llmctl.web_search", fromlist=["ensure_safe_fetch_url"]
        ).ensure_safe_fetch_url

        def _allow_initial_only(url: str, *, allow_private: bool = False) -> str:
            if url.endswith("/start"):
                return url
            return real_check(url, allow_private=allow_private)

        with patch("llmctl.web_search.ensure_safe_fetch_url", side_effect=_allow_initial_only):
            page = fetch_and_extract_page(f"http://127.0.0.1:{port}/start", allow_private=False)
    finally:
        srv.shutdown()
        srv.server_close()

    assert page.error
    assert "TOP_SECRET" not in page.text
    assert not hit_private.is_set()


# ---------------------------------------------------------------------------
# 2. Homelab proxy auth guard on /v1/* and /models/*
# ---------------------------------------------------------------------------


def test_homelab_proxy_requires_auth_for_inference_and_models(tmp_path: Path) -> None:
    class _UpstreamHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True, "path": self.path}).encode("utf-8"))

        def do_POST(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True, "path": self.path}).encode("utf-8"))

    up = ThreadingHTTPServer(("127.0.0.1", 0), _UpstreamHandler)
    up_port = up.server_address[1]
    threading.Thread(target=up.serve_forever, daemon=True).start()

    cfg = _cfg(tmp_path, homelab_pw="homelab-secret!", api_key="bearer-key-123")
    srv = create_web_server(
        cfg,
        host="127.0.0.1",
        port=0,
        default_model="demo",
        upstream_url=f"http://127.0.0.1:{up_port}",
        proxy_enabled=True,
    )
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        # Unauthenticated /v1/models and /models/load MUST return 401
        code1, data1, _ = _http_req(f"http://127.0.0.1:{port}/v1/models")
        assert code1 == 401
        assert data1["error"]["type"] == "auth_required"

        code2, _, _ = _http_req(
            f"http://127.0.0.1:{port}/models/load", method="POST", payload={"model": "demo"}
        )
        assert code2 == 401

        # /health remains accessible as basic health probe
        code_h, data_h, _ = _http_req(f"http://127.0.0.1:{port}/health")
        assert code_h == 200
        assert data_h["ok"] is True

        # Bearer API key is accepted
        code_b, data_b, _ = _http_req(
            f"http://127.0.0.1:{port}/v1/models",
            headers={"Authorization": "Bearer bearer-key-123"},
        )
        assert code_b == 200
        assert data_b["path"] == "/v1/models"

        # Homelab session cookie is also accepted
        _, _, hdrs_in = _http_req(
            f"http://127.0.0.1:{port}/api/auth/login",
            method="POST",
            payload={"password": "homelab-secret!"},
        )
        cookie = hdrs_in.get("set-cookie", "").split(";", 1)[0]
        code_c, data_c, _ = _http_req(
            f"http://127.0.0.1:{port}/v1/models",
            headers={"Cookie": cookie},
        )
        assert code_c == 200
        assert data_c["path"] == "/v1/models"
    finally:
        srv.shutdown()
        srv.server_close()
        up.shutdown()
        up.server_close()


# ---------------------------------------------------------------------------
# 3. Cursor-based Deep Research SSE replay (no duplicates, no dropped done)
# ---------------------------------------------------------------------------


def test_research_sse_replays_and_streams_without_duplicates_or_drops(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    state = WebUIState(cfg, default_model="demo")
    job = state.create_job(user_id="default")
    # Push 3 events BEFORE client connects
    job.push("progress", {"seq": 1})
    job.push("progress", {"seq": 2})
    job.push("token", {"text": "A"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def _emit_rest() -> None:
        time.sleep(0.15)
        job.push("token", {"text": "B"})
        job.push("done", {"ok": True})
        job.finish()

    threading.Thread(target=_emit_rest, daemon=True).start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/research/{job.job_id}/events", timeout=5.0
        ) as resp:
            raw = resp.read().decode("utf-8")
    finally:
        srv.shutdown()
        srv.server_close()

    events: list[tuple[str, dict[str, Any]]] = []
    cur_ev = ""
    for line in raw.splitlines():
        if line.startswith("event: "):
            cur_ev = line[7:].strip()
        elif line.startswith("data: "):
            events.append((cur_ev, json.loads(line[6:])))

    assert events == [
        ("progress", {"seq": 1}),
        ("progress", {"seq": 2}),
        ("token", {"text": "A"}),
        ("token", {"text": "B"}),
        ("done", {"ok": True}),
    ]


# ---------------------------------------------------------------------------
# 4. Deep Research synthesis streaming honours cancel_event
# ---------------------------------------------------------------------------


def test_synthesize_report_cancels_mid_stream(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    plan = ResearchPlan(
        topic="Tema de prueba",
        title="Informe de prueba",
        objective="Objetivo",
        sections=["Introducción"],
        queries=["prueba"],
        depth="quick",
        rigor_level=3,
    )
    sources = [
        ResearchSource(
            cite_id="1",
            origin="web",
            title="Fuente 1",
            url="https://example.org/1",
            notes="Dato verificado.",
        )
    ]
    cancel_ev = threading.Event()
    seen_tokens: list[str] = []

    def _fake_stream(*_a: Any, **_k: Any) -> Any:
        yield {"choices": [{"delta": {"content": "Parte 1 "}}]}
        cancel_ev.set()
        yield {"choices": [{"delta": {"content": "Parte 2 que no debe continuar"}}]}
        yield {"choices": [{"delta": {"content": "Parte 3"}}]}

    with (
        patch("llmctl.research.stream_sse_json", side_effect=_fake_stream),
        pytest.raises(ResearchCancelledError),
    ):
        synthesize_report(
            "demo",
            plan,
            sources,
            cfg,
            stream=True,
            polish=True,
            on_token=seen_tokens.append,
            cancel_event=cancel_ev,
        )

    assert seen_tokens == ["Parte 1 "]


# ---------------------------------------------------------------------------
# 5. /api/research/plan simplifies raw HTTP/context overflow errors
# ---------------------------------------------------------------------------


def test_research_plan_simplifies_context_overflow_error(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    srv = create_web_server(cfg, host="127.0.0.1", port=0, default_model="demo")
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    raw_err = (
        'HTTP 400: {"error":{"code":400,"message":"request (9760 tokens) exceeds '
        'the available context size (4096 tokens), try increasing it",'
        '"type":"exceed_context_size_error"}}'
    )
    try:
        with (
            patch("llmctl.web_handlers_domains.ensure_deep_research_eligible"),
            patch(
                "llmctl.web_handlers_domains.generate_research_plan",
                side_effect=HttpError(raw_err, url="http://127.0.0.1:18080/v1/chat/completions"),
            ),
        ):
            code, data, _ = _http_req(
                f"http://127.0.0.1:{port}/api/research/plan",
                method="POST",
                payload={"model": "demo", "topic": "Investigación larga"},
            )
    finally:
        srv.shutdown()
        srv.server_close()

    assert code == 400
    assert "exceed_context_size_error" not in data["error"]
    assert "9760" in data["error"] and "4096" in data["error"]
