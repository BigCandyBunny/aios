"""Snapshot persistence and diffing.

Glues the Proxmox / ZFS / Ollama probes to the `homelab` ORM rows and
provides a previous-vs-current diff for alert generation.

Author: Leif Naess
"""

import logging
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from aios.homelab.models import (
    GpuHostRecord,
    HomelabGpuHost,
    HomelabSnapshot,
    HomelabStorage,
    HomelabVm,
    HomelabZfsPool,
    InventorySnapshot,
    StorageRecord,
    VmRecord,
    ZfsPoolRecord,
)

logger = logging.getLogger(__name__)

# Threshold (fraction of total) above which a storage is flagged as crossed.
STORAGE_USED_THRESHOLD: float = 0.90


@dataclass(slots=True)
class SnapshotDiff:
    """Structured diff between the latest snapshot and the prior one.

    Author: Leif Naess
    """

    new_vmids: list[int] = field(default_factory=list)
    removed_vmids: list[int] = field(default_factory=list)
    storage_threshold_crossings: list[str] = field(
        default_factory=list,
        metadata={"help": "Storage names that crossed the 90% used threshold"},
    )
    pool_health_changes: list[str] = field(default_factory=list)


class SnapshotWriter:
    """Persist :class:`InventorySnapshot` instances to the `homelab` schema.

    Author: Leif Naess
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialise with an open async DB session.

        Author: Leif Naess
        """
        self._session = session

    async def persist(self, snapshot: InventorySnapshot) -> HomelabSnapshot:
        """Write a snapshot row plus all child rows in a single transaction.

        The caller is expected to ``await session.commit()`` — keeping commit
        external lets the orchestrator batch the snapshot with subsequent
        markdown writes (or roll back together on failure).

        Author: Leif Naess
        """
        row = HomelabSnapshot(taken_at=snapshot.taken_at)
        row.vms = [self._vm_orm(v) for v in snapshot.vms]
        row.storages = [self._storage_orm(s) for s in snapshot.storages]
        row.zfs_pools = [self._zfs_orm(p) for p in snapshot.zfs_pools]
        if snapshot.gpu_host is not None:
            row.gpu_host = self._gpu_host_orm(snapshot.gpu_host)
        self._session.add(row)
        await self._session.flush()
        return row

    async def latest(self) -> HomelabSnapshot | None:
        """Return the most recent snapshot row, or None if the table is empty.

        Author: Leif Naess
        """
        stmt = (
            select(HomelabSnapshot)
            .options(
                selectinload(HomelabSnapshot.vms),
                selectinload(HomelabSnapshot.storages),
                selectinload(HomelabSnapshot.zfs_pools),
                selectinload(HomelabSnapshot.gpu_host),
            )
            .order_by(HomelabSnapshot.id.desc())
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def previous(self, before_id: int) -> HomelabSnapshot | None:
        """Return the most recent snapshot row whose id is strictly less than ``before_id``.

        Author: Leif Naess
        """
        stmt = (
            select(HomelabSnapshot)
            .options(
                selectinload(HomelabSnapshot.vms),
                selectinload(HomelabSnapshot.storages),
                selectinload(HomelabSnapshot.zfs_pools),
                selectinload(HomelabSnapshot.gpu_host),
            )
            .where(HomelabSnapshot.id < before_id)
            .order_by(HomelabSnapshot.id.desc())
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def diff_against_previous(self, current: HomelabSnapshot) -> SnapshotDiff:
        """Compare ``current`` against the most recent prior snapshot.

        Returns an empty :class:`SnapshotDiff` (all empty lists) when no prior
        snapshot exists, so the first run is treated as a clean baseline.

        Author: Leif Naess
        """
        prior = await self.previous(current.id)
        if prior is None:
            return SnapshotDiff()

        prior_vmids = {v.vmid for v in prior.vms}
        current_vmids = {v.vmid for v in current.vms}
        new_vmids = sorted(current_vmids - prior_vmids)
        removed_vmids = sorted(prior_vmids - current_vmids)

        prior_used_pct = {
            s.name: (s.used_bytes / s.total_bytes if s.total_bytes else 0.0)
            for s in prior.storages
        }
        current_used_pct = {
            s.name: (s.used_bytes / s.total_bytes if s.total_bytes else 0.0)
            for s in current.storages
        }
        crossings = sorted(
            name
            for name, pct in current_used_pct.items()
            if pct >= STORAGE_USED_THRESHOLD
            and prior_used_pct.get(name, 0.0) < STORAGE_USED_THRESHOLD
        )

        prior_pool_health = {p.name: p.health for p in prior.zfs_pools}
        pool_health_changes = sorted(
            p.name
            for p in current.zfs_pools
            if prior_pool_health.get(p.name) not in (None, p.health)
        )

        return SnapshotDiff(
            new_vmids=new_vmids,
            removed_vmids=removed_vmids,
            storage_threshold_crossings=crossings,
            pool_health_changes=pool_health_changes,
        )

    @staticmethod
    def _vm_orm(record: VmRecord) -> HomelabVm:
        """Convert a :class:`VmRecord` to its ORM row.

        Author: Leif Naess
        """
        return HomelabVm(
            vmid=record.vmid,
            name=record.name,
            status=record.status,
            template=record.template,
            node=record.node,
            max_mem_bytes=record.max_mem_bytes,
            cur_mem_bytes=record.cur_mem_bytes,
            max_disk_bytes=record.max_disk_bytes,
            cur_disk_bytes=record.cur_disk_bytes,
            cpus=record.cpus,
            disk_records=list(record.disk_records),
        )

    @staticmethod
    def _storage_orm(record: StorageRecord) -> HomelabStorage:
        """Convert a :class:`StorageRecord` to its ORM row.

        Author: Leif Naess
        """
        return HomelabStorage(
            name=record.name,
            type=record.type,
            node=record.node,
            total_bytes=record.total_bytes,
            used_bytes=record.used_bytes,
            avail_bytes=record.avail_bytes,
            enabled=record.enabled,
            active=record.active,
        )

    @staticmethod
    def _zfs_orm(record: ZfsPoolRecord) -> HomelabZfsPool:
        """Convert a :class:`ZfsPoolRecord` to its ORM row.

        Author: Leif Naess
        """
        return HomelabZfsPool(
            name=record.name,
            health=record.health,
            size_bytes=record.size_bytes,
            alloc_bytes=record.alloc_bytes,
            free_bytes=record.free_bytes,
            fragmentation_pct=record.fragmentation_pct,
            dedup_ratio=record.dedup_ratio,
        )

    @staticmethod
    def _gpu_host_orm(record: GpuHostRecord) -> HomelabGpuHost:
        """Convert a :class:`GpuHostRecord` to its ORM row.

        Author: Leif Naess
        """
        return HomelabGpuHost(
            host=record.host,
            online=record.online,
            version=record.version,
            models=list(record.models),
            error=record.error,
        )
