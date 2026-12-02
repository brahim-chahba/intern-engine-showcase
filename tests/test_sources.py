"""Source mappers against saved fixtures — never a live call (CLAUDE.md §4/§7)."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from internship_engine.config import REPO_ROOT, SearchRegion
from internship_engine.discovery import jobspy_source
from internship_engine.discovery.base import RawPosting, is_excluded_location
from internship_engine.discovery.github_internships import parse_listings
from internship_engine.discovery.jobspy_source import records_to_postings
from internship_engine.discovery.rekrute import parse_listing
from internship_engine.discovery.wttj import hits_to_postings

FIXTURES = REPO_ROOT / "tests" / "fixtures"


# ----------------------------------------------------------------------- rekrute
def test_rekrute_parses_saved_real_page() -> None:
    html = (FIXTURES / "rekrute_listing.html").read_text(encoding="utf-8")
    postings = parse_listing(html)
    assert len(postings) == 10  # captured live 2026-06-10
    first = postings[0]
    assert first.source == "rekrute"
    assert first.job_url.startswith("https://www.rekrute.com/offre-emploi-")
    assert first.title == "Acheteur"
    assert first.location is not None and "Casablanca" in first.location
    # all URLs unique (dedupe inside one page)
    urls = [p.job_url for p in postings]
    assert len(urls) == len(set(urls))


def test_rekrute_handles_empty_page() -> None:
    assert parse_listing("<html><body>No offers</body></html>") == []


# -------------------------------------------------------------------------- wttj
def test_wttj_maps_hits_and_drops_malformed() -> None:
    hits = json.loads((FIXTURES / "wttj_hits.json").read_text(encoding="utf-8"))
    postings = hits_to_postings(hits)
    assert len(postings) == 2  # the third hit lacks an org slug -> dropped
    first = postings[0]
    assert first.source == "wttj"
    assert first.job_url == (
        "https://www.welcometothejungle.com/en/companies/acme-saas/jobs/"
        "backend-engineer-intern_paris"
    )
    assert first.company == "Acme SaaS"
    assert first.location == "Paris, France"
    assert first.posted_at is not None
    assert first.description is not None and first.description.startswith("Remote: fulltime")
    second = postings[1]
    assert second.location == "Casablanca, Morocco"


# ------------------------------------------------------------------------ jobspy
def test_jobspy_records_map_and_clean_nans() -> None:
    records: list[dict[str, Any]] = [
        {
            "site": "indeed",
            "job_url": "https://ma.indeed.com/viewjob?jk=abc",
            "title": "Backend Intern",
            "company": "Acme",
            "location": "Casablanca, Morocco",
            "description": "Spring Boot APIs",
            "date_posted": "2026-06-08",
            "min_amount": 4000.0,
            "max_amount": float("nan"),
            "currency": "MAD",
        },
        {"site": "indeed", "job_url": float("nan"), "title": "No URL -> dropped"},
        {"site": "indeed", "job_url": "https://x", "title": None},
    ]
    postings = records_to_postings(records, source="indeed")
    assert len(postings) == 1
    posting = postings[0]
    assert posting.salary_min is not None and int(posting.salary_min) == 4000
    assert posting.salary_max is None  # NaN cleaned
    assert posting.posted_at is not None and posting.posted_at.year == 2026


# ------------------------------------------------------ jobspy multi-region fetch
def test_fetch_iterates_every_region_and_term(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    class FakeFrame:
        def to_dict(self, orient: str) -> list[dict[str, Any]]:
            return [
                {
                    "site": "indeed",
                    "job_url": f"https://x/{len(calls)}",
                    "title": "Machine Learning Intern",
                }
            ]

    def fake_scrape(**kwargs: Any) -> FakeFrame:
        calls.append(kwargs)
        return FakeFrame()

    monkeypatch.setitem(sys.modules, "jobspy", SimpleNamespace(scrape_jobs=fake_scrape))
    regions = [
        SearchRegion(location="Morocco", country_indeed="morocco", is_remote=False),
        SearchRegion(location="United States", country_indeed="usa", is_remote=True),
    ]
    postings = jobspy_source.fetch(["ml intern", "backend"], regions, site="indeed")

    assert len(calls) == 4  # 2 regions x 2 terms
    assert {c["location"] for c in calls} == {"Morocco", "United States"}
    assert {c["is_remote"] for c in calls} == {True, False}  # remote flag threaded per region
    assert len(postings) == 4


def test_one_failing_region_does_not_abort_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeFrame:
        def to_dict(self, orient: str) -> list[dict[str, Any]]:
            return [
                {"site": "indeed", "job_url": "https://x/ok", "title": "Machine Learning Intern"}
            ]

    def fake_scrape(**kwargs: Any) -> FakeFrame:
        if kwargs["location"] == "Worldwide":
            raise RuntimeError("region blocked")
        return FakeFrame()

    monkeypatch.setitem(sys.modules, "jobspy", SimpleNamespace(scrape_jobs=fake_scrape))
    regions = [
        SearchRegion(location="Worldwide", country_indeed="usa", is_remote=True),
        SearchRegion(location="Morocco", country_indeed="morocco", is_remote=False),
    ]
    postings = jobspy_source.fetch(["ml intern"], regions, site="indeed")
    assert len(postings) == 1  # Morocco still returned despite Worldwide failing soft


# --------------------------------------------------------------- exclude location
def test_is_excluded_location_matches_india() -> None:
    kw = ["india", "bengaluru", "mumbai"]
    india = RawPosting(
        source="linkedin", job_url="https://x/1", title="ML Intern", location="Bengaluru, India"
    )
    remote_us = RawPosting(
        source="linkedin",
        job_url="https://x/2",
        title="ML Intern (Remote)",
        location="United States",
    )
    assert is_excluded_location(india, kw) is True
    assert is_excluded_location(remote_us, kw) is False
    assert is_excluded_location(india, []) is False  # no keywords -> never excludes


# ---------------------------------------------------------- github internship list
def test_github_listings_parse_active_relevant_only() -> None:
    data = json.loads((FIXTURES / "github_internships.json").read_text(encoding="utf-8"))
    postings = parse_listings(data)
    # active+visible+relevant only: AI Research + Backend SWE (marketing/inactive/hidden dropped)
    assert [p.title for p in postings] == ["AI Research Intern", "Backend Software Engineer Intern"]
    first = postings[0]
    assert first.source == "github"
    assert first.company == "Acme AI"
    assert first.location == "New York, NY, Remote in USA"  # location list joined
    assert first.posted_at is not None and first.posted_at.year == 2025
    # relevant_only=False keeps the (active, visible) marketing role too
    assert len(parse_listings(data, relevant_only=False)) == 3


def test_github_listings_remote_only() -> None:
    data = json.loads((FIXTURES / "github_internships.json").read_text(encoding="utf-8"))
    assert [p.title for p in parse_listings(data, remote_only=True)] == ["AI Research Intern"]


def test_jobspy_gives_up_on_a_block_and_respects_the_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def throttled(**kwargs: Any) -> Any:
        calls.append(kwargs["search_term"])
        raise RuntimeError("response status code 429")

    monkeypatch.setitem(sys.modules, "jobspy", SimpleNamespace(scrape_jobs=throttled))
    regions = [SearchRegion(location="Morocco", country_indeed="morocco")] * 3
    assert jobspy_source.fetch(["a", "b"], regions, site="linkedin") == []
    assert calls == ["a"]  # stopped after the first 429, not 6 calls

    class FakeFrame:
        def to_dict(self, orient: str) -> list[dict[str, Any]]:
            return []

    calls.clear()
    ticks = iter([0.0, 0.0, 500.0, 500.0])

    def slow(**kwargs: Any) -> FakeFrame:
        calls.append(kwargs["search_term"])
        return FakeFrame()

    monkeypatch.setitem(sys.modules, "jobspy", SimpleNamespace(scrape_jobs=slow))
    jobspy_source.fetch(
        ["a", "b"], regions, site="indeed", budget_seconds=300, clock=lambda: next(ticks)
    )
    assert calls == ["a"]  # second call skipped: budget exhausted
