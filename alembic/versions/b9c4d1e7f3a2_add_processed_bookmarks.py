"""add processed_bookmarks table

Revision ID: b9c4d1e7f3a2
Revises: 8f2f6bb8f2ea
Create Date: 2026-06-07 00:00:00.000000

Author: Leif Naess
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b9c4d1e7f3a2"
down_revision: str | None = "8f2f6bb8f2ea"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create processed_bookmarks table."""
    op.create_table(
        "processed_bookmarks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tweet_id", sa.String(length=50), nullable=False),
        sa.Column("author_handle", sa.String(length=255), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column("notion_page_id", sa.String(length=100), nullable=True),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_processed_bookmarks_tweet_id",
        "processed_bookmarks",
        ["tweet_id"],
        unique=True,
    )


def downgrade() -> None:
    """Drop processed_bookmarks table."""
    op.drop_index("ix_processed_bookmarks_tweet_id", table_name="processed_bookmarks")
    op.drop_table("processed_bookmarks")
