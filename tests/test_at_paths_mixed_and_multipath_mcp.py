"""Tests for multi-path MCPs, @ file/folder chat context, mixed local+server paths, and UI hints."""

from __future__ import annotations

import base64
import json
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl import chat, cli, context_paths, mcp_client, nodes, web_spa, web_ui
from llmctl.config import load_config


def _isolate_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cache_dir = tmp_path / "cache"
    for d in (home, cfg_dir, state_dir, cache_dir):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg_dir))
    monkeypatch.setenv("XDG_STATE_HOME", str(state_dir))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_dir))
    monkeypatch.setenv("APPDATA", str(cfg_dir))
    monkeypatch.setenv("LOCALAPPDATA", str(state_dir))
    return tmp_path


def _http_json(
    url: str, *, method: str = "GET", payload: dict[str, Any] | None = None
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        return int(resp.status), json.loads(resp.read().decode("utf-8"))


# ── 1. Multi-path & multi-instance MCPs ──────────────────────────────────────


def test_catalog_supports_multiple_vaults_and_paths() -> None:
    cat = {str(c["id"]): c for c in mcp_client.list_popular_mcp_catalog()}
    obs = cat["obsidian"]
    fs = cat["filesystem"]
    assert obs["allow_multiple"] is True
    assert fs["allow_multiple"] is True
    assert fs["multi_path"] is True
    assert [f["kind"] for f in obs["fields"]] == ["name_suffix", "arg"]
    assert [f["kind"] for f in fs["fields"]] == ["name_suffix", "multi_arg"]


def test_mcp_add_paths_cli_and_deduplication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    assert (
        cli.main(
            [
                "--json",
                "mcp",
                "add",
                "Filesystem",
                "--no-connect",
                "--command",
                "npx",
                "--args=-y @modelcontextprotocol/server-filesystem /ruta/uno",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert (
        cli.main(
            [
                "--json",
                "mcp",
                "add-path",
                "--no-connect",
                "filesystem",
                "/ruta/dos",
                "/ruta/uno",
                "/ruta/tres",
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["server"]["args"][-3:] == ["/ruta/uno", "/ruta/dos", "/ruta/tres"]

    # HTTP MCP rejects add-path
    cfg = load_config()
    http_srv = mcp_client.save_mcp_server(
        cfg,
        mcp_client.McpServerConfig(
            id="mcp_http_1",
            name="RemoteHttp",
            transport="http",
            url="http://127.0.0.1:8000/mcp",
        ),
    )
    with pytest.raises(ValueError):
        mcp_client.add_mcp_paths(cfg, http_srv.id, "/ruta/extra")


# ── 2. @ path tokens, folder browsing & mixed SSH paths ──────────────────────


def test_extract_at_path_tokens_ignores_emails_and_handles() -> None:
    text = (
        "Envia a usuario@ejemplo.com y pregunta a @equipo sobre "
        "@/tmp/notas.md y @~/Documentos/proyecto y @usuario@portatil:~/trabajo/plan.txt "
        'ademas de @"/tmp/mi carpeta/doc.txt"'
    )
    paths, cleaned = context_paths.extract_at_path_tokens(text)
    assert paths == [
        "/tmp/mi carpeta/doc.txt",
        "/tmp/notas.md",
        "~/Documentos/proyecto",
        "usuario@portatil:~/trabajo/plan.txt",
    ]
    assert "usuario@ejemplo.com" in cleaned
    assert "@equipo" in cleaned


def test_browse_and_load_folder_skips_junk_dirs(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    (root / "docs").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / "node_modules").mkdir()
    (root / "docs" / "guia.md").write_text("# Guia\nContenido util.", encoding="utf-8")
    (root / "main.py").write_text("print('hola')\n", encoding="utf-8")
    (root / ".git" / "config").write_text("secret", encoding="utf-8")
    (root / "node_modules" / "pkg.js").write_text("ignored", encoding="utf-8")

    entries = context_paths.browse_filesystem_entries(f"{root}/")
    names = [str(e["name"]) for e in entries]
    assert names == ["docs", "main.py"]
    assert entries[0]["kind"] == "dir"
    assert entries[1]["kind"] == "file"

    atts = context_paths.load_path_as_attachments(str(root))
    assert len(atts) == 1
    assert "Contenido util." in atts[0].text
    assert "print('hola')" in atts[0].text
    assert "secret" not in atts[0].text
    assert "ignored" not in atts[0].text


def test_mixed_path_ssh_and_hybrid_node_shortcut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    assert (
        cli.main(
            [
                "--json",
                "node",
                "add",
                "portatil",
                "http://127.0.0.1:18081",
                "--ssh",
                "usuario@portatil",
                "--ssh-port",
                "2222",
                "--no-test",
            ]
        )
        == 0
    )
    capsys.readouterr()

    cfg = load_config()
    reg_nodes = nodes.load_nodes(cfg)
    parsed = context_paths.parse_ssh_path_spec("portatil:~/Documentos/nota.md", nodes=reg_nodes)
    assert parsed == ("usuario@portatil", 2222, "~/Documentos/nota.md", "portatil")
    # Windows drive letter is NOT treated as SSH
    assert context_paths.parse_ssh_path_spec("C:/Users/usuario/nota.md", nodes=reg_nodes) is None

    class _FakeProc:
        def __init__(self, stdout: str) -> None:
            self.returncode = 0
            self.stdout = stdout
            self.stderr = ""

    fake_payload = json.dumps(
        {
            "kind": "file",
            "name": "nota.md",
            "files": [
                {
                    "rel_path": "nota.md",
                    "b64": base64.b64encode(b"Nota desde el portatil local").decode("ascii"),
                }
            ],
        }
    )
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ssh" if name == "ssh" else None)
    monkeypatch.setattr("subprocess.run", lambda *a, **k: _FakeProc(fake_payload))

    atts = context_paths.load_any_path_spec("portatil:~/Documentos/nota.md", nodes=reg_nodes)
    assert len(atts) == 1
    assert atts[0].name == "portatil:nota.md"
    assert "Nota desde el portatil local" in atts[0].text


# ── 3. Web UI endpoints, inline @path in /api/chat, and SPA placeholder ──────


def test_web_ui_fs_browse_folder_upload_and_inline_at_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    cfg = load_config()

    sample_dir = tmp_path / "proyecto"
    sample_dir.mkdir()
    sample_file = sample_dir / "resumen.txt"
    sample_file.write_text("Texto confidencial del servidor.", encoding="utf-8")

    captured_payloads: list[dict[str, Any]] = []

    class FakeLlama(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            n = int(self.headers.get("Content-Length", "0"))
            captured_payloads.append(json.loads(self.rfile.read(n).decode("utf-8")))
            sse = (
                b'data: {"choices":[{"delta":{"content":"Leido correctamente"}}]}\n\n'
                b"data: [DONE]\n\n"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(sse)))
            self.end_headers()
            self.wfile.write(sse)

    llama_srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlama)
    cfg.api_root = f"http://127.0.0.1:{llama_srv.server_address[1]}"
    threading.Thread(target=llama_srv.serve_forever, daemon=True).start()

    web_srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0, proxy_enabled=False)
    web_port = web_srv.server_address[1]
    threading.Thread(target=web_srv.serve_forever, daemon=True).start()

    try:
        base = f"http://127.0.0.1:{web_port}"

        # 1. GET /api/fs/browse
        st, br = _http_json(f"{base}/api/fs/browse?q={urllib.parse.quote(str(sample_dir) + '/')}")
        assert st == 200
        assert [e["name"] for e in br["entries"]] == ["resumen.txt"]

        # 2. POST /api/attachments/path (server folder)
        st_p, att_p = _http_json(
            f"{base}/api/attachments/path",
            method="POST",
            payload={"path": str(sample_dir)},
        )
        assert st_p == 200
        assert len(att_p["attachments"]) == 1
        assert "proyecto" in str(att_p["attachments"][0]["name"])

        # 3. POST /api/attachments/folder (mixed path: local device folder uploaded from browser)
        st_f, att_f = _http_json(
            f"{base}/api/attachments/folder",
            method="POST",
            payload={
                "folder_name": "notas-portatil",
                "files": [
                    {
                        "rel_path": "idea.md",
                        "content_b64": base64.b64encode(b"# Idea local").decode("ascii"),
                    }
                ],
            },
        )
        assert st_f == 200
        assert "local:notas-portatil" in str(att_f["attachments"][0]["name"])

        # 4. POST /api/chat resolves inline @<path> automatically
        req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "demo-model",
                    "messages": [{"role": "user", "content": f"Resume @{sample_file}"}],
                    "use_mcps": False,
                    "ephemeral": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            sse_out = resp.read().decode("utf-8")
        assert "Leido correctamente" in sse_out
        assert captured_payloads
        sent_user = str(captured_payloads[0]["messages"][-1]["content"])
        assert "Texto confidencial del servidor." in sent_user

        # 5. POST /api/mcps/<id>/paths
        srv = mcp_client.save_mcp_server(
            cfg,
            mcp_client.McpServerConfig(
                id="mcp_fs_1",
                name="Filesystem",
                transport="stdio",
                command="npx",
                args=["-y", "@modelcontextprotocol/server-filesystem", "/ruta/a"],
            ),
        )
        st_mp, mp_res = _http_json(
            f"{base}/api/mcps/{srv.id}/paths",
            method="POST",
            payload={"paths": "/ruta/b, /ruta/c", "auto_connect": False},
        )
        assert st_mp == 200
        assert mp_res["server"]["args"][-3:] == ["/ruta/a", "/ruta/b", "/ruta/c"]
    finally:
        web_srv.shutdown()
        web_srv.server_close()
        llama_srv.shutdown()
        llama_srv.server_close()


def test_web_spa_placeholder_teaches_at_and_slash_and_cli_chat_folder(tmp_path: Path) -> None:
    html = web_spa.SPA_HTML
    assert 'id="atMenu"' in html
    assert 'id="folderInput" webkitdirectory' in html
    assert "Usa @ para adjuntar" in html
    assert "y / para MCPs o /learn" in html

    # CLI chat `build_user_message` handles both folder via `-f` and inline `@<path>`
    folder = tmp_path / "docs"
    folder.mkdir()
    f1 = folder / "a.md"
    f1.write_text("Contenido A", encoding="utf-8")
    msg_folder = chat.build_user_message("Resume esto", files=[folder])
    assert "Contenido A" in str(msg_folder["content"])

    msg_at = chat.build_user_message(f"Analiza @{f1}")
    assert "Contenido A" in str(msg_at["content"])
