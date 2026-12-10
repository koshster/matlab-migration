"""student accommodations and score overrides

Revision ID: d5e9f2a1b4c8
Revises: c4d81f0a7e35
Create Date: 2026-12-09 20:55:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d5e9f2a1b4c8"
down_revision: str | None = "c4d81f0a7e35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "student_assignments",
        sa.Column("due_at_override", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "student_assignments",
        sa.Column("extra_attempts", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "student_assignments",
        sa.Column("score_override", sa.Float(), nullable=True),
    )
    op.add_column(
        "student_assignments",
        sa.Column("override_reason", sa.String(length=512), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("student_assignments", "override_reason")
    op.drop_column("student_assignments", "score_override")
    op.drop_column("student_assignments", "extra_attempts")
    op.drop_column("student_assignments", "due_at_override")
