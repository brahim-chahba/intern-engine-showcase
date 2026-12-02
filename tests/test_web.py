"""Control-panel routes render the warehouse views (read-only, no send path)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from internship_engine.warehouse.db import make_session_factory, session_scope
from internship_engine.warehouse.models import Application, Connection, Job
from internship_engine.web.app import create_app


def _apply(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def test_dashboard_renders_all_sections(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    with session_scope(factory) as session:
        job = Job(
            source="indeed",
            job_url="https://example.test/ml-intern",
            title="ML Engineering Intern",
            company="InstaDeep",
            city="Remote",
            is_remote=True,
            category="AI_ML",
            match_score=Decimal("88.00"),
            status="shortlisted",
        )
        connection = Connection(
            full_name="Youssef E.",
            current_company="InstaDeep",
            referral_score=Decimal("8.7"),
            suggested_ask="Ask for a referral",
            is_alumni=True,
        )
        session.add_all([job, connection])
        session.flush()
        session.add(Application(job_id=job.id, status="responded"))

    client = TestClient(create_app(session_factory=factory))
    resp = client.get("/")

    assert resp.status_code == 200
    html = resp.text
    assert "Internship Engine" in html
    assert "ML Engineering Intern" in html  # shortlist
    assert "88" in html  # rounded score badge
    assert "Pending follow-ups" not in html
    assert "Youssef E." in html  # referrer
    assert "alumni" in html  # alumni chip
    assert "responded" in html  # active application
    assert "job alerts go only to you" in html


def test_dashboard_empty_warehouse(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    client = TestClient(create_app(session_factory=factory))
    resp = client.get("/")

    assert resp.status_code == 200
    html = resp.text
    assert "Today's shortlist" in html
    assert "No jobs cleared the score threshold" in html  # graceful empty state


def test_shortlist_sorts_by_recency_or_fit(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    now = datetime.now(UTC)
    with session_scope(factory) as session:
        # Higher score but older; lower score but newer.
        session.add(
            Job(
                source="indeed",
                job_url="https://example.test/old-strong",
                title="Old Strong Match",
                match_score=Decimal("90.00"),
                status="shortlisted",
                posted_at=now - timedelta(days=10),
                first_seen=now - timedelta(days=10),
            )
        )
        session.add(
            Job(
                source="indeed",
                job_url="https://example.test/new-weaker",
                title="New Weaker Match",
                match_score=Decimal("60.00"),
                status="shortlisted",
                posted_at=now - timedelta(days=1),
                first_seen=now,
            )
        )

    client = TestClient(create_app(session_factory=factory))

    newest = client.get("/?sort=newest").text
    assert newest.index("New Weaker Match") < newest.index("Old Strong Match")

    fit = client.get("/?sort=fit").text
    assert fit.index("Old Strong Match") < fit.index("New Weaker Match")


def test_just_in_flag_for_freshly_seen(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    with session_scope(factory) as session:
        # first_seen defaults to now() in the DB -> within the fresh window.
        session.add(
            Job(
                source="indeed",
                job_url="https://example.test/fresh",
                title="Freshly Seen Role",
                match_score=Decimal("70.00"),
                status="shortlisted",
            )
        )

    client = TestClient(create_app(session_factory=factory))
    html = client.get("/").text
    assert "just in" in html
    assert "seen just now" in html


def test_unknown_sort_falls_back_to_newest(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    client = TestClient(create_app(session_factory=factory))
    resp = client.get("/?sort=bogus")
    assert resp.status_code == 200  # invalid sort is coerced, not rejected


def test_healthz(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    client = TestClient(create_app(session_factory=factory))
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
