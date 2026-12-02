"""Welcome to the Jungle source — public Algolia search API (no login, ToS-friendly).

``hits_to_postings`` is the pure mapping from Algolia hits to ``RawPosting``s (unit
tested on a saved fixture). ``fetch`` does the live query with explicit timeouts +
capped retries and fails soft (HTML/API changes break loudly in logs, never the run —
law #5 / SPECIFICATION.md §10).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from internship_engine.discovery.base import RawPosting
from internship_engine.log import get_logger

log = get_logger(__name__)

# WTTJ's client-side (public, search-only) Algolia credentials.
ALGOLIA_APP_ID = "CSEKHVMS53"
ALGOLIA_API_KEY = "02f0d440abd99cdb6e0ea7af096a00b4"
ALGOLIA_URL = (
    f"https://{ALGOLIA_APP_ID.lower()}-dsn.algolia.net/1/indexes/wttj_jobs_production/query"
)
_TIMEOUT = httpx.Timeout(20.0)
JOB_URL_TEMPLATE = "https://www.welcometothejungle.com/en/companies/{org}/jobs/{slug}"


def _hit_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def hits_to_postings(hits: list[dict[str, Any]]) -> list[RawPosting]:
    """Map Algolia hits to validated ``RawPosting``s, dropping malformed hits."""
    postings: list[RawPosting] = []
    for hit in hits:
        title = hit.get("name")
        slug = hit.get("slug")
        organization = hit.get("organization") or {}
        org_slug = organization.get("slug")
        if not title or not slug or not org_slug:
            log.warning("wttj_hit_dropped", reason="missing name/slug/org")
            continue
        offices = hit.get("offices") or []
        office = offices[0] if offices else {}
        city = office.get("city")
        country = office.get("country")
        location = ", ".join(part for part in (city, country) if part) or None
        remote = str(hit.get("remote") or "")
        description = hit.get("profile") or None
        if remote and remote.lower() in ("fulltime", "punctual", "partial"):
            description = f"Remote: {remote}. {description or ''}".strip()
        postings.append(
            RawPosting(
                source="wttj",
                job_url=JOB_URL_TEMPLATE.format(org=org_slug, slug=slug),
                title=str(title),
                company=organization.get("name"),
                location=location,
                description=description,
                posted_at=_hit_datetime(hit.get("published_at")),
            )
        )
    return postings


@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, max=8),
    retry=retry_if_exception_type(httpx.TransportError),
)
def _query(client: httpx.Client, term: str, hits_per_page: int) -> list[dict[str, Any]]:
    response = client.post(
        ALGOLIA_URL,
        headers={
            "X-Algolia-Application-Id": ALGOLIA_APP_ID,
            "X-Algolia-API-Key": ALGOLIA_API_KEY,
        },
        json={"query": term, "hitsPerPage": hits_per_page},
    )
    response.raise_for_status()
    hits = response.json().get("hits", [])
    return list(hits) if isinstance(hits, list) else []


def fetch(terms: list[str], geos: list[str], *, results_wanted: int = 30) -> list[RawPosting]:
    """Live fetch from WTTJ for each term. Fails soft per term."""
    postings: list[RawPosting] = []
    with httpx.Client(timeout=_TIMEOUT) as client:
        for term in terms:
            try:
                postings.extend(hits_to_postings(_query(client, term, results_wanted)))
            except Exception as exc:  # API change/outage must not abort the run
                log.warning("wttj_term_failed", term=term, error=str(exc)[:200])
    return postings
