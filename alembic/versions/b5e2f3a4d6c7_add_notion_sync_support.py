"""add notion sync support: content_hash column and sync_metadata table

Revision ID: b5e2f3a4d6c7
Revises: a3f8c1d2e4b5
Create Date: 2026-04-05 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b5e2f3a4d6c7"
down_revision: str | None = "a3f8c1d2e4b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add content_hash to articles and create sync_metadata table."""
    op.add_column("articles", sa.Column("content_hash", sa.String(64), nullable=True))

    op.create_table(
        "sync_metadata",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value", sa.Text, nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Remove content_hash column and sync_metadata table."""
    op.drop_table("sync_metadata")
    op.drop_column("articles", "content_hash")
