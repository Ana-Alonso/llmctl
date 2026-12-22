"""Regression tests for v0.38.4 Round 3 multi-user, skills UI, CLI parity, and completions."""

from __future__ import annotations

import io
import json
import tarfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from llmctl.chat import run_chat
from llmctl.cli import _cmd_load, _cmd_unload, main
from llmctl.completions import generate_completion
from llmctl.config import AppConfig
from llmctl.history import (
    add_project_file,
    create_project,
    list_project_files,
    list_web_conversations,
)
from llmctl.node_sync import transfer_node_data_to_central
from llmctl.nodes import (
    InferenceNode,
    NodeLinkConfig,
    save_node,
    save_node_link,
)
from llmctl.skills import install_skill_from_github, list_skills
from llmctl.ui import Console
from llmctl.updater import collect_update_nodes, propagate_update_to_nodes
from llmctl.user_context import add_user_fact, load_user_memory
from llmctl.users import config_for_user, create_user, set_active_cli_user_id
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path, *, api_key: str = "") -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    ini = cfg_dir / "models.ini"
    ini.write_text("[demo]\nmodel = demo.gguf\n", encoding="utf-8")
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=ini,
        hf_cache=tmp_path / "hf",
        log_dir=tmp_path / "logs",
        state_dir=state_dir,
        skills_dir=state_dir / "skills",
        api_key=api_key,
    )


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = {"raw": raw}
        return err.code, data


