"""how to apply: application_method (external_url / email / form) and apply_to

Moroccan employer campaigns (e.g. on Dreamjob.ma) are often answered by email or a form
rather than an ATS link. Columns only; existing rows stay untouched.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-28
"""

from __future__ import annotations

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_COLUMNS = ("application_method", "apply_to")


def upgrade() -> None:
    for column in _COLUMNS:
        op.execute(f"ALTER TABLE internship.jobs ADD COLUMN IF NOT EXISTS {column} TEXT")


def downgrade() -> None:
    for column in _COLUMNS:
        op.execute(f"ALTER TABLE internship.jobs DROP COLUMN IF EXISTS {column}")
