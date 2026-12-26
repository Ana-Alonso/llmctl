"""Regression tests for PR A: MCP Buzz catalog, model download progress, and SPA routing."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path

from llmctl.config import AppConfig
from llmctl.mcp_client import POPULAR_MCP_CATALOG
from llmctl.presets import add_preset, repo_cache_dirname
from llmctl.web_models import inspect_model_download_progress, list_active_model_downloads
from llmctl.web_spa import SPA_JS, list_js_module_names
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path) -> AppConfig:
    cfg = AppConfig(
        config_file=tmp_path / "cfg" / "config.toml",
        models_ini=tmp_path / "cfg" / "models.ini",
        hf_cache=tmp_path / "hf_cache",
        log_dir=tmp_path / "logs",
        state_dir=tmp_path / "state",
        skills_dir=tmp_path / "skills",
    )
    for d in (cfg.config_file.parent, cfg.hf_cache, cfg.log_dir, cfg.state_dir, cfg.skills_dir):
        d.mkdir(parents=True, exist_ok=True)
    return cfg


def test_popular_mcp_catalog_includes_buzz_servers() -> None:
    """POPULAR_MCP_CATALOG exposes BuzzSearch and Buzz Team Workspace over HTTP."""
    by_id = {entry["id"]: entry for entry in POPULAR_MCP_CATALOG}
    assert "buzzsearch" in by_id
    assert by_id["buzzsearch"]["transport"] == "http"
    assert by_id["buzzsearch"]["url"] == "https://buzzsearch.ai/api/mcp"

    assert "buzz-workspace" in by_id
    assert by_id["buzz-workspace"]["transport"] == "http"
    assert by_id["buzz-workspace"]["url"] == "https://buzz.ferrite.run/mcp"


def test_inspect_model_download_progress_detects_partial_gguf_and_eta(tmp_path: Path) -> None:
    """inspect_model_download_progress detects partial files, computes %, remaining, and ETA."""
    cfg = _make_cfg(tmp_path)
    add_preset(cfg.models_ini, "qwen-test", hf_repo="Qwen/Qwen3-8B-GGUF:Q4_K_M")

    # No partial file yet
    idle = inspect_model_download_progress(cfg, "qwen-test")
    assert idle["downloading"] is False

    # Create a partial download in HF cache repo dir
    repo_dir = cfg.hf_cache / repo_cache_dirname("Qwen/Qwen3-8B-GGUF:Q4_K_M") / "blobs"
    repo_dir.mkdir(parents=True, exist_ok=True)
    partial = repo_dir / "abc123.incomplete"
    partial.write_bytes(b"\x00" * (2 * 1024 * 1024))

    total = 8 * 1024 * 1024
    prog = inspect_model_download_progress(cfg, "qwen-test", expected_total_bytes=total)
    assert prog["downloading"] is True
    assert prog["downloaded_bytes"] == 2 * 1024 * 1024
    assert prog["total_bytes"] == total
    assert prog["remaining_bytes"] == 6 * 1024 * 1024
    assert prog["pct"] == 25.0

    active = list_active_model_downloads(cfg)
    assert len(active) == 1
    assert active[0]["alias"] == "qwen-test"

    # Once partial file is removed, downloading resets to False
    partial.unlink()
    assert inspect_model_download_progress(cfg, "qwen-test")["downloading"] is False


def test_api_models_downloads_endpoint_returns_active_downloads(tmp_path: Path) -> None:
    """GET /api/models/downloads returns active download entries cleanly."""
    cfg = _make_cfg(tmp_path)
    add_preset(cfg.models_ini, "dl-model", hf_repo="org/demo-gguf")
    repo_dir = cfg.hf_cache / repo_cache_dirname("org/demo-gguf")
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / "model.gguf.downloadInProgress").write_bytes(b"\x00" * 4096)

    srv = create_web_server(cfg, host="127.0.0.1", port=0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        port = srv.server_address[1]
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/models/downloads", timeout=5.0
        ) as r:
            data = json.loads(r.read().decode("utf-8"))
        assert isinstance(data.get("downloads"), list)
        assert len(data["downloads"]) == 1
        assert data["downloads"][0]["alias"] == "dl-model"
        assert data["downloads"][0]["downloading"] is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_spa_loads_routing_and_model_helpers() -> None:
    """web_spa includes spa_routing_and_models.js in the SPA bundle."""
    assert "spa_routing_and_models.js" in list_js_module_names()
    assert "function persistRouteState(" in SPA_JS
    assert "function formatModelNodeLabel(" in SPA_JS
    assert "function formatDownloadSummary(" in SPA_JS
