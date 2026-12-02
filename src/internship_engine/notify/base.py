"""Shared types for the notify layer: the alert payload and the channel protocol.

Channels (Discord, Telegram, …) are interchangeable backends — each renders the same
:class:`FreshAlert` into its own markup and pushes it. ``run.build_notifier`` picks one
based on which secret is configured. This keeps the warehouse-reading logic in ``run``
free of any channel/markup detail.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class NotifyConfigError(RuntimeError):
    """No (or invalid) notification channel is configured."""


@dataclass(frozen=True)
class AlertItem:
    """One fresh, high-fit role to surface in an alert."""

    score: float
    title: str
    company: str
    where: str
    url: str
    job_id: int | None = None
    cv: str | None = None  # CV variant to apply with
    note: str | None = None  # internship type / eligibility, e.g. "PFE · MA"


@dataclass(frozen=True)
class FreshAlert:
    """The payload for a scheduled alert: the fresh roles + the window they cover."""

    since_minutes: int
    items: list[AlertItem]
    #: Same-role copies from other sources, folded into ``items``; marked delivered too.
    duplicate_ids: tuple[int, ...] = ()

    @property
    def count(self) -> int:
        return len(self.items)


class Notifier(Protocol):
    """A push channel. Implementations own their own markup."""

    def send_alert(self, alert: FreshAlert) -> None: ...
