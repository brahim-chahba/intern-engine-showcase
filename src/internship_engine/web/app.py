"""FastAPI app for the read-only control panel.

Reads the same warehouse views the digest renders and serves one responsive page. The
session factory is injectable (like
:func:`internship_engine.digest.morning_digest.build_digest`) so
tests run against a fixture database without touching process-wide state.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import Row, text
from sqlalchemy.orm import Session, sessionmaker

from internship_engine.config import get_config
from internship_engine.warehouse.db import get_session_factory
from internship_engine.warehouse.models import SCHEMA

TEMPLATES_DIR = Path(__file__).parent / "templates"

# A listing counts as "just in" if the engine first saw it within this window.
# This is the honest version of the user's "first hour" goal: board posted_at is
# day-resolution, so first_seen (when we discovered it) is the only minute-accurate
# signal. Catching the true 1h-of-posting window depends on how often you scrape.
FRESH_MINUTES = 60

SORT_MODES = {"newest", "fit"}


def _rows(session: Session, sql: str, **params: object) -> Sequence[Row[Any]]:
    return session.execute(text(sql), params).all()


def _score_band(score: float) -> str:
    """Map a 0-100 match score to a CSS band class (high / mid / low)."""
    if score >= 80:
        return "high"
    if score >= 60:
        return "mid"
    return "low"


def _fmt_dt(value: Any) -> str:
    """Render a timestamp as a short, human date-time, or '—' when absent."""
    if value is None:
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return str(value)


def _rel_age(value: Any, now: datetime, *, day_resolution: bool = False) -> str:
    """Human relative age. ``day_resolution`` for board posted_at (date-only)."""
    if not isinstance(value, datetime):
        return "—"
    if day_resolution:
        days = (now.date() - value.date()).days
        if days <= 0:
            return "today"
        if days == 1:
            return "yesterday"
        if days < 30:
            return f"{days}d ago"
        return value.strftime("%b %d")
    secs = (now - value).total_seconds()
    if secs < 90:
        return "just now"
    if secs < 3600:
        return f"{int(secs // 60)}m ago"
    if secs < 86400:
        return f"{int(secs // 3600)}h ago"
    return f"{int(secs // 86400)}d ago"


def _gather(session: Session, *, sort: str = "newest") -> dict[str, Any]:
    """Pull every dashboard section from the views into plain, template-ready dicts.

    ``sort`` controls the shortlist order: ``newest`` ranks by recency (posted date,
    then discovery time), ``fit`` by match score. Both stay inside the score-filtered
    shortlist, so "newest" surfaces the freshest *high-fit* roles, never raw noise.
    """
    config = get_config()
    now = datetime.now(UTC)
    min_score = config.app.matching.min_score_to_surface
    limit = config.app.matching.shortlist_size

    order_by = (
        "COALESCE(posted_at, first_seen) DESC, first_seen DESC"
        if sort == "newest"
        else "match_score DESC, last_seen DESC"
    )
    shortlist_rows = _rows(
        session,
        f"SELECT match_score, title, company, city, is_remote, category, job_url, status, "
        f"posted_at, first_seen FROM {SCHEMA}.vw_daily_shortlist WHERE match_score >= :min "
        f"ORDER BY {order_by} LIMIT :lim",
        min=min_score,
        lim=limit,
    )
    referrer_rows = _rows(
        session,
        f"SELECT full_name, current_company, referral_score, suggested_ask, is_alumni "
        f"FROM {SCHEMA}.vw_top_referrers LIMIT 10",
    )
    application_rows = _rows(
        session,
        f"SELECT title, company, status, next_action_at, notes "
        f"FROM {SCHEMA}.vw_active_applications LIMIT 25",
    )
    run_rows = _rows(
        session,
        f"SELECT started_at, finished_at, jobs_scraped, jobs_new, status, error "
        f"FROM {SCHEMA}.vw_run_health LIMIT 6",
    )

    shortlist = [
        {
            "score": float(r.match_score),
            "band": _score_band(float(r.match_score)),
            "title": r.title,
            "company": r.company or "?",
            "where": "remote" if r.is_remote else (r.city or "?"),
            "category": r.category or "",
            "url": r.job_url,
            "status": r.status,
            "posted_age": _rel_age(r.posted_at, now, day_resolution=True),
            "seen_age": _rel_age(r.first_seen, now),
            "fresh": (
                isinstance(r.first_seen, datetime)
                and (now - r.first_seen).total_seconds() <= FRESH_MINUTES * 60
            ),
        }
        for r in shortlist_rows
    ]
    referrers = [
        {
            "name": r.full_name,
            "company": r.current_company or "?",
            "score": float(r.referral_score) if r.referral_score is not None else None,
            "ask": r.suggested_ask or "",
            "is_alumni": bool(r.is_alumni),
        }
        for r in referrer_rows
    ]
    applications = [
        {
            "title": r.title,
            "company": r.company or "?",
            "status": r.status,
            "next_action": _fmt_dt(r.next_action_at),
            "notes": r.notes or "",
        }
        for r in application_rows
    ]
    runs = [
        {
            "started": _fmt_dt(r.started_at),
            "jobs_scraped": r.jobs_scraped,
            "jobs_new": r.jobs_new,
            "status": r.status,
            "error": r.error,
        }
        for r in run_rows
    ]

    fresh_count = sum(1 for j in shortlist if j["fresh"])
    last_run = runs[0] if runs else None
    return {
        "today": now.date().isoformat(),
        "sort": sort,
        "fresh_minutes": FRESH_MINUTES,
        "fresh_count": fresh_count,
        "min_score": min_score,
        "shortlist_size": limit,
        "shortlist": shortlist,
        "referrers": referrers,
        "applications": applications,
        "runs": runs,
        "last_run": last_run,
    }


def create_app(*, session_factory: sessionmaker[Session] | None = None) -> FastAPI:
    """Build the control-panel app. Pass ``session_factory`` in tests."""
    app = FastAPI(title="Internship Engine", docs_url=None, redoc_url=None)
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request, sort: str = "newest") -> HTMLResponse:
        mode = sort if sort in SORT_MODES else "newest"
        factory = session_factory or get_session_factory()
        session = factory()
        try:
            context = _gather(session, sort=mode)
        finally:
            session.close()
        return templates.TemplateResponse(request, "dashboard.html", context)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app
