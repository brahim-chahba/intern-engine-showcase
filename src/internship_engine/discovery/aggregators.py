"""Aggregator APIs: Adzuna and Jooble (documented APIs; keys and terms required).

Both are off until their keys are set (``ADZUNA_APP_ID``/``ADZUNA_APP_KEY``,
``JOOBLE_API_KEY``); without keys the fetchers log and return ``[]``. Queries live in
``settings.yaml`` → ``aggregators``. Mappers follow the providers' documented response
shapes; they have not yet been checked against a live response (no keys in this repo).
Free-tier request quotas are small, so these run only in the slower ``full`` tier.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from internship_engine.config import AdzunaConfig, JoobleConfig, Settings
from internship_engine.discovery.ats import plain_text
from internship_engine.discovery.base import RawPosting, SourceNotConfigured
from internship_engine.discovery.eligibility import is_relevant
from internship_engine.log import get_logger

log = get_logger(__name__)

_TIMEOUT = httpx.Timeout(30.0)
ADZUNA_URL = "https://api.adzuna.com/v1/api/jobs/{country}/search/1"
#: Adzuna locations are often just a town; append the queried country by name so the
#: eligibility rules can place it ("Saint-Cyr-en-Val, Orléans" -> "..., France").
_ADZUNA_COUNTRIES = {
    "fr": "France",
    "nl": "Netherlands",
    "ch": "Switzerland",
    "be": "Belgium",
    "de": "Germany",
    "at": "Austria",
    "es": "Spain",
    "it": "Italy",
    "pl": "Poland",
    "gb": "United Kingdom",
}


def _parse_time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def _keep(rows: list[dict[str, Any]]) -> list[RawPosting]:
    postings = []
    for row in rows:
        if (
            row.get("job_url")
            and row.get("title")
            and is_relevant(row["title"], row.get("location"), row.get("description"))
        ):
            try:
                postings.append(RawPosting(**row))
            except ValueError:
                continue
    return postings


def parse_adzuna(data: dict[str, Any], country: str) -> list[RawPosting]:
    rows = []
    for j in data.get("results", []):
        place = (j.get("location") or {}).get("display_name")
        rows.append(
            {
                "source": "adzuna",
                "job_url": j.get("redirect_url"),
                "title": plain_text(j.get("title")),
                "company": (j.get("company") or {}).get("display_name"),
                "location": ", ".join(
                    x for x in (place, _ADZUNA_COUNTRIES.get(country, country.upper())) if x
                ),
                "description": plain_text(j.get("description")),
                "posted_at": _parse_time(j.get("created")),
            }
        )
    return _keep(rows)


#: Country sites -> country name appended to bare city names ("Toulouse" -> "Toulouse, France").
_JOOBLE_COUNTRIES = {"ma": "Maroc", "fr": "France", "nl": "Netherlands", "ch": "Switzerland"}


def _jooble_country(host: str) -> str | None:
    return _JOOBLE_COUNTRIES.get(host.split(".", 1)[0])


def jooble_key(settings: Settings, host: str) -> str | None:
    """The key for a Jooble host: country sites (ma., fr.) each need their own key."""
    prefix = host.split(".", 1)[0]
    if prefix == "ma":
        return settings.jooble_api_key_ma
    if prefix == "fr":
        return settings.jooble_api_key_fr
    return settings.jooble_api_key


def parse_jooble(data: dict[str, Any], country: str | None = None) -> list[RawPosting]:
    def where(location: str | None) -> str | None:
        if not location or not country or country.casefold() in location.casefold():
            return location or country
        return f"{location}, {country}"

    rows = [
        {
            "source": "jooble",
            "job_url": j.get("link"),
            "title": plain_text(j.get("title")),
            "company": j.get("company") or None,
            "location": where(j.get("location") or None),
            "description": plain_text(j.get("snippet")),
            "posted_at": _parse_time(j.get("updated")),
        }
        for j in data.get("jobs", [])
    ]
    return _keep(rows)


def fetch_adzuna(
    cfg: AdzunaConfig, settings: Settings, *, client: httpx.Client | None = None
) -> list[RawPosting]:
    if not (settings.adzuna_app_id and settings.adzuna_app_key):
        raise SourceNotConfigured("ADZUNA_APP_ID / ADZUNA_APP_KEY not set")
    if not cfg.queries:
        raise SourceNotConfigured("no Adzuna queries configured")
    http = client or httpx.Client(timeout=_TIMEOUT)
    postings: list[RawPosting] = []
    for country, words in cfg.queries.items():
        params: dict[str, str | int] = {
            "app_id": settings.adzuna_app_id,
            "app_key": settings.adzuna_app_key,
            "what_or": words,
            "results_per_page": 50,
            "sort_by": "date",  # newest first: one page per run stays inside the quota
            "max_days_old": cfg.max_days_old,
            "content-type": "application/json",
        }
        if cfg.category:
            params["category"] = cfg.category
        try:
            response = http.get(ADZUNA_URL.format(country=country), params=params)
            response.raise_for_status()
            postings.extend(parse_adzuna(response.json(), country))
        except Exception as exc:  # error text never includes the key (params aren't logged)
            log.warning("adzuna_query_failed", country=country, error=type(exc).__name__)
    return postings


def fetch_jooble(
    cfg: JoobleConfig, settings: Settings, *, client: httpx.Client | None = None
) -> list[RawPosting]:
    runnable = [q for q in cfg.queries if jooble_key(settings, q.host)]
    if not runnable:
        raise SourceNotConfigured("no Jooble query has a key for its host")
    http = client or httpx.Client(timeout=_TIMEOUT)
    postings: list[RawPosting] = []
    for q in runnable:
        try:
            response = http.post(
                f"https://{q.host}/api/{jooble_key(settings, q.host)}",
                json={"keywords": q.keywords, "location": q.location, "page": "1"},
            )
            response.raise_for_status()
            postings.extend(parse_jooble(response.json(), _jooble_country(q.host)))
        except Exception as exc:  # the key is in the URL: log the type only
            log.warning("jooble_query_failed", host=q.host, error=type(exc).__name__)
    return postings
