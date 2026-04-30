"""create homelab schema and inspector tables

Revision ID: f9a6b7c8d2e3
Revises: e8f5a6b7c0d1
Create Date: 2026-04-30 14:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f9a6b7c8d2e3"
down_revision: str | None = "e8f5a6b7c0d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the `homelab` schema and the five inspector tables."""
    op.execute("CREATE SCHEMA IF NOT EXISTS homelab")

    op.create_table(
        "snapshot",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "taken_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
            index=True,
        ),
        schema="homelab",
    )

    op.create_table(
        "vm",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "snapshot_id",
            sa.Integer(),
            sa.ForeignKey("homelab.snapshot.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("vmid", sa.Integer(), nullable=False, index=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("template", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("node", sa.String(64), nullable=False),
        sa.Column("max_mem_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("cur_mem_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("max_disk_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("cur_disk_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("cpus", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "disk_records",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
        schema="homelab",
    )

    op.create_table(
        "storage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "snapshot_id",
            sa.Integer(),
            sa.ForeignKey("homelab.snapshot.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("node", sa.String(64), nullable=False),
        sa.Column("total_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("used_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("avail_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        schema="homelab",
    )

    op.create_table(
        "zfs_pool",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "snapshot_id",
            sa.Integer(),
            sa.ForeignKey("homelab.snapshot.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("health", sa.String(32), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("alloc_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("free_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "fragmentation_pct", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("dedup_ratio", sa.Float(), nullable=False, server_default="1.0"),
        schema="homelab",
    )

    op.create_table(
        "gpu_host",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "snapshot_id",
            sa.Integer(),
            sa.ForeignKey("homelab.snapshot.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
            index=True,
        ),
        sa.Column("host", sa.String(128), nullable=False),
        sa.Column("online", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("version", sa.String(64), nullable=True),
        sa.Column(
            "models",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
        sa.Column("error", sa.String(512), nullable=True),
        schema="homelab",
    )


def downgrade() -> None:
    """Drop the inspector tables and the schema itself."""
    op.drop_table("gpu_host", schema="homelab")
    op.drop_table("zfs_pool", schema="homelab")
    op.drop_table("storage", schema="homelab")
    op.drop_table("vm", schema="homelab")
    op.drop_table("snapshot", schema="homelab")
    op.execute("DROP SCHEMA IF EXISTS homelab")
