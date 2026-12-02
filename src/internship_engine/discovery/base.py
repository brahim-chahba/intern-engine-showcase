"""Discovery primitives: the ``RawPosting`` model, ``normalize()``, and the dedupe key.

Every source returns ``RawPosting`` rows (validated pydantic — no raw dicts cross the
boundary, CLAUDE.md §4). ``normalize()`` cleans the city, detects remote, and
classifies the category before anything touches the warehouse. The dedupe key is
``job_url`` (jobs are upserted on it; re-running a scrape never duplicates rows).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, field_validator

from internship_engine.config import Geographies
from internship_engine.discovery.eligibility import country_of, eligibility_of, internship_kind

#: Category keyword tables — checked in order; first hit wins.
_CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "AI_ML",
        (
            "machine learning",
            "ml engineer",
            "deep learning",
            "data scientist",
            "data science",
            "intelligence artificielle",
            "artificial intelligence",
            "ai engineer",
            "llm",
            "nlp",
            "computer vision",
            "mlops",
        ),
    ),
    (
        "Data",
        ("data engineer", "data analyst", "ingénieur data", "big data", "etl", "power bi"),
    ),
    (
        "Backend",
        (
            "backend",
            "back-end",
            "back end",
            "java",
            "spring",
            "python developer",
            "développeur python",
            "api developer",
            "node.js",
            ".net",
            "php",
        ),
    ),
    (
        "Software",
        (
            "software",
            "développeur",
            "developer",
            "full stack",
            "fullstack",
            "full-stack",
            "ingénieur logiciel",
            "web",
            "mobile",
            "devops",
            "engineer",
        ),
    ),
)


class SourceNotConfigured(Exception):
    """The source has nothing to fetch (no boards, no API key): skipped, not failed."""


class PartialFetch(Exception):
    """Some of a source's endpoints failed; ``postings`` holds what did arrive."""

    def __init__(self, message: str, postings: list[RawPosting]) -> None:
        super().__init__(message)
        self.postings = postings


class RawPosting(BaseModel):
    """One job posting as fetched from a source, before normalization."""

    model_config = ConfigDict(extra="ignore")

    source: str
    job_url: str
    title: str
    company: str | None = None
    location: str | None = None
    description: str | None = None
    posted_at: datetime | None = None
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    currency: str | None = None
    application_method: str | None = None  # external_url / email / form
    apply_to: str | None = None  # email address or form URL

    @field_validator("job_url", "title")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("must be non-empty")
        return value.strip()


class NormalizedPosting(BaseModel):
    """A posting after normalization — exactly what gets upserted into ``jobs``."""

    source: str
    job_url: str
    title: str
    company: str | None
    location: str | None
    city: str | None
    is_remote: bool
    description: str | None
    posted_at: datetime | None
    salary_min: Decimal | None
    salary_max: Decimal | None
    currency: str | None
    category: str
    country: str | None = None
    internship_type: str | None = None
    eligibility: str | None = None
    application_method: str | None = None
    apply_to: str | None = None


def detect_remote(text: str, geo: Geographies) -> bool:
    """True if any configured remote keyword appears in ``text``."""
    lowered = text.casefold()
    return any(keyword.casefold() in lowered for keyword in geo.remote_keywords)


def is_excluded_location(raw: RawPosting, keywords: list[str]) -> bool:
    """True if the posting's location/title matches an excluded keyword (e.g. India)."""
    if not keywords:
        return False
    haystack = f"{raw.location or ''} {raw.title or ''}".casefold()
    return any(keyword.casefold() in haystack for keyword in keywords)


def normalize_city(location: str | None, geo: Geographies, *, is_remote: bool) -> str | None:
    """Map a raw location to a configured city name ('remote' when applicable)."""
    if location:
        lowered = location.casefold()
        # Prefer a specific city over the country-level entry ("Morocco").
        specific = [c for c in geo.cities if c.casefold() != "morocco"]
        for city in specific:
            if city.casefold() in lowered:
                return city
        for city in geo.cities:
            if city.casefold() in lowered:
                return city
    if is_remote:
        return "remote"
    return None


def classify_category(text: str) -> str:
    """Classify a posting into AI_ML / Data / Backend / Software / Other."""
    lowered = text.casefold()
    for category, keywords in _CATEGORY_KEYWORDS:
        if any(keyword in lowered for keyword in keywords):
            return category
    return "Other"


def normalize(raw: RawPosting, geo: Geographies) -> NormalizedPosting:
    """Clean a raw posting: detect remote, normalize the city, classify the category."""
    haystack = " ".join(
        part for part in (raw.title, raw.location, (raw.description or "")[:2000]) if part
    )
    is_remote = detect_remote(haystack, geo)
    return NormalizedPosting(
        source=raw.source,
        job_url=raw.job_url,
        title=raw.title,
        company=raw.company,
        location=raw.location,
        city=normalize_city(raw.location, geo, is_remote=is_remote),
        is_remote=is_remote,
        description=raw.description,
        posted_at=raw.posted_at,
        salary_min=raw.salary_min,
        salary_max=raw.salary_max,
        currency=raw.currency,
        category=classify_category(f"{raw.title} {(raw.description or '')[:500]}"),
        country=(country := country_of(raw.location)),
        internship_type=(kind := internship_kind(raw.title, raw.description)),
        eligibility=eligibility_of(country, kind),
        application_method=raw.application_method or "external_url",
        apply_to=raw.apply_to,
    )
