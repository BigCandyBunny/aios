"""ZFS pool metrics, sourced from the Proxmox API.

Wraps `/nodes/{node}/disks/zfs`. Pool-level metrics only (alloc/size/free/
health/fragmentation/dedup); per-dataset detail is out of scope for Phase 0.

Author: Leif Naess
"""

import logging

from aios.homelab.inspector.proxmox import ProxmoxClient
from aios.homelab.models import ZfsPoolRecord

logger = logging.getLogger(__name__)


class ZfsClient:
    """Pool-level ZFS read client backed by the Proxmox API.

    Author: Leif Naess
    """

    def __init__(self, proxmox: ProxmoxClient) -> None:
        """Initialise with an existing :class:`ProxmoxClient`.

        Author: Leif Naess
        """
        self._proxmox = proxmox

    async def list_pools(self, node: str = "pve") -> list[ZfsPoolRecord]:
        """Return all ZFS pools visible to the API token on ``node``.

        Author: Leif Naess
        """
        items = await self._proxmox._fetch_zfs_pools(node)
        return [
            ZfsPoolRecord(
                name=str(item["name"]),
                health=str(item.get("health", "UNKNOWN")),
                size_bytes=int(item.get("size", 0) or 0),
                alloc_bytes=int(item.get("alloc", 0) or 0),
                free_bytes=int(item.get("free", 0) or 0),
                fragmentation_pct=int(item.get("frag", 0) or 0),
                dedup_ratio=float(item.get("dedup", 1.0) or 1.0),
            )
            for item in items
        ]
