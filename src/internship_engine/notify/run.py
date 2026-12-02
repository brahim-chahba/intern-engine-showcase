"""Build and push the 'fresh high-fit roles' alert — the scheduled-run payload.

Reads ``vw_daily_shortlist`` for roles the engine discovered within the recency window
(``first_seen``, the only minute-accurate freshness signal) that clear the score
threshold, and pushes each job once through Discord or Telegram. Successfully delivered
jobs are marked so the next five-minute poll does not send duplicates.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Row, text, update
from sqlalchemy.orm import Session, sessionmaker

from internship_engine.config import Settings, get_config, get_settings
from internship_engine.log import get_logger
from internship_engine.notify.base import AlertItem, FreshAlert, Notifier, NotifyConfigError
from internship_engine.warehouse.db import get_session_factory
from internship_engine.warehouse.models import SCHEMA, Job

log = get_logger(__name__)


def _fresh_rows(
    session: Session,
    *,
    min_score: float,
    since_minutes: int,
    limit: int | None,
    claim: bool = False,
    priority: list[str] | None = None,
) -> Sequence[Row[Any]]:
    # Same filter as vw_daily_shortlist, but on the base table so rows can be locked.
    # claim=True locks the selected rows until the caller's transaction ends; a second
    # poller running at the same moment skips them instead of sending them twice.
    lock = " FOR UPDATE SKIP LOCKED" if claim else ""
    return session.execute(
        text(
            "SELECT id, match_score, title, company, city, location, is_remote, job_url, "
            "cv_variant, country, internship_type, eligibility, application_method, apply_to "
            f"FROM {SCHEMA}.jobs "
            "WHERE status IN ('new', 'shortlisted') AND match_score >= :min "
            "AND notified_at IS NULL AND eligibility IS DISTINCT FROM 'ineligible' "
            "AND first_seen >= now() - make_interval(mins => :mins) "
            # Priority countries first (Morocco > France > Netherlands by default), then the
            # newest, then the best score.
            "ORDER BY COALESCE(array_position(CAST(:prio AS text[]), country), 999), "
            f"first_seen DESC, match_score DESC LIMIT :lim{lock}"
        ),
        {"min": min_score, "mins": since_minutes, "lim": limit, "prio": priority},
    ).all()


def build_fresh_alert(
    session: Session,
    *,
    since_minutes: int = 35,
    limit: int | None = 10,
    min_score: float | None = None,
    claim: bool = False,
) -> FreshAlert | None:
    """The alert for roles seen within the window, or ``None`` if there are none.

    ``claim`` locks the selected jobs for the rest of the session's transaction.
    """
    threshold = get_config().app.matching.min_score_to_surface if min_score is None else min_score
    if not 0 <= threshold <= 100:
        raise ValueError("min_score must be between 0 and 100")
    rows = _fresh_rows(
        session,
        min_score=threshold,
        since_minutes=since_minutes,
        limit=limit,
        claim=claim,
        priority=get_config().app.geographies.priority_countries,
    )
    if not rows:
        return None
    # The same role often arrives from several sources (employer ATS + aggregator copies):
    # alert once per company + title, keeping the best-scored copy; mark all delivered.
    best: dict[tuple[str, str], Row[Any]] = {}
    duplicates: list[int] = []
    for r in rows:  # already in priority order; the first copy of a role wins
        key = (_norm(r.company), _norm(r.title))
        if key in best:
            duplicates.append(int(r.id))
        else:
            best[key] = r
    items = [
        AlertItem(
            score=float(r.match_score),
            title=str(r.title),
            company=str(r.company or "?"),
            where=_where(r.location, r.city, r.country),
            url=str(r.job_url),
            job_id=int(r.id),
            cv=r.cv_variant,
            note=_note(
                r.internship_type, r.country, r.eligibility, r.application_method, r.apply_to
            ),
        )
        for r in best.values()
    ]
    return FreshAlert(since_minutes=since_minutes, items=items, duplicate_ids=tuple(duplicates))


def _where(location: str | None, city: str | None, country: str | None) -> str:
    """Where the role is. ``is_remote`` is not used: "hybrid" counts as remote there."""
    if country == "REMOTE":
        return "remote"
    text = location or city or country or "?"
    return text if len(text) <= 40 else text[:39] + "…"


def _norm(text: str | None) -> str:
    return re.sub(r"[^0-9a-z]+", " ", (text or "").casefold()).strip()


def _note(
    kind: str | None,
    country: str | None,
    eligibility: str | None,
    method: str | None = None,
    apply_to: str | None = None,
) -> str | None:
    """Short alert tag: internship type, what to check, and how to apply if not a link."""
    parts = []
    if kind == "pfe":
        parts.append("PFE")
    if eligibility == "eligible":
        parts.append(country or "eligible")
    elif eligibility == "possibly_eligible":
        parts.append(
            "remote" if country == "REMOTE" else f"{country}: needs convention de stage + visa"
        )
    if method == "email" and apply_to:
        parts.append(f"apply by email: {apply_to}")
    elif method == "form" and apply_to:
        parts.append(f"apply via form: {apply_to}")
    return " · ".join(parts) or None


def build_notifier(settings: Settings) -> Notifier:
    """Pick the configured channel: Discord webhook if set, else Telegram."""
    from internship_engine.notify.discord import build_discord_notifier
    from internship_engine.notify.telegram import build_telegram_notifier

    if settings.discord_webhook_url:
        return build_discord_notifier(settings)
    if settings.telegram_bot_token and settings.telegram_chat_id:
        return build_telegram_notifier(settings)
    raise NotifyConfigError(
        "No notification channel configured: set DISCORD_WEBHOOK_URL "
        "(or TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID)."
    )


def _mark_notified(session: Session, alert: FreshAlert) -> None:
    job_ids = [item.job_id for item in alert.items if item.job_id is not None]
    job_ids += list(alert.duplicate_ids)
    if job_ids:
        session.execute(update(Job).where(Job.id.in_(job_ids)).values(notified_at=text("now()")))


def run_notify(
    *,
    since_minutes: int = 35,
    limit: int | None = 10,
    min_score: float | None = None,
    dry_run: bool = False,
    baseline: bool = False,
    session_factory: sessionmaker[Session] | None = None,
    notifier: Notifier | None = None,
) -> FreshAlert | None:
    """Build the fresh-roles alert and push it. Returns the alert, or ``None`` if empty.

    The selected jobs stay locked (``FOR UPDATE SKIP LOCKED``) from selection until they
    are marked delivered, in one transaction, so concurrent pollers (PC container + cloud
    runner) never alert the same job twice. A failed send rolls back: nothing is marked and
    the jobs stay eligible for the next run.

    ``baseline`` marks every matching role as notified without sending — run it once on a
    new warehouse so the existing backlog does not flood the channel.
    """
    factory = session_factory or get_session_factory()
    if baseline:
        limit = None  # LIMIT NULL = no limit in PostgreSQL
    session = factory()
    try:
        alert = build_fresh_alert(
            session,
            since_minutes=since_minutes,
            limit=limit,
            min_score=min_score,
            claim=not dry_run,
        )
        if alert is None:
            log.info("notify_no_fresh", since_minutes=since_minutes)
            return None
        if dry_run:
            log.info("notify_dry_run", count=alert.count)
            return alert
        if not baseline:
            (notifier or build_notifier(get_settings())).send_alert(alert)
        _mark_notified(session, alert)
        session.commit()
        log.info("notify_baselined" if baseline else "notify_sent", count=alert.count)
        return alert
    finally:
        session.rollback()  # no-op after commit; releases the claim after a failed send
        session.close()
