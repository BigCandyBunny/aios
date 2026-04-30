"""Celery tasks for the homelab inspector.

The single Phase 0 task ``run_inspector`` runs all probes, persists a
snapshot, and regenerates the markdown reports. It is intentionally
partial-failure-tolerant — see Decision 10 in the plan.

The module-level ``_session_factory``, ``_output_dir``, ``_proxmox_transport``
and ``_ollama_transport`` are seams the test suite patches; in production
they are populated lazily from :class:`Settings` on first call.

Author: Leif Naess
"""

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aios.homelab.inspector.ollama import OllamaProbe
from aios.homelab.inspector.proxmox import ProxmoxClient
from aios.homelab.inspector.renderer import ReportRenderer
from aios.homelab.inspector.snapshot import SnapshotWriter
from aios.homelab.inspector.zfs import ZfsClient
from aios.homelab.models import (
    GpuHostRecord,
    InventorySnapshot,
    StorageRecord,
    VmRecord,
    ZfsPoolRecord,
)

logger = logging.getLogger(__name__)

# Test seams — patched in tests/homelab/test_celery_task.py.
_session_factory: async_sessionmaker[AsyncSession] | None = None
_output_dir: Path | None = None
_proxmox_transport: httpx.MockTransport | None = None
_ollama_transport: httpx.MockTransport | None = None


async def run_inspector() -> dict[str, Any]:
    """Execute one full inspector cycle.

    Returns a small JSON-serialisable summary suitable for Celery result
    backends and structured logs: snapshot id, counts per probe, and any
    probe-level failures captured as ``online=False`` rather than raised.

    The Celery task wrapper (registered in beat_schedule) is responsible for
    bridging this coroutine into a sync Celery task body.

    Author: Leif Naess
    """
    if _session_factory is None or _output_dir is None:
        raise RuntimeError("homelab.tasks not configured — call configure(...) first")

    proxmox = _build_proxmox_client()
    zfs = ZfsClient(proxmox)
    ollama = _build_ollama_probe()

    vms = await _safe_probe(proxmox.list_vms, "proxmox.list_vms", default=[])
    if isinstance(vms, list) and vms:
        try:
            await proxmox.enrich_vm_disk_records(vms)
        except Exception:
            logger.exception("Bulk VM disk enrichment failed")
    storages = await _safe_probe(proxmox.list_storages, "proxmox.list_storages", default=[])
    pools = await _safe_probe(zfs.list_pools, "zfs.list_pools", default=[])
    gpu_host = await _safe_gpu_probe(ollama)

    snapshot = InventorySnapshot(
        taken_at=datetime.now(UTC),
        vms=list(vms) if isinstance(vms, list) else [],
        storages=list(storages) if isinstance(storages, list) else [],
        zfs_pools=list(pools) if isinstance(pools, list) else [],
        gpu_host=gpu_host,
    )

    async with _session_factory() as session:
        writer = SnapshotWriter(session)
        row = await writer.persist(snapshot)
        await session.commit()
        diff = await writer.diff_against_previous(row)
        snapshot_id = row.id

    renderer = ReportRenderer(_output_dir)
    renderer.write_all(snapshot, diff)

    return {
        "snapshot_id": snapshot_id,
        "vm_count": len(snapshot.vms),
        "storage_count": len(snapshot.storages),
        "zfs_pool_count": len(snapshot.zfs_pools),
        "gpu_host_online": (snapshot.gpu_host.online if snapshot.gpu_host is not None else False),
        "alerts": _compute_alerts(snapshot),
    }


def _compute_alerts(snapshot: InventorySnapshot) -> list[str]:
    """Return short alert strings for the current snapshot.

    Format mirrors the markdown alerts file: ``"<name>: <detail>"`` so the
    Telegram summary stays one line per breach.

    Author: Leif Naess
    """
    alerts: list[str] = []
    for storage in snapshot.storages:
        if not storage.total_bytes:
            continue
        pct = storage.used_bytes / storage.total_bytes
        if pct >= 0.90:
            alerts.append(f"{storage.name}: {pct * 100:.1f}% used")
    for pool in snapshot.zfs_pools:
        if pool.health != "ONLINE":
            alerts.append(f"{pool.name}: pool {pool.health}")
    if snapshot.gpu_host is not None and not snapshot.gpu_host.online:
        alerts.append(f"{snapshot.gpu_host.host}: GPU offline")
    return alerts


def _build_proxmox_client() -> ProxmoxClient:
    """Construct a ProxmoxClient honouring test seams + Settings.

    Author: Leif Naess
    """
    from aios.config import Settings

    settings = Settings()  # type: ignore[call-arg]
    base_url = settings.proxmox_api_base_url or "http://proxmox.invalid"
    if _proxmox_transport is not None:
        client = httpx.AsyncClient(base_url=base_url, transport=_proxmox_transport)
    else:
        client = None
    return ProxmoxClient(
        base_url=base_url,
        auth_header=settings.proxmox_auth_header,
        verify_tls=settings.proxmox_verify_tls,
        client=client,
    )


def _build_ollama_probe() -> OllamaProbe:
    """Construct an OllamaProbe honouring test seams + Settings.

    Falls back to ``{ollama_base_url}/api/tags`` if ``OLLAMA_HEALTH_URL`` is
    unset, so a single ``OLLAMA_BASE_URL`` env var is enough to wire both
    inference and the inspector probe.

    Author: Leif Naess
    """
    from aios.config import Settings

    settings = Settings()  # type: ignore[call-arg]
    health_url = settings.ollama_health_url
    if not health_url and settings.ollama_base_url:
        health_url = settings.ollama_base_url.rstrip("/") + "/api/tags"
    if not health_url:
        health_url = "http://ollama.invalid/api/tags"
    if _ollama_transport is not None:
        client = httpx.AsyncClient(transport=_ollama_transport)
    else:
        client = None
    return OllamaProbe(health_url=health_url, client=client)


async def _safe_probe(coro_factory: Any, label: str, *, default: Any) -> Any:
    """Run a probe coroutine, swallowing exceptions into a default value.

    Author: Leif Naess
    """
    try:
        return await coro_factory()
    except Exception:
        logger.exception("Probe failed label=%s", label)
        return default


async def _safe_gpu_probe(ollama: OllamaProbe) -> GpuHostRecord:
    """Probe Ollama, returning ``online=False`` on any uncaught exception.

    Author: Leif Naess
    """
    try:
        return await ollama.probe()
    except Exception as exc:
        logger.exception("Ollama probe raised unexpectedly")
        return GpuHostRecord(
            host="unknown",
            online=False,
            error=f"{type(exc).__name__}: {exc}",
        )


def configure_from_settings(output_dir: Path | str | None = None) -> None:
    """Wire ``_session_factory`` and ``_output_dir`` from the live :class:`Settings`.

    Called once from the Celery task wrapper so the module-level seams are
    populated before ``run_inspector`` is awaited. Defaults the output
    directory to ``data/usecases_homelab/`` under the project root.

    Author: Leif Naess
    """
    global _session_factory, _output_dir
    from aios.config import Settings
    from aios.database import create_engine, create_session_factory

    settings = Settings()  # type: ignore[call-arg]
    if _session_factory is None:
        _session_factory = create_session_factory(create_engine(settings.database_url))
    if _output_dir is None:
        _output_dir = Path(output_dir) if output_dir else Path("data/usecases_homelab")


# Re-export the record types so callers/tests can import from this module.
__all__ = [
    "GpuHostRecord",
    "InventorySnapshot",
    "StorageRecord",
    "VmRecord",
    "ZfsPoolRecord",
    "configure_from_settings",
    "run_inspector",
]
