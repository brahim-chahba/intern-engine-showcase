"""Alembic chain: a fresh database upgrades to head, downgrades to base, and back."""

from __future__ import annotations

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, text

from internship_engine.config import REPO_ROOT, get_settings


def _alembic(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> AlembicConfig:
    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    get_settings.cache_clear()
    cfg = AlembicConfig(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


def _view_columns(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'internship' AND table_name = 'vw_daily_shortlist' "
                "ORDER BY ordinal_position"
            )
        )
        return [r[0] for r in rows]


def test_migrations_round_trip_on_fresh_database(
    pg_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE IF EXISTS public.alembic_version")
    cfg = _alembic(pg_engine, monkeypatch)
    try:
        command.upgrade(cfg, "head")
        assert _view_columns(pg_engine)[-2:] == ["notified_at", "cv_variant"]

        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
        assert _view_columns(pg_engine)[-1] == "cv_variant"
    finally:
        with pg_engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE IF EXISTS public.alembic_version")
        get_settings.cache_clear()
