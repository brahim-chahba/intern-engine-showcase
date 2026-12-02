"""Published RSS feeds (registry access ``rss``): Moroccan internship sources.

Only feeds a site publishes for syndication are read: nothing else on the site is fetched
(article pages of Dreamjob.ma, for instance, block automated clients and stay link-out).

* ``campaign`` feeds (Dreamjob.ma stage/PFE) carry employer recruitment campaigns: one post
  may list several roles across domains, and applying is often by **email** or a **form**.
  A post is kept when it is an internship and mentions a tech role anywhere in it.
* plain feeds (Jobsquare.ma) carry one job per item, ``"Title - details | City"``.

``application_method`` is ``email`` / ``form`` when the post shows an address or a form
link, otherwise ``external_url`` (the post itself).
"""

from __future__ import annotations

import email.utils
import html
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import httpx

from internship_engine.config import RssFeed
from internship_engine.discovery.ats import plain_text
from internship_engine.discovery.base import RawPosting
from internship_engine.discovery.eligibility import (
    INELIGIBLE,
    country_of,
    eligibility_of,
    internship_kind,
    is_relevant,
    mentions_tech,
)
from internship_engine.log import get_logger

log = get_logger(__name__)

_TIMEOUT = httpx.Timeout(30.0)
_HEADERS = {"User-Agent": "internship-engine/0.1 (personal internship search; feed reader)"}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_FORM = re.compile(
    r"https?://(?:forms\.gle|docs\.google\.com/forms|[\w-]+\.typeform\.com|tally\.so|"
    r"form\.jotform\.com|forms\.office\.com)[^\s\"'<>]*",
    re.I,
)
_DC_CREATOR = "{http://purl.org/dc/elements/1.1/}creator"
_DOT_CITY = re.compile(r"^\s*([^·]{2,60}?)\s+·\s+")
_COMPANY = re.compile(
    r"^\s*(.{2,70}?)\s+(?:recrute|lance|renforce|embauche|ouvre|propose|cherche|recherche|"
    r"sera présent|annonce)\b",
    re.I,
)
_MA_CITIES = re.compile(
    r"\b(Casablanca|Rabat|Tanger|Tangier|Marrakech|Agadir|Fès|Fes|Meknès|Meknes|Kénitra|"
    r"Kenitra|Oujda|Tétouan|Tetouan|Mohammedia|El Jadida|Benguerir|Berrechid|Settat|Salé|"
    r"Laâyoune|Nador)\b",
    re.I,
)


def application(text: str | None, link: str) -> tuple[str, str | None]:
    """``(method, apply_to)`` — email or form when the post shows one, else the link."""
    raw = text or ""
    if form := _FORM.search(raw):
        return "form", form.group(0)
    if mail := _EMAIL.search(raw):
        return "email", mail.group(0)
    return "external_url", None


def _date(value: str | None) -> datetime | None:
    try:
        return email.utils.parsedate_to_datetime(value) if value else None
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class _Item:
    title: str
    link: str
    posted_at: datetime | None
    raw: str  # description as published (may hold an email or form link)
    description: str | None
    categories: str
    creator: str | None  # dc:creator — the employer on Stage.fr


def _items(xml_text: str) -> list[_Item]:
    channel = ET.fromstring(xml_text).find("channel")
    return [
        _Item(
            title=html.unescape(item.findtext("title") or "").strip(),
            link=(item.findtext("link") or "").strip(),
            posted_at=_date(item.findtext("pubDate")),
            raw=item.findtext("description") or "",
            description=plain_text(item.findtext("description")),
            categories=" ".join(c.text or "" for c in item.findall("category")),
            creator=(item.findtext(_DC_CREATOR) or "").strip() or None,
        )
        for item in (channel.findall("item") if channel is not None else [])
    ]


def parse_feed(xml_text: str, feed: RssFeed) -> list[RawPosting]:
    postings: list[RawPosting] = []
    for it in _items(xml_text):
        if not it.title or not it.link:
            continue
        title, description = it.title, it.description
        if feed.campaign:
            company_match = _COMPANY.match(description or "")
            company = company_match.group(1).strip(" ,") if company_match else None
            city = _MA_CITIES.search(f"{title} {(description or '')[:300]}")
            location = f"{city.group(1)}, {feed.country}" if city else feed.country
            kind = internship_kind(title, description)
            body = f"{title} {description or ''} {it.categories}"
            if not mentions_tech(body) or eligibility_of(country_of(location), kind) == INELIGIBLE:
                continue
        else:
            # shortcut: the feed's country is appended to the city; a rare foreign post on a
            # national board (e.g. "Toronto" on Stage.fr) is then mislabelled.
            location = feed.country
            if feed.city_from == "description":
                dot = _DOT_CITY.match(description or "")
                if dot:
                    location = f"{dot.group(1).strip()}, {feed.country}"
            else:
                head, sep, tail = title.rpartition(" | ")
                if sep and len(tail) < 40:
                    title, location = head.strip(), f"{tail.strip()}, {feed.country}"
            company = it.creator
            if not is_relevant(title, location, description):
                continue
        method, apply_to = application(it.raw, it.link)
        try:
            postings.append(
                RawPosting(
                    source=feed.name,
                    job_url=it.link,
                    title=title,
                    company=company,
                    location=location,
                    description=description,
                    posted_at=it.posted_at,
                    application_method=method,
                    apply_to=apply_to,
                )
            )
        except ValueError:
            continue
    return postings


def fetch_feed(feed: RssFeed, *, client: httpx.Client | None = None) -> list[RawPosting]:
    """Fetch and parse one feed (raises on HTTP errors so ingest counts a failure)."""
    http = client or httpx.Client(timeout=_TIMEOUT, headers=_HEADERS, follow_redirects=True)
    try:
        response = http.get(feed.url)
        response.raise_for_status()
        if not response.text.lstrip().startswith("<?xml") and "<rss" not in response.text[:500]:
            # e.g. a bot-challenge HTML page served to datacenter IPs instead of the feed
            raise ValueError(
                f"{feed.name}: expected an RSS feed, got {response.headers.get('content-type')}"
            )
        return parse_feed(response.text, feed)
    finally:
        if client is None:
            http.close()


def fetcher_for(feed: RssFeed) -> Callable[[list[str], list[str]], list[RawPosting]]:
    return lambda terms, geos: fetch_feed(feed)
