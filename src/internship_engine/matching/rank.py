"""Rank jobs against the CV and produce the daily shortlist (SPECIFICATION.md §6).

Reads ``jobs`` (status new/shortlisted), embeds each description (cached), scores it
(cosine + boosts), writes ``match_score`` back, and transitions the top-N above
``min_score_to_surface`` to ``shortlisted``. One broken job is logged and skipped, not
fatal (CLAUDE.md law #5); the run is recorded in ``runs`` either way.

This layer reads jobs and writes ``match_score``/``status`` only (CLAUDE.md §3).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from internship_engine.config import REPO_ROOT, get_config
from internship_engine.log import get_logger
from internship_engine.matching.cv_parser import SUPPORTED_SUFFIXES, parse_cv
from internship_engine.matching.embedder import (
    Embedder,
    Vector,
    build_default_embedder,
    cosine_similarity,
)
from internship_engine.matching.scorer import score_job
from internship_engine.warehouse.db import get_session_factory
from internship_engine.warehouse.models import Job
from internship_engine.warehouse.repository import Repository

log = get_logger(__name__)

DEFAULT_CACHE_PATH = REPO_ROOT / "data" / "cache" / "embeddings.json"

_RANKABLE_STATUSES = ("new", "shortlisted")


@dataclass(frozen=True)
class RankedJob:
    """One row of the shortlist (presentation-friendly, decoupled from the ORM)."""

    job_id: int
    title: str
    company: str | None
    city: str | None
    is_remote: bool
    score: float
    cv_variant: str | None = None


def load_cv_variants(cv_dir: Path, fallback: Path) -> dict[str, str]:
    """CV text per variant name (file stem) from ``cv_dir``; ``fallback`` if it has none.

    A ``.md``/``.txt`` and a ``.tex`` with the same stem are one variant: the plain-text
    file (sorted first) is used for ranking, the ``.tex`` for tailoring.
    """
    variants: dict[str, str] = {}
    if cv_dir.is_dir():
        for path in sorted(cv_dir.iterdir()):
            if path.suffix.lower() in SUPPORTED_SUFFIXES and path.stem.upper() != "README":
                variants.setdefault(path.stem, parse_cv(path))
    return variants or {fallback.stem: parse_cv(fallback)}


def run_rank(
    shortlist_size: int | None = None,
    *,
    min_score: float | None = None,
    only_unscored: bool = False,
    embedder: Embedder | None = None,
    session_factory: sessionmaker[Session] | None = None,
    cv_path: Path | None = None,
    cv_dir: Path | None = None,
    now: datetime | None = None,
) -> list[RankedJob]:
    """Score every rankable job, write results back, and return the shortlist."""
    config = get_config()
    matching = config.app.matching
    size = shortlist_size if shortlist_size is not None else matching.shortlist_size
    threshold = matching.min_score_to_surface if min_score is None else min_score
    if not 0 <= threshold <= 100:
        raise ValueError("min_score must be between 0 and 100")
    if cv_path is not None:
        cv_texts = {cv_path.stem: parse_cv(cv_path)}
    else:
        cv_texts = load_cv_variants(
            cv_dir or REPO_ROOT / config.app.paths.cv_variants_dir,
            REPO_ROOT / config.app.paths.cv_base,
        )
    now = now or datetime.now(UTC)
    factory = session_factory or get_session_factory()
    embedder = embedder or build_default_embedder(matching.embedding_model, DEFAULT_CACHE_PATH)

    intern_markers = config.search_terms.intern_markers
    target_stack = config.search_terms.target_stack
    target_names = {c.name.casefold() for c in config.target_companies.companies}
    local_markers = [c.casefold() for c in config.app.geographies.cities] + ["maroc"]

    session = factory()
    try:
        repo = Repository(session)
        run = repo.start_run()
        session.commit()
        try:
            cv_vectors = dict(zip(cv_texts, embedder.encode(list(cv_texts.values())), strict=True))
            query = select(Job).where(
                Job.status.in_(_RANKABLE_STATUSES),
                Job.eligibility.is_distinct_from("ineligible"),  # not worth scoring
            )
            if only_unscored:
                query = query.where(Job.match_score.is_(None))
            jobs = list(session.execute(query).scalars())

            job_texts = [_job_text(job) for job in jobs]
            errors = 0
            job_vectors: list[Vector | None]
            try:
                job_vectors = list(embedder.encode(job_texts))
                if len(job_vectors) != len(jobs):
                    raise ValueError("embedder returned the wrong number of vectors")
            except Exception:
                # Preserve per-job fail-soft behavior if one item poisons a batch.
                job_vectors = []
                for job, job_text in zip(jobs, job_texts, strict=True):
                    try:
                        job_vectors.append(embedder.encode([job_text])[0])
                    except Exception as exc:
                        errors += 1
                        job_vectors.append(None)
                        log.warning("job_scoring_failed", job_id=job.id, error=str(exc))

            # The title names the role family (data / software / agentic / AI); long
            # descriptions blur it, so the CV variant is chosen on the title alone.
            try:
                title_vectors: list[Vector | None] = list(embedder.encode([j.title for j in jobs]))
            except Exception:
                title_vectors = [None] * len(jobs)

            scored: list[tuple[Job, float]] = []
            for job, job_text, job_vector, title_vector in zip(
                jobs, job_texts, job_vectors, title_vectors, strict=True
            ):
                if job_vector is None:
                    continue
                try:
                    allowed = _variants_for(job, cv_vectors, local_markers)
                    family = _role_family(job.title)
                    routed = [p for p in allowed if family and p[0].endswith(family)]
                    variant, cv_vector = max(
                        routed or allowed,
                        key=lambda pair: cosine_similarity(title_vector or job_vector, pair[1]),
                    )
                    value = score_job(
                        cv_vector=cv_vector,
                        job_vector=job_vector,
                        job_text=job_text,
                        company=job.company,
                        is_remote=job.is_remote,
                        posted_at=job.posted_at,
                        matching=matching,
                        intern_markers=intern_markers,
                        target_stack=target_stack,
                        target_company_names=target_names,
                        now=now,
                        country=job.country,
                    )
                    job.match_score = Decimal(f"{value:.2f}")
                    job.cv_variant = variant
                    scored.append((job, value))
                except Exception as exc:  # one bad job must not abort the run
                    errors += 1
                    log.warning("job_scoring_failed", job_id=job.id, error=str(exc))

            shortlist = _select_shortlist(scored, size, threshold)
            _apply_statuses(scored, {job.id for job, _ in shortlist})

            session.commit()
            # jobs_scraped = jobs this run scored; per-job skips are in the logs above.
            error_note = f"{errors} job(s) failed to score" if errors else None
            repo.finish_run(run, status="success", jobs_scraped=len(jobs), error=error_note)
            session.commit()
            log.info(
                "rank_complete",
                scored=len(scored),
                shortlisted=len(shortlist),
                errors=errors,
            )
            return [_to_ranked(job, value) for job, value in shortlist]
        except Exception as exc:
            session.rollback()
            repo.finish_run(run, status="failed", error=str(exc)[:2000])
            session.commit()
            raise
    finally:
        session.close()


#: Title keywords -> role family (the ``<region>_<family>`` variant suffix), checked in order.
#: Explicit routing beats bag-of-words similarity on short titles; similarity is the fallback.
_ROLE_FAMILIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("agentic_engineer", re.compile(r"\b(agentic|agents?|multi-agents?|agentique)\b", re.I)),
    (
        "data_engineer",
        re.compile(
            r"\b(data engineer\w*|ingénieur data|ingenieur data|data platform|etl|pipelines?|"
            r"big data|analytics engineer\w*|ingénierie des données|data analyst)\b",
            re.I,
        ),
    ),
    (
        "ai_engineer",
        re.compile(
            r"\b(ai|ia|ml|machine learning|deep learning|nlp|llm|genai|computer vision|"
            r"data scien\w*|applied scien\w*|research|intelligence artificielle)\b",
            re.I,
        ),
    ),
    (
        "software_engineer",
        re.compile(
            r"\b(software|full[- ]?stack|backend|back-end|frontend|front-end|d[ée]velopp\w*|"
            r"developer|devops|cloud|java|web|mobile|logiciel)\b",
            re.I,
        ),
    ),
)


def _role_family(title: str) -> str | None:
    return next((family for family, rx in _ROLE_FAMILIES if rx.search(title)), None)


def _is_local(job: Job, local_markers: list[str]) -> bool:
    """Morocco posting? (ReKrute, or a configured Moroccan city/country in its location)."""
    where = f"{job.location or ''} {job.city or ''}".casefold()
    return job.source == "rekrute" or any(marker in where for marker in local_markers)


def _variants_for(
    job: Job, cv_vectors: dict[str, Vector], local_markers: list[str]
) -> list[tuple[str, Vector]]:
    """CV variants allowed for this job's region.

    ``local_*`` variants (French CVs) are for Morocco postings and ``worldwide_*`` for the
    rest; unprefixed variants apply everywhere. Falls back to all variants if none match.
    """
    region = "local_" if _is_local(job, local_markers) else "worldwide_"
    other = "worldwide_" if region == "local_" else "local_"
    allowed = [(name, vec) for name, vec in cv_vectors.items() if not name.startswith(other)]
    return allowed or list(cv_vectors.items())


def _job_text(job: Job) -> str:
    return f"{job.title}\n{job.description or ''}".strip()


def _select_shortlist(
    scored: list[tuple[Job, float]], size: int, min_score: float
) -> list[tuple[Job, float]]:
    eligible = [pair for pair in scored if pair[1] >= min_score]
    eligible.sort(key=lambda pair: pair[1], reverse=True)
    return eligible[:size]


def _apply_statuses(scored: list[tuple[Job, float]], shortlist_ids: set[int]) -> None:
    for job, _ in scored:
        if job.status in _RANKABLE_STATUSES:
            job.status = "shortlisted" if job.id in shortlist_ids else "new"


def _to_ranked(job: Job, value: float) -> RankedJob:
    return RankedJob(
        job_id=job.id,
        title=job.title,
        company=job.company,
        city=job.city,
        is_remote=job.is_remote,
        score=round(value, 2),
        cv_variant=job.cv_variant,
    )
