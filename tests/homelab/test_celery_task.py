"""End-to-end test for the homelab Celery Beat task.

Mocks the Proxmox/Ollama HTTP layer with httpx fixtures, runs the task
synchronously against a SQLite-backed session, and verifies that a
snapshot is persisted *and* the markdown reports are regenerated.

Author: Leif Naess
"""

from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aios.homelab import tasks as homelab_tasks


class TestRunInspector:
    """Tests for ``aios.homelab.tasks.run_inspector``.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_inspector_task_runs_end_to_end(
        self,
        tmp_path: Path,
        session_factory: async_sessionmaker[AsyncSession],
        proxmox_cluster_vms_response: dict[str, Any],
        proxmox_cluster_storage_response: dict[str, Any],
        proxmox_storage_fast10_status: dict[str, Any],
        proxmox_storage_tank10_status: dict[str, Any],
        proxmox_zfs_response: dict[str, Any],
        ollama_tags_response: dict[str, Any],
    ) -> None:
        """End-to-end: mocked APIs → DB snapshot row + three regenerated md files."""
        per_storage = {
            "fast10": proxmox_storage_fast10_status,
            "tank10": proxmox_storage_tank10_status,
        }

        def proxmox_handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path.endswith("/version"):
                return httpx.Response(200, json={"data": {"version": "9.1.7"}})
            if path.endswith("/cluster/resources"):
                if request.url.params.get("type") == "vm":
                    return httpx.Response(200, json=proxmox_cluster_vms_response)
                return httpx.Response(200, json=proxmox_cluster_storage_response)
            for name, payload in per_storage.items():
                if path.endswith(f"/nodes/pve/storage/{name}/status"):
                    return httpx.Response(200, json=payload)
            if path.endswith("/nodes/pve/disks/zfs"):
                return httpx.Response(200, json=proxmox_zfs_response)
            return httpx.Response(
                200,
                json={"data": {"total": 0, "used": 0, "avail": 0, "type": "dir"}},
            )

        def ollama_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=ollama_tags_response)

        proxmox_transport = httpx.MockTransport(proxmox_handler)
        ollama_transport = httpx.MockTransport(ollama_handler)

        with (
            patch.object(homelab_tasks, "_session_factory", session_factory, create=True),
            patch.object(homelab_tasks, "_output_dir", tmp_path, create=True),
            patch.object(
                homelab_tasks,
                "_proxmox_transport",
                proxmox_transport,
                create=True,
            ),
            patch.object(
                homelab_tasks,
                "_ollama_transport",
                ollama_transport,
                create=True,
            ),
        ):
            result = await homelab_tasks.run_inspector()

        # Result summary populated.
        assert isinstance(result, dict)
        assert result["snapshot_id"] is not None
        assert result["vm_count"] == 15
        assert result["storage_count"] >= 2
        assert result["zfs_pool_count"] == 2
        assert result["gpu_host_online"] is True

        # Markdown files regenerated.
        for filename in (
            "homelab_vm_overview.md",
            "homelab_disks.md",
            "homelab_inspector_alerts.md",
        ):
            file_path = tmp_path / filename
            assert file_path.exists(), f"missing report: {filename}"
            assert file_path.read_text().strip() != ""
