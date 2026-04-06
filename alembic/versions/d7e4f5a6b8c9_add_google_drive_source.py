"""widen articles.source column for google_drive value

Revision ID: d7e4f5a6b8c9
Revises: c6d3e4f5a7b8
Create Date: 2026-04-06 18:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d7e4f5a6b8c9"
down_revision: str | None = "c6d3e4f5a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Widen articles.source from VARCHAR(6) to VARCHAR(20) for google_drive."""
    op.alter_column(
        "articles",
        "source",
        type_=sa.String(20),
        existing_type=sa.String(6),
        existing_nullable=False,
    )


def downgrade() -> None:
    """Restore articles.source to VARCHAR(6)."""
    op.alter_column(
        "articles",
        "source",
        type_=sa.String(6),
        existing_type=sa.String(20),
        existing_nullable=False,
    )
