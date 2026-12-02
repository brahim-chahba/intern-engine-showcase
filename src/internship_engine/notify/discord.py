"""Discord webhook notifier — pushes the fresh-roles alert to a private channel.

Like the Telegram backend, this is a *self-alert* channel (the user's own Discord), not
any employer-contact path (none exists). One HTTP POST to
the webhook URL; httpx with a timeout + capped retries; inject a client in tests.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from internship_engine.notify.base import AlertItem, FreshAlert

if TYPE_CHECKING:
    from internship_engine.config import Settings

_TIMEOUT = httpx.Timeout(20.0)
_MAX_CONTENT = 1900  # Discord hard-caps message content at 2000 chars.


class DiscordError(RuntimeError):
    """Discord config or non-retryable webhook error."""


class _Retryable(RuntimeError):
    """Transient error (429/5xx) — retried with backoff."""


def _md_label(text: str) -> str:
    """Sanitize a string for use as a Markdown link label (no bracket breakage)."""
    return text.replace("[", "(").replace("]", ")")


def _render_discord(alert: FreshAlert) -> str:
    n = alert.count
    lines = [
        f"**{n} new high-fit role{'s' if n != 1 else ''}** · last {alert.since_minutes} min",
        "",
    ]
    for item in alert.items:
        lines.append(f"**{item.score:.0f}** · [{_md_label(item.title)}]({item.url})")
        cv = f" · CV: {item.cv}" if item.cv else ""
        note = f" · {item.note}" if item.note else ""
        lines.append(f"   {item.company} · {item.where}{cv}{note}")
    lines.extend(("", "Review and apply now — nothing is submitted for you."))
    return "\n".join(lines)


def format_discord(alert: FreshAlert) -> str:
    """Render one Discord-safe message; oversized batches are split by the notifier."""
    return _render_discord(alert)[:_MAX_CONTENT]


def _split_alert(alert: FreshAlert) -> list[FreshAlert]:
    """Split only at role boundaries so truncation never silently drops later roles."""
    chunks: list[FreshAlert] = []
    items: list[AlertItem] = []
    for item in alert.items:
        candidate = FreshAlert(alert.since_minutes, [*items, item])
        if items and len(_render_discord(candidate)) > _MAX_CONTENT:
            chunks.append(FreshAlert(alert.since_minutes, items))
            items = [item]
        else:
            items.append(item)
    if items:
        chunks.append(FreshAlert(alert.since_minutes, items))
    return chunks


class DiscordNotifier:
    """Posts to a Discord webhook URL. Inject an ``httpx.Client`` in tests."""

    def __init__(self, webhook_url: str, *, client: httpx.Client | None = None) -> None:
        if not webhook_url:
            raise DiscordError("DISCORD_WEBHOOK_URL must be set.")
        self._url = webhook_url
        self._client = client or httpx.Client(timeout=_TIMEOUT)

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.5, max=8),
        retry=retry_if_exception_type((_Retryable, httpx.TransportError)),
    )
    def send(self, content: str) -> None:
        """Post raw message content. ``flags=4`` suppresses link-preview embeds."""
        response = self._client.post(self._url, json={"content": content, "flags": 4})
        self._raise_for_status(response)

    def send_alert(self, alert: FreshAlert) -> None:
        for chunk in _split_alert(alert):
            self.send(format_discord(chunk))

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        if response.status_code in (429, 500, 502, 503, 504):
            raise _Retryable(f"Discord transient {response.status_code}")
        if response.is_error:
            raise DiscordError(f"Discord {response.status_code}: {response.text[:300]}")


def build_discord_notifier(settings: Settings) -> DiscordNotifier:
    """Build a live Discord notifier from settings (raises if the webhook is missing)."""
    return DiscordNotifier(settings.discord_webhook_url or "")
