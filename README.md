# Internship Engine

[![CI](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)

A self-hosted pipeline that discovers job listings, normalizes and deduplicates them, ranks each opportunity against configurable candidate profiles, and sends useful alerts once.

[![Internship Engine architecture](docs/architecture.svg)](docs/architecture.html)

## How it works

1. **Discover** — adapters collect listings from ATS boards, APIs, feeds, and permitted public pages.
2. **Normalize** — typed records enter one consistent schema and duplicate listings are merged.
3. **Rank** — configurable rules and semantic similarity score each new opportunity.
4. **Notify** — shortlisted matches are claimed atomically and delivered once; failed sends remain retryable.

## Why it is reliable

- Independent source adapters fail softly, so one unavailable source does not stop a polling cycle.
- Idempotent upserts and cross-source deduplication keep the warehouse clean.
- Concurrent workers use PostgreSQL row locking to prevent duplicate alerts.
- Lightweight fingerprints skip unchanged sources before waking the database.
- Migrations, static analysis, unit tests, and PostgreSQL integration tests run in CI.
- Credentials and private candidate data stay in environment variables or secret storage.

## Run locally

```bash
pip install -e ".[dev,web]"
cp .env.example .env
internship-engine init-db
BASELINE=1 scripts/poll.sh full
scripts/poll.sh fast
```

The baseline run records existing listings without alerting on old inventory. Source adapters, schedules, ranking profiles, thresholds, and notification channels are configurable.

## Stack

Python · PostgreSQL · SQLAlchemy · Alembic · Pydantic · Typer · FastAPI · Docker · GitHub Actions

## Responsible operation

Use only sources whose terms permit automation. The project does not bypass authentication, CAPTCHAs, or access controls, and it does not contact employers or submit applications.
