"""Shared pytest fixtures.

Integration tests need a real Postgres because the warehouse uses Postgres-specific
features (a named schema, ``TEXT[]`` arrays, ``timestamptz``). The ``pg_engine``
fixture resolves one of, in order:

1. ``$TEST_DATABASE_URL`` — a Postgres you already have running (used in CI).
2. a throwaway ``testcontainers`` Postgres (needs a running Docker daemon).
3. otherwise the test is **skipped** — never silently passed.

No unit test hits a live external network (CLAUDE.md §4); Postgres is local infra.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine, text

from internship_engine.config import REPO_ROOT

INIT_SQL_PATH = REPO_ROOT / "sql" / "init_schema.sql"


@pytest.fixture(scope="session")
def init_sql() -> str:
    """The canonical warehouse DDL as text."""
    return INIT_SQL_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def _pg_url() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url
        return
    try:
        from testcontainers.postgres import PostgresContainer
    except ImportError:
        pytest.skip("Set TEST_DATABASE_URL or install testcontainers for DB tests.")
    try:
        with PostgresContainer("postgres:15-alpine") as postgres:
            yield postgres.get_connection_url()
    except Exception as exc:  # docker not running / image pull failed
        pytest.skip(f"Could not start a Postgres test container: {exc}")


@pytest.fixture(scope="session")
def _pg_engine(_pg_url: str) -> Iterator[Engine]:
    engine = create_engine(_pg_url, future=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        engine.dispose()
        pytest.skip(f"Postgres not reachable at the test URL: {exc}")
    yield engine
    engine.dispose()


@pytest.fixture
def pg_engine(_pg_engine: Engine) -> Engine:
    """A Postgres engine with the warehouse schema dropped — each test starts clean."""
    with _pg_engine.begin() as conn:
        conn.exec_driver_sql("DROP SCHEMA IF EXISTS internship CASCADE")
    return _pg_engine
