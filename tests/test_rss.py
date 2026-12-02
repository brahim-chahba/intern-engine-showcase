"""Moroccan RSS sources on saved real feeds (Dreamjob.ma stage/PFE, Jobsquare.ma)."""

from __future__ import annotations

from pathlib import Path

from internship_engine.config import RssFeed
from internship_engine.discovery.catalog import load_catalog
from internship_engine.discovery.rss import application, parse_feed

FIXTURES = Path(__file__).parent / "fixtures"
DREAMJOB = RssFeed(name="dreamjob", url="https://x/feed/", country="Maroc", campaign=True)
JOBSQUARE = RssFeed(name="jobsquare", url="https://x/rss/", country="Maroc")


def test_dreamjob_campaigns_keep_tech_internships_in_morocco() -> None:
    xml = (FIXTURES / "rss_dreamjob_stage.xml").read_text(encoding="utf-8")
    postings = parse_feed(xml, DREAMJOB)
    assert 5 <= len(postings) < 14  # tech internship campaigns kept, others dropped
    by_company = {p.company: p for p in postings}
    circet = by_company["Circet Morocco"]
    assert circet.location == "Casablanca, Maroc"
    assert circet.application_method == "external_url" and circet.apply_to is None
    assert all(p.location and p.location.endswith("Maroc") for p in postings)
    assert all(p.source == "dreamjob" for p in postings)


def test_jobsquare_splits_city_and_keeps_only_relevant() -> None:
    real = (FIXTURES / "rss_jobsquare.xml").read_text(encoding="utf-8")
    assert parse_feed(real, JOBSQUARE) == []  # today's feed: no tech internships
    sample = """<rss><channel>
      <item><title>Stagiaire PFE Data Engineer (H/F) - Python, Spark | Rabat</title>
        <link>https://www.jobsquare.ma/offre/1</link>
        <pubDate>Sat, 28 Nov 2026 15:45:04 GMT</pubDate>
        <description>Envoyez votre CV à rh@example.ma</description></item>
      <item><title>Téléconseiller(ère) (H/F) | Fès</title>
        <link>https://www.jobsquare.ma/offre/2</link></item>
    </channel></rss>"""
    postings = parse_feed(sample, JOBSQUARE)
    assert [p.title for p in postings] == ["Stagiaire PFE Data Engineer (H/F) - Python, Spark"]
    assert postings[0].location == "Rabat, Maroc" and postings[0].posted_at is not None
    assert (postings[0].application_method, postings[0].apply_to) == ("email", "rh@example.ma")


def test_application_method_detection() -> None:
    assert application("Postulez via https://forms.gle/AbC123 avant le 10", "https://p") == (
        "form",
        "https://forms.gle/AbC123",
    )
    assert application("CV à recrutement@orange.ma", "https://p") == (
        "email",
        "recrutement@orange.ma",
    )
    assert application("Voir l'annonce", "https://p") == ("external_url", None)


def test_registry_allows_feeds_and_blocks_reviewed_portals() -> None:
    catalog = load_catalog()
    assert catalog.check("dreamjob")[0] and catalog.check("jobsquare")[0]
    for source_id in ("stagema", "pfe-daba", "jobo-morocco-internships", "rekrute-stage-pfe"):
        entry = catalog.get(source_id)
        assert entry is not None and not entry.automatable, source_id


STAGEFR = RssFeed(
    name="stagefr", url="https://x/rss.xml", country="France", city_from="description"
)


def test_stagefr_city_from_description_and_company_from_creator() -> None:
    real = (FIXTURES / "rss_stagefr.xml").read_text(encoding="utf-8")
    assert parse_feed(real, STAGEFR) == []  # saved feed: no tech internships that day
    sample = """<rss xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
      <item><title>Stage Développeur Python / Data (H/F)</title>
        <link>https://www.stage.fr/job/1/stage-dev</link><dc:creator>Acme Data</dc:creator>
        <description>Toulouse · Acme Data Nous recherchons un stagiaire...</description></item>
      <item><title>Stagiaire Business Developer B2B H/F</title>
        <link>https://www.stage.fr/job/2/bizdev</link><dc:creator>DevOpti</dc:creator>
        <description>Pessac · DevOpti ...</description></item>
    </channel></rss>"""
    postings = parse_feed(sample, STAGEFR)
    assert [(p.title, p.company, p.location) for p in postings] == [
        ("Stage Développeur Python / Data (H/F)", "Acme Data", "Toulouse, France")
    ]


def test_fetch_feed_rejects_html_challenge_pages() -> None:
    import httpx
    import pytest

    from internship_engine.discovery.rss import fetch_feed

    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, text="<!DOCTYPE html><html>Just a moment...</html>")
        )
    )
    with pytest.raises(ValueError, match="expected an RSS feed"):
        fetch_feed(DREAMJOB, client=client)