def _make_skill_tarball(skill_name: str, description: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        md = (
            f"---\nname: {skill_name}\ndescription: {description}\n---\n"
            f"# {skill_name}\nInstrucciones.\n"
        ).encode()
        info = tarfile.TarInfo(name=f"repo-main/skills/{skill_name}/SKILL.md")
        info.size = len(md)
        tf.addfile(info, io.BytesIO(md))
    return buf.getvalue()


def test_secondary_user_project_file_upload_and_models_load_isolation(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana", role="user")
    ana_cfg = config_for_user(cfg, ana.id)

    proj = create_project(ana_cfg, name="Proyecto Ana", description="Privado")
    save_node(
        ana_cfg,
        InferenceNode(
            id="n_ana",
            name="ana-gpu",
            api_url="http://127.0.0.1:19091",
            ssh_target="ana@10.0.0.5",
            enabled=True,
        ),
    )

    srv = create_web_server(cfg, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        hdrs = {"X-LLMCTL-User": ana.id}

        # 1) POST /api/projects/<pid>/files must write into Ana's DB, not default
        status, data = _http_json(
            f"{base}/api/projects/{proj.id}/files",
            method="POST",
            payload={"filename": "notas.txt", "text": "Contenido privado de Ana"},
            headers=hdrs,
        )
        assert status == 201, data
        assert data["file"]["filename"] == "notas.txt"
        assert len(list_project_files(ana_cfg, proj.id)) == 1
        assert list_project_files(cfg, proj.id) == []

        # 2) GET /api/models/presets must expose Ana's node, not default's empty registry
        with mock.patch("llmctl.web_ui.collect_hybrid_models", return_value=([], [])):
            status, pdata = _http_json(f"{base}/api/models/presets", headers=hdrs)
        assert status == 200
        assert any(n["slug"] == "ana-gpu" for n in pdata["nodes"])

        # 3) POST /api/models/load & unload must resolve model@ana-gpu against Ana's config
        seen_urls: list[tuple[str, str]] = []

        def _fake_load(icfg: AppConfig, model: str, **_kw: Any) -> tuple[bool, str]:
            seen_urls.append(("load", f"{icfg.api_root}|{model}"))
            return True, "ok"

        def _fake_unload(icfg: AppConfig, model: str, **_kw: Any) -> tuple[bool, str]:
            seen_urls.append(("unload", f"{icfg.api_root}|{model}"))
            return True, "ok"

        with (
            mock.patch("llmctl.web_ui.load_model_via_api", side_effect=_fake_load),
            mock.patch("llmctl.web_ui.unload_model_via_api", side_effect=_fake_unload),
            mock.patch("llmctl.web_ui.list_router_models", return_value=(True, [])),
        ):
            st1, d1 = _http_json(
                f"{base}/api/models/load",
                method="POST",
                payload={"model": "qwen3@ana-gpu"},
                headers=hdrs,
            )
            st2, d2 = _http_json(
                f"{base}/api/models/unload",
                method="POST",
                payload={"model": "qwen3@ana-gpu"},
                headers=hdrs,
            )
        assert st1 == 200 and d1["ok"] is True
        assert st2 == 200 and d2["ok"] is True
        assert ("load", "http://127.0.0.1:19091|qwen3") in seen_urls
        assert ("unload", "http://127.0.0.1:19091|qwen3") in seen_urls

        # 4) GET /api/update/check aggregates SSH nodes across users for admin, scopes for user
        with mock.patch(
            "llmctl.web_ui.check_latest_release",
            return_value=mock.Mock(to_dict=lambda: {"current": "0.38.4", "latest": "0.38.4"}),
        ):
            st_adm, d_adm = _http_json(f"{base}/api/update/check")
            st_ana, d_ana = _http_json(f"{base}/api/update/check", headers=hdrs)
        assert st_adm == 200 and d_adm["nodes_with_ssh"] == 1
        assert st_ana == 200 and d_ana["nodes_with_ssh"] == 1
    finally:
        srv.shutdown()
        srv.server_close()


def test_transfer_node_data_uses_bearer_and_central_user(tmp_path: Path) -> None:
    central_cfg = _make_cfg(tmp_path / "central", api_key="secret-homelab-key")
    ana = create_user(central_cfg, username="ana", display_name="Ana")
    ana_central_cfg = config_for_user(central_cfg, ana.id)

    node_cfg = _make_cfg(tmp_path / "node")
    add_user_fact(node_cfg, "Ana usa Fedora Workstation", category="entorno")

    srv = create_web_server(central_cfg, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        save_node_link(
            node_cfg,
            NodeLinkConfig(
                node_name="fedora-ana",
                central_url=f"http://127.0.0.1:{port}",
                central_api_key="secret-homelab-key",
                central_user=ana.id,
                enabled=True,
            ),
        )
        res = transfer_node_data_to_central(node_cfg)
        assert res["ok"] is True
        assert any("Fedora Workstation" in f.text for f in load_user_memory(ana_central_cfg).facts)
        assert not any("Fedora Workstation" in f.text for f in load_user_memory(central_cfg).facts)
    finally:
        srv.shutdown()
        srv.server_close()


def test_web_ui_skills_post_add_and_import_and_copy(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    srv = create_web_server(cfg, host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        tar_bytes = _make_skill_tarball("mi-skill-demo", "Skill de prueba")

        with mock.patch("llmctl.skills.download_bytes", return_value=tar_bytes):
            st, data = _http_json(
                f"{base}/api/skills",
                method="POST",
                payload={"action": "add", "source": "octocat/demo-skills"},
            )
        assert st == 200, data
        assert data["ok"] is True
        assert "mi-skill-demo" in data["installed"]
        assert any(sk.name == "mi-skill-demo" for sk in list_skills(cfg.skills_dir))

        st_bad, d_bad = _http_json(
            f"{base}/api/skills",
            method="POST",
            payload={"action": "add", "source": "/etc/passwd"},
        )
        assert st_bad == 400
        assert "error" in d_bad

        with mock.patch("llmctl.web_ui.import_local_skills", return_value=["imported-a"]):
            st_imp, d_imp = _http_json(
                f"{base}/api/skills",
                method="POST",
                payload={"action": "import"},
            )
        assert st_imp == 200 and d_imp["installed"] == ["imported-a"]
    finally:
        srv.shutdown()
        srv.server_close()

    with pytest.raises(ValueError):
        install_skill_from_github("not-a-valid-source", tmp_path / "s")

    app_js = (Path(__file__).resolve().parents[1] / "src/llmctl/static/app.js").read_text(
        encoding="utf-8"
    )
    assert "llmctl skill install" not in app_js
    assert "llmctl skill add" in app_js


def test_updater_collect_and_propagate_across_users(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana")
    ana_cfg = config_for_user(cfg, ana.id)
    save_node(
        ana_cfg,
        InferenceNode(
            id="n_ssh",
            name="fedora-ana",
            api_url="http://127.0.0.1:18082",
            ssh_target="ana@100.73.0.2",
            enabled=True,
        ),
    )

    assert collect_update_nodes(cfg, all_users=False) == []
    found = collect_update_nodes(cfg, all_users=True)
    assert [n.slug for n in found] == ["fedora-ana"]

    with mock.patch("llmctl.updater.propagate_update_to_node") as m_prop:
        m_prop.return_value = mock.Mock(ok=True, status="updated")
        res = propagate_update_to_nodes(cfg, node_ref="fedora-ana", all_users=True)
        assert len(res) == 1
        assert m_prop.call_count == 1


def test_cli_chat_project_persists_conversation_and_uses_active_user(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana")
    ana_cfg = config_for_user(cfg, ana.id)
    set_active_cli_user_id(cfg, ana.id)
    proj = create_project(ana_cfg, name="TFM", description="Proyecto TFM")
    add_project_file(ana_cfg, proj.id, "guia.md", "Guia de accesibilidad WCAG 2.2 AA")

    captured_tools: list[str] = []

    def _fake_request_json(url: str, *, payload: dict[str, Any] | None = None, **_kw: Any) -> Any:
        if payload and payload.get("tools"):
            captured_tools.extend(
                str((t.get("function") or {}).get("name") or "") for t in payload["tools"]
            )
        return {
            "choices": [{"message": {"role": "assistant", "content": "Respuesta dentro de TFM"}}],
            "usage": {"completion_tokens": 6},
        }

    console = Console(json_mode=True)
    with mock.patch("llmctl.chat.request_json", side_effect=_fake_request_json):
        rc = run_chat(
            "demo",
            ana_cfg,
            console,
            prompt="Resume el archivo guia.md",
            stream=False,
            project_ref="TFM",
        )
    assert rc == 0
    assert "llmctl__read_project_context" in captured_tools
    assert "llmctl__web_search" in captured_tools
    convs = list_web_conversations(ana_cfg, project_id=proj.id)
    assert len(convs) == 1
    assert convs[0].project_id == proj.id
    assert list_web_conversations(cfg) == []

    # Verify CLI dispatch `llmctl chat` passes active user's config (ana_cfg), not default
    seen_chat_cfgs: list[Path] = []

    def _spy_run_chat(_alias: str, passed_cfg: AppConfig, *_a: Any, **_kw: Any) -> int:
        seen_chat_cfgs.append(passed_cfg.state_dir)
        return 0

    with (
        mock.patch("llmctl.cli.load_config", return_value=cfg),
        mock.patch("llmctl.cli.run_chat", side_effect=_spy_run_chat),
    ):
        assert main(["chat", "demo", "hola"]) == 0
    assert seen_chat_cfgs == [ana_cfg.state_dir]


def test_cli_load_and_unload_resolve_hybrid_node_for_active_user(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    ana = create_user(cfg, username="ana", display_name="Ana")
    ana_cfg = config_for_user(cfg, ana.id)
    set_active_cli_user_id(cfg, ana.id)
    save_node(
        ana_cfg,
        InferenceNode(
            id="n_cli",
            name="gpu-box",
            api_url="http://127.0.0.1:19191",
            enabled=True,
        ),
    )

    calls: list[tuple[str, str, str]] = []
    console = Console(json_mode=True)
    with (
        mock.patch(
            "llmctl.cli.load_model_via_api",
            side_effect=lambda c, m, **_kw: calls.append(("load", c.api_root, m)) or (True, "ok"),
        ),
        mock.patch(
            "llmctl.cli.unload_model_via_api",
            side_effect=lambda c, m, **_kw: calls.append(("unload", c.api_root, m)) or (True, "ok"),
        ),
    ):
        assert _cmd_load(cfg, console, alias="qwen3@gpu-box") == 0
        assert _cmd_unload(cfg, console, alias="qwen3@gpu-box") == 0

    assert calls == [
        ("load", "http://127.0.0.1:19191", "qwen3"),
        ("unload", "http://127.0.0.1:19191", "qwen3"),
    ]


def test_completions_include_modern_subcommands_all_shells() -> None:
    expected = ["user", "rename", "sharing", "space", "slash", "bridge", "link", "code", "update"]
    for shell in ("bash", "zsh", "fish", "powershell"):
        script = generate_completion(shell)
        for tok in expected:
            assert tok in script, f"Missing {tok!r} in {shell} completion"
