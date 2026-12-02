-- Internship Engine — warehouse DDL (SPECIFICATION.md §5).
--
-- This file is the canonical bootstrap for the warehouse. It is:
--   * mounted into the Postgres container's /docker-entrypoint-initdb.d, and
--   * applied by the test fixture (tests/conftest.py) and the baseline Alembic
--     migration (migrations/versions/0001_initial.py).
--
-- It is written to be IDEMPOTENT (IF NOT EXISTS / CREATE OR REPLACE) so it can
-- be applied twice without error (proven by tests/test_schema.py). Future schema
-- CHANGES go through Alembic migrations, never an ad-hoc ALTER (CLAUDE.md §4).
--
-- The schema name below must match $DB_SCHEMA (.env / config). Default: internship.

CREATE SCHEMA IF NOT EXISTS internship;

SET search_path TO internship, public;

-- ---------------------------------------------------------------------------
-- companies — one row per organisation (discovered or hand-seeded)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS internship.companies (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,                  -- natural key
    domain      TEXT,
    size        TEXT,                                  -- e.g. "11-50" (range strings)
    industry    TEXT,
    location    TEXT,
    is_startup  BOOLEAN NOT NULL DEFAULT FALSE,
    tech_stack  TEXT[] NOT NULL DEFAULT '{}',
    notes       TEXT,
    source      TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- jobs — one row per unique posting, deduped on job_url
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS internship.jobs (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source       TEXT NOT NULL,                        -- indeed/linkedin/wttj/rekrute/glassdoor
    job_url      TEXT NOT NULL UNIQUE,                 -- dedupe key
    title        TEXT NOT NULL,
    company      TEXT,
    company_id   BIGINT REFERENCES internship.companies (id),
    location     TEXT,
    city         TEXT,                                 -- normalized (incl. "remote")
    is_remote    BOOLEAN NOT NULL DEFAULT FALSE,
    description  TEXT,
    posted_at    TIMESTAMPTZ,
    salary_min   NUMERIC,
    salary_max   NUMERIC,
    currency     TEXT,
    category     TEXT,                                 -- AI_ML/Backend/Software/Data/Other
    match_score  NUMERIC(5, 2),                        -- 0–100, set by matching layer
    first_seen   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen    TIMESTAMPTZ NOT NULL DEFAULT now(),
    notified_at  TIMESTAMPTZ,
    status       TEXT NOT NULL DEFAULT 'new',          -- new/shortlisted/applied/skipped
    cv_variant   TEXT,                                 -- best-matching CV variant (ranking)
    country      TEXT,                                 -- ISO code / REMOTE / OTHER
    internship_type TEXT,                              -- pfe / internship / work_study
    eligibility  TEXT,                                 -- eligible / possibly_eligible / ineligible / unknown
    application_method TEXT,                           -- external_url / email / form
    apply_to     TEXT                                  -- email address or form URL when not a link
);

-- Keep existing databases in lockstep with the canonical bootstrap.
ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS notified_at TIMESTAMPTZ;
ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS cv_variant TEXT;
ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS country TEXT;
ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS internship_type TEXT;
ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS eligibility TEXT;
ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS application_method TEXT;
ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS apply_to TEXT;

CREATE INDEX IF NOT EXISTS ix_jobs_status      ON internship.jobs (status);
CREATE INDEX IF NOT EXISTS ix_jobs_match_score ON internship.jobs (match_score DESC);
CREATE INDEX IF NOT EXISTS ix_jobs_company_id  ON internship.jobs (company_id);

-- ---------------------------------------------------------------------------
-- applications — one row per job we draft/apply to
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS internship.applications (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id         BIGINT NOT NULL REFERENCES internship.jobs (id),
    cv_path        TEXT,
    email_draft_id TEXT,
    applied_at     TIMESTAMPTZ,
    status         TEXT NOT NULL DEFAULT 'drafted',    -- drafted/applied/responded/interview/offer/rejected
    next_action_at TIMESTAMPTZ,
    notes          TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_applications_job_id ON internship.applications (job_id);
CREATE INDEX IF NOT EXISTS ix_applications_status ON internship.applications (status);

-- ---------------------------------------------------------------------------
-- connections — from the user's LinkedIn data export (CSV only, no scraping)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS internship.connections (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name       TEXT NOT NULL,
    current_company TEXT,
    current_title   TEXT,
    email           TEXT,
    connected_on    DATE,
    is_alumni       BOOLEAN NOT NULL DEFAULT FALSE,
    referral_score  NUMERIC,
    suggested_ask   TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- runs — pipeline observability (fail-soft logging target, CLAUDE.md §5)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS internship.runs (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dag_run_id     TEXT,
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at    TIMESTAMPTZ,
    jobs_scraped   INTEGER NOT NULL DEFAULT 0,
    jobs_new       INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'running',    -- running/success/failed
    error          TEXT
);

-- Retire the old follow-up view without deleting historical contact/outreach rows.
DROP VIEW IF EXISTS internship.vw_pending_followups;
-- CREATE OR REPLACE cannot remove the retired outreach metric columns from a view.
DROP VIEW IF EXISTS internship.vw_run_health;

-- ---------------------------------------------------------------------------
-- Views for digest / tracker (read-only consumers, SPECIFICATION.md §5)
-- ---------------------------------------------------------------------------
-- first_seen (when the engine first discovered the posting) is exposed so the
-- control panel can rank by recency and flag freshly-seen listings — the only
-- minute-accurate freshness signal we have (board posted_at is day-resolution).
-- It is appended LAST so CREATE OR REPLACE stays valid on an existing view.
CREATE OR REPLACE VIEW internship.vw_daily_shortlist AS
SELECT id, source, job_url, title, company, company_id, city, is_remote,
       category, match_score, posted_at, last_seen, status, first_seen, notified_at,
       cv_variant
FROM internship.jobs
WHERE status IN ('new', 'shortlisted')
  AND match_score IS NOT NULL
ORDER BY match_score DESC, last_seen DESC;

CREATE OR REPLACE VIEW internship.vw_active_applications AS
SELECT a.id, a.job_id, j.title, j.company, a.status, a.cv_path,
       a.applied_at, a.next_action_at, a.notes
FROM internship.applications a
JOIN internship.jobs j ON j.id = a.job_id
WHERE a.status NOT IN ('rejected', 'offer')
ORDER BY a.next_action_at NULLS LAST;

CREATE OR REPLACE VIEW internship.vw_top_referrers AS
SELECT id, full_name, current_company, current_title, is_alumni,
       referral_score, suggested_ask
FROM internship.connections
WHERE referral_score IS NOT NULL
ORDER BY referral_score DESC;

CREATE OR REPLACE VIEW internship.vw_run_health AS
SELECT id, dag_run_id, started_at, finished_at,
       EXTRACT(EPOCH FROM (finished_at - started_at)) AS duration_seconds,
       jobs_scraped, jobs_new, status, error
FROM internship.runs
ORDER BY started_at DESC;
