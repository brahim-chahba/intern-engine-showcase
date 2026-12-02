"""Application tracker state-machine tests."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine

from internship_engine.tracker import tracker
from internship_engine.warehouse.db import make_session_factory, session_scope
from internship_engine.warehouse.models import Application, Job

NOW = datetime(2026, 6, 10, tzinfo=UTC)


def _apply(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def test_application_transitions(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    with session_scope(factory) as session:
        job = Job(source="indeed", job_url="https://x/j", title="Backend Intern")
        session.add(job)
        session.flush()
        app = Application(job_id=job.id, status="drafted")
        session.add(app)
        session.flush()

        tracker.advance_application(session, app, "applied", now=NOW)
        assert app.status == "applied" and app.applied_at == NOW

        with pytest.raises(tracker.TrackerError):
            tracker.advance_application(session, app, "drafted", now=NOW)

        tracker.advance_application(session, app, "rejected", now=NOW)
        assert app.status == "rejected" and app.next_action_at is None
