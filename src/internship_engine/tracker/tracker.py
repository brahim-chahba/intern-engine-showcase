"""Application state machine."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from internship_engine.warehouse.models import Application

APPLICATION_TRANSITIONS: dict[str, set[str]] = {
    "drafted": {"applied", "rejected"},
    "applied": {"responded", "interview", "rejected"},
    "responded": {"interview", "rejected"},
    "interview": {"offer", "rejected"},
    "offer": set(),
    "rejected": set(),
}


class TrackerError(RuntimeError):
    """An illegal state transition was attempted."""


def _check(transitions: dict[str, set[str]], current: str, target: str) -> None:
    allowed = transitions.get(current, set())
    if target not in allowed:
        raise TrackerError(
            f"illegal transition {current!r} -> {target!r} (allowed: {sorted(allowed)})"
        )


def advance_application(
    session: Session, application: Application, target: str, *, now: datetime | None = None
) -> Application:
    """Move an application to ``target`` if the transition is legal."""
    now = now or datetime.now(UTC)
    _check(APPLICATION_TRANSITIONS, application.status, target)
    application.status = target
    if target == "applied":
        application.applied_at = application.applied_at or now
    if target in ("offer", "rejected"):
        application.next_action_at = None
    session.flush()
    return application
