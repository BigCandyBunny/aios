"""Tests for the markdown renderer.

Per Decision 11, output need only match the legacy manual files in column
set, row order, and totals row — exact whitespace/bolding may drift.

Author: Leif Naess
"""

from datetime import UTC, datetime
from pathlib import Path

from aios.homelab.inspector.renderer import ReportRenderer
from aios.homelab.inspector.snapshot import SnapshotDiff
from aios.homelab.models import (
    GpuHostRecord,
    InventorySnapshot,
    StorageRecord,
    VmRecord,
    ZfsPoolRecord,
)


def _snapshot_with_alerts() -> InventorySnapshot:
    """Build a snapshot with fast10 over the 90% alert threshold.

    Author: Leif Naess
    """
    return InventorySnapshot(
        taken_at=datetime(2026, 4, 30, 6, 0, tzinfo=UTC),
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
                disk_records=[
                    {"storage": "fast10", "size_bytes": 96099893248},
                    {"storage": "tank10", "size_bytes": 268435456000},
                ],
            ),
            VmRecord(
                vmid=8001,
                name="ubuntu-24.04-server",
                status="stopped",
                template=True,
                node="pve",
                max_mem_bytes=34359738368,
                cur_mem_bytes=0,
                max_disk_bytes=34359738368,
                cpus=4,
            ),
        ],
        storages=[
            StorageRecord(
                name="fast10",
                type="zfspool",
                node="pve",
                total_bytes=774033637376,
                used_bytes=731483582464,  # 94.5%
                avail_bytes=42550054912,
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
        gpu_host=GpuHostRecord(host="192.0.2.16", online=True),
    )


class TestVmOverviewRenderer:
    """Tests for ``ReportRenderer.render_vm_overview``.

    Author: Leif Naess
    """

    def test_renders_vm_table_matches_legacy_shape(self, tmp_path: Path) -> None:
        """Rendered VM overview has the legacy column set, row order, and totals row."""
        renderer = ReportRenderer(tmp_path)
        body = renderer.render_vm_overview(_snapshot_with_alerts())

        # Legacy storage columns must appear in the header.
        for column in ("fast10", "local", "local-lvm", "tank10"):
            assert column in body, f"missing storage column: {column}"

        # VMs ordered by vmid; running VM 101 listed before template 8001.
        assert body.index("ai") < body.index("ubuntu-24.04-server")

        # Templates appear under their own section heading or marker.
        assert "Template" in body or "template" in body.lower()

        # Grand total / totals row included.
        assert "total" in body.lower()


class TestDisksRenderer:
    """Tests for ``ReportRenderer.render_disks``.

    Author: Leif Naess
    """

    def test_renders_disk_summary(self, tmp_path: Path) -> None:
        """Disks summary includes per-storage usage and ZFS-pool health."""
        renderer = ReportRenderer(tmp_path)
        body = renderer.render_disks(_snapshot_with_alerts())

        assert "fast10" in body
        assert "tank10" in body
        # Pool health surfaced.
        assert "ONLINE" in body


class TestAlertsRenderer:
    """Tests for ``ReportRenderer.render_alerts``.

    Author: Leif Naess
    """

    def test_renders_alerts_when_threshold_crossed(self, tmp_path: Path) -> None:
        """fast10 > 90% surfaces in the alerts file with the storage name."""
        renderer = ReportRenderer(tmp_path)
        diff = SnapshotDiff(storage_threshold_crossings=["fast10"])
        body = renderer.render_alerts(_snapshot_with_alerts(), diff)

        assert "fast10" in body
        # Some signal that this is an alert row, not an empty placeholder.
        assert "%" in body or "90" in body or "threshold" in body.lower()

    def test_renders_empty_alerts_when_clean(self, tmp_path: Path) -> None:
        """No threshold crossings → an explicit empty-state body."""
        renderer = ReportRenderer(tmp_path)
        clean = _snapshot_with_alerts()
        # Drop fast10 below threshold.
        clean.storages[0].used_bytes = int(clean.storages[0].total_bytes * 0.5)

        body = renderer.render_alerts(clean, SnapshotDiff())

        assert body.strip() != ""
        assert "no alert" in body.lower() or "_no alerts._" in body.lower()


class TestWriteAll:
    """Tests for ``ReportRenderer.write_all``.

    Author: Leif Naess
    """

    def test_writes_three_files(self, tmp_path: Path) -> None:
        """write_all produces overview, disks, and alerts files."""
        renderer = ReportRenderer(tmp_path)
        paths = renderer.write_all(_snapshot_with_alerts(), SnapshotDiff())

        names = {p.name for p in paths}
        assert names == {
            "homelab_vm_overview.md",
            "homelab_disks.md",
            "homelab_inspector_alerts.md",
        }
        for path in paths:
            assert path.exists()
            assert path.read_text().strip() != ""
