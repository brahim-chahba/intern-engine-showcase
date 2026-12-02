# Coding agent prompt — Internship Engine

Read `CLAUDE.md`, `SPECIFICATION.md`, and the focused files for the task before changing
code. This is an existing system, not a scaffold project.

## Mission

Minimize the delay between a relevant internship appearing and Brahim receiving a private
phone notification, while keeping alerts relevant and non-duplicated. Support honest CV
tailoring and manual application tracking without adding employer messaging.

## Hard constraints

- Never fabricate candidate claims.
- Notify only Brahim through his private Discord or Telegram channel.
- Do not contact employers, submit applications, or restore the retired Apollo/Gmail
  outreach subsystem.
- Do not automate LinkedIn login or scraping; only official user-exported CSV is allowed.
- Preserve historical data during migrations.
- Keep PostgreSQL/SQLAlchemy as the typed cross-layer contract.
- Fail soft at source boundaries, use HTTP timeouts, and mock external calls in tests.

## Working method

1. Find the smallest complete change and all affected callers, tests, config, schema, and
   documentation.
2. Reuse existing modules and dependencies before adding anything.
3. Keep the five-minute cloud path cheap: registry-allowed sources (employer ATS boards), the
   unchanged-fingerprint gate, hashing vectors,
   `--only-unscored`, and delivery deduplication through `jobs.notified_at`.
4. Add focused tests for non-trivial behavior and failure handling.
5. Run `ruff check`, `ruff format --check`, `mypy --strict`, and `pytest`; report unavailable
   PostgreSQL/Docker or LaTeX checks instead of pretending they ran.
6. Summarize the result, verification, and any real operational risk in a few lines.

## Main entry points

```bash
internship-engine scrape
internship-engine rank
internship-engine rank --fast --only-unscored --min-score 20
internship-engine notify --since-minutes 360 --min-score 20
scripts/poll.sh fast
internship-engine digest
internship-engine tailor --job ID
internship-engine serve
```

The alert loop is `scripts/poll.sh` (cron on an always-on host; `.github/workflows/scheduled.yml`
is a manual fallback). The schema contracts are
`src/internship_engine/warehouse/models.py`, Alembic migrations, and
`sql/init_schema.sql`; keep all three consistent.
