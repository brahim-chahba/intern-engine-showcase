"""Score a job against the CV: ``w_cosine * cosine * 100`` + configurable boosts,
clamped to 0-100. Weights/boosts come from ``settings.yaml`` (CLAUDE.md §4 — no magic
numbers). Pure functions: no DB, no I/O, fully unit-testable.
"""

from __future__ import annotations

import re
from collections.abc import Container, Sequence
from datetime import datetime, timedelta

from internship_engine.config import MatchingConfig
from internship_engine.matching.embedder import Vector, cosine_similarity

_RECENT_WINDOW = timedelta(days=7)


def _has_keyword(text_lower: str, keywords: Sequence[str]) -> bool:
    # Whole words only: a plain substring test let "intern" match "international",
    # "ML" match "HTML" and "REST" match "interest", boosting unrelated senior roles.
    return any(re.search(rf"(?<!\w){re.escape(kw.lower())}(?!\w)", text_lower) for kw in keywords)


def score_job(
    *,
    cv_vector: Vector,
    job_vector: Vector,
    job_text: str,
    company: str | None,
    is_remote: bool,
    posted_at: datetime | None,
    matching: MatchingConfig,
    intern_markers: Sequence[str],
    target_stack: Sequence[str],
    target_company_names: Container[str],
    now: datetime,
    country: str | None = None,
) -> float:
    """Return a 0-100 match score for one job."""
    base = matching.weights.cosine * cosine_similarity(cv_vector, job_vector) * 100.0

    boosts = matching.boosts
    text_lower = job_text.lower()
    score = base
    if _has_keyword(text_lower, intern_markers):
        score += boosts.is_intern_or_pfe
    if _has_keyword(text_lower, target_stack):
        score += boosts.target_stack
    if is_remote:
        score += boosts.is_remote
    if posted_at is not None and _is_recent(posted_at, now):
        score += boosts.recent_7d
    if company is not None and company.casefold() in target_company_names:
        score += boosts.target_company
    if country is not None:
        score += boosts.country.get(country, 0)

    return max(0.0, min(100.0, score))


def _is_recent(posted_at: datetime, now: datetime) -> bool:
    # Tolerate naive timestamps by comparing on the same awareness.
    if posted_at.tzinfo is None and now.tzinfo is not None:
        now = now.replace(tzinfo=None)
    elif posted_at.tzinfo is not None and now.tzinfo is None:
        posted_at = posted_at.replace(tzinfo=None)
    return now - posted_at <= _RECENT_WINDOW
