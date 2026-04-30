"""Tests for ZFS pool metrics via the Proxmox API.

Sources from /nodes/{node}/disks/zfs — no SSH (Decision 8).

Author: Leif Naess
"""

from typing import Any
from unittest.mock import AsyncMock

import pytest

from aios.homelab.inspector.proxmox import ProxmoxClient
from aios.homelab.inspector.zfs import ZfsClient
from aios.homelab.models import ZfsPoolRecord


def _stub_proxmox_with_zfs(payload: dict[str, Any]) -> ProxmoxClient:
    """Build a ProxmoxClient stub whose ZFS-pool fetch returns ``payload``.

    Author: Leif Naess
    """
    proxmox = ProxmoxClient(
        base_url="https://proxmox.test:8006/api2/json",
        auth_header="PVEAPIToken=u@pam!t=secret",
        verify_tls=False,
    )
    proxmox._fetch_zfs_pools = AsyncMock(return_value=payload["data"])  # type: ignore[attr-defined]
    return proxmox


class TestZfsClient:
    """Tests for ``ZfsClient.list_pools``.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_pool_status_parsed(self, proxmox_zfs_response: dict[str, Any]) -> None:
        """Live fixture parses to two ONLINE pools with byte-level metrics."""
        proxmox = _stub_proxmox_with_zfs(proxmox_zfs_response)
        client = ZfsClient(proxmox)

        pools = await client.list_pools(node="pve")

        assert isinstance(pools, list)
        assert len(pools) == 2
        assert all(isinstance(p, ZfsPoolRecord) for p in pools)

        fast10 = next(p for p in pools if p.name == "fast10")
        assert fast10.health == "ONLINE"
        assert fast10.size_bytes == 798863917056
        assert fast10.alloc_bytes == 197570002944
        assert fast10.free_bytes == 601293914112
        assert fast10.fragmentation_pct == 40

        tank10 = next(p for p in pools if p.name == "tank10")
        assert tank10.health == "ONLINE"
        assert tank10.fragmentation_pct == 4

    @pytest.mark.anyio
    async def test_handles_missing_pool(self) -> None:
        """An empty `data` array returns an empty list, not None or error."""
        proxmox = _stub_proxmox_with_zfs({"data": []})
        client = ZfsClient(proxmox)

        pools = await client.list_pools(node="pve")

        assert pools == []
