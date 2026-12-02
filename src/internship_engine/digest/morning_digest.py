"""Build the daily digest from shortlist, referrer, and application views."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from internship_engine.config import get_config
from internship_engine.warehouse.db import get_session_factory
from internship_engine.warehouse.models import SCHEMA


def _rows(session: Session, sql: str, **params: object) -> Sequence[Any]:
    return session.execute(text(sql), params).all()


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return "_None._\n"
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines.extend("| " + " | ".join(cell for cell in row) + " |" for row in rows)
    return "\n".join(lines) + "\n"


def build_digest(
    output: Path | None = None,
    *,
    session_factory: sessionmaker[Session] | None = None,
    now: datetime | None = None,
) -> str:
    """Render today's digest to Markdown (and write it to ``output`` if given)."""
    config = get_config()
    now = now or datetime.now(UTC)
    factory = session_factory or get_session_factory()
    min_score = config.app.matching.min_score_to_surface
    limit = config.app.matching.shortlist_size

    session = factory()
    try:
        shortlist = _rows(
            session,
            f"SELECT match_score, title, company, city, is_remote FROM {SCHEMA}.vw_daily_shortlist "
            "WHERE match_score >= :min ORDER BY match_score DESC LIMIT :lim",
            min=min_score,
            lim=limit,
        )
        referrers = _rows(
            session,
            f"SELECT full_name, current_company, referral_score, suggested_ask "
            f"FROM {SCHEMA}.vw_top_referrers LIMIT 10",
        )
        applications = _rows(
            session,
            f"SELECT title, company, status, next_action_at FROM {SCHEMA}.vw_active_applications "
            "LIMIT 25",
        )
    finally:
        session.close()

    parts = [
        f"# Internship Engine — Digest {now.date().isoformat()}",
        "",
        f"## Today's shortlist (top {limit}, score >= {min_score})",
        _table(
            ["Score", "Title", "Company", "Where"],
            [
                [
                    f"{float(r[0]):.1f}",
                    str(r[1]),
                    str(r[2] or "?"),
                    "remote" if r[4] else str(r[3] or "?"),
                ]
                for r in shortlist
            ],
        ),
        "## Suggested referrers",
        _table(
            ["Name", "Company", "Score", "Ask"],
            [
                [str(r[0]), str(r[1] or "?"), f"{float(r[2]):.1f}", str(r[3] or "")]
                for r in referrers
            ],
        ),
        "## Active applications",
        _table(
            ["Title", "Company", "Status", "Next action"],
            [[str(r[0]), str(r[1] or "?"), str(r[2]), str(r[3] or "-")] for r in applications],
        ),
    ]
    markdown = "\n".join(parts)

    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(markdown, encoding="utf-8")
    return markdown


_COUNTRY_NAMES = {
    "MA": "Morocco",
    "FR": "France",
    "NL": "Netherlands",
    "CH": "Switzerland",
    "BE": "Belgium",
    "LU": "Luxembourg",
    "DE": "Germany",
    "ES": "Spain",
    "REMOTE": "Remote",
}


def _sections(rows: Sequence[Any], priority: list[str]) -> list[tuple[str, list[Any]]]:
    """Priority countries first (each its own section), then other places, then unknown."""
    out = []
    for code in priority:
        name = _COUNTRY_NAMES.get(code, code)
        note = "eligible" if code == "MA" else "convention de stage + visa"
        out.append((f"{name} — {note}", [r for r in rows if r[8] == code]))
    others = [r for r in rows if r[8] not in priority and r[0] != "unknown"]
    out.append(("Other Europe / remote — convention de stage + visa", others))
    out.append(("Location unclear — check the posting", [r for r in rows if r[0] == "unknown"]))
    return out


def _key(text: object) -> str:
    return re.sub(r"[^0-9a-z]+", " ", str(text or "").casefold()).strip()


def _dedupe(rows: Sequence[Any]) -> list[Any]:
    """One row per company + title (rows arrive best-scored first): aggregators such as
    1jeune1solution, Adzuna or Jooble re-list offers that also come from the employer."""
    seen: set[tuple[str, str]] = set()
    out = []
    for r in rows:
        key = (_key(r[3]), _key(r[2]))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def _cell(value: object) -> str:
    return str(value or "?").replace("|", "/").replace("\n", " ").strip()


def build_openings(
    output: Path | None = None,
    *,
    min_score: float = 0.0,
    session_factory: sessionmaker[Session] | None = None,
    now: datetime | None = None,
) -> tuple[str, int]:
    """Every open, classified internship that is not ineligible, best first, as Markdown.

    Unlike alerts (new postings only), this lists everything currently open, whether or not
    it was alerted, so nothing marked as "seen" at a baseline is lost. Returns the Markdown
    and the number of rows.
    """
    now = now or datetime.now(UTC)
    factory = session_factory or get_session_factory()
    session = factory()
    try:
        rows = _rows(
            session,
            f"SELECT eligibility, match_score, title, company, location, internship_type, "
            f"cv_variant, job_url, country FROM {SCHEMA}.jobs "
            "WHERE status IN ('new', 'shortlisted') AND match_score >= :min "
            "AND eligibility IN ('eligible', 'possibly_eligible', 'unknown') "
            "ORDER BY match_score DESC",
            min=min_score,
        )
    finally:
        session.close()
    rows = _dedupe(rows)

    parts = [
        f"# Open internships — {now.date().isoformat()}",
        "",
        f"{len(rows)} tech internships from the employer boards and APIs, best match first. "
        "`CV` is the variant to apply with.",
        "",
    ]
    for heading, section in _sections(rows, get_config().app.geographies.priority_countries):
        parts += [
            f"## {heading} ({len(section)})",
            _table(
                ["Score", "Role", "Company", "Where", "Type", "CV", "Link"],
                [
                    [
                        f"{float(r[1]):.0f}",
                        _cell(r[2]),
                        _cell(r[3]),
                        _cell(r[4])[:40],
                        "PFE" if r[5] == "pfe" else "internship",
                        _cell(r[6]),
                        f"[apply]({r[7]})",
                    ]
                    for r in section
                ],
            ),
        ]
    markdown = "\n".join(parts)
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(markdown, encoding="utf-8")
    return markdown, len(rows)
