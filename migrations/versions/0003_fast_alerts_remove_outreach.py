"""track delivered alerts and remove the retired outreach subsystem

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-24
"""

from __future__ import annotations

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


_UP = """
ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS notified_at TIMESTAMPTZ;
DROP VIEW IF EXISTS internship.vw_pending_followups;
DROP VIEW IF EXISTS internship.vw_run_health;

-- Retired outreach tables are deliberately left untouched so upgrades never destroy
-- historical user data. New databases no longer create them and application code ignores them.
CREATE OR REPLACE VIEW internship.vw_daily_shortlist AS
SELECT id, source, job_url, title, company, company_id, city, is_remote,
       category, match_score, posted_at, last_seen, status, first_seen, notified_at
FROM internship.jobs
WHERE status IN ('new', 'shortlisted')
  AND match_score IS NOT NULL
ORDER BY match_score DESC, last_seen DESC;

CREATE VIEW internship.vw_run_health AS
SELECT id, dag_run_id, started_at, finished_at,
       EXTRACT(EPOCH FROM (finished_at - started_at)) AS duration_seconds,
       jobs_scraped, jobs_new, status, error
FROM internship.runs
ORDER BY started_at DESC;
"""

_DOWN = """
DROP VIEW IF EXISTS internship.vw_daily_shortlist;
DROP VIEW IF EXISTS internship.vw_run_health;
ALTER TABLE internship.jobs DROP COLUMN IF EXISTS notified_at;
CREATE OR REPLACE VIEW internship.vw_daily_shortlist AS
SELECT id, source, job_url, title, company, company_id, city, is_remote,
       category, match_score, posted_at, last_seen, status, first_seen
FROM internship.jobs
WHERE status IN ('new', 'shortlisted')
  AND match_score IS NOT NULL
ORDER BY match_score DESC, last_seen DESC;

-- The pre-0003 view also exposed contacts_found/drafts_created, but those columns only
-- exist on databases created before the outreach removal, so the downgrade omits them.
CREATE VIEW internship.vw_run_health AS
SELECT id, dag_run_id, started_at, finished_at,
       EXTRACT(EPOCH FROM (finished_at - started_at)) AS duration_seconds,
       jobs_scraped, jobs_new, status, error
FROM internship.runs
ORDER BY started_at DESC;
"""


def upgrade() -> None:
    op.execute(_UP)


def downgrade() -> None:
    op.execute(_DOWN)
