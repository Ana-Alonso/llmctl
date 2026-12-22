"""Zero-dependency notification dispatcher (Telegram Bot, Discord Webhook, Browser Push SSE)."""

from __future__ import annotations

import contextlib
import html
import json
import queue
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmctl.config import AppConfig
from llmctl.http_client import default_headers
from llmctl.i18n import tr

_DISCORD_WEBHOOK_PATH_RE = re.compile(r"^/api/webhooks/(\d+)/([A-Za-z0-9._-]+)$")


def _build_discord_endpoint(raw_url: str) -> str:
    """Validate and rebuild a Discord webhook URL using literal allowlisted base prefixes."""
    parsed = urllib.parse.urlparse(raw_url.strip())
    raw_host = (parsed.hostname or "").lower()
    if parsed.scheme != "https":
        raise ValueError(
            tr(
                "Webhook de Discord inválido: debe usar https://discord.com/api/webhooks/...",
                "Invalid Discord webhook: must use https://discord.com/api/webhooks/...",
            )
        )
    match = _DISCORD_WEBHOOK_PATH_RE.match(parsed.path)
    if not match:
        raise ValueError(
            tr(
                "Ruta de webhook de Discord inválida (esperado /api/webhooks/<id>/<token>).",
                "Invalid Discord webhook path (expected /api/webhooks/<id>/<token>).",
            )
        )
    wh_id = str(int(match.group(1)))
    wh_token = urllib.parse.quote(match.group(2), safe="-_.")
    if raw_host == "discord.com":
        return f"https://discord.com/api/webhooks/{wh_id}/{wh_token}"
    if raw_host == "discordapp.com":
        return f"https://discordapp.com/api/webhooks/{wh_id}/{wh_token}"
    if raw_host == "ptb.discord.com":
        return f"https://ptb.discord.com/api/webhooks/{wh_id}/{wh_token}"
    if raw_host == "canary.discord.com":
        return f"https://canary.discord.com/api/webhooks/{wh_id}/{wh_token}"
    raise ValueError(
        tr(
            "Webhook de Discord inválido: debe usar https://discord.com/api/webhooks/...",
            "Invalid Discord webhook: must use https://discord.com/api/webhooks/...",
        )
    )


def validate_discord_webhook_url(raw_url: str) -> str:
    """Strictly validate a Discord webhook URL against official Discord hosts (SSRF-safe)."""
    return _build_discord_endpoint(raw_url)


