"""Tests for Fase 2: code_graph (TokenSave-lite), Plan/Act + Checkpoints + @mentions,
LLMLingua-lite context compression, and MarkItDown extras (.eml, CSV->MD).
"""

from __future__ import annotations

import json
from pathlib import Path

from llmctl.attachments import extract_attachments_from_bytes
from llmctl.code_graph import find_symbol_references, outline_file
from llmctl.config import load_config
from llmctl.context_budget import compress_text_for_budget
from llmctl.work_agent import (
    ApprovalGate,
    WorkAgentRunner,
    expand_work_mentions,
    list_work_checkpoints,
    restore_work_checkpoint,
)
from llmctl.work_providers import WorkProviderProfile
from llmctl.workspace_agent import WorkspaceAgentSession


def test_code_graph_outline_and_references(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text(
        "import os\n\nclass Greeter:\n    def hello(self, name: str) -> str:\n"
        "        return f'hi {name}'\n\ndef helper() -> int:\n    return 42\n",
        encoding="utf-8",
    )
    (tmp_path / "use.py").write_text(
        "from mod import helper\n\nval = helper()\n",
        encoding="utf-8",
    )

    out = outline_file(tmp_path, "mod.py")
    assert out["path"] == "mod.py"
    names = [s["name"] for s in out["symbols"]]
    assert "Greeter" in names
    assert "helper" in names

    refs = find_symbol_references(tmp_path, "helper")
    assert any(d["path"] == "mod.py" for d in refs["definitions"])
    assert any(r["path"] == "use.py" for r in refs["references"])


def test_workspace_agent_exposes_symbol_tools(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    sess = WorkspaceAgentSession(workspace_root=tmp_path, auto_approve=True)
    res_out = json.loads(sess.execute_tool("ws__symbols_outline", {"path": "a.py"}))
    assert res_out["symbols"][0]["name"] == "alpha"
    res_ref = json.loads(sess.execute_tool("ws__find_references", {"symbol": "alpha"}))
    assert len(res_ref["definitions"]) == 1


def test_work_plan_mode_blocks_mutations_and_checkpoints_restore(tmp_path: Path) -> None:
    cfg = load_config(config_path=tmp_path / "config.toml", env={})
    cfg.state_dir = tmp_path / "state"
    ws = tmp_path / "repo"
    ws.mkdir()
    target = ws / "demo.txt"
    target.write_text("original\n", encoding="utf-8")

    prof = WorkProviderProfile(name="local", kind="local", model="test")
    gate = ApprovalGate(policy="auto_all")

    # PLAN mode blocks mutating tools
    plan_runner = WorkAgentRunner(
        cfg, workspace_root=ws, provider=prof, approval_gate=gate, work_mode="plan"
    )
    blocked = json.loads(
        plan_runner._execute_tool("ws__write_file", {"path": "demo.txt", "content": "hacked"})
    )
    assert blocked["ok"] is False
    assert blocked["blocked_by_plan_mode"] is True
    assert target.read_text(encoding="utf-8") == "original\n"

    # ACT mode snapshots before edit and restores cleanly
    act_runner = WorkAgentRunner(
        cfg,
        workspace_root=ws,
        provider=prof,
        approval_gate=gate,
        work_mode="act",
        session_id="sess1",
    )
    written = json.loads(
        act_runner._execute_tool(
            "ws__edit_file", {"path": "demo.txt", "old_text": "original", "new_text": "modified"}
        )
    )
    assert written["ok"] is True
    assert target.read_text(encoding="utf-8") == "modified\n"

    ckpts = list_work_checkpoints(cfg, "sess1")
    assert len(ckpts) == 1
    assert "demo.txt" in ckpts[0]["files"]

    restored = restore_work_checkpoint(cfg, "sess1", ckpts[0]["checkpoint_id"])
    assert restored["ok"] is True
    assert "demo.txt" in restored["restored"]
    assert target.read_text(encoding="utf-8") == "original\n"


def test_expand_work_mentions(tmp_path: Path) -> None:
    (tmp_path / "notes.md").write_text("hello world", encoding="utf-8")
    expanded = expand_work_mentions(tmp_path, "Revisa @notes.md por favor")
    assert "### Contexto `@notes.md`" in expanded
    assert "hello world" in expanded


def test_llmlingua_lite_compressor_and_markitdown_extras() -> None:
    # JSON compaction
    pretty = json.dumps({"a": 1, "b": [1, 2, 3]}, indent=4)
    assert compress_text_for_budget(pretty) == '{"a":1,"b":[1,2,3]}'

    # Repeated log line collapsing
    noisy = "\n".join(["INFO downloading chunk 12345"] * 5 + ["DONE"])
    comp = compress_text_for_budget(noisy)
    assert "línea repetida 4x" in comp
    assert "DONE" in comp

    # CSV -> Markdown table
    csv_att = extract_attachments_from_bytes("data.csv", b"name,score\nAna,10\nBob,8\n")[0]
    assert "| name | score |" in csv_att.text
    assert "| Ana | 10 |" in csv_att.text

    # EML extraction
    eml_raw = b"Subject: Factura Octubre\nFrom: luz@ejemplo.es\n\nImporte total: 42 EUR.\n"
    eml_att = extract_attachments_from_bytes("mail.eml", eml_raw)[0]
    assert "**Subject:** Factura Octubre" in eml_att.text
    assert "Importe total: 42 EUR." in eml_att.text
