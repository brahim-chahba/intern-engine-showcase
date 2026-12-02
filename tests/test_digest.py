"""Digest renders the shortlist, referrers, and applications from warehouse views."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import Engine

from internship_engine.digest.morning_digest import build_digest
from internship_engine.warehouse.db import make_session_factory, session_scope
from internship_engine.warehouse.models import Application, Connection, Job

NOW = datetime(2026, 6, 10, tzinfo=UTC)


def _apply(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def test_digest_renders_all_sections(pg_engine: Engine, init_sql: str, tmp_path: Path) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    with session_scope(factory) as session:
        job = Job(
            source="indeed",
            job_url="https://x/strong",
            title="Backend Engineer Intern",
            company="Freterium",
            city="Casablanca",
            match_score=Decimal("82.50"),
            status="shortlisted",
        )
        connection = Connection(
            full_name="Alumni Helper",
            current_company="Agenz",
            referral_score=Decimal("9.0"),
            suggested_ask="Ask for a referral",
        )
        session.add_all([job, connection])
        session.flush()
        session.add(Application(job_id=job.id, status="applied"))

    markdown = build_digest(tmp_path / "digest.md", session_factory=factory, now=NOW)

    assert "# Internship Engine — Digest 2026-06-10" in markdown
    assert "Backend Engineer Intern" in markdown  # shortlist
    assert "82.5" in markdown
    assert "Pending follow-ups" not in markdown
    assert "Alumni Helper" in markdown  # referrer
    assert "applied" in markdown  # active application
    assert (tmp_path / "digest.md").exists()  # written to disk


def test_digest_empty_warehouse(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    markdown = build_digest(session_factory=factory, now=NOW)
    assert "Today's shortlist" in markdown
    assert "_None._" in markdown  # graceful empty sections


def test_openings_lists_eligible_first_and_skips_ineligible(
    pg_engine: Engine, init_sql: str, tmp_path: Path
) -> None:
    from internship_engine.digest.morning_digest import build_openings

    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    with session_scope(factory) as session:
        common = {"status": "new", "internship_type": "internship"}
        session.add_all(
            [
                Job(
                    source="ashby",
                    job_url="https://a/ma",
                    country="MA",
                    title="Stage PFE | Data",
                    company="Atlas",
                    location="Casablanca",
                    match_score=Decimal("40"),
                    eligibility="eligible",
                    cv_variant="local_data_engineer",
                    **common,
                ),
                Job(
                    source="lever",
                    job_url="https://a/fr",
                    country="FR",
                    title="ML Intern",
                    company="Theodo",
                    location="Paris",
                    match_score=Decimal("70"),
                    eligibility="possibly_eligible",
                    cv_variant="worldwide_ai_engineer",
                    **common,
                ),
                Job(
                    source="lever",
                    job_url="https://a/ch",
                    country="CH",
                    title="Data Intern",
                    company="Swiss",
                    location="Zurich",
                    match_score=Decimal("80"),
                    eligibility="possibly_eligible",
                    cv_variant="worldwide_data_engineer",
                    **common,
                ),
                Job(
                    source="greenhouse",
                    job_url="https://a/us",
                    title="SWE Intern",
                    company="X",
                    location="NYC",
                    match_score=Decimal("90"),
                    eligibility="ineligible",
                    **common,
                ),
                Job(
                    source="indeed",
                    job_url="https://a/old",
                    title="Old row",
                    company="Y",
                    match_score=Decimal("99"),
                    status="new",
                ),  # unclassified legacy row
            ]
        )
    markdown, count = build_openings(tmp_path / "o.md", session_factory=factory, now=NOW)
    assert count == 3 and (tmp_path / "o.md").exists()
    # Morocco, then France, then Netherlands (empty), then the rest — whatever the scores
    assert markdown.index("## Morocco — eligible (1)") < markdown.index("## France")
    assert markdown.index("## France") < markdown.index("## Netherlands")
    assert markdown.index("## Netherlands") < markdown.index("## Other Europe / remote")
    assert "## Netherlands — convention de stage + visa (0)" in markdown
    assert "Stage PFE / Data" in markdown  # pipe escaped for the table
    assert "local_data_engineer" in markdown and "[apply](https://a/fr)" in markdown
    assert "SWE Intern" not in markdown and "Old row" not in markdown


def test_openings_dedupes_cross_source_copies(
    pg_engine: Engine, init_sql: str, tmp_path: Path
) -> None:
    from internship_engine.digest.morning_digest import build_openings

    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    with session_scope(factory) as session:
        for src, url, title, score in [
            ("smartrecruiters", "https://emp/1", "Stage PFE - Data IA", "80"),
            ("jooble", "https://agg/1", "Stage PFE \u2013 Data IA", "70"),  # same role, copy
        ]:
            session.add(
                Job(
                    source=src,
                    job_url=url,
                    title=title,
                    company="Sopra Steria",
                    country="FR",
                    match_score=Decimal(score),
                    status="new",
                    eligibility="possibly_eligible",
                    internship_type="pfe",
                )
            )
    markdown, count = build_openings(tmp_path / "o.md", session_factory=factory, now=NOW)
    assert count == 1 and "https://emp/1" in markdown and "https://agg/1" not in markdown
