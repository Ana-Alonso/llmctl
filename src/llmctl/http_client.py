"""Zero-dependency HTTP client helpers for Hugging Face and llama-server APIs."""

from __future__ import annotations

import contextlib
import json
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import urlparse

from llmctl import __version__


class HttpError(Exception):
    """Raised when an HTTP request fails or returns a non-2xx status."""

    def __init__(
        self,
        message: str,
        *,
        url: str,
        status: int | None = None,
        body: str = "",
    ) -> None:
        super().__init__(message)
        self.url = url
        self.status = status
        self.body = body


def validate_http_url(url: str) -> str:
    """Ensure *url* uses http or https before opening it with urllib."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"URL HTTP inválida: {url!r}")
    return url


def default_headers(
    token: str | None = None, *, extra: dict[str, str] | None = None
) -> dict[str, str]:
    headers = {"User-Agent": f"llmctl/{__version__}"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if extra:
        headers.update(extra)
    return headers


def request_json(
    url: str,
    *,
    method: str = "GET",
    payload: Any | None = None,
    headers: dict[str, str] | None = None,
    token: str | None = None,
    timeout: float | None = 30.0,
) -> Any:
    """Send an HTTP request and parse the JSON response."""
    safe_url = validate_http_url(url)
    req_headers = default_headers(token=token, extra=headers)
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")

    req = urllib.request.Request(safe_url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            if raw.lstrip().lower().startswith(("<!doctype html", "<html")):
                raise HttpError(
                    f"El endpoint {safe_url} devolvió HTML en lugar de JSON "
                    "(¿llama-server está apagado o hay otro servicio ocupando ese puerto?). "
                    "Revisa con 'llmctl status'.",
                    url=safe_url,
                    status=resp.status,
                    body=raw[:200],
                )
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        body = ""
        with contextlib.suppress(Exception):
            body = exc.read().decode("utf-8", errors="replace")
        if body.lstrip().lower().startswith(("<!doctype html", "<html")):
            raise HttpError(
                f"HTTP {exc.code} desde {safe_url}: devolvió HTML en lugar de JSON "
                "(¿llama-server está apagado o hay otro servicio en ese puerto?). "
                "Revisa con 'llmctl status'.",
                url=safe_url,
                status=exc.code,
                body=body[:200],
            ) from exc
        raise HttpError(
            f"HTTP {exc.code}: {body or exc.reason}",
            url=safe_url,
            status=exc.code,
            body=body,
        ) from exc
    except urllib.error.URLError as exc:
        raise HttpError(f"Error de conexión con {safe_url}: {exc.reason}", url=safe_url) from exc
    except TimeoutError as exc:
        raise HttpError(f"Timeout consultando {safe_url}", url=safe_url) from exc
    except json.JSONDecodeError as exc:
        raise HttpError(f"Respuesta JSON inválida desde {safe_url}: {exc}", url=safe_url) from exc


def download_bytes(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    token: str | None = None,
    timeout: float = 60.0,
    on_progress: Callable[[int, int | None], None] | None = None,
) -> bytes:
    """Download raw bytes from an HTTP(S) endpoint, optionally reporting chunk progress."""
    safe_url = validate_http_url(url)
    req = urllib.request.Request(safe_url, headers=default_headers(token=token, extra=headers))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if on_progress is None:
                return resp.read()
            total_hdr = resp.headers.get("Content-Length") if hasattr(resp, "headers") else None
            total = int(total_hdr) if total_hdr and total_hdr.isdigit() else None
            chunks: list[bytes] = []
            downloaded = 0
            while True:
                block = resp.read(65536)
                if not block:
                    break
                chunks.append(block)
                downloaded += len(block)
                on_progress(downloaded, total)
            return b"".join(chunks)
    except urllib.error.HTTPError as exc:
        body = ""
        with contextlib.suppress(Exception):
            body = exc.read().decode("utf-8", errors="replace")
        raise HttpError(
            f"HTTP {exc.code}: {body or exc.reason}",
            url=safe_url,
            status=exc.code,
            body=body,
        ) from exc
    except urllib.error.URLError as exc:
        raise HttpError(f"Error descargando {safe_url}: {exc.reason}", url=safe_url) from exc


def stream_sse_json(
    url: str,
    *,
    payload: Any,
    headers: dict[str, str] | None = None,
    token: str | None = None,
    timeout: float | None = 300.0,
    cancel_check: Callable[[], bool] | None = None,
) -> Iterator[dict[str, Any]]:
    """POST JSON payload and yield parsed Server-Sent Events (`data: {...}`) chunks.

    When *cancel_check* returns True, closes the upstream HTTP response immediately to free
    the inference slot on llama-server.
    """
    safe_url = validate_http_url(url)
    req_headers = default_headers(token=token, extra=headers)
    req_headers.setdefault("Content-Type", "application/json")
    req_headers.setdefault("Accept", "text/event-stream")
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(safe_url, data=data, headers=req_headers, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = ""
            if hasattr(resp, "headers") and resp.headers is not None:
                ctype = str(resp.headers.get("Content-Type") or "").lower()
            if "application/json" in ctype:
                raw_json = resp.read().decode("utf-8", errors="replace").strip()
                if raw_json:
                    with contextlib.suppress(json.JSONDecodeError):
                        parsed_obj = json.loads(raw_json)
                        if isinstance(parsed_obj, dict):
                            yield parsed_obj
                return
            for raw_line in resp:
                if cancel_check is not None and cancel_check():
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("data:"):
                    continue
                body = line[5:].strip()
                if body == "[DONE]":
                    break
                try:
                    parsed = json.loads(body)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    yield parsed
    except urllib.error.HTTPError as exc:
        body = ""
        with contextlib.suppress(Exception):
            body = exc.read().decode("utf-8", errors="replace")
        raise HttpError(
            f"HTTP {exc.code}: {body or exc.reason}",
            url=safe_url,
            status=exc.code,
            body=body,
        ) from exc
    except urllib.error.URLError as exc:
        raise HttpError(f"Error de conexión con {safe_url}: {exc.reason}", url=safe_url) from exc
    except TimeoutError as exc:
        raise HttpError(f"Timeout consultando {safe_url}", url=safe_url) from exc


def check_json_endpoint(
    url: str, *, token: str | None = None, timeout: float = 2.5
) -> tuple[bool, Any]:
    """Probe a JSON endpoint, returning (reachable, data_or_error_message)."""
    try:
        return True, request_json(url, token=token, timeout=timeout)
    except (HttpError, ValueError) as exc:
        return False, str(exc)
