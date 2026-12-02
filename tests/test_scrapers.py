"""Portal scrapers: pure parsers on saved pages, gate opt-in, block handling (no live calls)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from internship_engine.discovery import scrapers
from internship_engine.discovery.catalog import load_catalog

FIXTURES = Path(__file__).parent / "fixtures"


def _read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_stagiairesma_reads_jsonld_and_keeps_tech_only() -> None:
    postings = scrapers.parse_stagiairesma(_read("scrape_stagiairesma.html"))
    titles = [p.title for p in postings]
    assert any("Data Scientist" in t for t in titles)
    assert not any("Designer d'espace" in t or "Achats" in t for t in titles)
    assert not any("Thermique" in t for t in titles)
    first = next(p for p in postings if "Data Scientist" in p.title)
    assert first.company == "Africa Specialty Risks"
    assert first.location == "Casablanca, Maroc"
    assert first.posted_at is not None
    assert first.job_url.startswith("https://stagiaires.ma/")


def test_stagema_reads_cards() -> None:
    postings = scrapers.parse_stagema(_read("scrape_stagema.html"))
    by_title = {p.title: p for p in postings}
    data = by_title["Stage data analyst : consolidation et analyse de données"]
    assert data.company == "ONEE - Direction régionale"
    assert data.location == "Tanger, Maroc"
    assert data.job_url.startswith("https://stage.ma/offres-stage/9363-")
    assert not any("padel" in t for t in by_title)  # community manager: not tech


def test_hellowork_reads_cards() -> None:
    postings = scrapers.parse_hellowork(_read("scrape_hellowork.html"))
    assert postings
    p = postings[0]
    assert p.job_url.startswith("https://www.hellowork.com/fr-fr/emplois/")
    assert p.company and p.location and p.location.endswith(", France")


def test_challenge_page_fails_the_source_instead_of_being_bypassed() -> None:
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, text="<html>Just a moment...</html>")
        )
    )
    with pytest.raises(ValueError, match="bot-challenge"):
        scrapers.fetch_stagema(client=client)


def test_http_block_fails_the_source() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    with pytest.raises(httpx.HTTPStatusError):
        scrapers.fetch_stagiairesma(client=client)


def test_scrapers_need_the_opt_in() -> None:
    catalog = load_catalog()
    for adapter in ("stagema", "linkedin", "rekrute", "hellowork"):
        assert catalog.check(adapter)[0] is False
        assert catalog.check(adapter, allow_scrapers=True)[0] is True
    assert catalog.check("wttj", allow_scrapers=True)[0] is False  # its search key is revoked