@dataclass
class NotificationSettings:
    """Persisted notification channels for scheduled task completion alerts."""

    browser_push_enabled: bool = True
    telegram_enabled: bool = False
    telegram_assistant_enabled: bool = True
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    discord_enabled: bool = False
    discord_webhook_url: str = ""

    def to_storage_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_public_dict(self) -> dict[str, object]:
        """Return UI-safe settings that never expose raw tokens or full webhook URLs."""
        return {
            "browser_push_enabled": self.browser_push_enabled,
            "telegram_enabled": self.telegram_enabled,
            "telegram_assistant_enabled": self.telegram_assistant_enabled,
            "telegram_has_token": bool(self.telegram_bot_token.strip()),
            "telegram_chat_id": self.telegram_chat_id,
            "discord_enabled": self.discord_enabled,
            "discord_has_webhook": bool(self.discord_webhook_url.strip()),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NotificationSettings:
        return cls(
            browser_push_enabled=bool(data.get("browser_push_enabled", True)),
            telegram_enabled=bool(data.get("telegram_enabled", False)),
            telegram_assistant_enabled=bool(data.get("telegram_assistant_enabled", True)),
            telegram_bot_token=str(data.get("telegram_bot_token") or "").strip(),
            telegram_chat_id=str(data.get("telegram_chat_id") or "").strip(),
            discord_enabled=bool(data.get("discord_enabled", False)),
            discord_webhook_url=str(data.get("discord_webhook_url") or "").strip(),
        )


def notifications_config_path(config: AppConfig) -> Path:
    return config.config_file.parent / "notifications.json"


def load_notification_settings(config: AppConfig) -> NotificationSettings:
    """Read persisted notification channel settings from `<config_dir>/notifications.json`."""
    path = notifications_config_path(config)
    if not path.is_file():
        return NotificationSettings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return NotificationSettings()
    return NotificationSettings.from_dict(raw) if isinstance(raw, dict) else NotificationSettings()


def save_notification_settings(config: AppConfig, updates: dict[str, Any]) -> NotificationSettings:
    """Merge and persist notification settings with owner-only `0600` permissions."""
    current = load_notification_settings(config)

    if "browser_push_enabled" in updates:
        current.browser_push_enabled = bool(updates["browser_push_enabled"])
    if "telegram_enabled" in updates:
        current.telegram_enabled = bool(updates["telegram_enabled"])
    if "telegram_assistant_enabled" in updates:
        current.telegram_assistant_enabled = bool(updates["telegram_assistant_enabled"])
    if "telegram_chat_id" in updates:
        current.telegram_chat_id = str(updates["telegram_chat_id"] or "").strip()
    if "telegram_bot_token" in updates:
        new_tok = str(updates["telegram_bot_token"] or "").strip()
        if new_tok:
            current.telegram_bot_token = new_tok
    if updates.get("clear_telegram_token"):
        current.telegram_bot_token = ""

    if "discord_enabled" in updates:
        current.discord_enabled = bool(updates["discord_enabled"])
    if "discord_webhook_url" in updates:
        new_hook = str(updates["discord_webhook_url"] or "").strip()
        if new_hook:
            current.discord_webhook_url = validate_discord_webhook_url(new_hook)
    if updates.get("clear_discord_webhook"):
        current.discord_webhook_url = ""

    from llmctl.fs_atomic import atomic_write_text

    path = notifications_config_path(config)
    atomic_write_text(
        path,
        json.dumps(current.to_storage_dict(), indent=2, ensure_ascii=False) + "\n",
        mode=0o600,
    )
    return current


def _format_inline_telegram_html(raw_line: str) -> str:
    """Convert inline Markdown to Telegram-safe HTML using a linear O(n) scanner (ReDoS-free)."""
    out: list[str] = []
    n = len(raw_line)
    i = 0
    while i < n:
        ch = raw_line[i]

        # Inline code: `code`
        if ch == "`":
            end = raw_line.find("`", i + 1)
            if end != -1 and end > i + 1:
                out.append(f"<code>{html.escape(raw_line[i + 1 : end], quote=False)}</code>")
                i = end + 1
                continue

        # Markdown link: [label](https://...)
        if ch == "[":
            close_b = raw_line.find("]", i + 1)
            if close_b != -1 and close_b + 1 < n and raw_line[close_b + 1] == "(":
                close_p = raw_line.find(")", close_b + 2)
                if close_p != -1:
                    label = raw_line[i + 1 : close_b]
                    href = raw_line[close_b + 2 : close_p].strip()
                    if href.lower().startswith(("http://", "https://")) and " " not in href:
                        safe_href = html.escape(href, quote=True)
                        safe_label = _format_inline_telegram_html(label)
                        out.append(f'<a href="{safe_href}">{safe_label}</a>')
                        i = close_p + 1
                        continue

        # Bold: **text** or __text__
        if raw_line[i : i + 2] in {"**", "__"}:
            delim = raw_line[i : i + 2]
            end = raw_line.find(delim, i + 2)
            if end != -1 and end > i + 2:
                inner = _format_inline_telegram_html(raw_line[i + 2 : end])
                out.append(f"<b>{inner}</b>")
                i = end + 2
                continue

        # Strikethrough: ~~text~~
        if raw_line[i : i + 2] == "~~":
            end = raw_line.find("~~", i + 2)
            if end != -1 and end > i + 2:
                inner = _format_inline_telegram_html(raw_line[i + 2 : end])
                out.append(f"<s>{inner}</s>")
                i = end + 2
                continue

        # Italic: *text* (only when not surrounded by whitespace on opening)
        if ch == "*" and i + 1 < n and not raw_line[i + 1].isspace():
            end = raw_line.find("*", i + 1)
            if end != -1 and end > i + 1 and not raw_line[end - 1].isspace():
                inner = _format_inline_telegram_html(raw_line[i + 1 : end])
                out.append(f"<i>{inner}</i>")
                i = end + 1
                continue

        out.append(html.escape(ch, quote=False))
        i += 1
    return "".join(out)


def markdown_to_telegram_html(text: str) -> str:
    """Render Markdown into clean, readable Telegram HTML (bold, italic, bullets, code, quotes)."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[str] = []
    i = 0
    total = len(lines)
    while i < total:
        raw = lines[i]
        stripped = raw.strip()

        # Fenced code block: ```...```
        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < total and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < total:
                i += 1
            code_body = html.escape("\n".join(code_lines), quote=False)
            blocks.append(f"<pre><code>{code_body}</code></pre>")
            continue

        # Horizontal rule
        if stripped in {"---", "***", "___"}:
            blocks.append("──────────")
            i += 1
            continue

        # Blockquote lines (> ...)
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < total and lines[i].strip().startswith(">"):
                q_txt = lines[i].strip().lstrip(">").strip()
                quote_lines.append(_format_inline_telegram_html(q_txt))
                i += 1
            blocks.append("<blockquote>" + "\n".join(quote_lines) + "</blockquote>")
            continue

        # Headings (# .. ######)
        if stripped.startswith("#"):
            hashes = 0
            while hashes < len(stripped) and stripped[hashes] == "#":
                hashes += 1
            if 1 <= hashes <= 6 and hashes < len(stripped) and stripped[hashes] == " ":
                heading = stripped[hashes + 1 :].strip()
                blocks.append(f"<b>{_format_inline_telegram_html(heading)}</b>")
                i += 1
                continue

        # Unordered bullet list (- item / * item)
        if len(stripped) >= 2 and stripped[0] in {"-", "*"} and stripped[1] == " ":
            item_txt = stripped[2:].strip()
            blocks.append(f"• {_format_inline_telegram_html(item_txt)}")
            i += 1
            continue

        if not stripped:
            blocks.append("")
            i += 1
            continue

        blocks.append(_format_inline_telegram_html(raw.rstrip()))
        i += 1

    # Collapse excessive blank lines while preserving natural paragraph spacing
    cleaned: list[str] = []
    blanks = 0
    for ln in blocks:
        if not ln:
            blanks += 1
            if blanks <= 1 and cleaned:
                cleaned.append("")
        else:
            blanks = 0
            cleaned.append(ln)
    return "\n".join(cleaned).strip()


def _markdown_to_clean_plain(text: str) -> str:
    """Strip noisy Markdown markers for plain-text fallback and browser push previews."""
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        st = raw.strip()
        if st.startswith("```"):
            continue
        if st.startswith("#"):
            st = st.lstrip("#").strip()
        if len(st) >= 2 and st[0] in {"-", "*"} and st[1] == " ":
            st = "• " + st[2:].strip()
        st = st.replace("**", "").replace("__", "").replace("~~", "").replace("`", "")
        lines.append(st)
    return "\n".join(lines).strip()


def _split_telegram_chunks(text: str, *, max_len: int = 3900) -> list[str]:
    """Split a long Telegram message on paragraph/line boundaries so HTML tags stay intact."""
    if len(text) <= max_len:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    cur_len = 0
    for para in text.split("\n\n"):
        piece = para.strip()
        if not piece:
            continue
        add_len = len(piece) + (2 if current else 0)
        if cur_len + add_len <= max_len:
            current.append(piece)
            cur_len += add_len
            continue
        if current:
            chunks.append("\n\n".join(current))
            current = []
            cur_len = 0
        if len(piece) <= max_len:
            current.append(piece)
            cur_len = len(piece)
        else:
            for line in piece.split("\n"):
                if cur_len + len(line) + 1 > max_len and current:
                    chunks.append("\n".join(current))
                    current = []
                    cur_len = 0
                if len(line) > max_len:
                    chunks.append(line[: max_len - 3] + "...")
                else:
                    current.append(line)
                    cur_len += len(line) + 1
    if current:
        chunks.append("\n\n".join(current))
    return chunks or [text[: max_len - 3] + "..."]


def _post_telegram_message(
    url: str,
    chat_id: str,
    text: str,
    *,
    parse_mode: str | None,
    timeout: float,
) -> tuple[bool, int | None, str]:
    body_obj: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    if parse_mode:
        body_obj["parse_mode"] = parse_mode
    payload = json.dumps(body_obj, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers=default_headers(extra={"Content-Type": "application/json"}),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw) if raw.strip().startswith("{") else {"ok": True}
            if isinstance(data, dict) and data.get("ok") is False:
                return (
                    False,
                    getattr(resp, "status", 400),
                    str(data.get("description") or "Telegram API error"),
                )
            return (
                True,
                getattr(resp, "status", 200),
                tr("Enviado por Telegram", "Sent via Telegram"),
            )
    except urllib.error.HTTPError as exc:
        err_body = ""
        with contextlib.suppress(Exception):
            err_body = exc.read().decode("utf-8", errors="replace")
        return False, exc.code, f"Telegram HTTP {exc.code}: {err_body or exc.reason}"
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return False, None, f"Telegram error: {exc}"


def send_telegram_notification(
    bot_token: str,
    chat_id: str,
    *,
    title: str,
    body: str,
    status: str = "ok",
    timeout: float = 12.0,
) -> tuple[bool, str]:
    """Send a clean, well-formatted HTML message via Telegram Bot API (`sendMessage`)."""
    token = bot_token.strip()
    chat = chat_id.strip()
    if not token or not chat:
        return False, tr(
            "Falta Bot Token o Chat ID de Telegram.",
            "Missing Telegram Bot Token or Chat ID.",
        )

    clean_title = title.strip() or "llmctl"
    safe_title = html.escape(clean_title, quote=False)
    body_html = markdown_to_telegram_html(body.strip())
    if status == "ok":
        header_html = f"<b>{safe_title}</b>"
        header_plain = clean_title
    else:
        err_note = tr("No se pudo completar la tarea", "Task could not be completed")
        header_html = f"⚠️ <b>{safe_title}</b>\n<i>{html.escape(err_note, quote=False)}</i>"
        header_plain = f"⚠️ {clean_title} — {err_note}"

    full_html = f"{header_html}\n\n{body_html}" if body_html else header_html
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    chunks = _split_telegram_chunks(full_html)
    for chunk in chunks:
        ok, code, detail = _post_telegram_message(
            url, chat, chunk, parse_mode="HTML", timeout=timeout
        )
        if not ok:
            # If Telegram rejects HTML formatting (HTTP 400), retry once as clean plain text
            if code == 400:
                clean_body = _markdown_to_clean_plain(body.strip())
                plain_full = f"{header_plain}\n\n{clean_body}" if clean_body else header_plain
                for p_chunk in _split_telegram_chunks(plain_full):
                    ok2, _c2, detail2 = _post_telegram_message(
                        url, chat, p_chunk, parse_mode=None, timeout=timeout
                    )
                    if not ok2:
                        return False, detail2
                return True, tr("Enviado por Telegram", "Sent via Telegram")
            return False, detail
    return True, tr("Enviado por Telegram", "Sent via Telegram")


def send_telegram_reply(
    bot_token: str,
    chat_id: str,
    body: str,
    *,
    timeout: float = 12.0,
) -> tuple[bool, str]:
    """Send a Markdown-formatted reply via Telegram Bot API without a forced alert title."""
    token = bot_token.strip()
    chat = chat_id.strip()
    if not token or not chat:
        return False, tr(
            "Falta Bot Token o Chat ID de Telegram.",
            "Missing Telegram Bot Token or Chat ID.",
        )
    body_html = markdown_to_telegram_html(body.strip()) or "OK"
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for chunk in _split_telegram_chunks(body_html):
        ok, code, detail = _post_telegram_message(
            url, chat, chunk, parse_mode="HTML", timeout=timeout
        )
        if not ok:
            if code == 400:
                clean_plain = _markdown_to_clean_plain(body.strip()) or "OK"
                for p_chunk in _split_telegram_chunks(clean_plain):
                    ok2, _c2, detail2 = _post_telegram_message(
                        url, chat, p_chunk, parse_mode=None, timeout=timeout
                    )
                    if not ok2:
                        return False, detail2
                return True, tr("Enviado por Telegram", "Sent via Telegram")
            return False, detail
    return True, tr("Enviado por Telegram", "Sent via Telegram")


def send_discord_notification(
    webhook_url: str,
    *,
    title: str,
    body: str,
    status: str = "ok",
    timeout: float = 12.0,
) -> tuple[bool, str]:
    """Send a rich embed alert to a Discord Webhook URL."""
    raw_url = webhook_url.strip()
    if not raw_url:
        return False, tr("Falta la URL de Webhook de Discord.", "Missing Discord Webhook URL.")
    try:
        endpoint = _build_discord_endpoint(raw_url)
    except ValueError as exc:
        return False, str(exc)

    desc = body.strip()
    if len(desc) > 3800:
        desc = desc[:3797] + "..."
    payload = json.dumps(
        {
            "username": "llmctl",
            "embeds": [
                {
                    "title": title[:250],
                    "description": desc or "(sin contenido)",
                    "color": 0x34D399 if status == "ok" else 0xF87171,
                    "timestamp": datetime.now(UTC).isoformat(),
                    "footer": {
                        "text": (
                            "llmctl · Programado"
                            if status == "ok"
                            else "llmctl · Error en tarea programada"
                        )
                    },
                }
            ],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers=default_headers(extra={"Content-Type": "application/json"}),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return True, tr("Enviado por Discord", "Sent via Discord")
            return False, f"Discord HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        err_body = ""
        with contextlib.suppress(Exception):
            err_body = exc.read().decode("utf-8", errors="replace")
        return False, f"Discord HTTP {exc.code}: {err_body or exc.reason}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, f"Discord error: {exc}"


class NotificationBus:
    """Thread-safe in-memory SSE broadcaster for live browser push notifications."""

    def __init__(self, *, max_subscribers: int = 32) -> None:
        self._max_subscribers = max(1, int(max_subscribers))
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=64)
        evicted: list[queue.Queue[dict[str, Any]]] = []
        with self._lock:
            while len(self._subscribers) >= self._max_subscribers:
                evicted.append(self._subscribers.pop(0))
            self._subscribers.append(q)
        sentinel: dict[str, Any] = {"event": "__shutdown__"}
        for old_q in evicted:
            try:
                old_q.put_nowait(sentinel)
            except queue.Full:
                with contextlib.suppress(queue.Empty):
                    old_q.get_nowait()
                with contextlib.suppress(queue.Full):
                    old_q.put_nowait(sentinel)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def has_subscribers(self) -> bool:
        with self._lock:
            return bool(self._subscribers)

    def publish(self, event: dict[str, Any]) -> int:
        with self._lock:
            targets = list(self._subscribers)
        delivered = 0
        for q in targets:
            with contextlib.suppress(queue.Full):
                q.put_nowait(event)
                delivered += 1
        return delivered

    def notify_shutdown(self) -> int:
        """Broadcast a shutdown sentinel so open SSE subscriber loops exit immediately."""
        sentinel: dict[str, Any] = {"event": "__shutdown__"}
        with self._lock:
            targets = list(self._subscribers)
        woken = 0
        for q in targets:
            try:
                q.put_nowait(sentinel)
                woken += 1
            except queue.Full:
                with contextlib.suppress(queue.Empty):
                    q.get_nowait()
                with contextlib.suppress(queue.Full):
                    q.put_nowait(sentinel)
                    woken += 1
        return woken


_GLOBAL_BUS = NotificationBus()


def get_notification_bus() -> NotificationBus:
    return _GLOBAL_BUS


def publish_live_event(event_name: str, **payload: Any) -> int:
    """Broadcast a typed real-time UI sync event to all connected SSE clients."""
    return _GLOBAL_BUS.publish({"event": event_name, "ts": int(time.time()), **payload})


def _infer_user_id_from_config(config: AppConfig) -> str:
    """Infer user_id from isolated `.../users/<uid>/state` path, defaulting to `'default'`."""
    parts = config.state_dir.parts
    if len(parts) >= 3 and parts[-1] == "state" and parts[-3] == "users":
        return parts[-2]
    return "default"


def dispatch_task_notifications(
    config: AppConfig,
    *,
    task_id: int,
    title: str,
    output_md: str,
    status: str,
    ran_at: str,
    user_id: str = "",
    bus: NotificationBus | None = None,
) -> dict[str, dict[str, object]]:
    """Notify all enabled channels (Browser SSE/Push, Telegram, Discord) after a task runs."""
    settings = load_notification_settings(config)
    active_bus = bus or _GLOBAL_BUS
    eff_uid = user_id.strip() or _infer_user_id_from_config(config)
    preview = " ".join(_markdown_to_clean_plain(output_md).split())[:240]
    results: dict[str, dict[str, object]] = {}

    if settings.browser_push_enabled:
        delivered = active_bus.publish(
            {
                "event": "scheduled_done",
                "user_id": eff_uid,
                "task_id": task_id,
                "title": title,
                "status": status,
                "ran_at": ran_at,
                "preview": preview,
            }
        )
        results["browser"] = {"ok": True, "subscribers": delivered}

    if settings.telegram_enabled and settings.telegram_bot_token and settings.telegram_chat_id:
        ok, detail = send_telegram_notification(
            settings.telegram_bot_token,
            settings.telegram_chat_id,
            title=title,
            body=output_md,
            status=status,
        )
        results["telegram"] = {"ok": ok, "detail": detail}

    if settings.discord_enabled and settings.discord_webhook_url:
        ok, detail = send_discord_notification(
            settings.discord_webhook_url,
            title=title,
            body=output_md,
            status=status,
        )
        results["discord"] = {"ok": ok, "detail": detail}

    return results
