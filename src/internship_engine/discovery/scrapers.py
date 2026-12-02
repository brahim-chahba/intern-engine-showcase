"""HTML scrapers for portals without a feed or API (user opt-in: ``allow_scrapers``).

Each ``parse_*`` is a pure HTML -> ``RawPosting`` step tested on saved fixtures; each
``fetch_*`` does a few polite GETs (honest User-Agent, timeout, capped retries on
transport errors only). They never log in and never work around a block: a 403 or a
bot-challenge page fails the source, and the run carries on (law #5).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import datetime
from html import unescape
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from internship_engine.discovery.base import RawPosting
from internship_engine.discovery.eligibility import is_relevant

_TIMEOUT = httpx.Timeout(20.0)
_UA = "Mozilla/5.0 (internship-engine; personal internship search)"
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")

#: Short French queries for search-based portals: a handful of requests per cycle.
QUERIES_FR = ("stage data", "stage intelligence artificielle", "stage développeur",
              "stage informatique")  # fmt: skip


def _text(fragment: str) -> str:
    return _WS.sub(" ", unescape(_TAG.sub(" ", fragment))).strip()


def _date(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def _keep(postings: list[RawPosting]) -> list[RawPosting]:
    """Tech internships not clearly out of reach, one per URL."""
    seen: set[str] = set()
    out = []
    for p in postings:
        if p.job_url not in seen and is_relevant(p.title, p.location, p.description):
            seen.add(p.job_url)
            out.append(p)
    return out


@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, max=8),
    retry=retry_if_exception_type(httpx.TransportError),
)
def _get(client: httpx.Client, url: str, params: dict[str, str] | None = None) -> str:
    response = client.get(url, params=params)
    response.raise_for_status()
    if re.search(r"cf-chl|Just a moment\.\.\.|captcha", response.text[:20000], re.I):
        raise ValueError(f"{url}: bot-challenge page (not bypassed)")
    return response.text


def _client(client: httpx.Client | None) -> httpx.Client:
    return client or httpx.Client(
        timeout=_TIMEOUT, follow_redirects=True, headers={"User-Agent": _UA}
    )


# --- Stagiaires.ma: schema.org JobPosting JSON-LD on the listing page ----------------
STAGIAIRES_URL = "https://www.stagiaires.ma/stage-emploi-maroc"


def _job_postings(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, list):
        for item in node:
            yield from _job_postings(item)
    elif isinstance(node, dict):
        if node.get("@type") == "JobPosting":
            yield node
        for key in ("@graph", "itemListElement", "item"):
            if key in node:
                yield from _job_postings(node[key])


def parse_stagiairesma(html: str) -> list[RawPosting]:
    postings = []
    for block in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html, re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for job in _job_postings(data):
            if not job.get("title") or not job.get("url"):
                continue
            org = job.get("hiringOrganization") or {}
            place = job.get("jobLocation") or {}
            place = place[0] if isinstance(place, list) and place else place
            address = place.get("address", {}) if isinstance(place, dict) else {}
            city = address.get("addressLocality") if isinstance(address, dict) else None
            postings.append(
                RawPosting(
                    source="stagiairesma",
                    job_url=str(job["url"]),
                    title=unescape(str(job["title"])).strip(),
                    company=org.get("name") if isinstance(org, dict) else None,
                    location=f"{city}, Maroc" if city else "Maroc",
                    description=_text(str(job.get("description") or "")) or None,
                    posted_at=_date(job.get("datePosted")),
                )
            )
    return _keep(postings)


def fetch_stagiairesma(client: httpx.Client | None = None) -> list[RawPosting]:
    with _client(client) as http:
        return parse_stagiairesma(_get(http, STAGIAIRES_URL))


# --- Stage.ma: server-rendered cards on /offres-stage ---------------------------------
STAGEMA_BASE = "https://stage.ma"
_STAGEMA_CARD = re.compile(
    r'href="(?P<href>/offres-stage/\d+-[^"]+)">(?P<title>[^<]+)</a></h3>'
    r"(?P<rest>.*?)</article>",
    re.S,
)
_STAGEMA_COMPANY = re.compile(r'href="/entreprises/[^"]+">([^<]+)</a>')
_STAGEMA_CITY = re.compile(r"lucide-map-pin.*?</svg>([^<]+)</span>", re.S)


def parse_stagema(html: str) -> list[RawPosting]:
    postings = []
    for m in _STAGEMA_CARD.finditer(html):
        rest = m.group("rest")
        company = _STAGEMA_COMPANY.search(rest)
        city = _STAGEMA_CITY.search(rest)
        town = _text(city.group(1)) if city else ""
        postings.append(
            RawPosting(
                source="stagema",
                job_url=STAGEMA_BASE + m.group("href"),
                title=_text(m.group("title")),
                company=_text(company.group(1)) if company else None,
                location=f"{town}, Maroc" if town else "Maroc",
            )
        )
    return _keep(postings)


def fetch_stagema(client: httpx.Client | None = None) -> list[RawPosting]:
    with _client(client) as http:
        return parse_stagema(_get(http, STAGEMA_BASE + "/offres-stage"))


# --- HelloWork: search results (contract = Stage) --------------------------------------
HELLOWORK_BASE = "https://www.hellowork.com"
_HELLOWORK_CARD = re.compile(
    r'href="(?P<href>/fr-fr/emplois/\d+\.html)"[^>]*data-cy="offerTitle"[^>]*>\s*<h3[^>]*>'
    r"\s*<span[^>]*>(?P<title>[^<]+)</span>\s*<span[^>]*>(?P<company>[^<]*)</span>"
    r'(?P<rest>.*?)data-cy="contractCard"',
    re.S,
)
_HELLOWORK_CITY = re.compile(r'data-cy="localisationCard"\s*>([^<]+)<')


def parse_hellowork(html: str) -> list[RawPosting]:
    postings = []
    for m in _HELLOWORK_CARD.finditer(html):
        city = _HELLOWORK_CITY.search(m.group("rest"))
        town = _text(city.group(1)) if city else ""
        postings.append(
            RawPosting(
                source="hellowork",
                job_url=HELLOWORK_BASE + m.group("href"),
                title=_text(m.group("title")),
                company=_text(m.group("company")) or None,
                location=f"{town}, France" if town else "France",
            )
        )
    return _keep(postings)


def fetch_hellowork(client: httpx.Client | None = None) -> list[RawPosting]:
    postings: list[RawPosting] = []
    with _client(client) as http:
        for query in QUERIES_FR:
            html = _get(
                http, HELLOWORK_BASE + "/fr-fr/emploi/recherche.html", {"k": query, "c": "Stage"}
            )
            postings.extend(parse_hellowork(html))
    return _keep(postings)
