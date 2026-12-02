"""End-to-end ranking against Postgres: write-back, ordering, idempotency, fail-soft."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, func, select

from internship_engine.matching.embedder import HashingEmbedder, Vector
from internship_engine.matching.rank import load_cv_variants, run_rank
from internship_engine.warehouse.db import make_session_factory, session_scope
from internship_engine.warehouse.models import Job, Run

NOW = datetime(2026, 6, 10, tzinfo=UTC)

CV_TEXT = "Python Java Spring Boot backend REST microservices RAG machine learning intern"

STRONG_TITLE = "Backend Engineer Intern - Spring Boot / Java"
STRONG_DESC = "We build REST microservices in Python and Spring Boot. Stage PFE, remote."
WEAK_TITLE = "Senior Marketing Manager"
WEAK_DESC = "Own brand strategy, communications and advertising campaigns."


def _apply(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def _seed_jobs(engine: Engine) -> None:
    factory = make_session_factory(engine)
    with session_scope(factory) as session:
        session.add(
            Job(
                source="indeed",
                job_url="https://example.com/strong",
                title=STRONG_TITLE,
                description=STRONG_DESC,
                company="Freterium",
                city="Casablanca",
                is_remote=True,
                posted_at=NOW,
                status="new",
            )
        )
        session.add(
            Job(
                source="indeed",
                job_url="https://example.com/weak",
                title=WEAK_TITLE,
                description=WEAK_DESC,
                company="SomeCorp",
                city="Rabat",
                is_remote=False,
                posted_at=NOW - timedelta(days=90),
                status="new",
            )
        )


def _cv(tmp_path: Path) -> Path:
    cv = tmp_path / "CV.txt"
    cv.write_text(CV_TEXT, encoding="utf-8")
    return cv


def test_rank_writes_scores_and_shortlists(
    pg_engine: Engine, init_sql: str, tmp_path: Path
) -> None:
    _apply(pg_engine, init_sql)
    _seed_jobs(pg_engine)
    factory = make_session_factory(pg_engine)

    shortlist = run_rank(
        embedder=HashingEmbedder(),
        session_factory=factory,
        cv_path=_cv(tmp_path),
        now=NOW,
    )

    assert shortlist, "expected a non-empty shortlist"
    assert shortlist[0].title == STRONG_TITLE  # best match ranks first

    with session_scope(factory) as session:
        strong = session.execute(
            select(Job).where(Job.job_url == "https://example.com/strong")
        ).scalar_one()
        weak = session.execute(
            select(Job).where(Job.job_url == "https://example.com/weak")
        ).scalar_one()

        assert strong.match_score is not None and weak.match_score is not None
        assert strong.match_score > weak.match_score
        assert strong.status == "shortlisted"
        assert weak.status == "new"  # below min_score_to_surface

        run = session.execute(select(Run)).scalar_one()
        assert run.status == "success"
        assert run.jobs_scraped == 2


def test_rank_is_idempotent(pg_engine: Engine, init_sql: str, tmp_path: Path) -> None:
    _apply(pg_engine, init_sql)
    _seed_jobs(pg_engine)
    factory = make_session_factory(pg_engine)
    cv = _cv(tmp_path)

    run_rank(embedder=HashingEmbedder(), session_factory=factory, cv_path=cv, now=NOW)
    with session_scope(factory) as session:
        first = {
            j.job_url: (j.match_score, j.status) for j in session.execute(select(Job)).scalars()
        }

    run_rank(embedder=HashingEmbedder(), session_factory=factory, cv_path=cv, now=NOW)
    with session_scope(factory) as session:
        second = {
            j.job_url: (j.match_score, j.status) for j in session.execute(select(Job)).scalars()
        }
        job_count = session.execute(select(func.count()).select_from(Job)).scalar_one()

    assert first == second  # stable scores + statuses
    assert job_count == 2  # no duplicate rows


class _FailOnSentinel:
    """Embedder that raises for any text containing a sentinel substring."""

    def __init__(self, sentinel: str) -> None:
        self._inner = HashingEmbedder()
        self._sentinel = sentinel
        self.batch_sizes: list[int] = []

    @property
    def name(self) -> str:
        return "fail-on-sentinel"

    @property
    def dim(self) -> int:
        return self._inner.dim

    def encode(self, texts: Sequence[str]) -> list[Vector]:
        self.batch_sizes.append(len(texts))
        if any(self._sentinel in t for t in texts):
            raise RuntimeError("boom")
        return self._inner.encode(texts)


def test_rank_fails_soft_on_one_bad_job(pg_engine: Engine, init_sql: str, tmp_path: Path) -> None:
    _apply(pg_engine, init_sql)
    _seed_jobs(pg_engine)
    factory = make_session_factory(pg_engine)

    # Embedding the weak job (Marketing) blows up; the strong job must still score.
    run_rank(
        embedder=_FailOnSentinel("Marketing"),
        session_factory=factory,
        cv_path=_cv(tmp_path),
        now=NOW,
    )

    with session_scope(factory) as session:
        strong = session.execute(
            select(Job).where(Job.job_url == "https://example.com/strong")
        ).scalar_one()
        weak = session.execute(
            select(Job).where(Job.job_url == "https://example.com/weak")
        ).scalar_one()
        run = session.execute(select(Run)).scalar_one()

    assert strong.match_score is not None  # good job scored
    assert weak.match_score is None  # bad job skipped, not fatal
    assert run.status == "success"  # run still succeeds despite the skip
    assert run.error is not None and "1 job" in run.error  # skip is noted, not fatal


def test_rank_picks_best_cv_variant_per_job(
    pg_engine: Engine, init_sql: str, tmp_path: Path
) -> None:
    _apply(pg_engine, init_sql)
    _seed_jobs(pg_engine)
    factory = make_session_factory(pg_engine)
    variants = tmp_path / "variants"
    variants.mkdir()
    (variants / "backend.md").write_text(CV_TEXT, encoding="utf-8")
    (variants / "marketing.txt").write_text(WEAK_TITLE + " " + WEAK_DESC, encoding="utf-8")
    (variants / "README.md").write_text("not a CV", encoding="utf-8")

    run_rank(
        embedder=HashingEmbedder(),
        session_factory=factory,
        cv_dir=variants,
        min_score=0,
        now=NOW,
    )

    with session_scope(factory) as session:
        picked = dict(session.execute(select(Job.job_url, Job.cv_variant)).all())
    assert picked == {
        "https://example.com/strong": "backend",
        "https://example.com/weak": "marketing",
    }


def test_load_cv_variants_falls_back_to_base_cv(tmp_path: Path) -> None:
    base = _cv(tmp_path)
    assert load_cv_variants(tmp_path / "missing", base) == {"CV": CV_TEXT}

    variants = tmp_path / "variants"
    variants.mkdir()
    (variants / "ai_ml.md").write_text("PyTorch RAG", encoding="utf-8")
    (variants / "ai_ml.tex").write_text(r"\begin{document}LaTeX\end{document}", encoding="utf-8")
    assert load_cv_variants(variants, base) == {"ai_ml": "PyTorch RAG"}


def test_variants_follow_job_region() -> None:
    from internship_engine.matching.rank import _variants_for

    vectors: dict[str, Vector] = {
        "local_ai_engineer": [1.0],
        "worldwide_ai_engineer": [1.0],
        "generic": [1.0],
    }
    markers = ["morocco", "casablanca", "maroc"]
    morocco = Job(source="indeed", job_url="u1", title="t", location="Casablanca, Morocco")
    rekrute = Job(source="rekrute", job_url="u2", title="t", location=None)
    paris = Job(source="wttj", job_url="u3", title="t", location="Paris, France")

    assert [n for n, _ in _variants_for(morocco, vectors, markers)] == [
        "local_ai_engineer",
        "generic",
    ]
    assert next(n for n, _ in _variants_for(rekrute, vectors, markers)) == "local_ai_engineer"
    assert [n for n, _ in _variants_for(paris, vectors, markers)] == [
        "worldwide_ai_engineer",
        "generic",
    ]
    only_local: dict[str, Vector] = {"local_x": [1.0]}
    assert [n for n, _ in _variants_for(paris, only_local, markers)] == ["local_x"]


def test_cv_variant_follows_title_not_long_description(
    pg_engine: Engine, init_sql: str, tmp_path: Path
) -> None:
    _apply(pg_engine, init_sql)
    factory = make_session_factory(pg_engine)
    with session_scope(factory) as session:
        session.add(
            Job(
                source="ashby",
                job_url="https://example.com/swe",
                title="Software Engineering Intern - Fullstack backend",
                # long description dominated by agentic/LLM vocabulary
                description="agents LLM agents RAG multi-agent orchestration " * 30,
                status="new",
            )
        )
        session.add(
            Job(
                source="ashby",
                job_url="https://example.com/legal",
                title="Legal Intern",
                status="new",
                eligibility="ineligible",
            )
        )
    variants = tmp_path / "variants"
    variants.mkdir()
    (variants / "worldwide_software_engineer.md").write_text(
        "Software engineering fullstack backend developer intern", encoding="utf-8"
    )
    (variants / "worldwide_agentic_engineer.md").write_text(
        "agents LLM agents RAG multi-agent orchestration", encoding="utf-8"
    )
    run_rank(embedder=HashingEmbedder(), session_factory=factory, cv_dir=variants, now=NOW)
    with session_scope(factory) as session:
        picked = dict(session.execute(select(Job.job_url, Job.cv_variant)).all())
        legal_score = session.execute(
            select(Job.match_score).where(Job.job_url == "https://example.com/legal")
        ).scalar_one()
    assert picked["https://example.com/swe"] == "worldwide_software_engineer"
    assert legal_score is None  # ineligible rows are not scored


@pytest.mark.parametrize(
    ("title", "family"),
    [
        ("Agentic AI Engineer Intern", "agentic_engineer"),
        ("Stage PFE - Agents LLM", "agentic_engineer"),
        ("Data Engineer Intern - ETL", "data_engineer"),
        ("Stage PFE Ingénieur Data", "data_engineer"),
        ("AI Engineer Intern (x/f/m)", "ai_engineer"),
        ("Applied Science Intern", "ai_engineer"),
        ("Data Scientist Intern", "ai_engineer"),
        ("Software Engineer Intern - Fullstack - Berlin", "software_engineer"),
        ("Stage - Développeur Java", "software_engineer"),
        ("Intern - Security Operations", None),
    ],
)
def test_role_family_routing(title: str, family: str | None) -> None:
    from internship_engine.matching.rank import _role_family

    assert _role_family(title) == family
