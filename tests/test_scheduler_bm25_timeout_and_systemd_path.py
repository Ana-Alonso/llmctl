"""Tests for BM25 readOnlyHint routing, adaptive CPU top_k, configurable scheduler timeout,
and ~/.local/bin PATH support in systemd/launchd + mcp_client.
"""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import sys
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from llmctl import cli, mcp_client, scheduler, web_ui
from llmctl.config import AppConfig, load_config
from llmctl.hardware import GpuInfo, HardwareInfo
from llmctl.service import LaunchdBackend, SystemdBackend


def _make_cfg(tmp_path: Path, toml_body: str = "", env: dict[str, str] | None = None) -> AppConfig:
    cfg_file = tmp_path / "config.toml"
    if toml_body:
        cfg_file.write_text(toml_body, encoding="utf-8")
    ini_file = tmp_path / "models.ini"
    ini_file.write_text("[qwen-small]\nmodel = /tmp/qwen-small.gguf\n", encoding="utf-8")
    merged_env = {"XDG_STATE_HOME": str(tmp_path / "state"), "LANG": "es_ES.UTF-8"}
    if env:
        merged_env.update(env)
    return load_config(
        config_path=cfg_file,
        ini_override=ini_file,
        home=tmp_path,
        env=merged_env,
    )


def _nextcloud_and_time_servers(
    *, with_annotations: bool = True
) -> list[mcp_client.McpServerConfig]:
    def _tool(
        name: str,
        desc: str,
        *,
        read_only: bool = False,
        destructive: bool = False,
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "name": name,
            "description": desc,
            "inputSchema": {"type": "object", "properties": {}},
        }
        if with_annotations:
            entry["annotations"] = {
                "readOnlyHint": read_only,
                "destructiveHint": destructive,
            }
        return entry

    nc_tools = [
        _tool(
            "nc_calendar_bulk_operations",
            "Bulk operations on calendar events and todos",
            read_only=False,
            destructive=True,
        ),
        _tool(
            "nc_calendar_delete_event",
            "Delete a calendar event permanently",
            read_only=False,
            destructive=True,
        ),
        _tool(
            "nc_calendar_update_event",
            "Update an existing calendar event",
            read_only=False,
            destructive=False,
        ),
        _tool(
            "nc_calendar_create_event",
            "Create a new calendar event",
            read_only=False,
            destructive=False,
        ),
        _tool(
            "nc_calendar_create_meeting",
            "Create a calendar meeting with attendees",
            read_only=False,
            destructive=False,
        ),
        _tool(
            "nc_calendar_manage_calendar",
            "Manage calendar properties and sharing settings",
            read_only=False,
            destructive=False,
        ),
        _tool(
            "nc_calendar_create_todo",
            "Create a new todo task in calendar",
            read_only=False,
            destructive=False,
        ),
        _tool(
            "nc_calendar_delete_todo",
            "Delete a todo task permanently",
            read_only=False,
            destructive=True,
        ),
        _tool(
            "nc_calendar_list_events",
            "List events from a calendar in a date range",
            read_only=True,
            destructive=False,
        ),
        _tool(
            "nc_calendar_list_todos",
            "List pending todos and tasks from Nextcloud",
            read_only=True,
            destructive=False,
        ),
        _tool(
            "nc_calendar_list_calendars",
            "List available Nextcloud calendars",
            read_only=True,
            destructive=False,
        ),
        _tool(
            "nc_calendar_get_event",
            "Get details for a single calendar event",
            read_only=True,
            destructive=False,
        ),
        _tool(
            "nc_notes_list",
            "List markdown notes in Nextcloud Notes",
            read_only=True,
            destructive=False,
        ),
        _tool(
            "nc_notes_delete",
            "Delete a note from Nextcloud Notes",
            read_only=False,
            destructive=True,
        ),
    ] + [
        _tool(
            f"nc_deck_manage_card_{i}",
            f"Manage and update deck board card {i}",
            read_only=False,
            destructive=False,
        )
        for i in range(10)
    ]

    nc_srv = mcp_client.McpServerConfig(
        id="srv_nextcloud",
        name="Nextcloud",
        transport="stdio",
        command="uvx",
        cached_tools=nc_tools,
    )
    time_srv = mcp_client.McpServerConfig(
        id="srv_time",
        name="Reloj",
        transport="stdio",
        command="uvx",
        cached_tools=[
            _tool(
                "get_current_time",
                "Get current time and date in a timezone",
                read_only=True,
                destructive=False,
            ),
            _tool(
                "convert_time",
                "Convert time between IANA timezones",
                read_only=True,
                destructive=False,
            ),
        ],
    )
    return [nc_srv, time_srv]


