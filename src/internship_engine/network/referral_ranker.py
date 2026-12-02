"""Score each connection by company-hiring-relevance x closeness and emit a
``suggested_ask`` (referral vs. intro to a target).

A connection is more valuable when their company is a target / has open eng roles
(relevance) and when they're an alumnus or a recent connection (closeness). The score
is a transparent weighted sum — no black box — written back to ``connections`` for the
digest's "top referrers" view. Pure scoring (``score_connection``) is unit-tested; the
DB pass wires it.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select

from internship_engine.log import get_logger
from internship_engine.warehouse.models import Company, Connection, Job
from internship_engine.warehouse.repository import Repository

log = get_logger(__name__)

_ALUMNI_BOOST = 3.0
_TARGET_COMPANY_BOOST = 4.0
_HAS_ENG_JOBS_BOOST = 2.0
_BASE = 1.0


def score_connection(
    *, is_alumni: bool, company_is_target: bool, company_has_eng_jobs: bool
) -> float:
    """Transparent weighted relevance x closeness score for a connection."""
    score = _BASE
    if is_alumni:
        score += _ALUMNI_BOOST
    if company_is_target:
        score += _TARGET_COMPANY_BOOST
    if company_has_eng_jobs:
        score += _HAS_ENG_JOBS_BOOST
    return score


def _suggested_ask(*, is_alumni: bool, company_is_target: bool, company: str | None) -> str:
    where = f" at {company}" if company else ""
    if company_is_target:
        return f"Ask for a referral{where} (target company)."
    if is_alumni:
        return f"Reconnect as an alum and ask about openings{where}."
    return f"Ask for an intro to the hiring team{where}."


def rank_referrers(repo: Repository, target_company_names: set[str]) -> int:
    """Score every connection and write back referral_score + suggested_ask."""
    targets = {name.casefold() for name in target_company_names}
    # Companies (by name) that currently have engineering-ish jobs in the warehouse.
    eng_companies = {
        str(name).casefold()
        for (name,) in repo.session.execute(
            select(Job.company)
            .where(
                Job.company.is_not(None), Job.category.in_(("AI_ML", "Backend", "Software", "Data"))
            )
            .group_by(Job.company)
        ).all()
        if name
    }
    # Also treat companies flagged is_startup in the warehouse as eng-relevant.
    startup_companies = {
        str(name).casefold()
        for (name,) in repo.session.execute(
            select(Company.name).where(Company.is_startup.is_(True))
        ).all()
    }

    ranked = 0
    for connection in repo.session.execute(select(Connection)).scalars():
        company = (connection.current_company or "").casefold()
        is_target = company in targets
        has_eng = company in eng_companies or company in startup_companies
        score = score_connection(
            is_alumni=connection.is_alumni,
            company_is_target=is_target,
            company_has_eng_jobs=has_eng,
        )
        connection.referral_score = Decimal(f"{score:.1f}")
        connection.suggested_ask = _suggested_ask(
            is_alumni=connection.is_alumni,
            company_is_target=is_target,
            company=connection.current_company,
        )
        ranked += 1
    repo.session.flush()
    log.info("referrers_ranked", count=ranked)
    return ranked


def count_connections(repo: Repository) -> int:
    return int(repo.session.execute(select(func.count()).select_from(Connection)).scalar_one())
