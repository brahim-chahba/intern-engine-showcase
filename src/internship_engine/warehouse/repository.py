"""Typed read/write helpers over the warehouse."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from internship_engine.warehouse.models import Base, Company, Job, Run

if TYPE_CHECKING:
    from internship_engine.discovery.base import NormalizedPosting


class Repository:
    """Thin, typed facade over a SQLAlchemy :class:`Session`."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, obj: Base) -> Base:
        self.session.add(obj)
        self.session.flush()
        return obj

    def count(self, model: type[Base]) -> int:
        result = self.session.execute(select(func.count()).select_from(model))
        return int(result.scalar_one())

    def start_run(self, dag_run_id: str | None = None) -> Run:
        run = Run(dag_run_id=dag_run_id, status="running")
        self.session.add(run)
        self.session.flush()
        return run

    def finish_run(
        self,
        run: Run,
        *,
        status: str,
        jobs_scraped: int = 0,
        jobs_new: int = 0,
        error: str | None = None,
    ) -> Run:
        """Close a discovery run and persist its outcome."""
        run.finished_at = datetime.now(UTC)
        run.status = status
        run.jobs_scraped = jobs_scraped
        run.jobs_new = jobs_new
        run.error = error
        self.session.flush()
        return run

    def upsert_job(self, posting: NormalizedPosting) -> tuple[Job, bool]:
        """Insert or refresh a job keyed on ``job_url``."""
        job = self.session.execute(
            select(Job).where(Job.job_url == posting.job_url)
        ).scalar_one_or_none()
        created = job is None
        if job is None:
            job = Job(job_url=posting.job_url, source=posting.source, title=posting.title)
            self.session.add(job)
        job.source = posting.source
        job.title = posting.title
        job.company = posting.company
        job.location = posting.location
        job.city = posting.city
        job.is_remote = posting.is_remote
        job.description = posting.description
        job.posted_at = posting.posted_at
        job.salary_min = posting.salary_min
        job.salary_max = posting.salary_max
        job.currency = posting.currency
        job.category = posting.category
        job.country = posting.country
        job.internship_type = posting.internship_type
        job.eligibility = posting.eligibility
        job.application_method = posting.application_method
        job.apply_to = posting.apply_to
        job.last_seen = datetime.now(UTC)
        self.session.flush()
        return job, created

    def upsert_company(
        self,
        name: str,
        *,
        domain: str | None = None,
        industry: str | None = None,
        size: str | None = None,
        is_startup: bool | None = None,
        tech_stack: list[str] | None = None,
        notes: str | None = None,
        source: str | None = None,
    ) -> Company:
        """Insert or update a company keyed on its unique ``name``."""
        company = self.session.execute(
            select(Company).where(Company.name == name)
        ).scalar_one_or_none()
        if company is None:
            company = Company(name=name)
            self.session.add(company)
        for attr, value in {
            "domain": domain,
            "industry": industry,
            "size": size,
            "is_startup": is_startup,
            "tech_stack": tech_stack,
            "notes": notes,
            "source": source,
        }.items():
            if value is not None:
                setattr(company, attr, value)
        self.session.flush()
        return company
