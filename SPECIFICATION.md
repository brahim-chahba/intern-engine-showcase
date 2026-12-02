# Internship Engine specification

## 1. Purpose

Internship Engine is Brahim's single-user internship-search accelerator. Its primary job is
to discover relevant roles and notify him as soon as practical. It also ranks the backlog,
tailors an evidence-based CV, tracks applications, ranks referral candidates from an
official LinkedIn export, and exposes a read-only dashboard.

The product does **not** find employer contacts, create cold messages, send employer email,
or submit applications. The former Apollo/Gmail outreach subsystem is retired.

## 2. Success criteria

1. A newly ingested high-fit role reaches Brahim's private Discord/Telegram once.
2. The frequent cloud loop targets five-minute polling and avoids ML/scraping extras.
3. Re-running any stage does not duplicate jobs or delivered alerts.
4. One blocked source does not abort other sources.
5. Candidate claims in CV output are confirmed and defensible.
6. Historical warehouse rows survive upgrades.

Five-minute polling is not a guaranteed end-to-end SLA: GitHub Actions can delay scheduled
runs and each upstream source controls when a posting enters its feed.

## 3. System shape

```text
                   +----------------------+
GitHub Actions --->| Typer commands       |<--- Airflow / local shell
                   +----------+-----------+
                              |
             +----------------+----------------+
             |                                 |
      discovery sources                 support tools
             |                    CV / network / tracker / web
             v                                 |
       PostgreSQL jobs <--- matching ----------+
             |
             v
      candidate notifier
      Discord / Telegram
```

PostgreSQL schema `internship` is the contract between layers. Production behavior is
exposed as normal Python functions and thin Typer commands so local and scheduled runs use
the same code.

## 4. Fast alert path

`scripts/poll.sh` runs from cron on an always-on host — `fast` every five minutes,
`full` (adds the Adzuna and Jooble APIs) every 30 minutes. `.github/workflows/scheduled.yml` runs the
same script on manual dispatch only:

1. `init-db` applies the idempotent canonical schema (once per host; every manual run).
2. `scrape` reads the employer ATS boards in `config/employers.yaml` (Greenhouse, Lever,
   Ashby, SmartRecruiters, Recruitee, Personio), keeps tech internships that are not clearly
   out of reach, and with `--gate` stops without touching the database if nothing changed;
   the `full` tier adds Adzuna and Jooble.
3. `rank --fast --only-unscored --min-score 20` uses a 512-dimensional hashing vector and
   scores only rows with no previous score.
4. `notify --since-minutes 360 --min-score 20` selects fresh, undelivered matches and sends
   one compact alert.
5. After the notifier succeeds, all included jobs receive `notified_at = now()`. A failed
   notifier leaves them unmarked so a later run retries.

On a new warehouse, `notify --baseline` (or `BASELINE=1 scripts/poll.sh full`) marks the
existing backlog as notified without sending.

The path installs only core dependencies. It must not download sentence-transformer
models or invoke broad job-board scraping.

## 5. Full discovery and ranking

### Discovery

Sources are governed by the source registry `config/source_catalog.json` (149 researched
sources): an adapter runs only if its catalog access mode is `official_api`, `public_ats`
or `rss`. Active: six employer ATS adapters over `config/employers.yaml`, plus Adzuna and
Jooble when keys are set. LinkedIn and Indeed (`manual_or_alerts`) and discovery-only
portals such as ReKrute and Welcome to the Jungle are blocked and stay manual search
destinations. Each posting is classified (country, PFE/internship/work-study, eligibility
for a Moroccan non-EU student) and only tech internships are stored. Sources return
`RawPosting`, which is normalized and upserted by `job_url`. Existing rows refresh content
and `last_seen` while preserving state owned by ranking/notification.

Location exclusions and geography normalization run before persistence. An unknown or
failed source is recorded on the `runs` row and does not abort the remaining sources.

### Matching

The normal local ranker parses the base CV and uses a cached sentence-transformer model.
The fast ranker uses deterministic hashing vectors with no extra dependency. Both feed the
same cosine/rule scoring function and write a 0–100 `match_score`.

Each job is scored against every CV variant in `cv/variants/` (one CV per target
position; `paths.cv_base` if the folder is empty). The best score is kept and its variant
name is written to `jobs.cv_variant`, shown in alerts and used by `tailor` as its base.

