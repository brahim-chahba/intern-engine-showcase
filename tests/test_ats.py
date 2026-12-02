"""ATS adapters on saved real board responses (trimmed); HTTP is mocked, never live.

One internship title per fixture was changed to a tech role so the mapping is covered;
the remaining real non-tech internships (HR, legal, recruiting) show the tech filter.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from internship_engine.discovery.ats import (
    fetch_all,
    parse_ashby,
    parse_greenhouse,
    parse_lever,
    parse_personio,
    parse_recruitee,
    parse_smartrecruiters,
    plain_text,
)
from internship_engine.discovery.base import PartialFetch, SourceNotConfigured

FIXTURES = Path(__file__).parent / "fixtures"


def _json(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_greenhouse_keeps_only_internships() -> None:
    postings = parse_greenhouse(_json("ats_greenhouse.json"), "Mirakl")
    assert [p.title for p in postings] == ["Data Engineering Intern - January 2027"]
    assert postings[0].company == "Mirakl"  # "Privacy Legal Intern" dropped: not a tech role
    assert postings[0].job_url.startswith("https://job-boards.greenhouse.io/mirakl/jobs/")
    assert postings[0].location == "Paris, France" and postings[0].posted_at is not None
    assert postings[0].description and "<" not in postings[0].description


def test_lever_adds_country_and_drops_non_internships() -> None:
    postings = parse_lever(_json("ats_lever.json"), "Malt")
    assert [p.title for p in postings] == ["Software Engineering Internship (January 2027)"]
    assert postings[0].location == "Paris, FR"
    assert postings[0].job_url.startswith("https://jobs.lever.co/malt/")


def test_ashby_marks_remote_and_filters() -> None:
    postings = parse_ashby(_json("ats_ashby.json"), "Alan")
    assert [p.title for p in postings] == ["Machine Learning Engineer - internship"]
    assert postings[0].location is not None and "France" in postings[0].location


def test_smartrecruiters_builds_public_job_urls() -> None:
    postings = parse_smartrecruiters(
        _json("ats_smartrecruiters.json"), "Sopra Steria", "SopraSteria1"
    )
    assert len(postings) == 1  # the recruiting internship is dropped: not a tech role
    assert postings[0].title.startswith("Stage - Développeur")
    assert postings[0].job_url.startswith("https://jobs.smartrecruiters.com/SopraSteria1/")
    assert postings[0].location is not None and "France" in postings[0].location


def test_recruitee_drops_out_of_region_and_non_internships() -> None:
    postings = parse_recruitee(_json("ats_recruitee.json"), "bunq")
    assert [p.title for p in postings] == ["Backend Engineering Intern"]


def test_personio_xml() -> None:
    xml = (FIXTURES / "ats_personio.xml").read_text(encoding="utf-8")
    postings = parse_personio(xml, "Example", "example")
    assert len(postings) == 1
    assert postings[0].job_url == "https://example.jobs.personio.de/job/2908001"
    assert postings[0].description == "Build RAG pipelines in Python."


def test_plain_text_strips_markup() -> None:
    assert plain_text("&lt;p&gt;Hello <b>world</b>&lt;/p&gt;") == "Hello world"
    assert plain_text(None) is None and plain_text("<p> </p>") is None


def test_fetch_all_fails_soft_per_board() -> None:
    good = _json("ats_ashby.json")

    def handler(request: httpx.Request) -> httpx.Response:
        if "broken" in request.url.path:
            return httpx.Response(500)
        return httpx.Response(200, json=good)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(PartialFetch) as partial:
        fetch_all("ashby", [("broken", "Broken Co"), ("alan", "Alan")], client=client)
    postings = partial.value.postings  # the healthy board's internships still arrive
    assert len(postings) == 1 and postings[0].company == "Alan"


def test_smartrecruiters_queries_dedupe_and_stop_paging() -> None:
    page = _json("ats_smartrecruiters.json")
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url.params.get("q")))
        return httpx.Response(200, json=page)  # totalFound=3 -> one page per query

    client = httpx.Client(transport=httpx.MockTransport(handler))
    postings = fetch_all("smartrecruiters", [("SopraSteria1", "Sopra Steria")], client=client)
    assert calls == ["stage", "stagiaire", "internship"]
    assert len(postings) == 1  # same job returned by every query, kept once


def test_fetch_all_raises_when_every_board_fails() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Temporary failure in name resolution")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(RuntimeError, match="all 2 ashby board"):
        fetch_all("ashby", [("a", "A"), ("b", "B")], client=client)
    with pytest.raises(SourceNotConfigured):  # no boards: skipped, neither success nor failure
        fetch_all("ashby", [], client=client)
