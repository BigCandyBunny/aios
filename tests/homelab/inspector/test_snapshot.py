"""Tests for snapshot persistence and diffing.

Uses the SQLite-backed `session` fixture from the project conftest. The
`homelab` schema is Postgres-only in production; SQLite ignores the
schema qualifier, so these tests still exercise the ORM mapping.

Author: Leif Naess
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from aios.homelab.inspector.snapshot import SnapshotDiff, SnapshotWriter
from aios.homelab.models import (
    GpuHostRecord,
    InventorySnapshot,
    StorageRecord,
    VmRecord,
    ZfsPoolRecord,
)


def _baseline_snapshot(
    taken_at: datetime, *, fast10_used: int = 600_000_000_000
) -> InventorySnapshot:
    """Build a minimal but realistic InventorySnapshot for tests.

    Author: Leif Naess
    """
    return InventorySnapshot(
        taken_at=taken_at,
        vms=[
            VmRecord(
                vmid=101,
                name="ai",
                status="running",
                template=False,
                node="pve",
                max_mem_bytes=34359738368,
                cur_mem_bytes=3049746432,
                max_disk_bytes=96099893248,
                cpus=4,
            ),
            VmRecord(
                vmid=110,
                name="dvlp",
                status="running",
                template=False,
                node="pve",
                max_mem_bytes=34359738368,
                cur_mem_bytes=8000000000,
                max_disk_bytes=64424509440,
                cpus=4,
            ),
        ],
        storages=[
            StorageRecord(
                name="fast10",
                type="zfspool",
                node="pve",
                total_bytes=774033637376,
                used_bytes=fast10_used,
                avail_bytes=774033637376 - fast10_used,
            ),
            StorageRecord(
                name="tank10",
                type="zfspool",
                node="pve",
                total_bytes=7834020347904,
                used_bytes=1581479845888,
                avail_bytes=6252540502016,
            ),
        ],
        zfs_pools=[
            ZfsPoolRecord(
                name="fast10",
                health="ONLINE",
                size_bytes=798863917056,
                alloc_bytes=197570002944,
                free_bytes=601293914112,
                fragmentation_pct=40,
            ),
        ],
        gpu_host=GpuHostRecord(host="192.0.2.16", online=True, models=["qwen3:8b"]),
    )


class TestSnapshotPersistence:
    """Tests for ``SnapshotWriter.persist`` and ``.latest``.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_persists_inventory_to_db(self, session: AsyncSession) -> None:
        """A full snapshot round-trips through the DB layer."""
        writer = SnapshotWriter(session)
        snapshot = _baseline_snapshot(datetime.now(UTC))

        row = await writer.persist(snapshot)
        await session.commit()

        assert row.id is not None
        latest = await writer.latest()
        assert latest is not None
        assert latest.id == row.id
        assert len(latest.vms) == 2
        assert len(latest.storages) == 2
        assert len(latest.zfs_pools) == 1
        assert latest.gpu_host is not None
        assert latest.gpu_host.online is True


class TestSnapshotDiff:
    """Tests for ``SnapshotWriter.diff_against_previous``.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_diff_against_previous_flags_changes(self, session: AsyncSession) -> None:
        """New VMs, removed VMs, and storage threshold crossings are flagged."""
        writer = SnapshotWriter(session)

        # Yesterday: fast10 below 90%, only VM 101.
        prior = _baseline_snapshot(
            datetime.now(UTC) - timedelta(days=1),
            fast10_used=600_000_000_000,  # ~77%
        )
        prior.vms = [v for v in prior.vms if v.vmid == 101]
        await writer.persist(prior)
        await session.commit()

        # Today: fast10 above 90%, VM 110 added, VM 101 unchanged.
        current = _baseline_snapshot(
            datetime.now(UTC),
            fast10_used=731_483_582_464,  # ~94.5%
        )
        current_row = await writer.persist(current)
        await session.commit()

        diff = await writer.diff_against_previous(current_row)

        assert isinstance(diff, SnapshotDiff)
        assert 110 in diff.new_vmids
        assert 101 not in diff.new_vmids
        assert 101 not in diff.removed_vmids
        assert "fast10" in diff.storage_threshold_crossings

    @pytest.mark.anyio
    async def test_diff_with_no_prior_returns_empty(self, session: AsyncSession) -> None:
        """First-ever snapshot diffs to all empty lists, not an error."""
        writer = SnapshotWriter(session)
        current = await writer.persist(_baseline_snapshot(datetime.now(UTC)))
        await session.commit()

        diff = await writer.diff_against_previous(current)

        assert diff.new_vmids == []
        assert diff.removed_vmids == []
        assert diff.storage_threshold_crossings == []


class TestPartialFailurePersistence:
    """Tests for partial-failure tolerance (Decision 10).

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_partial_failure_persists_with_nulls(self, session: AsyncSession) -> None:
        """When the Ollama probe fails, the snapshot still commits."""
        writer = SnapshotWriter(session)
        snapshot = _baseline_snapshot(datetime.now(UTC))
        snapshot.gpu_host = GpuHostRecord(
            host="192.0.2.16",
            online=False,
            error="ConnectError: Connection refused",
            models=[],
        )

        row = await writer.persist(snapshot)
        await session.commit()

        assert row.id is not None
        assert row.gpu_host is not None
        assert row.gpu_host.online is False
        assert row.gpu_host.error is not None
        # VM and storage probes succeeded; their data persisted intact.
        assert len(row.vms) == 2
        assert len(row.storages) == 2
