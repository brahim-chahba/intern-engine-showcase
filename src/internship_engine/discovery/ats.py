"""Employer ATS job boards: Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Personio.

Each provider documents a public job-board interface (see ``config/source_catalog.json``,
access ``public_ats``). Employers to poll are listed in ``config/employers.yaml``.

``parse_<ats>`` functions are pure mappers from one board's response to ``RawPosting``s,
keeping only internships that are not clearly out of reach (``eligibility.is_relevant``),
so the warehouse stays focused. ``fetch_board`` does the HTTP call; ``fetch_all`` loops
over the configured employers and fails soft per employer (one broken board never stops
the others). Descriptions are reduced to plain text: remote HTML is never executed.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from internship_engine.discovery.base import PartialFetch, RawPosting, SourceNotConfigured
from internship_engine.discovery.eligibility import is_relevant
from internship_engine.log import get_logger

log = get_logger(__name__)

ATS_NAMES = ("greenhouse", "lever", "ashby", "smartrecruiters", "recruitee", "personio")
_TIMEOUT = httpx.Timeout(30.0)
_HEADERS = {"User-Agent": "internship-engine/0.1 (personal internship search; link-out only)"}
_MAX_DESCRIPTION = 4000
#: SmartRecruiters boards can hold thousands of postings; its documented ``q`` filter keeps
#: each poll to a few requests. Titles are still filtered client-side.
SMARTRECRUITERS_QUERIES = ("stage", "stagiaire", "internship")
_SR_PAGES = 3
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")


def plain_text(value: str | None) -> str | None:
    """Strip tags and entities from posting HTML; ``None`` when empty."""
    if not value:
        return None
    text = _SPACE.sub(" ", _TAG.sub(" ", html.unescape(html.unescape(value)))).strip()
    return text[:_MAX_DESCRIPTION] or None


def _when(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    try:
        if isinstance(value, int | float):  # Lever: epoch milliseconds
            return datetime.fromtimestamp(value / 1000, tz=UTC)
        text = str(value).replace(" UTC", "+00:00").replace("Z", "+00:00")
        return datetime.fromisoformat(text)
    except (ValueError, OSError):
        return None


def _keep(source: str, company: str, rows: list[dict[str, Any]]) -> list[RawPosting]:
    postings: list[RawPosting] = []
    for row in rows:
        if not row.get("job_url") or not row.get("title"):
            continue
        if not is_relevant(row["title"], row.get("location"), row.get("description")):
            continue
        try:
            postings.append(RawPosting(source=source, company=company, **row))
        except ValueError as exc:  # malformed row: drop it, keep the rest
            log.warning("ats_row_invalid", source=source, company=company, error=str(exc)[:200])
    return postings


def parse_greenhouse(data: dict[str, Any], company: str) -> list[RawPosting]:
    rows = [
        {
            "job_url": j.get("absolute_url"),
            "title": j.get("title"),
            "location": (j.get("location") or {}).get("name"),
            "description": plain_text(j.get("content")),
            "posted_at": _when(j.get("first_published") or j.get("updated_at")),
        }
        for j in data.get("jobs", [])
    ]
    return _keep("greenhouse", company, rows)


def parse_lever(data: list[dict[str, Any]], company: str) -> list[RawPosting]:
    rows = []
    for j in data:
        categories = j.get("categories") or {}
        location = categories.get("location") or ""
        if j.get("country") and j["country"].casefold() not in location.casefold():
            location = f"{location}, {j['country']}".strip(", ")
        rows.append(
            {
                "job_url": j.get("hostedUrl"),
                "title": j.get("text"),
                "location": location or None,
                "description": plain_text(j.get("descriptionPlain") or j.get("description")),
                "posted_at": _when(j.get("createdAt")),
            }
        )
    return _keep("lever", company, rows)


def parse_ashby(data: dict[str, Any], company: str) -> list[RawPosting]:
    rows = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        country = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        location = ", ".join(x for x in (j.get("location"), country) if x) or None
        if j.get("isRemote"):
            location = f"{location or ''} (remote)".strip()
        rows.append(
            {
                "job_url": j.get("jobUrl"),
                "title": j.get("title"),
                "location": location,
                "description": plain_text(j.get("descriptionPlain") or j.get("descriptionHtml")),
                "posted_at": _when(j.get("publishedAt")),
            }
        )
    return _keep("ashby", company, rows)


def parse_smartrecruiters(data: dict[str, Any], company: str, slug: str) -> list[RawPosting]:
    rows = []
    for j in data.get("content", []):
        loc = j.get("location") or {}
        location = loc.get("fullLocation") or ", ".join(
            str(x) for x in (loc.get("city"), loc.get("country")) if x
        )
        if loc.get("remote"):
            location = f"{location} (remote)".strip()
        rows.append(
            {
                "job_url": f"https://jobs.smartrecruiters.com/{slug}/{j.get('id')}",
                "title": j.get("name"),
                "location": location or None,
                "posted_at": _when(j.get("releasedDate")),
            }
        )
    return _keep("smartrecruiters", company, rows)


def parse_recruitee(data: dict[str, Any], company: str) -> list[RawPosting]:
    rows = []
    for j in data.get("offers", []):
        location = j.get("location") or ", ".join(
            str(x) for x in (j.get("city"), j.get("country")) if x
        )
        if j.get("remote"):
            location = f"{location} (remote)".strip()
        rows.append(
            {
                "job_url": j.get("careers_url"),
                "title": j.get("title"),
                "location": location or None,
                "description": plain_text(j.get("description")),
                "posted_at": _when(j.get("published_at")),
            }
        )
    return _keep("recruitee", company, rows)


def parse_personio(xml_text: str, company: str, slug: str) -> list[RawPosting]:
    root = ET.fromstring(xml_text)
    rows = []
    for p in root.iter("position"):
        parts = [d.findtext("value") for d in p.iter("jobDescription")]
        rows.append(
            {
                "job_url": f"https://{slug}.jobs.personio.de/job/{p.findtext('id')}",
                "title": p.findtext("name"),
                "location": p.findtext("office"),
                "description": plain_text(" ".join(x for x in parts if x)),
                "posted_at": _when(p.findtext("createdAt")),
            }
        )
    return _keep("personio", company, rows)


def _get_json(client: httpx.Client, url: str, **params: Any) -> Any:
    response = client.get(url, params=params or None)
    response.raise_for_status()
    return response.json()


def fetch_board(ats: str, slug: str, company: str, client: httpx.Client) -> list[RawPosting]:
    """Fetch and parse one employer board (raises on HTTP/parse errors)."""
    if ats == "greenhouse":
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
        return parse_greenhouse(_get_json(client, url, content="true"), company)
    if ats == "lever":
        url = f"https://api.lever.co/v0/postings/{slug}"
        return parse_lever(_get_json(client, url, mode="json"), company)
    if ats == "ashby":
        url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
        return parse_ashby(_get_json(client, url), company)
    if ats == "recruitee":
        return parse_recruitee(
            _get_json(client, f"https://{slug}.recruitee.com/api/offers/"), company
        )
    if ats == "personio":
        response = client.get(f"https://{slug}.jobs.personio.de/xml")
        response.raise_for_status()
        return parse_personio(response.text, company, slug)
    if ats == "smartrecruiters":
        url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
        seen: dict[str, RawPosting] = {}
        for query in SMARTRECRUITERS_QUERIES:
            for page in range(_SR_PAGES):
                data = _get_json(client, url, q=query, limit=100, offset=page * 100)
                for posting in parse_smartrecruiters(data, company, slug):
                    seen.setdefault(posting.job_url, posting)
                if (page + 1) * 100 >= int(data.get("totalFound", 0)):
                    break
        return list(seen.values())
    raise ValueError(f"unknown ATS {ats!r}")


#: (slug, display name) pairs per ATS — built from config/employers.yaml.
Boards = list[tuple[str, str]]


def fetch_all(ats: str, boards: Boards, *, client: httpx.Client | None = None) -> list[RawPosting]:
    """All relevant internships from every configured board of one ATS.

    Fails soft per board. Raises ``SourceNotConfigured`` with no boards, ``RuntimeError`` if
    *every* board failed (e.g. the network is down) and ``PartialFetch`` if only some did,
    so ingest never mistakes an outage for "no internships".
    """
    if not boards:
        raise SourceNotConfigured(f"no {ats} boards configured")
    http = client or httpx.Client(timeout=_TIMEOUT, headers=_HEADERS, follow_redirects=True)
    postings: list[RawPosting] = []
    failures = 0
    try:
        for slug, company in boards:
            try:
                postings.extend(fetch_board(ats, slug, company, http))
            except Exception as exc:  # one employer's board must not stop the others
                failures += 1
                log.warning("ats_board_failed", ats=ats, board=slug, error=str(exc)[:200])
    finally:
        if client is None:
            http.close()
    if failures == len(boards):
        raise RuntimeError(f"all {failures} {ats} board(s) failed")
    if failures:
        raise PartialFetch(f"{failures} of {len(boards)} {ats} board(s) failed", postings)
    return postings


def fetcher_for(ats: str, boards: Boards) -> Callable[[list[str], list[str]], list[RawPosting]]:
    """Adapt to the ingest registry's ``(terms, geos) -> postings`` signature."""
    return lambda terms, geos: fetch_all(ats, boards)
