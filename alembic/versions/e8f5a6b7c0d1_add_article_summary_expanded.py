"""add summary_expanded and summary_expanded_model to articles

Revision ID: e8f5a6b7c0d1
Revises: d7e4f5a6b8c9
Create Date: 2026-04-26 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e8f5a6b7c0d1"
down_revision: str | None = "d7e4f5a6b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add summary_expanded (~80-token rich abstract) and the model that produced it.

    Both columns nullable so the existing 8,682 rows stay valid with NULL.
    No index — pgvector lands later as a separate migration over the embedding,
    not the text itself.
    """
    op.add_column(
        "articles",
        sa.Column("summary_expanded", sa.Text(), nullable=True),
    )
    op.add_column(
        "articles",
        sa.Column("summary_expanded_model", sa.String(50), nullable=True),
    )


def downgrade() -> None:
    """Drop the expanded summary columns."""
    op.drop_column("articles", "summary_expanded_model")
    op.drop_column("articles", "summary_expanded")
