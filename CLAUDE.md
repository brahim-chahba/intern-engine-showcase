# CLAUDE.md — Internship Engine engineering rules

## Mission

Help Brahim find AI, backend, and software internships in Morocco or remotely with the
least delay and noise. The critical path is:

```text
discover -> deduplicate -> rank -> notify Brahim once
```

CV tailoring and application tracking support the search, but may never slow the frequent
alert path.

## Non-negotiable rules

1. **No fabrication.** Candidate claims and CV content must trace to confirmed evidence.
2. **Candidate alerts only.** The system may notify Brahim through his private Discord or
   Telegram channel. It must not contact employers, submit applications, or add mass
   messaging. The retired Apollo/Gmail outreach feature must not return.
3. **Scraping limits (user decision 2026-11-29).** Public job pages may be scraped when
   `discovery.allow_scrapers` is on (PC poller only, a few polite requests per cycle). Never
   automate a login (LinkedIn or any site), never work around a block, CAPTCHA or bot
   challenge, and LinkedIn network data still comes only from the official CSV export.
4. **The warehouse is the contract.** Layers communicate through typed SQLAlchemy rows, not
   imports of each other's internals.
5. **Fail soft and log.** A broken external source must not abort other sources. Every HTTP
   call needs a timeout; transient notification failures may retry with a cap.
6. **Preserve user data.** Schema migrations must not silently delete historical rows.

## Architecture

```text
GitHub Actions / Airflow / Typer CLI
                    |
  discovery -> PostgreSQL jobs -> matching -> notify
                    |
       CV / applications / digest / network / dashboard
```

- `discovery` normalizes postings and upserts on `jobs.job_url`.
- `matching` reads jobs and writes `match_score` plus shortlist status.
- `notify` reads fresh scored jobs, sends only to Brahim, and sets `notified_at` only after
  successful delivery.
- `cv` delegates to the `offermaxing` workflow and verifies generated LaTeX output.
- `tracker`, `digest`, `network`, and `web` support manual application work.
- PostgreSQL schema `internship` is defined by SQLAlchemy models, Alembic, and
  `sql/init_schema.sql`; keep them aligned.

## Fast-alert invariant

The poll path (`scripts/poll.sh`, run by cron on an always-on host) must stay lightweight:
core dependencies, compliant public sources, dependency-free hashing vectors, and only jobs
whose `match_score` is null. The
current target cadence is five minutes. Durable `notified_at` deduplication is mandatory;
a notifier failure must leave the job eligible for retry.

The full local path may use all configured sources and sentence-transformer embeddings.
Do not make the cloud path install those expensive extras without measured justification.

## Technical conventions

- Python 3.11+, complete type annotations, SQLAlchemy 2, Alembic, Pydantic settings.
- Typer commands are the public entry points used by humans and orchestration.
- `httpx` with explicit timeouts; `tenacity` only for bounded transient retries.
- Structured logging; `print`/`typer.echo` only for CLI presentation.
- Secrets come from environment variables and are documented in `.env.example`.
- No live network calls in tests. Use injected clients, fakes, and saved fixtures.
- Prefer the smallest change that solves the current requirement. Do not add speculative
  abstractions, services, or dependencies.

## Data and idempotency

- Repeated discovery updates `last_seen`; it never duplicates a `job_url`.
- Existing scores can be recomputed locally, while frequent automation uses
  `rank --only-unscored`.
- A delivered job is not alerted again unless `notified_at` is explicitly cleared.
- Never delete jobs, runs, applications, or retired historical data in a routine migration.
- Embeddings are cached by model and content hash.

## Definition of done

Before reporting a code change complete:

1. Update the implementation, callers, config, schema/migration, and documentation that the
   behavior actually touches.
2. Add the smallest useful happy-path and edge/failure tests for non-trivial logic.
3. Run `ruff check`, `ruff format --check`, `mypy --strict`, and `pytest`.
4. State skipped integration checks plainly; Docker/PostgreSQL and `pdflatex` checks cannot
   be claimed when those tools are unavailable.
5. Review the diff for secrets, destructive SQL, stale outreach references, and accidental
   expensive work in the fast path.

## Commands

```bash
make check
make up / make down
internship-engine scrape
internship-engine rank
internship-engine rank --fast --only-unscored --min-score 20
internship-engine notify --since-minutes 360 --min-score 20
scripts/poll.sh fast   # the 5-minute alert cycle: employer ATS boards (full = + Adzuna/Jooble)
internship-engine sources --automatable   # source registry (config/source_catalog.json)
internship-engine digest
internship-engine tailor --job ID
internship-engine serve
```

Generated Graphify output, `.env`, `data/**`, and generated CVs are local artifacts and
must not be committed.
