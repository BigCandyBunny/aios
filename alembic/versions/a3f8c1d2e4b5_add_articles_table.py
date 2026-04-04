"""add articles table

Revision ID: a3f8c1d2e4b5
Revises: 91d7705f891f
Create Date: 2026-04-03 16:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3f8c1d2e4b5"
down_revision: str | Sequence[str] | None = "91d7705f891f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create articles table."""
    op.create_table(
        "articles",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "source",
            sa.Enum("medium", "notion", name="articlesource", native_enum=False),
            nullable=False,
        ),
        sa.Column("source_url", sa.String(length=2000), nullable=False),
        sa.Column("source_id", sa.String(length=200), nullable=True),
        sa.Column("url_hash", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("author", sa.String(length=500), nullable=True),
        sa.Column("source_file", sa.String(length=200), nullable=True),
        sa.Column("raw_markdown", sa.Text(), nullable=True),
        sa.Column("word_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_paywalled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("header", sa.String(length=200), nullable=True),
        sa.Column("abstract_line1", sa.String(length=500), nullable=True),
        sa.Column("abstract_line2", sa.String(length=500), nullable=True),
        sa.Column("abstract_line3", sa.String(length=500), nullable=True),
        sa.Column("primary_tag", sa.String(length=100), nullable=True),
        sa.Column(
            "download_status",
            sa.Enum(
                "pending",
                "downloading",
                "completed",
                "paywalled",
                "skipped",
                "failed",
                name="downloadstatus",
                native_enum=False,
            ),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "summarize_status",
            sa.Enum(
                "pending",
                "processing",
                "completed",
                "failed",
                name="summarizestatus",
                native_enum=False,
            ),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("synced_to_hub", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("hub_file_path", sa.String(length=500), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summarized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_articles_source"), "articles", ["source"], unique=False)
    op.create_index(op.f("ix_articles_source_url"), "articles", ["source_url"], unique=True)
    op.create_index(op.f("ix_articles_source_id"), "articles", ["source_id"], unique=False)
    op.create_index(op.f("ix_articles_url_hash"), "articles", ["url_hash"], unique=True)
    op.create_index(op.f("ix_articles_slug"), "articles", ["slug"], unique=False)
    op.create_index(op.f("ix_articles_primary_tag"), "articles", ["primary_tag"], unique=False)
    op.create_index(
        op.f("ix_articles_download_status"),
        "articles",
        ["download_status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_articles_summarize_status"),
        "articles",
        ["summarize_status"],
        unique=False,
    )
    op.create_index(op.f("ix_articles_synced_to_hub"), "articles", ["synced_to_hub"], unique=False)


def downgrade() -> None:
    """Drop articles table."""
    op.drop_index(op.f("ix_articles_synced_to_hub"), table_name="articles")
    op.drop_index(op.f("ix_articles_summarize_status"), table_name="articles")
    op.drop_index(op.f("ix_articles_download_status"), table_name="articles")
    op.drop_index(op.f("ix_articles_primary_tag"), table_name="articles")
    op.drop_index(op.f("ix_articles_slug"), table_name="articles")
    op.drop_index(op.f("ix_articles_url_hash"), table_name="articles")
    op.drop_index(op.f("ix_articles_source_id"), table_name="articles")
    op.drop_index(op.f("ix_articles_source_url"), table_name="articles")
    op.drop_index(op.f("ix_articles_source"), table_name="articles")
    op.drop_table("articles")
