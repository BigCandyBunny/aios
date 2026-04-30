"""Proxmox API client for the inspector.

Read-only HTTP client over the Proxmox VE REST API. Uses an API token
(`PVEAPIToken=USER!NAME=SECRET`) and supports self-signed homelab certs
when `verify_tls=False`.

Author: Leif Naess
"""

import logging
import re
from typing import Any

import httpx

from aios.homelab.models import StorageRecord, VmRecord

logger = logging.getLogger(__name__)

_DISK_KEY_RE = re.compile(r"^(?:scsi|virtio|sata|ide)\d+$")
_SIZE_UNITS: dict[str, int] = {
    "K": 1024,
    "M": 1024**2,
    "G": 1024**3,
    "T": 1024**4,
}


class ProxmoxAuthError(Exception):
    """Raised when the Proxmox API rejects the token (HTTP 401).

    Author: Leif Naess
    """


class ProxmoxClient:
    """Read-only client for the Proxmox VE API.

    Author: Leif Naess
    """

    def __init__(
        self,
        base_url: str,
        auth_header: str,
        *,
        verify_tls: bool = False,
        timeout_seconds: float = 10.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialise with the API base URL and prebuilt auth header.

        Author: Leif Naess
        """
        self._base_url = base_url.rstrip("/")
        self._auth_header = auth_header
        self._verify_tls = verify_tls
        self._timeout_seconds = timeout_seconds
        self._client = client

    async def list_vms(self) -> list[VmRecord]:
        """Return all qemu VMs across all nodes via /cluster/resources?type=vm.

        Author: Leif Naess
        """
        payload = await self._get("/cluster/resources", params={"type": "vm"})
        return [self._vm_from_resource(item) for item in payload.get("data", [])]

    async def list_storages(self) -> list[StorageRecord]:
        """Return per-storage status (used/total/avail) for every node.

        Calls /nodes/{node}/storage/{name}/status per storage because
        /cluster/resources does not reliably populate `used` for all storage
        types.

        Author: Leif Naess
        """
        cluster = await self._get("/cluster/resources", params={"type": "storage"})
        records: list[StorageRecord] = []
        for item in cluster.get("data", []):
            node = item.get("node", "pve")
            name = item["storage"]
            status = await self._get(f"/nodes/{node}/storage/{name}/status")
            data = status.get("data", {})
            records.append(
                StorageRecord(
                    name=name,
                    type=data.get("type") or item.get("plugintype", "dir"),
                    node=node,
                    total_bytes=int(data.get("total", 0) or 0),
                    used_bytes=int(data.get("used", 0) or 0),
                    avail_bytes=int(data.get("avail", 0) or 0),
                    enabled=bool(data.get("enabled", 1)),
                    active=bool(data.get("active", 1)),
                )
            )
        return records

    async def get_vm_config(self, node: str, vmid: int) -> dict[str, str]:
        """Return the raw VM config dict (for parsing per-disk attributions).

        Author: Leif Naess
        """
        payload = await self._get(f"/nodes/{node}/qemu/{vmid}/config")
        return {str(k): str(v) for k, v in payload.get("data", {}).items()}

    async def enrich_vm_disk_records(self, vms: list[VmRecord]) -> None:
        """Populate ``VmRecord.disk_records`` for each VM by fetching its config.

        Per-VM failures are caught and logged; the offending VM keeps an
        empty ``disk_records`` list so the daily inspector remains
        partial-failure tolerant.

        Author: Leif Naess
        """
        for vm in vms:
            try:
                config = await self.get_vm_config(vm.node, vm.vmid)
            except Exception:
                logger.exception("Failed to fetch config vmid=%s node=%s", vm.vmid, vm.node)
                continue
            vm.disk_records = self._parse_disk_records(config)

    @staticmethod
    def _parse_disk_records(config: dict[str, str]) -> list[dict[str, Any]]:
        """Parse Proxmox VM config disk lines into ``[{"storage", "size_bytes"}]``.

        Recognises ``scsiN``, ``virtioN``, ``sataN`` and ``ideN`` keys with
        a ``storage:path,...,size=N[KMGT]`` value. Skips cloudinit drives
        and empty cdrom slots.

        Author: Leif Naess
        """
        records: list[dict[str, Any]] = []
        for key, value in config.items():
            if not _DISK_KEY_RE.match(key):
                continue
            if "media=cdrom" in value:
                continue
            parts = value.split(",")
            if not parts or ":" not in parts[0]:
                continue
            storage, _, _path = parts[0].partition(":")
            size_bytes = 0
            for part in parts[1:]:
                if part.startswith("size="):
                    size_bytes = ProxmoxClient._parse_size(part[len("size=") :])
                    break
            if size_bytes == 0:
                continue
            records.append({"storage": storage, "size_bytes": size_bytes})
        return records

    @staticmethod
    def _parse_size(token: str) -> int:
        """Parse a Proxmox size token (e.g. ``91648M``, ``2T``) into bytes.

        Author: Leif Naess
        """
        token = token.strip()
        if not token:
            return 0
        suffix = token[-1].upper()
        if suffix in _SIZE_UNITS:
            try:
                return int(float(token[:-1]) * _SIZE_UNITS[suffix])
            except ValueError:
                return 0
        try:
            return int(token)
        except ValueError:
            return 0

    async def _fetch_zfs_pools(self, node: str) -> list[dict[str, Any]]:
        """Return raw ZFS pool dicts from /nodes/{node}/disks/zfs.

        Internal helper consumed by :class:`ZfsClient`.

        Author: Leif Naess
        """
        payload = await self._get(f"/nodes/{node}/disks/zfs")
        return list(payload.get("data") or [])

    @staticmethod
    def _vm_from_resource(item: dict[str, Any]) -> VmRecord:
        """Convert one /cluster/resources?type=vm item to a VmRecord.

        Author: Leif Naess
        """
        return VmRecord(
            vmid=int(item["vmid"]),
            name=str(item.get("name", f"vm-{item['vmid']}")),
            status=str(item.get("status", "unknown")),
            template=bool(item.get("template", 0)),
            node=str(item.get("node", "pve")),
            max_mem_bytes=int(item.get("maxmem", 0) or 0),
            cur_mem_bytes=int(item.get("mem", 0) or 0),
            max_disk_bytes=int(item.get("maxdisk", 0) or 0),
            cur_disk_bytes=int(item.get("disk", 0) or 0),
            cpus=int(item.get("maxcpu", 0) or 0),
        )

    async def _get(self, path: str, *, params: dict[str, str] | None = None) -> dict[str, Any]:
        """GET ``path`` and return the parsed JSON body, raising on auth/http errors.

        Author: Leif Naess
        """
        client = self._client or self._build_client()
        owns_client = self._client is None
        try:
            response = await client.get(
                path,
                params=params,
                headers={"Authorization": self._auth_header},
            )
        except httpx.HTTPError:
            logger.exception("Proxmox API transport error path=%s", path)
            raise
        finally:
            if owns_client:
                await client.aclose()

        if response.status_code == 401:
            try:
                raise ProxmoxAuthError(f"Proxmox API rejected token (path={path})")
            except ProxmoxAuthError:
                logger.exception("Proxmox API auth failed path=%s status=401", path)
                raise
        if response.status_code >= 400:
            logger.error(
                "Proxmox API non-2xx path=%s status=%s body=%s",
                path,
                response.status_code,
                response.text[:200],
            )
            response.raise_for_status()
        result = response.json()
        return result if isinstance(result, dict) else {}

    def _build_client(self) -> httpx.AsyncClient:
        """Construct a fresh httpx client honouring the configured base URL and TLS.

        Author: Leif Naess
        """
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout_seconds,
            verify=self._verify_tls,
        )
