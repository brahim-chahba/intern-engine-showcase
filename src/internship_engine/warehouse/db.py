"""Engine + session factory for the warehouse.

Everything that touches Postgres goes through here so connection handling,
transactions, and the configured schema live in one place.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def create_db_engine(url: str, *, echo: bool = False) -> Engine:
    """Build an :class:`Engine` for ``url`` (no connection is opened yet)."""
    return create_engine(url, echo=echo, pool_pre_ping=True, future=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a configured ``sessionmaker`` bound to ``engine``."""
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Process-wide engine built from settings (lazy; imported on first use)."""
    from internship_engine.config import get_settings

    return create_db_engine(get_settings().database_url)


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Process-wide session factory built from :func:`get_engine`."""
    return make_session_factory(get_engine())


@contextmanager
def session_scope(
    factory: sessionmaker[Session] | None = None,
) -> Iterator[Session]:
    """Transactional session scope: commit on success, roll back on error.

    Pass an explicit ``factory`` in tests; defaults to the process-wide one.
    """
    session_factory = factory or get_session_factory()
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
