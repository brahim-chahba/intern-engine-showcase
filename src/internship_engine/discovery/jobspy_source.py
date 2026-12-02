"""Indeed / Glassdoor postings via the ``jobspy`` library.

LinkedIn runs through jobspy's public guest job search only (no login, no account),
by the user's decision of 2026-11-29; it stays off unless ``allow_scrapers`` is on.

``records_to_postings`` is the pure mapping from jobspy's row dicts to validated
``RawPosting``s — that's what unit tests exercise (saved fixture records, no live
calls). ``fetch`` is the live wrapper: it lazily imports jobspy (the ``scrape``
extra), queries one term at a time, and fails soft per term (one blocked board must
not abort the others — law #5).
"""

from __future__ import annotations

import math
import re
import time
from datetime import datetime
from decimal import Decimal
from typing import Any

from internship_engine.config import SearchRegion
from internship_engine.discovery.base import RawPosting
from internship_engine.discovery.eligibility import internship_kind, is_relevant
from internship_engine.log import get_logger

log = get_logger(__name__)

#: jobspy site names we support, mapped from config source names.
SITES = ("indeed", "glassdoor", "linkedin")

#: A few broad queries per region keep each hourly run to a few dozen calls.
TERMS = ("internship data AI", "internship software engineer", "stage informatique")

#: Wall-clock cap per site per run. The full poll cycle holds the lock that the 5-minute
#: cycle needs, so a throttled board must not stretch it (LinkedIn 429s + Indeed DNS
#: retries once held it for 8 hours).
BUDGET_SECONDS = 300.0
#: Errors that mean "this board is blocking us / unreachable now": stop the site for this
#: run instead of retrying every region x term.
_GIVE_UP = re.compile(
    r"429|NameResolution|Failed to resolve|Max retries|Connection aborted|timed? ?out",
    re.I,
)


def _clean(value: Any) -> Any:
    """jobspy uses pandas — NaN means missing."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def _to_decimal(value: Any) -> Decimal | None:
    value = _clean(value)
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except ArithmeticError:
        return None


def _to_datetime(value: Any) -> datetime | None:
    value = _clean(value)
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def records_to_postings(records: list[dict[str, Any]], *, source: str) -> list[RawPosting]:
    """Map jobspy row dicts to validated ``RawPosting``s, dropping malformed rows."""
    postings: list[RawPosting] = []
    for record in records:
        url = _clean(record.get("job_url"))
        title = _clean(record.get("title"))
        if not url or not title:
            log.warning("jobspy_row_dropped", reason="missing url/title", source=source)
            continue
        postings.append(
            RawPosting(
                source=str(_clean(record.get("site")) or source),
                job_url=str(url),
                title=str(title),
                company=_clean(record.get("company")),
                location=_clean(record.get("location")),
                description=_clean(record.get("description")),
                posted_at=_to_datetime(record.get("date_posted")),
                salary_min=_to_decimal(record.get("min_amount")),
                salary_max=_to_decimal(record.get("max_amount")),
                currency=_clean(record.get("currency")),
            )
        )
    return postings


def fetch(
    terms: list[str],
    regions: list[SearchRegion],
    *,
    site: str,
    results_wanted: int = 30,
    hours_old: int = 720,
    budget_seconds: float = BUDGET_SECONDS,
    clock: Any = time.monotonic,
) -> list[RawPosting]:
    """Live fetch from one jobspy site across each region and term. Fails soft per call.

    Each (region, term) is wrapped: one blocked board, blocked region, or bad term must
    not abort the rest (law #5). Regions carry the jobspy ``country_indeed`` and the
    ``is_remote`` flag, so Morocco + remote-US + remote-worldwide are all covered.
    """
    try:
        from jobspy import scrape_jobs
    except ImportError as exc:
        raise RuntimeError(
            "python-jobspy is not installed. Run: pip install -e '.[scrape]'"
        ) from exc

    postings: list[RawPosting] = []
    deadline = clock() + budget_seconds
    calls = [(region, term) for region in regions for term in terms]
    for done, (region, term) in enumerate(calls):
        if clock() > deadline:
            log.warning("jobspy_budget_exhausted", site=site, skipped=len(calls) - done)
            break
        try:
            frame = scrape_jobs(
                site_name=[site],
                search_term=term,
                location=region.location,
                results_wanted=results_wanted,
                hours_old=hours_old,
                country_indeed=region.country_indeed,
                is_remote=region.is_remote,
            )
            records = frame.to_dict("records") if frame is not None else []
            postings.extend(
                p
                for p in records_to_postings(records, source=site)
                # broad boards: keep only postings that say they are internships
                if internship_kind(p.title, p.description)
                and is_relevant(p.title, p.location, p.description)
            )
        except Exception as exc:  # one term/region failing never aborts the rest...
            log.warning(
                "jobspy_term_failed",
                site=site,
                region=region.location,
                term=term,
                error=str(exc)[:200],
            )
            if _GIVE_UP.search(str(exc)):  # ...but a block/outage stops this site now
                log.warning("jobspy_site_gave_up", site=site, skipped=len(calls) - done - 1)
                break
    return postings
