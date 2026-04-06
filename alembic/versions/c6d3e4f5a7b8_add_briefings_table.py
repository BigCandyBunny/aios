"""add briefings table

Revision ID: c6d3e4f5a7b8
Revises: b5e2f3a4d6c7
Create Date: 2026-04-06 11:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c6d3e4f5a7b8"
down_revision: str | None = "b5e2f3a4d6c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the briefings table."""
    op.create_table(
        "briefings",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("articles_ingested", sa.Integer, nullable=False, server_default="0"),
        sa.Column("articles_summarized", sa.Integer, nullable=False, server_default="0"),
        sa.Column("articles_synced", sa.Integer, nullable=False, server_default="0"),
        sa.Column("articles_failed", sa.Integer, nullable=False, server_default="0"),
        sa.Column("emails_processed", sa.Integer, nullable=False, server_default="0"),
        sa.Column("messages_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("events_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("body_text", sa.Text, nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False, unique=True),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
            index=True,
        ),
    )


def downgrade() -> None:
    """Drop the briefings table."""
    op.drop_table("briefings")
