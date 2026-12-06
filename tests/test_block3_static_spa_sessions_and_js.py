"""Tests for Block 3 (v0.20.0): static SPA assets, persistent SQLite sessions & JS smoke test."""

from __future__ import annotations

import contextlib
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from llmctl import privacy, web_sessions, web_spa, web_ui
from llmctl.config import AppConfig, load_config


def _make_cfg(tmp_path: Path) -> AppConfig:
    ini = tmp_path / "models.ini"
    ini.write_text("[demo]\nhf-repo = org/demo:Q4_K_M\n", encoding="utf-8")
    return load_config(
        config_path=tmp_path / "config.toml",
        ini_override=ini,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )


def test_static_spa_assets_loaded_and_served_cleanly(tmp_path: Path) -> None:
    web_spa_file = Path(web_spa.__file__)
    assert len(web_spa_file.read_text(encoding="utf-8").splitlines()) < 60
    assert "<style>" in web_spa.SPA_HTML
    assert "<script>" in web_spa.SPA_HTML
    assert web_spa.FAVICON_SVG.startswith("<svg")
    assert len(web_spa.SPA_CSS) > 10_000
    assert len(web_spa.SPA_JS) > 30_000

    # Verify /static/* endpoints serve the split assets directly
    cfg = _make_cfg(tmp_path)
    state = web_ui.WebUIState(cfg, proxy_enabled=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web_ui._make_handler(state))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/static/styles.css", timeout=5) as r:
            assert "text/css" in (r.headers.get("Content-Type") or "")
            assert "--accent" in r.read().decode("utf-8")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/static/app.js", timeout=5) as r:
            assert "javascript" in (r.headers.get("Content-Type") or "")
            assert "function renderMarkdown" in r.read().decode("utf-8")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/static/favicon.svg", timeout=5) as r:
            assert "image/svg+xml" in (r.headers.get("Content-Type") or "")
            svg_body = r.read().decode("utf-8")
            assert "llmctl-sig" in svg_body and "<circle" in svg_body
    finally:
        srv.shutdown()
        srv.server_close()


def test_frontend_js_syntax_and_unique_html_ids() -> None:
    static_dir = Path(web_spa.__file__).parent / "static"
    app_js = static_dir / "app.js"
    index_html = static_dir / "index.html"
    assert app_js.is_file()
    assert index_html.is_file()

    # Check HTML does not declare duplicate element IDs
    ids = re.findall(r'\bid="([^"]+)"', index_html.read_text(encoding="utf-8"))
    dups = sorted({x for x in ids if ids.count(x) > 1})
    assert dups == [], f"Duplicate HTML IDs found: {dups}"

    # Validate JS syntax with `node --check` whenever node is installed (including CI runners)
    node_bin = shutil.which("node")
    if node_bin:
        proc = subprocess.run(
            [node_bin, "--check", str(app_js)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert proc.returncode == 0, f"JS syntax error in app.js:\n{proc.stderr}"


def test_persistent_homelab_sessions_survive_restart_and_hash_tokens(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    state1 = web_ui.WebUIState(cfg, proxy_enabled=False)
    tok = state1.create_session(ttl_seconds=3600.0)
    assert state1.validate_session(tok) is True

    # Simulate service restart with a brand-new WebUIState instance (empty RAM cache)
    state2 = web_ui.WebUIState(cfg, proxy_enabled=False)
    assert state2.validate_session(tok) is True

    # Raw token must NEVER be persisted in plaintext in sessions.db
    db_path = web_sessions.sessions_db_path(cfg)
    assert db_path.is_file()
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        rows = conn.execute("SELECT token_hash FROM web_sessions").fetchall()
    assert len(rows) == 1
    assert rows[0][0] != tok
    assert len(rows[0][0]) == 64

    # Expired session is rejected and pruned
    exp_tok = web_sessions.create_persistent_session(cfg, ttl_seconds=60.0)
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute(
            "UPDATE web_sessions SET expires_at = ? WHERE token_hash = ?",
            (time.time() - 10.0, web_sessions._hash_token(exp_tok)),
        )
        conn.commit()
    assert web_sessions.validate_persistent_session(cfg, exp_tok) is False

    # Revocation invalidates across instances
    state2.revoke_session(tok)
    state3 = web_ui.WebUIState(cfg, proxy_enabled=False)
    assert state3.validate_session(tok) is False

    # Privacy full purge removes sessions.db
    state3.create_session()
    assert db_path.is_file()
    privacy.purge_user_data(cfg, ["all"])
    assert not db_path.exists()
