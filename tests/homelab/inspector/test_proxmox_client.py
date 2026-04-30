"""Tests for the Proxmox API client.

The client speaks JSON over the Proxmox VE REST API using a PVEAPIToken
header. We mock httpx at the transport level so tests run offline against
fixtures captured from the live 192.0.2.11 homelab.

Author: Leif Naess
"""

from typing import Any

import httpx
import pytest

from aios.homelab.inspector.proxmox import ProxmoxAuthError, ProxmoxClient
from aios.homelab.models import StorageRecord, VmRecord

BASE_URL = "https://proxmox.test:8006/api2/json"
AUTH_HEADER = "PVEAPIToken=api-user@pam!homelab-automation=test-secret"


def _make_client(handler: httpx.MockTransport) -> ProxmoxClient:
    """Build a ProxmoxClient wired to a httpx MockTransport.

    Author: Leif Naess
    """
    return ProxmoxClient(
        base_url=BASE_URL,
        auth_header=AUTH_HEADER,
        verify_tls=False,
        client=httpx.AsyncClient(transport=handler, base_url=BASE_URL),
    )


class TestProxmoxClientListVms:
    """Tests for ``ProxmoxClient.list_vms``.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_list_vms_returns_pydantic_models(
        self, proxmox_cluster_vms_response: dict[str, Any]
    ) -> None:
        """Mocked /cluster/resources?type=vm returns parsed VmRecord list."""

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["authorization"] == AUTH_HEADER
            assert request.url.path.endswith("/cluster/resources")
            assert request.url.params.get("type") == "vm"
            return httpx.Response(200, json=proxmox_cluster_vms_response)

        client = _make_client(httpx.MockTransport(handler))
        vms = await client.list_vms()

        assert isinstance(vms, list)
        assert all(isinstance(v, VmRecord) for v in vms)
        # The fixture has 15 VMs (13 active + 2 templates).
        assert len(vms) == 15
        # VM 101 is the running "ai" VM with 32 GB max memory.
        ai = next(v for v in vms if v.vmid == 101)
        assert ai.name == "ai"
        assert ai.status == "running"
        assert ai.max_mem_bytes == 34359738368  # 32 GiB

    @pytest.mark.anyio
    async def test_list_vms_marks_templates(
        self, proxmox_cluster_vms_response: dict[str, Any]
    ) -> None:
        """VMs with template=1 in the API response surface as VmRecord.template=True."""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=proxmox_cluster_vms_response)

        client = _make_client(httpx.MockTransport(handler))
        vms = await client.list_vms()

        templates = [v for v in vms if v.template]
        # VMs 8001 and 8002 are flagged as templates in the fixture.
        assert {v.vmid for v in templates} >= {8001, 8002}


class TestProxmoxClientListStorages:
    """Tests for ``ProxmoxClient.list_storages``.

    The cluster-level resources endpoint does not reliably populate `used`
    for every storage type, so the client falls back to per-node status.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_list_storages_includes_usage(
        self,
        proxmox_cluster_storage_response: dict[str, Any],
        proxmox_storage_fast10_status: dict[str, Any],
        proxmox_storage_tank10_status: dict[str, Any],
    ) -> None:
        """Each storage row exposes total/used/avail in bytes."""

        per_node_status = {
            "fast10": proxmox_storage_fast10_status,
            "tank10": proxmox_storage_tank10_status,
        }

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path.endswith("/cluster/resources"):
                return httpx.Response(200, json=proxmox_cluster_storage_response)
            for storage_name, payload in per_node_status.items():
                if path.endswith(f"/nodes/pve/storage/{storage_name}/status"):
                    return httpx.Response(200, json=payload)
            # Other storages — return a degenerate empty status.
            return httpx.Response(
                200,
                json={"data": {"total": 0, "used": 0, "avail": 0, "type": "dir"}},
            )

        client = _make_client(httpx.MockTransport(handler))
        storages = await client.list_storages()

        assert isinstance(storages, list)
        assert all(isinstance(s, StorageRecord) for s in storages)

        fast10 = next(s for s in storages if s.name == "fast10")
        # fast10 status fixture: total=774033637376, used=731483582464.
        assert fast10.total_bytes == 774033637376
        assert fast10.used_bytes == 731483582464
        # ~94.5% — the threshold the inspector watches.
        assert fast10.used_bytes / fast10.total_bytes > 0.9

        tank10 = next(s for s in storages if s.name == "tank10")
        assert tank10.total_bytes == 7834020347904


