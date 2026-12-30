"""Tests for zero-dependency repository packer (`llmctl pack` / repo_packer.py)."""

from __future__ import annotations

from pathlib import Path

from llmctl.repo_packer import compress_source_content, pack_repository


def test_pack_repository_respects_gitignore_and_binaries(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("ignored.txt\nsecret_dir/\n", encoding="utf-8")
    (tmp_path / "ignored.txt").write_text("should skip", encoding="utf-8")
    (tmp_path / "secret_dir").mkdir()
    (tmp_path / "secret_dir" / "a.py").write_text("x = 1", encoding="utf-8")
    (tmp_path / "bin.dat").write_bytes(b"\x00\x01\x02\x03binary")
    (tmp_path / "main.py").write_text(
        'import os\n\ndef greet(name: str) -> str:\n    """Say hi."""\n    return f"hi {name}"\n',
        encoding="utf-8",
    )

    res = pack_repository(tmp_path, fmt="md")
    paths = [f.rel_path for f in res.files]
    assert "main.py" in paths
    assert "ignored.txt" not in paths
    assert "secret_dir/a.py" not in paths
    assert "bin.dat" not in paths
    assert "# Repository Pack:" in res.output
    assert "def greet(name: str) -> str:" in res.output


def test_pack_repository_compress_and_xml_and_budget(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        "import json\n\nclass Engine:\n    def run(self) -> int:\n"
        "        x = 1\n        y = 2\n        return x + y\n",
        encoding="utf-8",
    )
    (tmp_path / "big.txt").write_text("word " * 5000, encoding="utf-8")

    comp = compress_source_content("app.py", (tmp_path / "app.py").read_text(encoding="utf-8"))
    assert "class Engine:" in comp
    assert "def run(self) -> int:" in comp
    assert "x = 1" not in comp

    xml_res = pack_repository(tmp_path, compress=True, fmt="xml", max_tokens=500)
    assert xml_res.format == "xml"
    assert "<repository " in xml_res.output
    assert xml_res.truncated_by_budget is True
