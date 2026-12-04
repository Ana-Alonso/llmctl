"""Tests for UI presenter, editor resolution, and HTTP client error handling."""

from __future__ import annotations

import io
import json
import urllib.error
from email.message import Message
from pathlib import Path
from typing import Any

import pytest

from llmctl import http_client, ui


def test_console_formatting_and_table() -> None:
    out = io.StringIO()
    err = io.StringIO()
    con = ui.Console(color_mode="always", stdout=out, stderr=err)
    con.header("Title")
    con.ok("Good")
    con.info("Note")
    con.warn("Careful")
    con.error("Bad")
    con.print_table(["A", "B"], [["1", "two"], ["333", "four"]])

    text = out.getvalue()
    assert "Title" in text
    assert "[OK]" in text
    assert "[INFO]" in text
    assert "[AVISO]" in text
    assert "333" in text
    assert "[ERROR]" in err.getvalue()


def test_console_confirm_and_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    con_yes = ui.Console(
        assume_yes=True, color_mode="never", stdout=io.StringIO(), stderr=io.StringIO()
    )
    assert con_yes.confirm("Proceed?") is True

    con_non_tty = ui.Console(color_mode="never", stdout=io.StringIO(), stderr=io.StringIO())
    monkeypatch.setattr(con_non_tty, "is_interactive", lambda: False)
    assert con_non_tty.confirm("Proceed?") is False

    monkeypatch.setattr(con_non_tty, "is_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "s")
    assert con_non_tty.confirm("Proceed?") is True
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert con_non_tty.prompt("Name", default="fallback") == "fallback"


def test_resolve_and_open_editor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ui.shutil, "which", lambda cmd: f"/usr/bin/{cmd}" if cmd in {"vim", "notepad"} else None
    )
    assert ui.resolve_editor("vim", sys_platform="linux") == ["vim"]
    assert ui.resolve_editor("", sys_platform="win32") == ["notepad"]

    # No editor available -> prints file contents without error
    monkeypatch.setattr(ui.shutil, "which", lambda cmd: None)
    f = tmp_path / "models.ini"
    f.write_text("[*]\n", encoding="utf-8")
    out = io.StringIO()
    con = ui.Console(color_mode="never", stdout=out, stderr=io.StringIO())
    assert ui.open_in_editor(f, console=con) == 0
    assert "[*]" in out.getvalue()


def test_http_client_validation_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="inválida"):
        http_client.validate_http_url("file:///etc/passwd")

    assert http_client.validate_http_url("https://example.com/api") == "https://example.com/api"

    class FakeResp:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> FakeResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr(
        http_client.urllib.request,
        "urlopen",
        lambda req, timeout=None: FakeResp(json.dumps({"ok": True}).encode()),
    )
    assert http_client.request_json("http://127.0.0.1:8080/health") == {"ok": True}
    assert http_client.download_bytes("http://127.0.0.1:8080/file") == b'{"ok": true}'

    def raise_http(req: Any, timeout: Any = None) -> Any:
        raise urllib.error.HTTPError(
            req.full_url, 502, "Bad Gateway", Message(), io.BytesIO(b"upstream err")
        )

    monkeypatch.setattr(http_client.urllib.request, "urlopen", raise_http)
    with pytest.raises(http_client.HttpError) as exc_info:
        http_client.request_json("http://127.0.0.1:8080/fail")
    assert exc_info.value.status == 502

    ok, err_msg = http_client.check_json_endpoint("http://127.0.0.1:8080/fail")
    assert ok is False
    assert "502" in err_msg


def test_http_download_progress_and_sse_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class ChunkedResp:
        def __init__(self) -> None:
            self.headers = {"Content-Length": "10"}
            self._chunks = [b"hello", b"world", b""]

        def read(self, n: int = -1) -> bytes:
            return self._chunks.pop(0)

        def __enter__(self) -> ChunkedResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr(
        http_client.urllib.request, "urlopen", lambda req, timeout=None: ChunkedResp()
    )
    events: list[tuple[int, int | None]] = []
    data = http_client.download_bytes(
        "https://example.com/file.bin", on_progress=lambda d, t: events.append((d, t))
    )
    assert data == b"helloworld"
    assert events == [(5, 10), (10, 10)]

    def raise_err(req: Any, timeout: Any = None) -> Any:
        raise urllib.error.HTTPError(
            req.full_url, 401, "Unauthorized", Message(), io.BytesIO(b"bad key")
        )

    monkeypatch.setattr(http_client.urllib.request, "urlopen", raise_err)
    with pytest.raises(http_client.HttpError) as exc_info:
        list(http_client.stream_sse_json("http://127.0.0.1:8080/v1/chat/completions", payload={}))
    assert exc_info.value.status == 401
