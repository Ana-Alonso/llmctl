"""End-to-end HTTP/SSE tests for `llmctl work --web` (Issue #186)."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from llmctl import work_agent as wa
from llmctl.config import AppConfig
from llmctl.work_providers import WorkStreamEvent
from llmctl.work_web import create_work_web_server


def _make_cfg(tmp_path: Path) -> AppConfig:
    return AppConfig(
        config_file=tmp_path / "config.toml",
        models_ini=tmp_path / "models.ini",
        hf_cache=tmp_path / "hf",
        state_dir=tmp_path,
        skills_dir=tmp_path / "skills",
        log_dir=tmp_path / "logs",
    )


def _http_json(
    url: str, *, method: str = "GET", body: dict[str, Any] | None = None
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_standard_web_ui_remains_isolated_from_work_web() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "llmctl"
    web_src = (root / "web_ui.py").read_text(encoding="utf-8")
    assert "work_web" not in web_src
    assert "work_providers" not in web_src


def test_work_web_static_files_providers_and_traversal_guard(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "README.md").write_text("# Demo Workspace\n", encoding="utf-8")

    server, _state = create_work_web_server(cfg, workspace_root=ws, host="127.0.0.1", port=0)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    try:
        # 1. Static assets + security headers
        with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "llmctl work" in html
            assert resp.headers.get("X-Frame-Options") == "DENY"
            assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        with urllib.request.urlopen(f"{base}/static/work.js", timeout=5) as resp:
            assert resp.status == 200
        with urllib.request.urlopen(f"{base}/static/work.css", timeout=5) as resp:
            assert resp.status == 200

        # 2. Status & files + path traversal protection
        st, status_data = _http_json(f"{base}/api/work/status")
        assert st == 200 and status_data["ok"] is True

        st, files_data = _http_json(f"{base}/api/work/files?path=.")
        assert st == 200 and any(e["path"] == "README.md" for e in files_data["entries"])

        st, file_data = _http_json(f"{base}/api/work/file?path=README.md")
        assert st == 200 and "Demo Workspace" in file_data["content"]

        st_bad, _ = _http_json(f"{base}/api/work/file?path=../../etc/passwd")
        assert st_bad == 403

        # 3. Providers CRUD + masking (never leak plaintext api_key)
        st, add_res = _http_json(
            f"{base}/api/work/providers",
            method="POST",
            body={
                "name": "anthropic",
                "kind": "anthropic",
                "model": "claude-sonnet-4-5",
                "api_key": "sk-ant-supersecret-9999",
                "activate": True,
            },
        )
        assert st == 200
        assert add_res["active_profile"] == "anthropic"
        assert "sk-ant-supersecret-9999" not in json.dumps(add_res)

        st, del_res = _http_json(f"{base}/api/work/providers/anthropic", method="DELETE")
        assert st == 200 and del_res["ok"] is True

        # 4. Models discovery endpoint + session create/delete
        st, mod_res = _http_json(f"{base}/api/work/models?provider=local")
        assert st == 200 and mod_res["ok"] is True and isinstance(mod_res["models"], list)

        st, s_new = _http_json(f"{base}/api/work/sessions", method="POST", body={"title": "Demo"})
        assert st == 200 and s_new["ok"] is True
        sid = s_new["session"]["id"]
        st, s_del = _http_json(f"{base}/api/work/sessions/{sid}", method="DELETE")
        assert st == 200 and s_del["ok"] is True
    finally:
        server.shutdown()
        server.server_close()


def test_work_web_sse_interactive_approval_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    ws = tmp_path / "ws"
    ws.mkdir()

    rounds = [
        [
            WorkStreamEvent(
                kind="tool_call",
                tool_call={
                    "id": "tc_w1",
                    "type": "function",
                    "function": {
                        "name": "ws__write_file",
                        "arguments": json.dumps({"path": "app.py", "content": "x = 42\n"}),
                    },
                },
            ),
            WorkStreamEvent(kind="done"),
        ],
        [
            WorkStreamEvent(kind="token", text="Archivo app.py creado."),
            WorkStreamEvent(kind="done"),
        ],
    ]
    idx = {"n": 0}

    def _fake_stream(*_a: Any, **_kw: Any) -> Any:
        i = idx["n"]
        idx["n"] += 1
        return iter(rounds[i])

    monkeypatch.setattr(wa, "stream_work_completion", _fake_stream)

    server, _state = create_work_web_server(
        cfg, workspace_root=ws, host="127.0.0.1", port=0, approval_policy="ask"
    )
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    try:
        # Configure a provider so stream_work_completion has a model name
        _http_json(
            f"{base}/api/work/providers",
            method="POST",
            body={
                "name": "gemini",
                "kind": "gemini",
                "model": "gemini-2.5-pro",
                "api_key": "AIza-test",
                "activate": True,
            },
        )

        req = urllib.request.Request(
            f"{base}/api/work/chat/stream",
            data=json.dumps({"prompt": "Crea app.py"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        events: list[tuple[str, dict[str, Any]]] = []
        with urllib.request.urlopen(req, timeout=15) as resp:
            cur_ev = ""
            for raw_line in resp:
                line = raw_line.decode("utf-8").strip()
                if line.startswith("event:"):
                    cur_ev = line[6:].strip()
                elif line.startswith("data:"):
                    payload = json.loads(line[5:].strip())
                    events.append((cur_ev, payload))
                    if cur_ev == "approval_required":
                        st_app, app_res = _http_json(
                            f"{base}/api/work/approve",
                            method="POST",
                            body={"action_id": payload["action_id"], "approved": True},
                        )
                        assert st_app == 200 and app_res["ok"] is True

        ev_names = [e[0] for e in events]
        assert "session" in ev_names
        assert "approval_required" in ev_names
        assert "token" in ev_names
        assert "done" in ev_names
        assert (ws / "app.py").read_text(encoding="utf-8") == "x = 42\n"
    finally:
        server.shutdown()
        server.server_close()