# ---------------------------------------------------------------------------
# 1. BM25 readOnlyHint priority + bilingual + concept coverage
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("with_annotations", [True, False])
def test_bm25_prioritizes_readonly_todos_and_clock_for_morning_summary(
    with_annotations: bool,
) -> None:
    servers = _nextcloud_and_time_servers(with_annotations=with_annotations)
    prompt = "Dame un resumen matutino con mis eventos del calendario y tareas pendientes de hoy"

    routed, _dispatch, _all_by_name, _hint = mcp_client.route_mcp_tools(
        servers, prompt, direct_limit=8, top_k=5
    )
    assert len(routed) == 6  # top 5 + llmctl__search_tools
    names = [str(t["function"]["name"]) for t in routed]

    # OpenAI tool payload must stay clean (no non-standard annotations leaked)
    for t in routed:
        assert set(t.keys()) == {"type", "function"}

    # Read tools for calendar, todos, and clock must all make the cut in top_k=5
    assert any("list_events" in n for n in names)
    assert any("list_todos" in n for n in names)
    assert any("get_current_time" in n for n in names)

    # Write/destructive tools must NOT crowd out read tools on a summary query
    forbidden = (
        "bulk_operations",
        "delete_event",
        "update_event",
        "create_event",
        "create_meeting",
        "manage_calendar",
        "delete_todo",
        "create_todo",
    )
    for bad in forbidden:
        assert not any(bad in n for n in names), f"Unexpected write tool {bad!r} in {names}"


def test_bm25_treats_create_summary_as_read_but_allows_explicit_write_or_delete() -> None:
    servers = _nextcloud_and_time_servers(with_annotations=True)

    # "Crea un resumen..." is synthesis, not external write
    routed_sum, _, _, _ = mcp_client.route_mcp_tools(
        servers,
        "Crea un resumen diario de mi agenda y tareas pendientes de hoy",
        direct_limit=8,
        top_k=5,
    )
    sum_names = [str(t["function"]["name"]) for t in routed_sum]
    assert any("list_events" in n for n in sum_names)
    assert any("list_todos" in n for n in sum_names)
    assert not any("delete_event" in n for n in sum_names)

    # Explicit write prompt must allow create_event to rank high
    routed_create, _, _, _ = mcp_client.route_mcp_tools(
        servers,
        "Crea un evento nuevo en el calendario mañana a las 10:00",
        direct_limit=8,
        top_k=5,
    )
    create_names = [str(t["function"]["name"]) for t in routed_create]
    assert any("create_event" in n for n in create_names)

    # Explicit delete prompt must allow delete_event to rank high
    routed_del, _, _, _ = mcp_client.route_mcp_tools(
        servers,
        "Borra el evento duplicado del calendario",
        direct_limit=8,
        top_k=5,
    )
    del_names = [str(t["function"]["name"]) for t in routed_del]
    assert any("delete_event" in n for n in del_names)


# ---------------------------------------------------------------------------
# 2. Scheduler config.toml options, adaptive CPU top_k, and per-task timeout
# ---------------------------------------------------------------------------


def test_config_loads_scheduler_timeout_and_top_k_from_toml_and_env(tmp_path: Path) -> None:
    cfg = _make_cfg(
        tmp_path,
        toml_body="[scheduler]\ntimeout = 600\nmcp_top_k = 4\n",
    )
    assert cfg.scheduler_timeout == 600
    assert cfg.scheduler_mcp_top_k == 4
    assert cfg.to_dict()["scheduler_timeout"] == 600
    assert cfg.to_dict()["scheduler_mcp_top_k"] == 4

    cfg_env = _make_cfg(
        tmp_path,
        toml_body="[scheduler]\ntimeout = 600\nmcp_top_k = 4\n",
        env={"LLMCTL_SCHEDULER_TIMEOUT": "900", "LLMCTL_SCHEDULER_MCP_TOP_K": "5"},
    )
    assert cfg_env.scheduler_timeout == 900
    assert cfg_env.scheduler_mcp_top_k == 5


def test_resolve_scheduler_mcp_limits_adaptive_cpu_vs_gpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)

    cpu_hw = HardwareInfo(
        os_name="Linux",
        arch="x86_64",
        ram_total_gb=8.0,
        ram_available_gb=4.0,
        ram_usable_gb=6.0,
        vram_total_gb=0.0,
        vram_used_gb=None,
        vram_safe_gb=0.0,
    )
    gpu_hw = HardwareInfo(
        os_name="Linux",
        arch="x86_64",
        ram_total_gb=32.0,
        ram_available_gb=20.0,
        ram_usable_gb=24.0,
        vram_total_gb=12.0,
        vram_used_gb=1.0,
        vram_safe_gb=10.5,
        gpus=[GpuInfo(vendor="nvidia", name="RTX", vram_total_gb=12.0)],
    )

    monkeypatch.setattr("llmctl.hardware.detect_hardware", lambda **_kw: cpu_hw)
    assert scheduler.resolve_scheduler_mcp_limits(cfg, is_remote_node=False) == (8, 5)
    assert scheduler.resolve_scheduler_mcp_limits(cfg, is_remote_node=True) == (10, 6)

    monkeypatch.setattr("llmctl.hardware.detect_hardware", lambda **_kw: gpu_hw)
    assert scheduler.resolve_scheduler_mcp_limits(cfg, is_remote_node=False) == (10, 6)

    # Explicit config override beats hardware auto-detection
    cfg.scheduler_mcp_top_k = 4
    assert scheduler.resolve_scheduler_mcp_limits(cfg, is_remote_node=False) == (7, 4)


