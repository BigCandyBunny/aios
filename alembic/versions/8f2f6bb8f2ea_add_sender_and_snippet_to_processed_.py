"""add sender and snippet to processed_emails

Revision ID: 8f2f6bb8f2ea
Revises: f9a6b7c8d2e3
Create Date: 2026-06-07 12:56:43.606015

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8f2f6bb8f2ea"
down_revision: str | None = "f9a6b7c8d2e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add sender and snippet columns so the daily digest can list emails.

    Both nullable so existing rows (if any) stay valid with NULL.
    """
    op.add_column(
        "processed_emails",
        sa.Column("sender", sa.String(255), nullable=True),
    )
    op.add_column(
        "processed_emails",
        sa.Column("snippet", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """Drop the sender and snippet columns."""
    op.drop_column("processed_emails", "snippet")
    op.drop_column("processed_emails", "sender")
