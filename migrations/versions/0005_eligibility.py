"""classify jobs: country, internship type, eligibility

Discovery now records where a posting is (ISO code, REMOTE or OTHER), what kind of
role it is (pfe / internship / work_study) and whether a Moroccan non-EU final-year
student can take it (eligible / possibly_eligible / ineligible / unknown). Notify skips
ineligible jobs. Columns only; existing rows stay untouched (NULL = not yet classified).

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-28
"""

from __future__ import annotations

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_COLUMNS = ("country", "internship_type", "eligibility")


def upgrade() -> None:
    for column in _COLUMNS:
        op.execute(f"ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS {column} TEXT")


def downgrade() -> None:
    for column in _COLUMNS:
        op.execute(f"ALTER TABLE internship.jobs DROP COLUMN IF EXISTS {column}")
