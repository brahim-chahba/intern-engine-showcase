"""Repository base helpers (add/count) against the real warehouse schema."""

from __future__ import annotations

from sqlalchemy import Engine

from internship_engine.warehouse.db import make_session_factory, session_scope
from internship_engine.warehouse.models import Company, Job
from internship_engine.warehouse.repository import Repository


def _apply(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def test_add_assigns_pk_and_count(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)

    with session_scope(factory) as session:
        repo = Repository(session)
        assert repo.count(Company) == 0

        company = repo.add(Company(name="Nuelink"))
        assert isinstance(company, Company)
        assert company.id is not None  # flush assigned the primary key

        repo.add(
            Job(source="indeed", job_url="https://example.com/j/42", title="ML Engineer Intern")
        )
        assert repo.count(Company) == 1
        assert repo.count(Job) == 1
