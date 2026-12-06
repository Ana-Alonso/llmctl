"""Tests for v0.29.0: guaranteed visible chat replies, editable hybrid nodes, & smart scheduler."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from llmctl.config import AppConfig
from llmctl.nodes import InferenceNode, NodeDuplicateError, find_node, save_node, update_node
from llmctl.scheduler import (
    TaskSchedulerDaemon,
    create_scheduled_task,
    execute_scheduled_task,
    get_scheduled_task,
    list_scheduled_runs,
    rename_node_slug_in_schedules,
)
from llmctl.web_spa import SPA_HTML, SPA_JS
from llmctl.web_ui import create_web_server


def _make_cfg(tmp_path: Path, *, models_max: int = 1) -> AppConfig:
    cfg_dir = tmp_path / "cfg"
    state_dir = tmp_path / "state"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    models_ini = cfg_dir / "models.ini"
    models_ini.write_text(
        "[server-fast]\nmodel = /tmp/server-fast.gguf\n\n"
        "[server-big]\nmodel = /tmp/server-big.gguf\n",
        encoding="utf-8",
    )
    return AppConfig(
        config_file=cfg_dir / "config.toml",
        models_ini=models_ini,
        hf_cache=tmp_path / "hf",
        skills_dir=tmp_path / "skills",
        state_dir=state_dir,
        log_dir=tmp_path / "logs",
        api_root="http://127.0.0.1:18081",
        models_max=models_max,
    )


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def _http_sse(url: str, payload: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = resp.read().decode("utf-8")
    events: list[tuple[str, dict[str, Any]]] = []
    cur_ev = ""
    for line in raw.splitlines():
        if line.startswith("event: "):
            cur_ev = line[7:].strip()
        elif line.startswith("data: "):
            events.append((cur_ev, json.loads(line[6:])))
    return events


def test_chat_reasoning_only_triggers_recovery_pass(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    srv = create_web_server(cfg, host="127.0.0.1", port=0, default_model="server-fast")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    calls: list[dict[str, Any]] = []

    def fake_stream(_url: str, *, payload: dict[str, Any], **_kw: Any):
        calls.append(payload)
        if len(calls) == 1:
            yield {"choices": [{"delta": {"reasoning_content": "Analizando eventos..."}}]}
        else:
            yield {"choices": [{"delta": {"content": "Tienes 2 reuniones esta semana."}}]}

    try:
        with patch("llmctl.web_ui.stream_sse_json", side_effect=fake_stream):
            events = _http_sse(
                f"http://127.0.0.1:{port}/api/chat",
                {
                    "model": "server-fast",
                    "messages": [{"role": "user", "content": "Muestrame mi calendario"}],
                    "ephemeral": True,
                },
            )
        assert len(calls) == 2
        assert "tools" not in calls[1]
        thinking_evs = [d["text"] for ev, d in events if ev == "thinking"]
        token_evs = [d["text"] for ev, d in events if ev == "token"]
        assert "Analizando eventos..." in "".join(thinking_evs)
        assert "Tienes 2 reuniones esta semana." in "".join(token_evs)
        assert any(ev == "done" for ev, _ in events)
    finally:
        srv.shutdown()
        srv.server_close()


def test_chat_still_empty_after_recovery_emits_guaranteed_warning(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    srv = create_web_server(cfg, host="127.0.0.1", port=0, default_model="server-fast")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    def fake_stream_only_thinking(_url: str, **_kw: Any):
        yield {"choices": [{"delta": {"reasoning_content": "Solo pensando..."}}]}

    try:
        with patch("llmctl.web_ui.stream_sse_json", side_effect=fake_stream_only_thinking):
            events = _http_sse(
                f"http://127.0.0.1:{port}/api/chat",
                {
                    "model": "server-fast",
                    "messages": [{"role": "user", "content": "Hola"}],
                    "ephemeral": True,
                },
            )
        joined_tokens = "".join(d["text"] for ev, d in events if ev == "token")
        assert "sin emitir una respuesta visible" in joined_tokens
        assert any(ev == "done" for ev, _ in events)
    finally:
        srv.shutdown()
        srv.server_close()


def test_update_node_renames_alias_clears_key_and_updates_schedules(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    n1 = save_node(
        cfg,
        InferenceNode(
            id="node_a",
            name="Workstation One",
            api_url="http://192.168.1.50:8081",
            api_key="secret-token",
            ssh_target="demo_user@192.168.1.50",
            ssh_port=22,
        ),
    )
    save_node(
        cfg,
        InferenceNode(
            id="node_b",
            name="Laptop Demo",
            api_url="http://192.168.1.51:8081",
        ),
    )
    task = create_scheduled_task(
        cfg,
        title="Resumen diario",
        prompt="Resume novedades",
        schedule_expr="0 8 * * *",
        schedule_label="Cada día 08:00",
        model="demo-7b@workstation-one",
    )

    # Duplicate alias raises NodeDuplicateError
    with pytest.raises(NodeDuplicateError):
        update_node(cfg, n1.id, name="Laptop Demo")

    # Rename preserves existing key when api_key omitted and migrates schedules
    saved, old_slug, new_slug = update_node(
        cfg,
        n1.id,
        name="Studio Rig",
        api_url="http://192.168.1.60:8081",
        ssh_port=2222,
    )
    assert old_slug == "workstation-one"
    assert new_slug == "studio-rig"
    assert saved.api_key == "secret-token"
    assert saved.ssh_port == 2222

    migrated = rename_node_slug_in_schedules(cfg, old_slug, new_slug)
    assert migrated == 1
    refreshed = get_scheduled_task(cfg, task.id)
    assert refreshed is not None
    assert refreshed.model == "demo-7b@studio-rig"

    # Explicit clear_api_key wipes the stored key
    cleared, _, _ = update_node(cfg, n1.id, clear_api_key=True)
    assert cleared.api_key == ""
    reloaded = find_node(cfg, n1.id)
    assert reloaded is not None and reloaded.api_key == ""


def test_http_put_node_and_models_presets_include_nodes(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    node = save_node(
        cfg,
        InferenceNode(
            id="gpu_box",
            name="GPU Box",
            api_url="http://192.168.1.70:8081",
            cached_models=["qwen-demo"],
        ),
    )
    task = create_scheduled_task(
        cfg,
        title="Tarea en nodo",
        prompt="Analiza estado",
        schedule_expr="0 9 * * *",
        schedule_label="Cada día 09:00",
        model="qwen-demo@gpu-box",
    )
    srv = create_web_server(cfg, host="127.0.0.1", port=0, default_model="server-fast")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        status, data = _http_json(
            f"http://127.0.0.1:{port}/api/nodes/{node.id}",
            method="PUT",
            payload={
                "name": "Render Node",
                "api_url": "http://192.168.1.75:8081",
                "auto_test": False,
            },
        )
        assert status == 200
        assert data["old_slug"] == "gpu-box"
        assert data["new_slug"] == "render-node"
        assert data["node"]["name"] == "Render Node"
        updated_task = get_scheduled_task(cfg, task.id)
        assert updated_task is not None
        assert updated_task.model == "qwen-demo@render-node"

        with patch(
            "llmctl.web_ui.collect_hybrid_models",
            return_value=([], [find_node(cfg, node.id).to_public_dict()]),  # type: ignore[union-attr]
        ):
            st_presets, presets_data = _http_json(f"http://127.0.0.1:{port}/api/models/presets")
        assert st_presets == 200
        assert isinstance(presets_data.get("nodes"), list)
        assert presets_data["nodes"][0]["slug"] == "render-node"
    finally:
        srv.shutdown()
        srv.server_close()


def test_scheduler_offline_node_fallback_defer_and_skip(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    save_node(
        cfg,
        InferenceNode(
            id="demo_rig",
            name="Demo Rig",
            api_url="http://192.168.1.99:8081",
            cached_models=["big-model"],
        ),
    )

    # 1) fallback -> executes on main server fallback model with clear note
    t_fb = create_scheduled_task(
        cfg,
        title="Fallback task",
        prompt="Genera informe",
        schedule_expr="0 7 * * *",
        schedule_label="07:00",
        model="big-model@demo-rig",
        offline_policy="fallback",
        fallback_model="server-fast",
    )
    with (
        patch("llmctl.scheduler.probe_node_models", return_value=(False, [], "timeout")),
        patch("llmctl.scheduler.detect_loaded_router_models", return_value={"server-fast"}),
        patch("llmctl.scheduler.fetch_server_slots", return_value=[]),
        patch(
            "llmctl.scheduler.request_json",
            return_value={"choices": [{"message": {"content": "Informe completado."}}]},
        ) as req_mock,
    ):
        run_fb = execute_scheduled_task(cfg, t_fb.id, notify=False)
    assert run_fb.status == "ok"
    assert "Nodo «Demo Rig» apagado — ejecutado con respaldo" in run_fb.output_md
    assert "Informe completado." in run_fb.output_md
    assert req_mock.call_args.kwargs["payload"]["model"] == "server-fast"

    # 2) defer -> waiting_node without error, then tick() auto-enqueues when online
    t_def = create_scheduled_task(
        cfg,
        title="Deferred task",
        prompt="Informe diferido",
        schedule_expr="0 7 * * *",
        schedule_label="07:00",
        model="big-model@demo-rig",
        offline_policy="defer",
    )
    with patch("llmctl.scheduler.probe_node_models", return_value=(False, [], "offline")):
        run_def = execute_scheduled_task(cfg, t_def.id, notify=False)
    assert run_def.status == "waiting_node"
    reloaded_def = get_scheduled_task(cfg, t_def.id)
    assert reloaded_def is not None and reloaded_def.last_status == "waiting_node"

    daemon = TaskSchedulerDaemon(cfg)
    ran_ids: list[int] = []
    with (
        patch("llmctl.scheduler.probe_node_models", return_value=(True, ["big-model"], "")),
        patch.object(daemon, "_safe_run", side_effect=ran_ids.append),
    ):
        due_ids = daemon.tick()
        if daemon._drain_thread is not None:
            daemon._drain_thread.join(timeout=2.0)
    assert t_def.id in due_ids
    assert ran_ids == [t_def.id]

    # 3) skip -> skipped run recorded cleanly
    t_skip = create_scheduled_task(
        cfg,
        title="Skipped task",
        prompt="Omitible",
        schedule_expr="0 7 * * *",
        schedule_label="07:00",
        model="big-model@demo-rig",
        offline_policy="skip",
    )
    with patch("llmctl.scheduler.probe_node_models", return_value=(False, [], "offline")):
        run_skip = execute_scheduled_task(cfg, t_skip.id, notify=False)
    assert run_skip.status == "skipped"
    runs = list_scheduled_runs(cfg, t_skip.id)
    assert runs and runs[0].status == "skipped"


def test_scheduler_auto_model_busy_wait_and_vram_restore(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path, models_max=1)

    # Auto model uses currently loaded VRAM model without swapping
    t_auto = create_scheduled_task(
        cfg,
        title="Auto VRAM",
        prompt="Hola",
        schedule_expr="0 10 * * *",
        schedule_label="10:00",
        model="auto",
    )
    slot_calls = {"n": 0}

    def fake_slots(_cfg: AppConfig, timeout: float = 1.0) -> list[dict[str, Any]]:
        slot_calls["n"] += 1
        return [{"is_processing": True}] if slot_calls["n"] == 1 else [{"is_processing": False}]

    with (
        patch("llmctl.scheduler.fetch_server_slots", side_effect=fake_slots),
        patch("llmctl.scheduler.time.sleep") as sleep_mock,
        patch("llmctl.scheduler.detect_loaded_router_models", return_value={"server-big"}),
        patch(
            "llmctl.scheduler.request_json",
            return_value={"choices": [{"message": {"content": "OK auto"}}]},
        ) as req_mock,
        patch("llmctl.scheduler.load_model_via_api") as load_mock,
    ):
        run = execute_scheduled_task(cfg, t_auto.id, notify=False, wait_for_idle_s=2.0)
    assert run.status == "ok"
    assert sleep_mock.called
    assert req_mock.call_args.kwargs["payload"]["model"] == "server-big"
    load_mock.assert_not_called()

    # Specific model that evicts previously loaded model restores it after completion
    t_swap = create_scheduled_task(
        cfg,
        title="Specific swap",
        prompt="Tarea pesada",
        schedule_expr="0 11 * * *",
        schedule_label="11:00",
        model="server-fast",
    )
    loaded_seq = iter([{"server-big"}, {"server-fast"}])
    with (
        patch("llmctl.scheduler.fetch_server_slots", return_value=[]),
        patch(
            "llmctl.scheduler.detect_loaded_router_models", side_effect=lambda _c: next(loaded_seq)
        ),
        patch(
            "llmctl.scheduler.request_json",
            return_value={"choices": [{"message": {"content": "OK swap"}}]},
        ),
        patch("llmctl.scheduler.load_model_via_api", return_value=(True, "loaded")) as load_mock,
    ):
        run_swap = execute_scheduled_task(cfg, t_swap.id, notify=False)
    assert run_swap.status == "ok"
    load_mock.assert_called_once_with(cfg, "server-big")


def test_spa_assets_expose_v029_controls_and_interruption_guards() -> None:
    for token in (
        'id="schedOfflinePolicy"',
        'id="schedFallbackModel"',
        'id="modelsNodesSection"',
        'id="modelsNodesList"',
        "solo si el nodo usa --api-key",
    ):
        assert token in SPA_HTML

    for token in (
        "beforeunload",
        "Se ha interrumpido la ejecución.",
        "node-edit-panel",
        "renderHybridModelsInModelsView",
        "syncSchedOfflineFields",
        "Auto (modelo ya cargado en VRAM)",
    ):
        assert token in SPA_JS
