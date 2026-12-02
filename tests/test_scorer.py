"""Scoring: cosine base + each configured boost, clamped to 0-100."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from internship_engine.config import get_config
from internship_engine.matching.scorer import score_job

NOW = datetime(2026, 6, 10, tzinfo=UTC)


def _score(
    *,
    cv: list[float],
    job: list[float],
    text: str = "generic role",
    company: str | None = None,
    is_remote: bool = False,
    posted_at: datetime | None = None,
    targets: set[str] | None = None,
) -> float:
    cfg = get_config()
    return score_job(
        cv_vector=cv,
        job_vector=job,
        job_text=text,
        company=company,
        is_remote=is_remote,
        posted_at=posted_at,
        matching=cfg.app.matching,
        intern_markers=cfg.search_terms.intern_markers,
        target_stack=cfg.search_terms.target_stack,
        target_company_names=targets or set(),
        now=NOW,
    )


def test_identical_vectors_give_full_base() -> None:
    assert _score(cv=[1.0, 0.0], job=[1.0, 0.0]) == pytest.approx(100.0)


def test_orthogonal_base_is_zero_then_boosts_add() -> None:
    boosts = get_config().app.matching.boosts
    # cosine 0 -> base 0; intern marker + remote add exactly their boosts.
    score = _score(cv=[1.0, 0.0], job=[0.0, 1.0], text="stage internship", is_remote=True)
    assert score == pytest.approx(boosts.is_intern_or_pfe + boosts.is_remote)


def test_target_company_boost() -> None:
    boosts = get_config().app.matching.boosts
    score = _score(
        cv=[1.0, 0.0],
        job=[0.0, 1.0],
        text="hello world",
        company="Freterium",
        targets={"freterium"},
    )
    assert score == pytest.approx(boosts.target_company)


def test_recency_boost_window() -> None:
    boosts = get_config().app.matching.boosts
    recent = _score(cv=[1.0, 0.0], job=[0.0, 1.0], text="x", posted_at=NOW - timedelta(days=3))
    old = _score(cv=[1.0, 0.0], job=[0.0, 1.0], text="x", posted_at=NOW - timedelta(days=30))
    assert recent == pytest.approx(boosts.recent_7d)
    assert old == pytest.approx(0.0)


def test_score_clamped_to_zero() -> None:
    # Opposite vectors -> negative base -> clamp at 0.
    assert _score(cv=[1.0, 0.0], job=[-1.0, 0.0], text="x") == pytest.approx(0.0)


def test_score_clamped_to_hundred() -> None:
    score = _score(
        cv=[1.0, 0.0],
        job=[1.0, 0.0],
        text="stage spring boot",
        is_remote=True,
        company="Freterium",
        posted_at=NOW,
        targets={"freterium"},
    )
    assert score == pytest.approx(100.0)  # 100 base + boosts, clamped


def test_keyword_boosts_match_whole_words_only() -> None:
    from internship_engine.matching.scorer import _has_keyword

    assert not _has_keyword("international marketing director", ["intern"])
    assert not _has_keyword("html and xml templates; interest in sales", ["ML", "REST"])
    assert _has_keyword("ml engineer intern (stage pfe)", ["intern", "ML"])
    assert _has_keyword("spring boot / rest apis", ["Spring Boot", "REST"])
    assert _has_keyword("c++ developer", ["C++"])


def test_country_boost_follows_priority() -> None:
    from internship_engine.config import get_config

    boosts = get_config().app.matching.boosts.country
    assert boosts["MA"] > boosts["FR"] > boosts["NL"] > boosts.get("CH", 0)
