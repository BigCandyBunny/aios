"""Markdown renderer — turns a snapshot into the existing usecase docs.

Outputs three files into ``data/usecases_homelab/``:

* ``homelab_vm_overview.md``    — VM inventory table
* ``homelab_disks.md``           — storage and ZFS-pool summary
* ``homelab_inspector_alerts.md`` — current threshold breaches

Per Decision 11, the rendered shape only needs to match the manual files
in column set, row order, and totals row — exact whitespace/bolding may drift.

Author: Leif Naess
"""

import logging
from pathlib import Path

from aios.homelab.inspector.snapshot import SnapshotDiff
from aios.homelab.models import (
    InventorySnapshot,
    VmRecord,
    ZfsPoolRecord,
)

logger = logging.getLogger(__name__)

GIB = 1024**3


def _gb(byte_count: int) -> float:
    """Convert bytes to GB (decimal, matching the legacy manual files)."""
    return round(byte_count / 1_000_000_000, 2)


class ReportRenderer:
    """Render an :class:`InventorySnapshot` to the homelab usecase markdown set.

    Author: Leif Naess
    """

    # Storage column order for both vm_overview and disks summary, matching
    # the legacy manual files.
    STORAGE_COLUMNS: tuple[str, ...] = (
        "fast10",
        "local",
        "local-lvm",
        "tank10",
    )

    # Threshold for the "fast10 > 90%" style alert on any storage.
    STORAGE_USED_PCT_ALERT: float = 90.0

    def __init__(self, output_dir: Path | str) -> None:
        """Initialise with the directory to write report files into.

        Author: Leif Naess
        """
        self._output_dir = Path(output_dir)

    def render_vm_overview(self, snapshot: InventorySnapshot) -> str:
        """Return the markdown body for ``homelab_vm_overview.md``.

        Author: Leif Naess
        """
        active = sorted((v for v in snapshot.vms if not v.template), key=lambda v: v.vmid)
        templates = sorted((v for v in snapshot.vms if v.template), key=lambda v: v.vmid)

        header = (
            "| No. | VM Id | VM | Memory [GB] | "
            + " | ".join(f"{c} [GB]" for c in self.STORAGE_COLUMNS)
            + " | Total Disk [GB] | Status |"
        )
        sep = "| " + " | ".join(["---"] * (5 + len(self.STORAGE_COLUMNS))) + " |"

        lines = ["# Homelab VM Overview", "", header, sep]
        for idx, vm in enumerate(active, start=1):
            lines.append(self._vm_row(idx, vm))
        lines.append(self._totals_row(active))

        if templates:
            lines.extend(["", "## Templates", "", header, sep])
            for idx, vm in enumerate(templates, start=1):
                lines.append(self._vm_row(idx, vm))

        lines.append("")
        lines.append(f"_Generated {snapshot.taken_at.isoformat()} (UTC)_")
        return "\n".join(lines) + "\n"

    def render_disks(self, snapshot: InventorySnapshot) -> str:
        """Return the markdown body for ``homelab_disks.md``.

        Author: Leif Naess
        """
        lines: list[str] = ["# Homelab Storage", ""]
        lines.append("| Storage | Type | Total [GB] | Used [GB] | Free [GB] | Used % |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        total_total = total_used = total_free = 0
        for storage in sorted(snapshot.storages, key=lambda s: s.name):
            pct = storage.used_bytes / storage.total_bytes * 100 if storage.total_bytes else 0.0
            lines.append(
                f"| {storage.name} | {storage.type} "
                f"| {_gb(storage.total_bytes):,.2f} "
                f"| {_gb(storage.used_bytes):,.2f} "
                f"| {_gb(storage.avail_bytes):,.2f} "
                f"| {pct:.1f}% |"
            )
            total_total += storage.total_bytes
            total_used += storage.used_bytes
            total_free += storage.avail_bytes
        lines.append(
            "| **Total** |  "
            f"| **{_gb(total_total):,.2f}** "
            f"| **{_gb(total_used):,.2f}** "
            f"| **{_gb(total_free):,.2f}** |  |"
        )

        if snapshot.zfs_pools:
            lines.extend(
                [
                    "",
                    "## ZFS Pools",
                    "",
                    "| Pool | Health | Size [GB] | Alloc [GB] | Free [GB] | Frag % |",
                    "| --- | --- | --- | --- | --- | --- |",
                ]
            )
            for pool in sorted(snapshot.zfs_pools, key=lambda p: p.name):
                lines.append(self._zfs_row(pool))

        lines.append("")
        lines.append(f"_Generated {snapshot.taken_at.isoformat()} (UTC)_")
        return "\n".join(lines) + "\n"

    def render_alerts(self, snapshot: InventorySnapshot, diff: SnapshotDiff | None = None) -> str:
        """Return the markdown body for ``homelab_inspector_alerts.md``.

        Returns the empty-state body (an ``"_No alerts._"`` line under the
        heading) when no thresholds are crossed.

        Author: Leif Naess
        """
        lines: list[str] = ["# Homelab Inspector Alerts", ""]

        breaches: list[str] = []
        for storage in sorted(snapshot.storages, key=lambda s: s.name):
            if not storage.total_bytes:
                continue
            pct = storage.used_bytes / storage.total_bytes * 100
            if pct >= self.STORAGE_USED_PCT_ALERT:
                breaches.append(
                    f"- **{storage.name}**: {pct:.1f}% used "
                    f"(threshold {self.STORAGE_USED_PCT_ALERT:.0f}%)"
                )

        unhealthy_pools = [
            f"- **{p.name}**: pool health {p.health}"
            for p in snapshot.zfs_pools
            if p.health != "ONLINE"
        ]

        gpu_offline: list[str] = []
        if snapshot.gpu_host is not None and not snapshot.gpu_host.online:
            gpu_offline.append(
                f"- **{snapshot.gpu_host.host}**: GPU host offline"
                + (f" ({snapshot.gpu_host.error})" if snapshot.gpu_host.error else "")
            )

        diff_lines: list[str] = []
        if diff is not None:
            for name in diff.storage_threshold_crossings:
                diff_lines.append(
                    f"- **{name}**: crossed {self.STORAGE_USED_PCT_ALERT:.0f}% "
                    "since previous snapshot"
                )
            if diff.new_vmids:
                diff_lines.append(
                    "- New VMs since previous snapshot: "
                    + ", ".join(str(v) for v in diff.new_vmids)
                )
            if diff.removed_vmids:
                diff_lines.append(
                    "- Removed VMs since previous snapshot: "
                    + ", ".join(str(v) for v in diff.removed_vmids)
                )

        sections: list[tuple[str, list[str]]] = [
            ("## Storage thresholds", breaches),
            ("## ZFS pool health", unhealthy_pools),
            ("## GPU host", gpu_offline),
            ("## Changes since previous snapshot", diff_lines),
        ]

        any_alert = False
        for heading, items in sections:
            if not items:
                continue
            any_alert = True
            lines.append(heading)
            lines.append("")
            lines.extend(items)
            lines.append("")

        if not any_alert:
            lines.append("_No alerts._")
            lines.append("")

        lines.append(f"_Generated {snapshot.taken_at.isoformat()} (UTC)_")
        return "\n".join(lines) + "\n"

    def write_all(
        self, snapshot: InventorySnapshot, diff: SnapshotDiff | None = None
    ) -> list[Path]:
        """Render and write all three files; return the paths written.

        Author: Leif Naess
        """
        self._output_dir.mkdir(parents=True, exist_ok=True)
        files: list[tuple[str, str]] = [
            ("homelab_vm_overview.md", self.render_vm_overview(snapshot)),
            ("homelab_disks.md", self.render_disks(snapshot)),
            ("homelab_inspector_alerts.md", self.render_alerts(snapshot, diff)),
        ]
        paths: list[Path] = []
        for name, body in files:
            path = self._output_dir / name
            path.write_text(body)
            paths.append(path)
        return paths

    def _vm_row(self, idx: int, vm: VmRecord) -> str:
        """Return a single Markdown table row for one VM.

        Author: Leif Naess
        """
        per_storage = self._per_storage_gb(vm)
        cells = [str(_gb(per_storage.get(name, 0))) for name in self.STORAGE_COLUMNS]
        total_disk = sum(per_storage.values()) or vm.max_disk_bytes
        mem_gb = round(vm.max_mem_bytes / GIB, 1)
        return (
            f"| {idx} | {vm.vmid} | {vm.name} "
            f"| {mem_gb} | " + " | ".join(cells) + f" | {_gb(total_disk):,.2f} | {vm.status} |"
        )

    def _totals_row(self, vms: list[VmRecord]) -> str:
        """Return the grand-total row for the active-VM section.

        Author: Leif Naess
        """
        total_mem = sum(round(v.max_mem_bytes / GIB, 1) for v in vms)
        per_storage_totals: dict[str, int] = {n: 0 for n in self.STORAGE_COLUMNS}
        for vm in vms:
            for name, byte_count in self._per_storage_gb(vm).items():
                if name in per_storage_totals:
                    per_storage_totals[name] += byte_count
        cells = [f"**{_gb(per_storage_totals[name]):,.2f}**" for name in self.STORAGE_COLUMNS]
        grand_total = sum(per_storage_totals.values())
        return (
            f"|  |  | **Total** | **{total_mem:.1f}** | "
            + " | ".join(cells)
            + f" | **{_gb(grand_total):,.2f}** |  |"
        )

    def _zfs_row(self, pool: ZfsPoolRecord) -> str:
        """Return a single Markdown row for one ZFS pool.

        Author: Leif Naess
        """
        return (
            f"| {pool.name} | {pool.health} "
            f"| {_gb(pool.size_bytes):,.2f} "
            f"| {_gb(pool.alloc_bytes):,.2f} "
            f"| {_gb(pool.free_bytes):,.2f} "
            f"| {pool.fragmentation_pct} |"
        )

    @staticmethod
    def _per_storage_gb(vm: VmRecord) -> dict[str, int]:
        """Sum per-storage disk allocation for a VM from its parsed disk_records.

        Author: Leif Naess
        """
        totals: dict[str, int] = {}
        for record in vm.disk_records:
            storage = str(record.get("storage", ""))
            size_bytes = int(record.get("size_bytes", 0))
            if not storage:
                continue
            totals[storage] = totals.get(storage, 0) + size_bytes
        return totals
