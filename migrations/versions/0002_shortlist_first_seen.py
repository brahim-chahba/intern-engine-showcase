"""expose first_seen on vw_daily_shortlist

Adds ``first_seen`` to the daily-shortlist view so the read-only control panel
(`web/`) can rank by recency and flag freshly-discovered listings. ``first_seen``
is the only minute-accurate freshness signal we have (job-board ``posted_at`` is
day-resolution). The column is appended last so ``CREATE OR REPLACE VIEW`` remains
valid against an already-existing view (Postgres only allows new columns at the end).

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-15
"""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_UP = """
CREATE OR REPLACE VIEW internship.vw_daily_shortlist AS
SELECT id, source, job_url, title, company, company_id, city, is_remote,
       category, match_score, posted_at, last_seen, status, first_seen
FROM internship.jobs
WHERE status IN ('new', 'shortlisted')
  AND match_score IS NOT NULL
ORDER BY match_score DESC, last_seen DESC;
"""

_DOWN = """
CREATE OR REPLACE VIEW internship.vw_daily_shortlist AS
SELECT id, source, job_url, title, company, company_id, city, is_remote,
       category, match_score, posted_at, last_seen, status
FROM internship.jobs
WHERE status IN ('new', 'shortlisted')
  AND match_score IS NOT NULL
ORDER BY match_score DESC, last_seen DESC;
"""


def upgrade() -> None:
    # 0001 applies the *current* init_schema.sql, whose view may already carry later
    # columns; CREATE OR REPLACE cannot drop them, so recreate the view outright.
    op.execute("DROP VIEW IF EXISTS internship.vw_daily_shortlist")
    op.execute(_UP)


def downgrade() -> None:
    # CREATE OR REPLACE cannot drop a column; replace the whole view definition.
    op.execute("DROP VIEW IF EXISTS internship.vw_daily_shortlist")
    op.execute(_DOWN)
