"""Public GitHub internship list → ``RawPosting``s (ToS-clean, no scraping).

Source: SimplifyJobs/Summer2027-Internships — a public community list of US tech
internships (SE / data / AI-ML / quant), refreshed periodically and explicitly meant to
be consumed via its raw ``listings.json``. This is the compliant alternative to scraping
aggregators like intern-list.com / jobright.ai (which violate ToS).

``parse_listings`` is the pure mapper (tested on a saved fixture — no live call, CLAUDE.md
§4/§7); ``fetch`` is the live wrapper (one httpx GET, fails soft on any error — law #5).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from internship_engine.discovery.base import RawPosting
from internship_engine.log import get_logger

log = get_logger(__name__)

LISTINGS_URL = (
    "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/"
    ".github/scripts/listings.json"
)
_TIMEOUT = httpx.Timeout(30.0)

# Keep the warehouse focused on the candidate's clusters; matching scores the rest.
_RELEVANT = (
    "engineer",
    "developer",
    "software",
    "data",
    "machine learning",
    " ml ",
    " ai ",
    "artificial intelligence",
    "backend",
    "full stack",
    "fullstack",
    "deep learning",
    "nlp",
)


def _is_relevant(title: str) -> bool:
    padded = f" {title.casefold()} "
    return any(keyword in padded for keyword in _RELEVANT)


def parse_listings(
    data: list[dict[str, Any]], *, relevant_only: bool = True, remote_only: bool = False
) -> list[RawPosting]:
    """Map active+visible listing dicts to ``RawPosting``s, dropping the rest."""
    postings: list[RawPosting] = []
    for entry in data:
        if not entry.get("active") or not entry.get("is_visible", True):
            continue
        url = entry.get("url")
        title = entry.get("title")
        if not url or not title:
            continue
        if relevant_only and not _is_relevant(str(title)):
            continue
        locations = entry.get("locations")
        location = (
            ", ".join(str(x) for x in locations) if isinstance(locations, list) else None
        ) or None
        if remote_only and "remote" not in (location or "").casefold():
            continue
        ts = entry.get("date_posted")
        posted = (
            datetime.fromtimestamp(int(ts), tz=UTC) if isinstance(ts, int | float) and ts else None
        )
        postings.append(
            RawPosting(
                source="github",
                job_url=str(url),
                title=str(title),
                company=entry.get("company_name"),
                location=location,
                posted_at=posted,
            )
        )
    return postings


def fetch(
    terms: list[str], geos: list[str], *, client: httpx.Client | None = None
) -> list[RawPosting]:
    """Fetch the public listings JSON and map it. Fails soft (returns [] on any error)."""
    http = client or httpx.Client(timeout=_TIMEOUT, follow_redirects=True)
    try:
        response = http.get(LISTINGS_URL)
        response.raise_for_status()
        data = response.json()
    except Exception as exc:  # network/parse error must not abort the run (law #5)
        log.warning("github_internships_failed", error=str(exc)[:200])
        return []
    if not isinstance(data, list):
        return []
    # US on-site internships need US work authorization; only remote ones are actionable
    # for a candidate based in Morocco.
    return parse_listings(data, remote_only=True)
