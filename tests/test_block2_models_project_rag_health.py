"""Tests for Block 2 (v0.19.0): Web Models manager, Project RAG docs, chat controls & health."""

from __future__ import annotations

import base64
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from llmctl import rag, web_models, web_ui
from llmctl.config import AppConfig, load_config
from llmctl.history import (
    add_project_file,
    create_project,
    delete_project,
    delete_project_file,
    list_project_files,
)
from llmctl.web_spa import SPA_HTML


def _make_cfg(tmp_path: Path) -> AppConfig:
    ini = tmp_path / "models.ini"
    ini.write_text("[demo]\nhf-repo = org/demo:Q4_K_M\nctx-size = 16384\n", encoding="utf-8")
    cfg = load_config(
        config_path=tmp_path / "config.toml",
        ini_override=ini,
        home=tmp_path,
        env={"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"},
    )
    cfg.api_root = "http://127.0.0.1:18081"
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    (cfg.log_dir / "llama-server.log").write_text(
        "line 1: boot\nline 2: listening on 127.0.0.1:8081\n", encoding="utf-8"
    )
    return cfg


def test_project_files_crud_rag_index_and_cascade_delete(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    proj = create_project(cfg, name="Investigación Solar", description="Energía térmica")
    pf = add_project_file(
        cfg,
        proj.id,
        "baterias.md",
        "Las baterías de sodio-ion operan de forma estable en climas fríos extremos.",
    )
    assert pf.filename == "baterias.md"
    assert len(list_project_files(cfg, proj.id)) == 1

    # RAG immediately retrieves the project document scoped to proj.id
    hits = rag.search_rag(cfg, "sodio-ion climas fríos", project_id=proj.id)
    assert any(h.source_type == "project_file" and h.source_id == pf.id for h in hits)

    # Reindex preserves project_file chunks
    from llmctl.rag_indexer import reindex_workspace_rag

    summary = reindex_workspace_rag(cfg)
    assert summary["file_chunks"] >= 1

    # Deleting individual file removes its RAG chunks
    assert delete_project_file(cfg, proj.id, pf.id) is True
    assert list_project_files(cfg, proj.id) == []
    assert rag.search_rag(cfg, "sodio-ion", project_id=proj.id) == []

    # Cascade delete when deleting the entire project
    add_project_file(cfg, proj.id, "nota.txt", "Contenido exclusivo del proyecto solar.")
    assert delete_project(cfg, proj.id) is True
    assert list_project_files(cfg, proj.id) == []


def test_web_api_models_management_project_files_chat_opts_and_health(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    proj = create_project(cfg, name="Mi Proyecto")

    monkeypatch.setattr(
        web_models,
        "request_json",
        lambda *_a, **_k: [
            {
                "id": "unsloth/Qwen3-8B-GGUF",
                "downloads": 95000,
                "likes": 420,
                "tags": ["gguf", "text-generation"],
            }
        ],
    )
    monkeypatch.setattr(
        web_models, "fetch_server_slots", lambda *_a, **_k: [{"id": 0, "n_ctx": 16384}]
    )
    from llmctl.hardware import GpuInfo, HardwareInfo

    fake_hw = HardwareInfo(
        os_name="linux",
        arch="x86_64",
        cpu_cores_physical=8,
        cpu_cores_logical=16,
        ram_total_gb=32.0,
        ram_available_gb=24.0,
        ram_usable_gb=24.0,
        vram_total_gb=16.0,
        vram_used_gb=1.0,
        vram_safe_gb=14.0,
        gpus=[GpuInfo(vendor="nvidia", name="TestGPU", vram_total_gb=16.0, vram_used_gb=1.0)],
    )
    monkeypatch.setattr(web_models, "detect_hardware", lambda: fake_hw)
    monkeypatch.setattr(web_ui, "detect_hardware", lambda: fake_hw)
    monkeypatch.setattr("llmctl.tester._fetch_router_models_map", lambda *_a, **_k: {})
    monkeypatch.setattr(web_models, "collect_diagnostics", lambda *_a, **_k: [])

    captured_chat: list[dict[str, Any]] = []

    def _fake_stream(_url: str, *, payload: dict[str, Any], **_k: Any) -> Any:
        captured_chat.append(payload)
        return iter([{"choices": [{"delta": {"content": "OK con temperatura"}}]}])

    monkeypatch.setattr(web_ui, "stream_sse_json", _fake_stream)

    state = web_ui.WebUIState(cfg, proxy_enabled=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web_ui._make_handler(state))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        # 1. Search Hugging Face GGUFs
        with urllib.request.urlopen(f"{base}/api/models/search?q=qwen3&trusted=1", timeout=5) as r:
            search_d = json.loads(r.read().decode("utf-8"))
        assert search_d["results"][0]["repo_id"] == "unsloth/Qwen3-8B-GGUF"

        # 2. Add preset via Web API (skip remote header network probe)
        req_add = urllib.request.Request(
            f"{base}/api/models/add",
            data=json.dumps(
                {
                    "hf_repo": "unsloth/Qwen3-8B-GGUF:Q4_K_M",
                    "alias": "qwen3-8b",
                    "auto_tune": False,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_add, timeout=5) as r:
            add_d = json.loads(r.read().decode("utf-8"))
        assert add_d["preset"]["name"] == "qwen3-8b"

        # 3. Edit preset options via PUT /api/models/<alias>
        req_put = urllib.request.Request(
            f"{base}/api/models/qwen3-8b",
            data=json.dumps({"options": {"ctx-size": "32768", "temp": "0.4"}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="PUT",
        )
        with urllib.request.urlopen(req_put, timeout=5) as r:
            put_d = json.loads(r.read().decode("utf-8"))
        assert put_d["preset"]["options"]["ctx-size"] == "32768"
        assert put_d["preset"]["options"]["temp"] == "0.4"

        # 4. Tune preset via POST /api/models/tune (mocked GGUF header)
        from llmctl.gguf import GgufInfo

        fake_ginfo = GgufInfo(
            path=Path("qwen3.gguf"),
            file_size_bytes=5 * (1024**3),
            total_weights_bytes=5 * (1024**3),
            shard_count=1,
            gguf_version=3,
            tensor_count=200,
            architecture="qwen3",
            name="Qwen3-8B",
            size_label="8B",
            quantization="Q4_K_M",
            block_count=32,
            head_count=32,
            head_count_kv=8,
            head_dim=128,
            embedding_length=4096,
            context_length=32768,
        )
        monkeypatch.setattr(
            web_models, "inspect_hf_repo_gguf", lambda *_a, **_k: (fake_ginfo, "qwen3.gguf")
        )
        req_tune = urllib.request.Request(
            f"{base}/api/models/tune",
            data=json.dumps({"alias": "qwen3-8b", "apply": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_tune, timeout=15) as r:
            tune_d = json.loads(r.read().decode("utf-8"))
        assert tune_d["applied"] is True
        assert "ctx-size" in tune_d["recommended"]

        # 5. List presets
        with urllib.request.urlopen(f"{base}/api/models/presets", timeout=15) as r:
            pres_d = json.loads(r.read().decode("utf-8"))
        assert any(p["alias"] == "qwen3-8b" for p in pres_d["presets"])

        # 5. Delete preset
        req_del = urllib.request.Request(f"{base}/api/models/qwen3-8b", method="DELETE")
        with urllib.request.urlopen(req_del, timeout=5) as r:
            del_d = json.loads(r.read().decode("utf-8"))
        assert del_d["removed"] == "qwen3-8b"

        # 6. Upload & delete persistent project document via /api/projects/<id>/files
        b64_doc = base64.b64encode(b"Guia tecnica de despliegue homelab seguro.").decode("ascii")
        req_pf = urllib.request.Request(
            f"{base}/api/projects/{proj.id}/files",
            data=json.dumps({"filename": "guia.txt", "content_b64": b64_doc}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_pf, timeout=5) as r:
            pf_d = json.loads(r.read().decode("utf-8"))
        file_id = pf_d["file"]["id"]

        with urllib.request.urlopen(f"{base}/api/projects/{proj.id}/files", timeout=5) as r:
            pf_list = json.loads(r.read().decode("utf-8"))
        assert len(pf_list["files"]) == 1
        assert pf_list["rag"]["chunks_total"] >= 1

        req_pf_del = urllib.request.Request(
            f"{base}/api/projects/{proj.id}/files/{file_id}", method="DELETE"
        )
        with urllib.request.urlopen(req_pf_del, timeout=5) as r:
            assert json.loads(r.read().decode("utf-8"))["deleted"] is True

        # 7. Chat passes custom temperature and system_prompt
        req_chat = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps(
                {
                    "model": "demo",
                    "messages": [{"role": "user", "content": "Hola"}],
                    "temperature": 0.25,
                    "system_prompt": "Responde en una frase.",
                    "ephemeral": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_chat, timeout=5) as r:
            assert "OK con temperatura" in r.read().decode("utf-8")
        assert captured_chat[0]["temperature"] == 0.25
        assert any(
            "Responde en una frase." in str(m.get("content", ""))
            for m in captured_chat[0]["messages"]
        )

        # 8. System health & logs endpoint
        with urllib.request.urlopen(f"{base}/api/system/health?lines=20", timeout=15) as r:
            health_d = json.loads(r.read().decode("utf-8"))
        assert isinstance(health_d["checks"], list)
        assert health_d["slots"] == [{"id": 0, "n_ctx": 16384}]
        assert any("listening on" in ln for ln in health_d["logs"])
    finally:
        srv.shutdown()
        srv.server_close()


def test_spa_block2_markers() -> None:
    assert web_models._resolve_safe_local_gguf("/etc/passwd") is None
    assert web_models._resolve_safe_local_gguf("not-a-gguf.txt") is None
    assert 'id="modelsView"' in SPA_HTML
    assert 'id="healthView"' in SPA_HTML
    assert 'id="projDocsList"' in SPA_HTML
    assert 'id="projRagReindexBtn"' in SPA_HTML
    assert 'id="ctxUsagePill"' in SPA_HTML
    assert 'id="chatOptsMenu"' in SPA_HTML
    assert 'id="exportChatBtn"' in SPA_HTML
    assert "msg-att-thumb" in SPA_HTML
    assert "loadSystemHealth" in SPA_HTML
