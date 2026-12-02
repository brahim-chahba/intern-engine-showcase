"""record the best-matching CV variant per job

Ranking scores each job against every CV variant (``cv/variants/*``) and stores the
winner in ``jobs.cv_variant`` so alerts and tailoring know which CV to start from.
The column is appended last to the shortlist view, so CREATE OR REPLACE stays valid.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-27
"""

from __future__ import annotations

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_VIEW = """
CREATE OR REPLACE VIEW internship.vw_daily_shortlist AS
SELECT id, source, job_url, title, company, company_id, city, is_remote,
       category, match_score, posted_at, last_seen, status, first_seen, notified_at{extra}
FROM internship.jobs
WHERE status IN ('new', 'shortlisted')
  AND match_score IS NOT NULL
ORDER BY match_score DESC, last_seen DESC;
"""


def upgrade() -> None:
    op.execute("ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS cv_variant TEXT")
    op.execute(_VIEW.format(extra=",\n       cv_variant"))


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS internship.vw_daily_shortlist")
    op.execute(_VIEW.format(extra=""))
    op.execute("ALTER TABLE internship.jobs DROP COLUMN IF EXISTS cv_variant")
