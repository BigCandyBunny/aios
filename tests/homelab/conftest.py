"""Homelab-specific test fixtures.

The SQLite ``schema_translate_map`` lives in the project conftest so all
tests get it consistently; this conftest only carries the homelab JSON
fixture loaders and ensures the ORM rows are registered before any
``Base.metadata.create_all`` runs.

Author: Leif Naess
"""

import json
from pathlib import Path
from typing import Any

import pytest

import aios.homelab.models  # noqa: F401 — registers homelab.* tables with Base.metadata

FIXTURE_DIR = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict[str, Any]:
    """Read a JSON fixture from tests/homelab/fixtures by filename.

    Author: Leif Naess
    """
    return json.loads((FIXTURE_DIR / name).read_text())


@pytest.fixture
def proxmox_version_response() -> dict[str, Any]:
    """`/version` response captured from the live homelab Proxmox 9.1.7."""
    return _load("version.json")


@pytest.fixture
def proxmox_cluster_vms_response() -> dict[str, Any]:
    """`/cluster/resources?type=vm` response (15 VMs incl. templates)."""
    return _load("cluster_resources_vm.json")


@pytest.fixture
def proxmox_cluster_storage_response() -> dict[str, Any]:
    """`/cluster/resources?type=storage` response (5 storages)."""
    return _load("cluster_resources_storage.json")


@pytest.fixture
def proxmox_storage_fast10_status() -> dict[str, Any]:
    """`/nodes/pve/storage/fast10/status` — total/used/avail bytes."""
    return _load("nodes_pve_storage_fast10_status.json")


@pytest.fixture
def proxmox_storage_tank10_status() -> dict[str, Any]:
    """`/nodes/pve/storage/tank10/status` — total/used/avail bytes."""
    return _load("nodes_pve_storage_tank10_status.json")


@pytest.fixture
def proxmox_zfs_response() -> dict[str, Any]:
    """`/nodes/pve/disks/zfs` response (fast10 + tank10 ONLINE)."""
    return _load("nodes_pve_disks_zfs.json")


@pytest.fixture
def proxmox_qemu_list_response() -> dict[str, Any]:
    """`/nodes/pve/qemu` response — same VMs, plus per-node detail."""
    return _load("nodes_pve_qemu.json")


@pytest.fixture
def proxmox_vm_101_config() -> dict[str, Any]:
    """`/nodes/pve/qemu/101/config` — disk attribution for parsing tests."""
    return _load("nodes_pve_qemu_101_config.json")


@pytest.fixture
def ollama_tags_response() -> dict[str, Any]:
    """Ollama `/api/tags` response from 192.0.2.16."""
    return _load("ollama_tags.json")
