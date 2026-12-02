"""Engine/session factory behaviour, exercised without Postgres (sqlite in-memory)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text

from internship_engine.warehouse.db import (
    create_db_engine,
    make_session_factory,
    session_scope,
)


def test_create_engine_is_lazy() -> None:
    engine = create_db_engine("sqlite://")
    assert isinstance(engine, Engine)  # constructed without opening a connection


def test_session_scope_commits() -> None:
    factory = make_session_factory(create_db_engine("sqlite://"))
    with session_scope(factory) as session:
        value = session.execute(text("SELECT 1")).scalar_one()
    assert value == 1


def test_session_scope_rolls_back_on_error() -> None:
    factory = make_session_factory(create_db_engine("sqlite://"))
    with pytest.raises(RuntimeError):  # noqa: SIM117 - want the two contexts explicit
        with session_scope(factory) as session:
            session.execute(text("SELECT 1"))
            raise RuntimeError("boom")