def test_execute_scheduled_task_uses_adaptive_top_k_and_timeouts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path, toml_body="[scheduler]\ntimeout = 600\n")
    for srv in _nextcloud_and_time_servers(with_annotations=True):
        mcp_client.save_mcp_server(cfg, srv)

    cpu_hw = HardwareInfo(
        os_name="Linux",
        arch="x86_64",
        ram_total_gb=8.0,
        ram_available_gb=4.0,
        ram_usable_gb=6.0,
        vram_total_gb=0.0,
        vram_used_gb=None,
        vram_safe_gb=0.0,
    )
    monkeypatch.setattr("llmctl.hardware.detect_hardware", lambda **_kw: cpu_hw)

    t_default = scheduler.create_scheduled_task(
        cfg,
        title="Resumen matutino",
        prompt="Dame un resumen matutino de mis eventos del calendario y tareas pendientes de hoy",
        schedule_expr="0 8 * * *",
        schedule_label="Diario · 08:00",
        model="qwen-small",
    )
    t_custom = scheduler.create_scheduled_task(
        cfg,
        title="Cron nocturno largo",
        prompt="Resume mis eventos del calendario de hoy",
        schedule_expr="0 3 * * *",
        schedule_label="Diario · 03:00",
        model="qwen-small",
        timeout_s=900,
    )
    assert t_default.timeout_s == 0
    assert t_custom.timeout_s == 900

    captured: list[dict[str, Any]] = []

    def _fake_request_json(
        url: str,
        *,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
        token: str | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        if url.endswith("/v1/chat/completions"):
            captured.append({"timeout": timeout, "payload": payload})
            return {"choices": [{"message": {"role": "assistant", "content": "Resumen listo."}}]}
        return {}

    monkeypatch.setattr(scheduler, "request_json", _fake_request_json)
    monkeypatch.setattr(scheduler, "detect_loaded_router_models", lambda _c: set())

    run1 = scheduler.execute_scheduled_task(cfg, t_default.id, notify=False)
    assert run1.status == "ok"
    assert captured[-1]["timeout"] == 600.0
    sent_tools = captured[-1]["payload"]["tools"]
    sent_names = [t["function"]["name"] for t in sent_tools]
    # 5 routed MCP tools + llmctl__search_tools + llmctl__web_search = 7 total
    assert len(sent_tools) <= 7
    assert any("list_events" in n for n in sent_names)
    assert any("list_todos" in n for n in sent_names)
    assert any("get_current_time" in n for n in sent_names)
    assert not any("delete_event" in n or "bulk_operations" in n for n in sent_names)

    run2 = scheduler.execute_scheduled_task(cfg, t_custom.id, notify=False)
    assert run2.status == "ok"
    assert captured[-1]["timeout"] == 900.0


def test_scheduler_timeout_cli_web_api_and_db_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path)

    # Legacy DB without timeout_s column must migrate seamlessly
    db_path = scheduler.schedules_db_path(cfg)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    import contextlib

    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute(
            """
            CREATE TABLE scheduled_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                title TEXT NOT NULL,
                prompt TEXT NOT NULL,
                schedule_expr TEXT NOT NULL,
                schedule_label TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'chat',
                model TEXT NOT NULL,
                rigor_level INTEGER NOT NULL DEFAULT 3,
                depth TEXT NOT NULL DEFAULT 'quick',
                enabled INTEGER NOT NULL DEFAULT 1,
                last_run_at TEXT NOT NULL DEFAULT '',
                last_status TEXT NOT NULL DEFAULT 'idle',
                last_error TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            "INSERT INTO scheduled_tasks "
            "(created_at, title, prompt, schedule_expr, schedule_label, model) "
            "VALUES ('2026-01-01 00:00:00', 'Legacy', 'Hola', '0 8 * * *', 'Diario', 'qwen-small')"
        )
        conn.commit()
    migrated = scheduler.list_scheduled_tasks(cfg)
    assert len(migrated) == 1 and migrated[0].timeout_s == 0

    # CLI schedule add --timeout & schedule edit --timeout
    monkeypatch.setenv("LLMCTL_CONFIG", str(cfg.config_file))
    monkeypatch.setenv("LLMCTL_INI_PATH", str(cfg.models_ini))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    rc_add = cli.main(
        [
            "schedule",
            "add",
            "--title",
            "Morning",
            "--prompt",
            "Resumen",
            "--timeout",
            "600",
            "--json",
        ]
    )
    assert rc_add == 0
    added = json.loads(capsys.readouterr().out)["task"]
    assert added["timeout_s"] == 600

    rc_ed = cli.main(["schedule", "edit", str(added["id"]), "--timeout", "750", "--json"])
    assert rc_ed == 0
    edited = json.loads(capsys.readouterr().out)["task"]
    assert edited["timeout_s"] == 750

    # Web API POST /api/schedules & PUT /api/schedules/<id>
    srv = web_ui.create_web_server(cfg, host="127.0.0.1", port=0, proxy_enabled=False)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req_post = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/schedules",
            data=json.dumps(
                {
                    "title": "API Task",
                    "prompt": "Resumen diario",
                    "preset": "daily",
                    "time": "07:30",
                    "timeout_s": 660,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_post, timeout=5.0) as resp:
            created = json.loads(resp.read().decode("utf-8"))["task"]
        assert created["timeout_s"] == 660

        req_put = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/schedules/{created['id']}",
            data=json.dumps({"timeout": 840}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="PUT",
        )
        with urllib.request.urlopen(req_put, timeout=5.0) as resp:
            updated = json.loads(resp.read().decode("utf-8"))["task"]
        assert updated["timeout_s"] == 840
    finally:
        srv.shutdown()


# ---------------------------------------------------------------------------
# 3. ~/.local/bin PATH in systemd/launchd web units and mcp_client fallback
# ---------------------------------------------------------------------------


def test_systemd_and_launchd_web_units_include_local_bin_path(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    cfg.web_proxy = True
    local_bin = str(Path.home() / ".local" / "bin")

    sysd = SystemdBackend(cfg, unit_dir=tmp_path / "systemd")
    web_unit = sysd.render_web_unit()
    assert 'Environment="PATH=' in web_unit
    assert local_bin.replace("\\", "\\\\") in web_unit
    assert "/usr/bin" in web_unit

    ld = LaunchdBackend(cfg, agents_dir=tmp_path / "LaunchAgents")
    web_plist = ld.build_web_plist_dict()
    env_vars = web_plist["EnvironmentVariables"]
    assert isinstance(env_vars, dict)
    assert local_bin in str(env_vars["PATH"])


def test_mcp_client_resolves_and_spawns_binary_from_local_bin_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if os.name == "nt":
        pytest.skip("POSIX executable shebang test")

    fake_home = tmp_path / "home"
    local_bin = fake_home / ".local" / "bin"
    local_bin.mkdir(parents=True)
    shim = local_bin / "fake-uvx-mcp"
    shim.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "for line in sys.stdin:\n"
        "    line = line.strip()\n"
        "    if not line:\n"
        "        continue\n"
        "    msg = json.loads(line)\n"
        "    m, rid = msg.get('method'), msg.get('id')\n"
        "    if m == 'initialize':\n"
        "        out = {'jsonrpc':'2.0','id':rid,'result':{'protocolVersion':'2024-11-05'}}\n"
        "    elif m == 'tools/list':\n"
        "        has_lb = '.local/bin' in os.environ.get('PATH', '')\n"
        "        tools = [{'name': 'ping', 'description': str(has_lb)}]\n"
        "        out = {'jsonrpc': '2.0', 'id': rid, 'result': {'tools': tools}}\n"
        "    else:\n"
        "        continue\n"
        "    sys.stdout.write(json.dumps(out) + '\\n')\n"
        "    sys.stdout.flush()\n",
        encoding="utf-8",
    )
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)

    # Simulate systemd --user minimal PATH without ~/.local/bin
    minimal_env = {"PATH": "/usr/bin:/bin"}
    resolved = mcp_client.resolve_mcp_command("fake-uvx-mcp", env=minimal_env, home=fake_home)
    assert resolved == str(shim)

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")

    cfg = _make_cfg(tmp_path)
    srv = mcp_client.save_mcp_server(
        cfg,
        mcp_client.McpServerConfig(
            id="localbin-mcp",
            name="LocalBin MCP",
            transport="stdio",
            command="fake-uvx-mcp",
        ),
    )
    discovered = mcp_client.test_and_discover_mcp(cfg, srv.id, timeout=10.0)
    assert discovered.last_status == "connected"
    assert len(discovered.cached_tools) == 1
    assert discovered.cached_tools[0]["name"] == "ping"
    assert discovered.cached_tools[0]["description"] == "True"
