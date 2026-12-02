"""Ingest: upsert-on-job_url idempotency, fail-soft sources, runs logging (Postgres)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import Engine, select

from internship_engine.discovery.base import RawPosting
from internship_engine.discovery.catalog import load_catalog
from internship_engine.discovery.ingest import Fetcher, run_ingest
from internship_engine.warehouse.db import make_session_factory, session_scope
from internship_engine.warehouse.models import Job, Run

POSTING_A = RawPosting(
    source="rekrute",
    job_url="https://example.com/a",
    title="Stage Développeur Backend Java",
    company="Acme",
    location="Casablanca (Maroc)",
    description="Spring Boot. Stage PFE.",
)
POSTING_B = RawPosting(
    source="wttj",
    job_url="https://example.com/b",
    title="ML Engineer Intern",
    company="DataCo",
    location="Remote",
    description="Machine learning, remote.",
)


class _AllowAll:
    """Registry stand-in for the pipeline-mechanics tests below (names are arbitrary)."""

    def check(self, adapter: str, **_: object) -> tuple[bool, str]:
        return True, adapter


@pytest.fixture(autouse=True)
def _open_registry(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    if "real_registry" not in request.keywords:
        monkeypatch.setattr("internship_engine.discovery.ingest.get_catalog", _AllowAll)


def _apply(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def _fetchers(fail_source: str | None = None) -> dict[str, Fetcher]:
    def ok_a(terms: list[str], geos: list[str]) -> list[RawPosting]:
        return [POSTING_A]

    def ok_b(terms: list[str], geos: list[str]) -> list[RawPosting]:
        return [POSTING_B]

    def boom(terms: list[str], geos: list[str]) -> list[RawPosting]:
        raise RuntimeError("source down")

    registry: dict[str, Fetcher] = {"rekrute": ok_a, "wttj": ok_b}
    if fail_source:
        registry[fail_source] = boom
    return registry


def test_ingest_upserts_and_normalizes(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    summary = run_ingest(
        ["rekrute", "wttj"],
        fetchers=_fetchers(),
        session_factory=factory,
    )
    assert summary.jobs_seen == 2
    assert summary.jobs_new == 2
    with session_scope(factory) as session:
        job_a = session.execute(select(Job).where(Job.job_url == POSTING_A.job_url)).scalar_one()
        assert job_a.category == "Backend"
        assert job_a.city == "Casablanca"
        assert job_a.status == "new"
        job_b = session.execute(select(Job).where(Job.job_url == POSTING_B.job_url)).scalar_one()
        assert job_b.is_remote is True
        assert job_b.city == "remote"


def test_ingest_is_idempotent(pg_engine: Engine, init_sql: str) -> None:
    """Running the same scrape twice never duplicates rows; last_seen refreshes."""
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    run_ingest(["rekrute"], fetchers=_fetchers(), session_factory=factory)
    with session_scope(factory) as session:
        first_seen = session.execute(select(Job)).scalar_one().last_seen

    second = run_ingest(
        ["rekrute"],
        fetchers=_fetchers(),
        session_factory=factory,
    )
    assert second.jobs_seen == 1
    assert second.jobs_new == 0  # nothing new on re-run
    with session_scope(factory) as session:
        jobs = session.execute(select(Job)).scalars().all()
        assert len(jobs) == 1  # no duplicate
        assert jobs[0].last_seen >= first_seen


def test_one_failing_source_never_aborts_the_run(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    summary = run_ingest(
        ["rekrute", "wttj"],
        fetchers=_fetchers(fail_source="rekrute"),
        session_factory=factory,
    )
    assert summary.sources_failed == 1
    assert summary.jobs_seen == 1  # wttj still ingested
    with session_scope(factory) as session:
        run = session.execute(select(Run)).scalar_one()
        assert run.status == "success"  # fail soft: run completes
        assert run.error is not None and "rekrute" in run.error


def test_india_postings_are_filtered_out(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    india = RawPosting(
        source="linkedin",
        job_url="https://example.com/in",
        title="ML Engineer Intern",
        company="X",
        location="Bengaluru, India",
        description="remote",
    )
    morocco = RawPosting(
        source="linkedin",
        job_url="https://example.com/ma",
        title="ML Engineer Intern",
        company="Y",
        location="Casablanca",
        description="stage",
    )

    def mixed(terms: list[str], geos: list[str]) -> list[RawPosting]:
        return [india, morocco]

    summary = run_ingest(["linkedin"], fetchers={"linkedin": mixed}, session_factory=factory)
    assert summary.jobs_excluded == 1  # India dropped
    assert summary.jobs_seen == 1
    with session_scope(factory) as session:
        urls = [j.job_url for j in session.execute(select(Job)).scalars()]
        assert urls == ["https://example.com/ma"]  # only the non-India posting upserted


def test_unknown_source_is_recorded_not_fatal(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    summary = run_ingest(
        ["nope", "wttj"],
        fetchers=_fetchers(),
        session_factory=factory,
    )
    assert summary.jobs_seen == 1
    assert any("unknown source" in e for e in summary.errors)


@pytest.mark.real_registry
def test_registry_blocks_manual_only_sources(pg_engine: Engine, init_sql: str) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)

    def must_not_run(terms: list[str], geos: list[str]) -> list[RawPosting]:  # pragma: no cover
        raise AssertionError("blocked source was fetched")

    # wttj / github are blocked even with allow_scrapers (only listed scrapers opt in)
    names = ["wttj", "github", "not-a-source"]
    summary = run_ingest(
        names,
        fetchers=dict.fromkeys(names, must_not_run),
        session_factory=factory,
        catalog=load_catalog(),
    )
    assert summary.sources_blocked == 3 and summary.sources_run == 0
    assert all(e.startswith("blocked") for e in summary.errors)


@pytest.mark.real_registry
def test_real_registry_allows_ats_and_blocks_scrapers() -> None:
    catalog = load_catalog()
    for name in (
        "greenhouse",
        "lever",
        "ashby",
        "smartrecruiters",
        "recruitee",
        "personio",
        "adzuna",
        "jooble",
    ):
        assert catalog.check(name)[0], name
    for name in ("linkedin", "indeed", "rekrute", "wttj", "glassdoor", "github"):
        assert not catalog.check(name)[0], name


def test_change_gate_skips_database_when_nothing_changed(
    pg_engine: Engine, init_sql: str, tmp_path: Path
) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    gate = tmp_path / "fingerprint"

    first = run_ingest(["rekrute"], fetchers=_fetchers(), session_factory=factory, gate_file=gate)
    assert not first.unchanged and first.jobs_new == 1 and gate.exists()

    def no_db() -> None:  # pragma: no cover - must not be called
        raise AssertionError("database touched although nothing changed")

    again = run_ingest(
        ["rekrute"],
        fetchers=_fetchers(),
        session_factory=no_db,  # type: ignore[arg-type]
        gate_file=gate,
    )
    assert again.unchanged and again.jobs_new == 0


def test_change_gate_not_saved_when_a_source_failed(
    pg_engine: Engine, init_sql: str, tmp_path: Path
) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    gate = tmp_path / "fingerprint"
    summary = run_ingest(
        ["rekrute", "wttj"],
        fetchers=_fetchers(fail_source="wttj"),
        session_factory=factory,
        gate_file=gate,
    )
    assert summary.sources_failed == 1
    stored = json.loads(gate.read_text())
    assert list(stored) == ["rekrute"]  # only the fully fetched source is remembered


def test_persistently_failing_source_does_not_force_db_cycles(
    pg_engine: Engine, init_sql: str, tmp_path: Path
) -> None:
    """The cloud case: one feed blocks datacenter IPs on every run."""
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    gate = tmp_path / "fingerprint"
    fetchers = _fetchers(fail_source="wttj")
    first = run_ingest(
        ["rekrute", "wttj"], fetchers=fetchers, session_factory=factory, gate_file=gate
    )
    assert first.jobs_new == 1

    def no_db() -> None:  # pragma: no cover - must not be called
        raise AssertionError("database touched although the healthy source did not change")

    again = run_ingest(
        ["rekrute", "wttj"],
        fetchers=fetchers,
        session_factory=no_db,  # type: ignore[arg-type]
        gate_file=gate,
    )
    assert again.unchanged and again.sources_failed == 1


def test_all_sources_failing_never_touches_database(tmp_path: Path) -> None:
    def no_db() -> None:  # pragma: no cover - must not be called
        raise AssertionError("database touched although every source failed")

    gate = tmp_path / "fingerprint"
    summary = run_ingest(
        ["rekrute", "wttj"],
        fetchers=_fetchers(fail_source="rekrute") | {"wttj": _fetchers(fail_source="wttj")["wttj"]},
        session_factory=no_db,  # type: ignore[arg-type]
        gate_file=gate,
    )
    assert summary.sources_failed == 2 and not summary.unchanged and not gate.exists()


def test_outage_with_unconfigured_sources_never_touches_database(tmp_path: Path) -> None:
    """The real outage: every board down, plus sources with nothing configured."""
    from internship_engine.discovery.base import SourceNotConfigured

    def down(terms: list[str], geos: list[str]) -> list[RawPosting]:
        raise RuntimeError("all boards failed: Name or service not known")

    def unconfigured(terms: list[str], geos: list[str]) -> list[RawPosting]:
        raise SourceNotConfigured("no boards configured")

    def no_db() -> None:  # pragma: no cover - must not be called
        raise AssertionError("database touched during an outage")

    summary = run_ingest(
        ["greenhouse", "personio", "adzuna"],
        fetchers={"greenhouse": down, "personio": unconfigured, "adzuna": unconfigured},
        session_factory=no_db,  # type: ignore[arg-type]
        gate_file=tmp_path / "fp",
    )
    assert (summary.sources_run, summary.sources_failed, summary.sources_skipped) == (1, 1, 2)


def test_partial_fetch_stores_what_arrived_but_keeps_gate_open(
    pg_engine: Engine, init_sql: str, tmp_path: Path
) -> None:
    from internship_engine.discovery.base import PartialFetch

    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)

    def partial(terms: list[str], geos: list[str]) -> list[RawPosting]:
        raise PartialFetch("1 of 2 boards failed", [POSTING_A])

    gate = tmp_path / "fp"
    summary = run_ingest(
        ["rekrute"], fetchers={"rekrute": partial}, session_factory=factory, gate_file=gate
    )
    assert summary.sources_partial == 1 and summary.jobs_new == 1
    assert not gate.exists()  # a partial view must not suppress the next full cycle


def test_only_skipped_sources_never_touches_database() -> None:
    from internship_engine.discovery.base import SourceNotConfigured

    def unconfigured(terms: list[str], geos: list[str]) -> list[RawPosting]:
        raise SourceNotConfigured("no key")

    def no_db() -> None:  # pragma: no cover - must not be called
        raise AssertionError("database touched with nothing fetched")

    summary = run_ingest(
        ["adzuna"],
        fetchers={"adzuna": unconfigured},
        session_factory=no_db,  # type: ignore[arg-type]
    )
    assert summary.sources_run == 0 and summary.sources_skipped == 1
