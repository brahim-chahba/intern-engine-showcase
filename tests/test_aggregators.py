"""Adzuna / Jooble mappers on documented response shapes, and key gating (no live calls).

The payloads follow the providers' documented formats; they are not captured from a live
response because this repository has no API keys yet.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from internship_engine.config import AdzunaConfig, JoobleConfig, JoobleQuery, Settings
from internship_engine.discovery.aggregators import (
    fetch_adzuna,
    fetch_jooble,
    parse_adzuna,
    parse_jooble,
)
from internship_engine.discovery.base import SourceNotConfigured

ADZUNA: dict[str, Any] = {
    "count": 3,
    "results": [
        {
            "id": "4501",
            "title": "Stage <strong>Data Scientist</strong> - PFE",
            "description": "Stage de fin d'études en machine learning…",
            "redirect_url": "https://www.adzuna.fr/land/ad/4501",
            "created": "2026-11-27T09:00:00Z",
            "company": {"display_name": "DataCorp"},
            "location": {"display_name": "Paris, Ile-de-France"},
        },
        {
            "id": "4502",
            "title": "Senior Data Engineer",
            "redirect_url": "https://www.adzuna.fr/land/ad/4502",
            "company": {"display_name": "BigCo"},
            "location": {"display_name": "Lyon"},
        },
        {"id": "4503", "title": "Stage", "redirect_url": ""},
    ],
}

JOOBLE: dict[str, Any] = {
    "totalCount": 2,
    "jobs": [
        {
            "title": "Stage PFE Développeur IA",
            "location": "Casablanca",
            "snippet": "&nbsp;Stage de fin d'études <b>Python</b>",
            "link": "https://ma.jooble.org/desc/1",
            "company": "Atlas Tech",
            "updated": "2026-11-26T00:00:00.0000000",
            "id": 1,
        },
        {"title": "Comptable", "location": "Rabat", "link": "https://ma.jooble.org/desc/2"},
    ],
}


def test_parse_adzuna_keeps_relevant_internships() -> None:
    postings = parse_adzuna(ADZUNA, "fr")
    assert [p.title for p in postings] == ["Stage Data Scientist - PFE"]
    assert postings[0].location == "Paris, Ile-de-France, France"
    assert postings[0].company == "DataCorp" and postings[0].source == "adzuna"


def test_parse_jooble_strips_markup() -> None:
    postings = parse_jooble(JOOBLE)
    assert [p.title for p in postings] == ["Stage PFE Développeur IA"]
    assert postings[0].description == "Stage de fin d'études Python"


def test_no_keys_no_requests() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("must not call the API without keys")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    settings = Settings(_env_file=None)  # never read the real .env keys
    with pytest.raises(SourceNotConfigured):
        fetch_adzuna(AdzunaConfig(queries={"fr": "stage"}), settings, client=client)
    jooble = JoobleConfig(queries=[JoobleQuery(host="ma.jooble.org", keywords="pfe", location="x")])
    with pytest.raises(SourceNotConfigured):
        fetch_jooble(jooble, settings, client=client)


def test_fetch_with_keys_and_fail_soft() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host + request.url.path)
        if request.url.host == "api.adzuna.com" and "/nl/" in request.url.path:
            return httpx.Response(500)
        if request.url.host == "api.adzuna.com":
            assert request.url.params["category"] == "it-jobs"
            return httpx.Response(200, json=ADZUNA)
        return httpx.Response(200, json=JOOBLE)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    settings = Settings(
        _env_file=None, adzuna_app_id="id", adzuna_app_key="key", jooble_api_key_ma="jk"
    )
    adz = fetch_adzuna(
        AdzunaConfig(queries={"fr": "stage", "nl": "stage"}, category="it-jobs"),
        settings,
        client=client,
    )
    assert len(adz) == 1  # fr ok, nl 500 -> skipped, not fatal
    joo = fetch_jooble(
        JoobleConfig(queries=[JoobleQuery(host="ma.jooble.org", keywords="pfe", location="Maroc")]),
        settings,
        client=client,
    )
    assert len(joo) == 1 and "ma.jooble.org/api/jk" in seen


def test_parse_adzuna_real_response() -> None:
    import json
    from pathlib import Path

    data = json.loads(
        (Path(__file__).parent / "fixtures" / "adzuna_fr.json").read_text(encoding="utf-8")
    )
    postings = parse_adzuna(data, "fr")
    titles = sorted(p.title for p in postings)
    # kept: the two tech internships; dropped: a permanent engineer role and accounting
    assert len(titles) == 2
    assert any("Stagiaire Data" in t for t in titles)
    assert any("Full Stack" in t for t in titles)
    assert all(p.location and p.location.endswith("France") for p in postings)
    assert all(p.job_url.startswith("https://www.adzuna.fr/") for p in postings)


def test_jooble_key_per_country_site_and_country_suffix() -> None:
    from internship_engine.discovery.aggregators import jooble_key

    s = Settings(  # never read the real .env keys
        _env_file=None, jooble_api_key="us", jooble_api_key_ma="ma", jooble_api_key_fr="fr"
    )
    assert [jooble_key(s, h) for h in ("ma.jooble.org", "fr.jooble.org", "jooble.org")] == [
        "ma",
        "fr",
        "us",
    ]
    data = {
        "jobs": [{"title": "Stage PFE Data IA", "location": "Casablanca", "link": "https://j/1"}]
    }
    assert parse_jooble(data, "Maroc")[0].location == "Casablanca, Maroc"
    data["jobs"][0]["location"] = "Rabat, Maroc"
    assert parse_jooble(data, "Maroc")[0].location == "Rabat, Maroc"  # not doubled
