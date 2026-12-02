"""ReKrute source (Morocco) — parses the public search-results HTML.

``parse_listing`` is the pure HTML→``RawPosting`` step, unit tested against a saved
fixture (never a live call). ``fetch`` does the live GET with timeout + retries and
fails soft: ReKrute markup changes must break loudly in logs, never the run
(SPECIFICATION.md §10 names this exact risk).
"""

from __future__ import annotations

import re
from html import unescape

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from internship_engine.discovery.base import RawPosting
from internship_engine.discovery.eligibility import is_relevant
from internship_engine.log import get_logger

log = get_logger(__name__)

BASE_URL = "https://www.rekrute.com"
SEARCH_URL = BASE_URL + "/offres.html"
_TIMEOUT = httpx.Timeout(20.0)

# <a class='titreJob' href="/offre-...">Title | Location</a> — ReKrute mixes quote
# styles, so accept either around both attributes.
_JOB_LINK_RE = re.compile(
    r"<a[^>]*class=[\"'][^\"']*titreJob[^\"']*[\"'][^>]*href=[\"'](?P<href>[^\"']+)[\"']"
    r"[^>]*>(?P<title>.*?)</a>",
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")


def _clean_text(html_fragment: str) -> str:
    return unescape(_TAG_RE.sub(" ", html_fragment)).replace("\xa0", " ").strip()


def parse_listing(html: str) -> list[RawPosting]:
    """Extract postings from a ReKrute search-results page."""
    postings: list[RawPosting] = []
    seen: set[str] = set()
    for match in _JOB_LINK_RE.finditer(html):
        href = match.group("href").strip()
        url = href if href.startswith("http") else BASE_URL + href
        if url in seen:
            continue
        seen.add(url)
        text = _clean_text(match.group("title"))
        if not text:
            log.warning("rekrute_link_dropped", reason="empty title", url=url)
            continue
        # Titles look like "Stage Développeur Java | Casablanca (Maroc)" — the
        # location follows the pipe.
        title, location = text, None
        if "|" in text:
            head, _, tail = text.partition("|")
            title = head.strip()
            location = tail.strip() or None
        elif " - " in title:
            head, _, tail = title.rpartition(" - ")
            if head and len(tail) < 40:
                title, location = head.strip(), tail.strip()
        postings.append(RawPosting(source="rekrute", job_url=url, title=title, location=location))
    return postings


@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, max=8),
    retry=retry_if_exception_type(httpx.TransportError),
)
def _get(client: httpx.Client, term: str) -> str:
    response = client.get(
        SEARCH_URL,
        params={"s": "1", "p": "1", "keywordSearch": term},
        headers={"User-Agent": "Mozilla/5.0 (internship-engine; personal job search)"},
    )
    response.raise_for_status()
    return response.text


def fetch(terms: list[str], geos: list[str]) -> list[RawPosting]:
    """Live fetch from ReKrute for each term. Fails soft per term."""
    postings: list[RawPosting] = []
    with httpx.Client(timeout=_TIMEOUT, follow_redirects=True) as client:
        for term in terms:
            try:
                # its keyword search returns every kind of job: keep tech internships only
                postings.extend(
                    p
                    for p in parse_listing(_get(client, term))
                    if is_relevant(p.title, p.location, p.description)
                )
            except Exception as exc:  # markup/outage must not abort the run
                log.warning("rekrute_term_failed", term=term, error=str(exc)[:200])
    return postings
