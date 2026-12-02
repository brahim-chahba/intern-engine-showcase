"""Telegram Bot API client for push alerts (httpx + tenacity, injectable for tests).

This notifies the *user* on their phone; the system
has no employer-send capability by design (law #2). External calls use an explicit
timeout and capped retries (CLAUDE.md §4/§5); inject an ``httpx.Client`` in tests so
no live network is touched.
"""

from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING, Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from internship_engine.notify.base import FreshAlert

if TYPE_CHECKING:
    from internship_engine.config import Settings

_API = "https://api.telegram.org"
_TIMEOUT = httpx.Timeout(20.0)


class TelegramError(RuntimeError):
    """Telegram config or non-retryable API error."""


class _Retryable(RuntimeError):
    """Transient error (429/5xx) — retried with backoff."""


def format_telegram(alert: FreshAlert) -> str:
    """Render the alert as Telegram HTML (bold scores, escaped tappable links)."""
    n = alert.count
    lines = [
        f"<b>{n} new high-fit role{'s' if n != 1 else ''}</b> · last {alert.since_minutes} min",
        "",
    ]
    for item in alert.items:
        lines.append(
            f'<b>{item.score:.0f}</b> · <a href="{escape(item.url)}">{escape(item.title)}</a>'
        )
        cv = f" · CV: {escape(item.cv)}" if item.cv else ""
        note = f" · {escape(item.note)}" if item.note else ""
        lines.append(f"   {escape(item.company)} · {escape(item.where)}{cv}{note}")
    lines.append("")
    lines.append("Review and apply now — nothing is submitted for you.")
    return "\n".join(lines)


class TelegramNotifier:
    """Sends messages to one chat. Inject an ``httpx.Client`` in tests."""

    def __init__(self, token: str, chat_id: str, *, client: httpx.Client | None = None) -> None:
        if not token or not chat_id:
            raise TelegramError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must both be set.")
        self._token = token
        self._chat_id = str(chat_id)
        self._client = client or httpx.Client(base_url=_API, timeout=_TIMEOUT)

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.5, max=8),
        retry=retry_if_exception_type((_Retryable, httpx.TransportError)),
    )
    def send(self, text: str, *, parse_mode: str = "HTML", preview: bool = False) -> None:
        """Push one message. ``preview=False`` keeps link previews out of the alert."""
        response = self._client.post(
            f"/bot{self._token}/sendMessage",
            json={
                "chat_id": self._chat_id,
                "text": text,
                "parse_mode": parse_mode,
                "disable_web_page_preview": not preview,
            },
        )
        self._raise_for_status(response)

    def send_alert(self, alert: FreshAlert) -> None:
        self.send(format_telegram(alert))

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        if response.status_code in (429, 500, 502, 503, 504):
            raise _Retryable(f"Telegram transient {response.status_code}")
        if response.is_error:
            raise TelegramError(f"Telegram {response.status_code}: {response.text[:300]}")


def build_telegram_notifier(settings: Settings) -> TelegramNotifier:
    """Build a live Telegram notifier from settings (raises if creds are missing)."""
    return TelegramNotifier(settings.telegram_bot_token or "", settings.telegram_chat_id or "")


def discover_chat_id(token: str, *, client: httpx.Client | None = None) -> str | None:
    """Return the chat id of the most recent message to the bot (run once after DMing it)."""
    if not token:
        raise TelegramError("TELEGRAM_BOT_TOKEN must be set.")
    http = client or httpx.Client(base_url=_API, timeout=_TIMEOUT)
    response = http.get(f"/bot{token}/getUpdates")
    if response.is_error:
        raise TelegramError(f"Telegram {response.status_code}: {response.text[:200]}")
    payload: Any = response.json()
    results = payload.get("result") if isinstance(payload, dict) else None
    if not results:
        return None
    for update in reversed(results):
        message = update.get("message") or update.get("channel_post") or {}
        chat_id = (message.get("chat") or {}).get("id")
        if chat_id is not None:
            return str(chat_id)
    return None
