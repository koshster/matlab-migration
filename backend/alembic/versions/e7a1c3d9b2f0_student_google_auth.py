"""student google auth fields

Revision ID: e7a1c3d9b2f0
Revises: d5e9f2a1b4c8
Create Date: 2026-12-11 12:45:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e7a1c3d9b2f0"
down_revision: str | None = "d5e9f2a1b4c8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("students", sa.Column("email", sa.String(length=255), nullable=True))
    op.add_column("students", sa.Column("google_sub", sa.String(length=255), nullable=True))
    op.create_index(op.f("ix_students_email"), "students", ["email"], unique=True)
    op.create_index(op.f("ix_students_google_sub"), "students", ["google_sub"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_students_google_sub"), table_name="students")
    op.drop_index(op.f("ix_students_email"), table_name="students")
    op.drop_column("students", "google_sub")
    op.drop_column("students", "email")
