"""Warehouse schema: applies cleanly, is idempotent, and the ORM round-trips.

Requires Postgres (see tests/conftest.py); skipped if none is available.
"""

from __future__ import annotations

from sqlalchemy import Engine, inspect, text

from internship_engine.warehouse.db import make_session_factory, session_scope
from internship_engine.warehouse.models import Company, Job

EXPECTED_TABLES = {
    "companies",
    "jobs",
    "applications",
    "connections",
    "runs",
}
EXPECTED_VIEWS = {
    "vw_daily_shortlist",
    "vw_active_applications",
    "vw_top_referrers",
    "vw_run_health",
}


def _apply(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def test_schema_creates_cleanly(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)

    inspector = inspect(pg_engine)
    tables = set(inspector.get_table_names(schema="internship"))
    views = set(inspector.get_view_names(schema="internship"))

    assert tables >= EXPECTED_TABLES, f"missing tables: {EXPECTED_TABLES - tables}"
    assert views >= EXPECTED_VIEWS, f"missing views: {EXPECTED_VIEWS - views}"


def test_schema_is_idempotent(pg_engine: Engine, init_sql: str) -> None:
    """Applying the DDL twice must not error or duplicate objects (CLAUDE.md §5/§6)."""
    _apply(pg_engine, init_sql)
    with pg_engine.connect() as conn:
        before = conn.execute(
            text("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'internship'")
        ).scalar_one()

    _apply(pg_engine, init_sql)  # second apply
    with pg_engine.connect() as conn:
        after = conn.execute(
            text("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'internship'")
        ).scalar_one()

    assert before == after


def test_orm_round_trip(pg_engine: Engine, init_sql: str) -> None:
    """ORM insert/read works end to end, incl. the TEXT[] default and the FK."""
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)

    with session_scope(factory) as session:
        company = Company(name="Freterium", domain="freterium.com", is_startup=True)
        session.add(company)
        session.flush()
        session.add(
            Job(
                source="indeed",
                job_url="https://example.com/jobs/1",
                title="Backend Engineer Intern",
                company="Freterium",
                company_id=company.id,
            )
        )

    with session_scope(factory) as session:
        stored = session.query(Company).filter_by(name="Freterium").one()
        assert stored.tech_stack == []  # server default '{}'
        assert stored.is_startup is True
        job = session.query(Job).filter_by(job_url="https://example.com/jobs/1").one()
        assert job.company_id == stored.id
        assert job.status == "new"  # column default
