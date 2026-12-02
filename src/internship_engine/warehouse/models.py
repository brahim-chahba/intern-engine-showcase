"""SQLAlchemy ORM models — the typed contract between layers (SPECIFICATION.md §5).

The models define the typed *column* contract — names, types, nullability, defaults,
the natural-key uniqueness on ``companies.name``/``jobs.job_url`` — and mirror
``sql/init_schema.sql``. Layers communicate only through these typed rows; no layer
imports another layer's internals (CLAUDE.md law #4).

The schema name is read from ``$DB_SCHEMA`` (default ``internship``) so the ORM and
the DDL stay in lockstep without importing the config layer here.
"""

from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, MetaData, Numeric, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, TIMESTAMP
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

#: Postgres schema that holds every warehouse table. Must match ``init_schema.sql``.
SCHEMA: str = os.environ.get("DB_SCHEMA", "internship")

_TZ = TIMESTAMP(timezone=True)


class Base(DeclarativeBase):
    """Declarative base; all tables live in the configured warehouse schema."""

    metadata = MetaData(schema=SCHEMA)


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    domain: Mapped[str | None] = mapped_column(Text)
    size: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(Text)
    is_startup: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tech_stack: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(_TZ, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(_TZ, nullable=False, server_default=func.now())

    jobs: Mapped[list[Job]] = relationship(back_populates="company_ref")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    job_url: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    company: Mapped[str | None] = mapped_column(Text)
    company_id: Mapped[int | None] = mapped_column(ForeignKey(Company.id))
    location: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    is_remote: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    description: Mapped[str | None] = mapped_column(Text)
    posted_at: Mapped[datetime | None] = mapped_column(_TZ)
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric)
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric)
    currency: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    match_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    first_seen: Mapped[datetime] = mapped_column(_TZ, nullable=False, server_default=func.now())
    last_seen: Mapped[datetime] = mapped_column(_TZ, nullable=False, server_default=func.now())
    notified_at: Mapped[datetime | None] = mapped_column(_TZ)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="new")
    cv_variant: Mapped[str | None] = mapped_column(Text)  # best-matching CV, set by ranking
    country: Mapped[str | None] = mapped_column(Text)  # ISO code, "REMOTE" or "OTHER"
    internship_type: Mapped[str | None] = mapped_column(Text)  # pfe/internship/work_study
    eligibility: Mapped[str | None] = mapped_column(Text)  # eligible/possibly_eligible/...
    application_method: Mapped[str | None] = mapped_column(Text)  # external_url/email/form
    apply_to: Mapped[str | None] = mapped_column(Text)  # email address or form URL, if any

    company_ref: Mapped[Company | None] = relationship(back_populates="jobs")


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey(Job.id), nullable=False)
    cv_path: Mapped[str | None] = mapped_column(Text)
    email_draft_id: Mapped[str | None] = mapped_column(Text)
    applied_at: Mapped[datetime | None] = mapped_column(_TZ)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="drafted")
    next_action_at: Mapped[datetime | None] = mapped_column(_TZ)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(_TZ, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(_TZ, nullable=False, server_default=func.now())


class Connection(Base):
    __tablename__ = "connections"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    current_company: Mapped[str | None] = mapped_column(Text)
    current_title: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    connected_on: Mapped[date | None] = mapped_column()
    is_alumni: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    referral_score: Mapped[Decimal | None] = mapped_column(Numeric)
    suggested_ask: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(_TZ, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(_TZ, nullable=False, server_default=func.now())


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dag_run_id: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(_TZ, nullable=False, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(_TZ)
    jobs_scraped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    jobs_new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="running")
    error: Mapped[str | None] = mapped_column(Text)


#: Every mapped table, in dependency order — handy for tests and bulk ops.
ALL_MODELS: tuple[type[Base], ...] = (
    Company,
    Job,
    Application,
    Connection,
    Run,
)
