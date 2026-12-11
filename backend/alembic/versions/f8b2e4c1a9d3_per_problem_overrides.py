"""per-problem score overrides on student_assignments

Revision ID: f8b2e4c1a9d3
Revises: e7a1c3d9b2f0
Create Date: 2026-12-11 14:05:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f8b2e4c1a9d3"
down_revision: str | None = "e7a1c3d9b2f0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "student_assignments",
        sa.Column("problem_overrides", sa.JSON(), server_default="{}", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("student_assignments", "problem_overrides")