class TestProxmoxClientDiskRecords:
    """Tests for parsing per-VM disk attribution from VM config.

    Author: Leif Naess
    """

    def test_parse_disk_records_skips_cdrom_and_cloudinit(
        self, proxmox_vm_101_config: dict[str, Any]
    ) -> None:
        """VM 101 has scsi0 on fast10 + ide2 cloudinit + sata0 cdrom; only the disk counts."""
        records = ProxmoxClient._parse_disk_records(proxmox_vm_101_config["data"])

        assert len(records) == 1
        assert records[0]["storage"] == "fast10"
        # 91648 MiB → 91648 * 1024^2 bytes.
        assert records[0]["size_bytes"] == 91648 * 1024**2

    def test_parse_disk_records_handles_multiple_storages(self) -> None:
        """A VM with disks across fast10 and tank10 is parsed correctly."""
        config = {
            "scsi0": "fast10:vm-200-disk-0,size=64G,ssd=1",
            "scsi1": "tank10:vm-200-disk-0,backup=1,size=500G",
            "ide2": "fast10:vm-200-cloudinit,media=cdrom",
            "sata0": "cdrom,media=cdrom",
            "name": "test-vm",
        }
        records = ProxmoxClient._parse_disk_records(config)

        by_storage = {r["storage"]: r["size_bytes"] for r in records}
        assert by_storage == {
            "fast10": 64 * 1024**3,
            "tank10": 500 * 1024**3,
        }

    def test_parse_disk_records_handles_kib_and_tib_units(self) -> None:
        """Size suffixes K/M/G/T all parse correctly."""
        config = {
            "scsi0": "tank10:vm-300-disk-0,size=2T",
            "virtio0": "fast10:vm-300-disk-1,size=512K",
        }
        records = ProxmoxClient._parse_disk_records(config)

        sizes = sorted(r["size_bytes"] for r in records)
        assert sizes == [512 * 1024, 2 * 1024**4]

    @pytest.mark.anyio
    async def test_enrich_vm_disk_records_populates_field(
        self, proxmox_vm_101_config: dict[str, Any]
    ) -> None:
        """enrich_vm_disk_records populates VmRecord.disk_records by fetching configs."""

        def handler(request: httpx.Request) -> httpx.Response:
            assert "/qemu/" in request.url.path
            assert request.url.path.endswith("/config")
            return httpx.Response(200, json=proxmox_vm_101_config)

        client = _make_client(httpx.MockTransport(handler))
        vms = [
            VmRecord(
                vmid=101,
                name="ai",
                status="running",
                template=False,
                node="pve",
                max_mem_bytes=34359738368,
            ),
        ]
        await client.enrich_vm_disk_records(vms)

        assert len(vms[0].disk_records) == 1
        assert vms[0].disk_records[0]["storage"] == "fast10"

    @pytest.mark.anyio
    async def test_enrich_tolerates_per_vm_failure(
        self, proxmox_vm_101_config: dict[str, Any]
    ) -> None:
        """If one VM's config fetch fails, the others are still enriched."""

        call_log: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            # Path looks like /nodes/{node}/qemu/{vmid}/config.
            parts = request.url.path.split("/")
            vmid = int(parts[parts.index("qemu") + 1])
            call_log.append(vmid)
            if vmid == 999:
                return httpx.Response(500, text="boom")
            return httpx.Response(200, json=proxmox_vm_101_config)

        client = _make_client(httpx.MockTransport(handler))
        vms = [
            VmRecord(
                vmid=101,
                name="ai",
                status="running",
                template=False,
                node="pve",
                max_mem_bytes=0,
            ),
            VmRecord(
                vmid=999,
                name="broken",
                status="stopped",
                template=False,
                node="pve",
                max_mem_bytes=0,
            ),
        ]
        await client.enrich_vm_disk_records(vms)

        assert call_log == [101, 999]
        assert len(vms[0].disk_records) == 1  # 101 enriched
        assert vms[1].disk_records == []  # 999 left empty


class TestProxmoxClientAuthFailure:
    """Tests for HTTP 401 handling.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_handles_proxmox_auth_failure(self, caplog: pytest.LogCaptureFixture) -> None:
        """A 401 from Proxmox raises ProxmoxAuthError and is logged with stack info."""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, text="")

        client = _make_client(httpx.MockTransport(handler))

        with caplog.at_level("ERROR"), pytest.raises(ProxmoxAuthError):
            await client.list_vms()

        # logger.exception was used → record carries exc_info.
        auth_log = next(
            (r for r in caplog.records if "auth" in r.message.lower()),
            None,
        )
        assert auth_log is not None
        assert auth_log.exc_info is not None
