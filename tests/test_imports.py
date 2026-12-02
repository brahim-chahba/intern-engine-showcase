"""Every module imports cleanly and the package surface is wired as specified."""

from __future__ import annotations

import importlib

from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from internship_engine.warehouse.db import get_engine, get_session_factory
from internship_engine.warehouse.models import ALL_MODELS

# Mirrors SPECIFICATION.md §4 — keep in lockstep with the repo layout.
MODULES = [
    "internship_engine.cli",
    "internship_engine.config",
    "internship_engine.log",
    "internship_engine.warehouse.db",
    "internship_engine.warehouse.models",
    "internship_engine.warehouse.repository",
    "internship_engine.discovery.base",
    "internship_engine.discovery.indeed_mcp",
    "internship_engine.discovery.jobspy_source",
    "internship_engine.discovery.wttj",
    "internship_engine.discovery.rekrute",
    "internship_engine.discovery.github_internships",
    "internship_engine.discovery.ingest",
    "internship_engine.matching.cv_parser",
    "internship_engine.matching.embedder",
    "internship_engine.matching.scorer",
    "internship_engine.matching.rank",
    "internship_engine.cv.tailor",
    "internship_engine.network.connections_loader",
    "internship_engine.network.alumni_loader",
    "internship_engine.network.referral_ranker",
    "internship_engine.tracker.tracker",
    "internship_engine.digest.morning_digest",
]


def test_all_modules_import() -> None:
    for name in MODULES:
        assert importlib.import_module(name) is not None


def test_all_models_present() -> None:
    table_names = {m.__tablename__ for m in ALL_MODELS}
    assert table_names == {
        "companies",
        "jobs",
        "applications",
        "connections",
        "runs",
    }


def test_engine_factories_build_without_connecting() -> None:
    assert isinstance(get_engine(), Engine)
    assert isinstance(get_session_factory(), sessionmaker)
