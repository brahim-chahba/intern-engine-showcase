"""Network layer: LinkedIn CSV parse, alumni flagging, referral ranking."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import Engine, select

from internship_engine.network.alumni_loader import mark_alumni, parse_alumni_names
from internship_engine.network.connections_loader import (
    load_connections,
    parse_connections_csv,
)
from internship_engine.network.referral_ranker import rank_referrers, score_connection
from internship_engine.warehouse.db import make_session_factory, session_scope
from internship_engine.warehouse.models import Connection
from internship_engine.warehouse.repository import Repository

# A LinkedIn export: a "Notes" preamble precedes the real header.
LINKEDIN_CSV = (
    "Notes:\n"
    '"When exporting your connection data..."\n'
    "\n"
    "First Name,Last Name,URL,Email Address,Company,Position,Connected On\n"
    "Sara,El Amrani,https://linkedin.com/in/sara,sara@x.com,Freterium,CTO,15 May 2025\n"
    "Youssef,Bennani,https://linkedin.com/in/youssef,,RandomCorp,Accountant,02 Jan 2024\n"
)


def _apply(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def test_parse_linkedin_export_skips_preamble() -> None:
    records = parse_connections_csv(LINKEDIN_CSV)
    assert [r.full_name for r in records] == ["Sara El Amrani", "Youssef Bennani"]
    assert records[0].current_company == "Freterium"
    assert records[0].current_title == "CTO"
    assert records[0].email == "sara@x.com"


def test_parse_rejects_unrecognized_csv() -> None:
    with pytest.raises(ValueError, match="header"):
        parse_connections_csv("col1,col2\na,b\n")


def test_score_connection_weights() -> None:
    assert (
        score_connection(is_alumni=False, company_is_target=False, company_has_eng_jobs=False)
        == 1.0
    )
    alum = score_connection(is_alumni=True, company_is_target=False, company_has_eng_jobs=False)
    target = score_connection(is_alumni=False, company_is_target=True, company_has_eng_jobs=False)
    assert target > alum > 1.0  # target company outranks alumni


def test_alumni_parser() -> None:
    assert parse_alumni_names("Full Name\nSara El Amrani\nUnknown Person\n") == [
        "Sara El Amrani",
        "Unknown Person",
    ]


def test_load_connections_end_to_end(pg_engine: Engine, init_sql: str, tmp_path: Path) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    csv_file = tmp_path / "Connections.csv"
    csv_file.write_text(LINKEDIN_CSV, encoding="utf-8")

    count = load_connections(csv_file, session_factory=factory)
    assert count == 2

    # idempotent: re-loading does not duplicate
    load_connections(csv_file, session_factory=factory)

    with session_scope(factory) as session:
        rows = session.execute(select(Connection)).scalars().all()
        assert len(rows) == 2  # no duplicates
        sara = next(c for c in rows if c.full_name == "Sara El Amrani")
        # Freterium is a target company -> highest referral score + a referral ask
        assert sara.referral_score is not None and float(sara.referral_score) > 1.0
        assert sara.suggested_ask is not None and "referral" in sara.suggested_ask.lower()


def test_mark_alumni_flags_matches(pg_engine: Engine, init_sql: str, tmp_path: Path) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    csv_file = tmp_path / "Connections.csv"
    csv_file.write_text(LINKEDIN_CSV, encoding="utf-8")
    load_connections(csv_file, session_factory=factory)

    with session_scope(factory) as session:
        repo = Repository(session)
        matched = mark_alumni(repo, ["Sara El Amrani", "Nobody Here"])
        assert matched == 1
        # re-rank now that Sara is an alum
        rank_referrers(repo, {"Freterium"})

    with session_scope(factory) as session:
        sara = session.execute(
            select(Connection).where(Connection.full_name == "Sara El Amrani")
        ).scalar_one()
        assert sara.is_alumni is True
