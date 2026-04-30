"""Pydantic schemas and SQLAlchemy ORM for the homelab inspector.

The Pydantic records are what each inspector probe returns; the ORM rows
are what gets persisted to the `homelab` Postgres schema.

Author: Leif Naess
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from aios.models.base import Base


class VmRecord(BaseModel):
    """Single-VM inventory record returned by the Proxmox probe.

    Memory is reported in **bytes** internally and converted to GB only
    at the report-rendering layer to avoid premature rounding.

    Author: Leif Naess
    """

    vmid: int = Field(..., description="Proxmox numeric VM ID")
    name: str
    status: str = Field(..., description="running | stopped | paused | …")
    template: bool = False
    node: str
    max_mem_bytes: int
    cur_mem_bytes: int = 0
    max_disk_bytes: int = 0
    cur_disk_bytes: int = 0
    cpus: int = 0
    disk_records: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Per-disk attribution parsed from VM config (storage, size_bytes)",
    )


class StorageRecord(BaseModel):
    """Single Proxmox storage record (per-node status).

    Author: Leif Naess
    """

    name: str
    type: str = Field(..., description="zfspool | dir | nfs | lvm | …")
    node: str
    total_bytes: int
    used_bytes: int
    avail_bytes: int
    enabled: bool = True
    active: bool = True


class ZfsPoolRecord(BaseModel):
    """Pool-level ZFS metrics from the Proxmox API.

    `alloc_bytes` is pool-level allocation, distinct from in-VM `df -h`
    figures — both views are useful and stored separately.

    Author: Leif Naess
    """

    name: str
    health: str
    size_bytes: int
    alloc_bytes: int
    free_bytes: int
    fragmentation_pct: int = 0
    dedup_ratio: float = 1.0


class GpuHostRecord(BaseModel):
    """Health snapshot for a remote inference host (Ollama).

    Author: Leif Naess
    """

    host: str
    online: bool
    version: str | None = None
    models: list[str] = Field(default_factory=list)
    error: str | None = None


class InventorySnapshot(BaseModel):
    """Full inspector run output before persistence.

    Author: Leif Naess
    """

    taken_at: datetime
    vms: list[VmRecord] = Field(default_factory=list)
    storages: list[StorageRecord] = Field(default_factory=list)
    zfs_pools: list[ZfsPoolRecord] = Field(default_factory=list)
    gpu_host: GpuHostRecord | None = None


# ---- ORM ---------------------------------------------------------------


class HomelabSnapshot(Base):
    """Top-level inspector run row; one per scheduled execution.

    Author: Leif Naess
    """

    __tablename__ = "snapshot"
    __table_args__ = {"schema": "homelab"}

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    taken_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    vms: Mapped[list["HomelabVm"]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )
    storages: Mapped[list["HomelabStorage"]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )
    zfs_pools: Mapped[list["HomelabZfsPool"]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )
    gpu_host: Mapped["HomelabGpuHost | None"] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
        uselist=False,
    )


class HomelabVm(Base):
    """Per-VM inventory row attached to a snapshot.

    Author: Leif Naess
    """

    __tablename__ = "vm"
    __table_args__ = {"schema": "homelab"}

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("homelab.snapshot.id", ondelete="CASCADE"), index=True
    )
    vmid: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32))
    template: Mapped[bool] = mapped_column(default=False)
    node: Mapped[str] = mapped_column(String(64))
    max_mem_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    cur_mem_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    max_disk_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    cur_disk_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    cpus: Mapped[int] = mapped_column(default=0)
    disk_records: Mapped[dict[str, Any]] = mapped_column(JSON, default=list)

    snapshot: Mapped[HomelabSnapshot] = relationship(back_populates="vms")


class HomelabStorage(Base):
    """Per-storage row attached to a snapshot.

    Author: Leif Naess
    """

    __tablename__ = "storage"
    __table_args__ = {"schema": "homelab"}

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("homelab.snapshot.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(32))
    node: Mapped[str] = mapped_column(String(64))
    total_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    used_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    avail_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    enabled: Mapped[bool] = mapped_column(default=True)
    active: Mapped[bool] = mapped_column(default=True)

    snapshot: Mapped[HomelabSnapshot] = relationship(back_populates="storages")


class HomelabZfsPool(Base):
    """Per-ZFS-pool row attached to a snapshot.

    Author: Leif Naess
    """

    __tablename__ = "zfs_pool"
    __table_args__ = {"schema": "homelab"}

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("homelab.snapshot.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(64))
    health: Mapped[str] = mapped_column(String(32))
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    alloc_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    free_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    fragmentation_pct: Mapped[int] = mapped_column(default=0)
    dedup_ratio: Mapped[float] = mapped_column(default=1.0)

    snapshot: Mapped[HomelabSnapshot] = relationship(back_populates="zfs_pools")


class HomelabGpuHost(Base):
    """GPU host probe row (one per snapshot).

    `online=False` with a non-null `error` is the canonical partial-failure
    representation for the Ollama probe.

    Author: Leif Naess
    """

    __tablename__ = "gpu_host"
    __table_args__ = {"schema": "homelab"}

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("homelab.snapshot.id", ondelete="CASCADE"), index=True, unique=True
    )
    host: Mapped[str] = mapped_column(String(128))
    online: Mapped[bool] = mapped_column(default=False)
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    models: Mapped[list[str]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(String(512), nullable=True)

    snapshot: Mapped[HomelabSnapshot] = relationship(back_populates="gpu_host")
