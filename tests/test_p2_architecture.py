"""Architecture and scalability tests for P2 (issue #135)."""

from __future__ import annotations

import ast
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

from llmctl.config import AppConfig
from llmctl.mcp_pool import StdioMcpPool
from llmctl.nodes import compute_entity_fingerprints, diff_entity_fingerprints
from llmctl.turn_engine import ContextOverflowController, clip_tool_result
from llmctl.web_helpers import (
    clean_visible_reply,
    is_llama_proxy_path,
    override_host_port_argv,
    safe_download_filename,
)
from llmctl.web_spa import SPA_JS, list_js_module_names

SRC = Path(__file__).resolve().parents[1] / "src" / "llmctl"


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    st_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    st_dir.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=cfg_dir / "models.ini",
        hf_cache=tmp_path / "hf",
        skills_dir=tmp_path / "skills",
        log_dir=tmp_path / "logs",
        state_dir=st_dir,
    )


def _imports_of(module_file: Path) -> set[str]:
    tree = ast.parse(module_file.read_text(encoding="utf-8"))
    deps: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("llmctl"):
            deps.add(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("llmctl"):
                    deps.add(alias.name)
    return deps


def test_import_cycles_broken_for_tombstones_and_gguf() -> None:
    assert "llmctl.hf" not in _imports_of(SRC / "gguf.py")
    assert _imports_of(SRC / "tombstones.py") <= {"llmctl.config", "llmctl.fs_atomic"}
    for mod in ("history.py", "scheduler.py", "user_context.py"):
        assert "llmctl.privacy" not in _imports_of(SRC / mod)


def test_turn_engine_progressive_overflow_recovery(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    tools = [
        {"type": "function", "function": {"name": f"t{i}", "description": "x" * 200}}
        for i in range(6)
    ]
    msgs = [{"role": "user", "content": "hola"}]
    ctrl = ContextOverflowController(ctx_size=8192, tools=tools, tools_enabled=True, max_retries=3)

    err = "request (9000 tokens) exceeds the available context size (4096 tokens)"
    with patch("llmctl.turn_engine.fit_messages_to_context", side_effect=lambda *a, **k: (msgs, 0)):
        ok1, _ = ctrl.recover(err, config=cfg, model="m1", messages=msgs, requester=lambda *a: {})
        assert ok1 is True and ctrl.ctx_size == 4096 and ctrl.tools_enabled is True
        ok2, _ = ctrl.recover(err, config=cfg, model="m1", messages=msgs, requester=lambda *a: {})
        assert ok2 is True and ctrl.tools_enabled is True and len(ctrl.tools) <= 3
        ok3, _ = ctrl.recover(err, config=cfg, model="m1", messages=msgs, requester=lambda *a: {})
        assert ok3 is True and ctrl.tools_enabled is False
        ok4, _ = ctrl.recover(err, config=cfg, model="m1", messages=msgs, requester=lambda *a: {})
        assert ok4 is False

    clipped = clip_tool_result("a" * 50000, ctx_size=2048)
    assert len(clipped) < 50000 and "truncado" in clipped


def test_stdio_mcp_pool_reuses_warm_process_and_evicts_on_ttl() -> None:
    server_script = (
        "import json, os, sys\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    if 'id' not in msg:\n"
        "        continue\n"
        "    m = msg.get('method')\n"
        "    res = {'pid': os.getpid()} if m == 'tools/list' else {'capabilities': {}}\n"
        "    out = json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': res})\n"
        "    sys.stdout.write(out + '\\n')\n"
        "    sys.stdout.flush()\n"
    )
    pool = StdioMcpPool(ttl_seconds=60.0)
    try:
        r1 = pool.run_actions(
            server_id="warm",
            argv=[sys.executable, "-u", "-c", server_script],
            env=dict(os.environ),
            env_key=(),
            actions=[("tools/list", {})],
            timeout=5.0,
            protocol_version="2024-11-05",
            error_cls=RuntimeError,
        )
        r2 = pool.run_actions(
            server_id="warm",
            argv=[sys.executable, "-u", "-c", server_script],
            env=dict(os.environ),
            env_key=(),
            actions=[("tools/list", {})],
            timeout=5.0,
            protocol_version="2024-11-05",
            error_cls=RuntimeError,
        )
        assert r1[0]["pid"] == r2[0]["pid"]
        assert pool.evict_expired(now=time.monotonic() + 120.0) == 1
    finally:
        pool.close_all()


def test_entity_fingerprints_detect_wal_writes_incrementally(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    fp1 = compute_entity_fingerprints(cfg)
    assert diff_entity_fingerprints(fp1, fp1) == []

    # Simulate a SQLite WAL write to history.db-wal without modifying history.db itself
    (cfg.state_dir / "history.db-wal").write_bytes(b"wal-frame-1")
    fp2 = compute_entity_fingerprints(cfg)
    assert diff_entity_fingerprints(fp2, fp1) == ["history"]


def test_web_helpers_and_modular_spa_js() -> None:
    assert "updater_and_sched_chat.js" in list_js_module_names()
    assert "Module: js/updater_and_sched_chat.js" in SPA_JS
    assert clean_visible_reply("<think>secret</think>Hola mundo") == "Hola mundo"
    assert safe_download_filename("Mi Informe #1!", "md") == "Mi-Informe-1.md"
    assert is_llama_proxy_path("/v1/chat/completions") is True
    assert is_llama_proxy_path("/api/config") is False
    assert override_host_port_argv(["llama-server", "--port", "8080"], "127.0.0.1", 8081) == [
        "llama-server",
        "--port",
        "8081",
        "--host",
        "127.0.0.1",
    ]