Configured boosts cover target skills, internship title signals, recency, remote status,
and target companies. Ranking accepts a threshold override and shortlist-size override.
`--only-unscored` is intended for frequent automation; a normal local run can recompute the
whole rankable warehouse.

## 6. Candidate alerts

A notifier implements `send_alert(FreshAlert)`. Discord is preferred when a webhook is
configured; Telegram is the fallback. HTTP calls have explicit timeouts and bounded
retries for transient failures.

Fresh selection requires:

- `match_score >= threshold`
- `first_seen` within the requested window
- status `new` or `shortlisted`
- `notified_at IS NULL`

Alerts include score, title, company, location/remote label, and application URL. Empty
selections send nothing. `--dry-run` renders the selection and never marks delivery.

## 7. Supporting workflows

### CV tailoring

`cv/tailor.py` delegates to the `offermaxing` workflow. It uses confirmed evidence from
`config/candidate.yaml`, does not place a target company name inside the CV body, and
compiles LaTeX to verify the final page count when a TeX toolchain is available.

### Applications and digest

The application tracker enforces legal state transitions and keeps application timestamps
and next actions. The digest reads warehouse views and renders the ranked shortlist,
suggested referrers, and active applications. There is no outreach follow-up section.

### Network

The network layer imports only the user's official LinkedIn `Connections.csv`, marks
alumni through configured education evidence, and ranks potential referrers. It never logs
into or scrapes LinkedIn.

### Dashboard

The optional FastAPI dashboard is read-only. It displays the shortlist, referrers, active
applications, and run health. It binds to localhost by default.

## 8. Warehouse contract

Core tables:

- `companies` — normalized company metadata and optional target-company evidence
- `jobs` — source URL natural key, normalized posting fields, score, timestamps, status,
  and nullable `notified_at`
- `applications` — one manual application workflow per job
- `connections` — user-exported professional network rows and referral score
- `runs` — discovery/ranking observability and errors

Core views:

- `vw_daily_shortlist`
- `vw_active_applications`
- `vw_top_referrers`
- `vw_run_health`

New databases do not create contact or outreach tables. Upgrade migrations deliberately
leave any old contact/outreach table data untouched, while no active model, command, view,
or service reads it.

Schema changes require aligned edits to SQLAlchemy models, Alembic, canonical bootstrap
SQL, consumers, and tests. Routine initialization and migration must not delete user data.

## 9. Configuration and secrets

YAML:

- `settings.yaml` — geographies, matching, discovery, and paths
- `search_terms.yaml` — role and stack terms
- `target_companies.yaml` — optional scoring targets
- `candidate.yaml` — confirmed candidate evidence

Environment:

- `DATABASE_URL`, `DB_SCHEMA`
- optional source credentials such as `INDEED_API_KEY`
- `DISCORD_WEBHOOK_URL`, or `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`

Secrets are never committed. Apollo and Gmail credentials are not accepted by active
settings.

## 10. Quality and safety requirements

- Python 3.11+, SQLAlchemy 2, Pydantic settings, Typer, `httpx`, and structured logging.
- `ruff`, formatting, `mypy --strict`, and pytest are required gates.
- Unit tests use fakes, injected clients, and saved fixtures rather than live network calls.
- PostgreSQL integration tests run against `TEST_DATABASE_URL`, testcontainers, or CI's
  database and skip explicitly if none is available.
- Discovery upserts and notification deduplication need repeat-run tests.
- A source failure, malformed posting, or one scoring failure is isolated and logged.
- No employer messaging, application submission, candidate fabrication, or automated
  LinkedIn access may be introduced.

## 11. Operational commands

```bash
internship-engine init-db
internship-engine scrape [--source SOURCE]
internship-engine rank [--fast] [--only-unscored] [--min-score N]
internship-engine notify [--since-minutes N] [--min-score N] [--dry-run] [--baseline]
scripts/poll.sh fast|full
internship-engine tailor --job ID
internship-engine digest
internship-engine load-connections --csv PATH
internship-engine serve
```

The local daily Airflow DAG runs discovery, full ranking, and digest generation. The GitHub
workflow is the separate low-latency alert path.
