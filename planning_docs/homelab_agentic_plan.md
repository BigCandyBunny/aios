# Homelab Agentic Operations — Plan V1

## Context

Leif's homelab (HPE ML-350 Gen 10, dual Xeon Gold 6148, 315 GB RAM, ~9.5 TB across SSD + tank10 ZFS, ~12 active VMs under Proxmox 9.1) is the operational substrate for both AIOS development and a planned consultancy in agentic AI. The goal of this initiative is to professionalize homelab operations *using* agentic AI, so that:

1. The homelab itself becomes a demonstrable agentic-AI capability for prospective customers.
2. Daily operations (VM lifecycle, capacity planning, demo provisioning) are automated through Infrastructure-as-Code, with agents proposing and applying changes through approval gates.
3. Customer demos can be spun up and torn down on demand from a curated template library.

This is a parallel track to AIOS Phase 19+. The homelab IaC lives in its own repo; the agents that consume it live in AIOS as new modules.

## Current State Observations

Source: `data/usecases_homelab/homelab_*.md` (manually maintained, to be replaced by Phase 0 inspector).

- **fast10 SSD**: 731/774 GB used (94%) — capacity pressure, not urgent (no production load).
- **RAM**: 244/315 GB allocated across VMs; 2-4 VMs typically active concurrently, so real headroom is large.
- **tank10**: 1.7/7.83 TB used — natural target for NFS exports, datasets, demo artifacts.
- **Backups**: ~3 TB on TrueNAS via Proxmox Backup Server (daily/weekly/monthly profiles). Healthy.
- **No GPU on this host**; separate Ollama host at 192.0.2.16. DGX Spark or similar planned (no firm date).
- **No structured IaC today** — Tofu/Ansible explored case-by-case but not codified.
- **Nothing is production**; AIOS itself runs here as a learning project.

## Key Decisions (locked 2026-04-27, amended 2026-04-30)

| # | Decision | Rationale |
|---|----------|-----------|
| 1 | **Operating mode = gated execution.** Agents read freely, mutate only via a fixed library of approved Tofu/Ansible actions behind explicit human confirmation. | Demonstrable to customers, bounded blast radius, no autonomous changes to a homelab that hosts AIOS |
| 2 | **Two-repo split.** `homelab-iac/` (new, public-or-private TBD) holds Tofu modules + Ansible roles + cloud-init templates. `aios/` gains new modules under `src/aios/homelab/` for inspector and orchestrator agents that consume the IaC repo. | Clean separation: AIOS is the agent platform; homelab-iac is the infrastructure substrate. Either is independently useful |
| 3 | **Inspector data sink = existing AIOS Postgres**, new `homelab` schema. | Already monitored, backed up, observable; no reason to multiply databases |
| 4 | **Tofu provider = `bpg/proxmox`.** | Modern, actively maintained; Telmate is older and less responsive |
| 5 | **NFS host = rebuild via Phase 1 IaC.** Existing VM 108 retired. | First end-to-end IaC validation on a non-critical service |
| 6 | **Inspector built as Celery Beat task from day one** in AIOS, not as a standalone script. | Cleaner; no rewrite later; integrates with existing Prometheus/logging |
| 7 | **NFS scope = backups, datasets, artifacts only.** No PostgreSQL datadir on NFS. | Avoids fsync/locking foot-guns; databases stay on VM-local SSD |
| 8 | **ZFS metrics via Proxmox API**, not SSH. Use `/nodes/{node}/disks/zfs` and per-storage status endpoints. | Single auth path (the existing API token), no separate Linux user / SSH key on the Proxmox host, fewer secrets in `.env` |
| 9 | **TLS verification disabled** for the Proxmox API endpoint (`PROXMOX_VERIFY_TLS=false`). | Homelab uses self-signed certs; installing a CA on the AIOS VM is overkill for a non-production target |
| 10 | **Inspector partial-failure tolerance.** Each probe (Proxmox, ZFS-via-API, Ollama) runs in its own try/except; failures persist a snapshot row with `null` / `online=False` and `logger.exception`-logged context, rather than aborting the whole run. | A flaky Ollama host should not blank out VM inventory; per-probe failure mode keeps the daily cadence reliable |
| 11 | **Snapshot retention = keep all** in Phase 0; revisit pruning in Phase 3 once volume is real. | Inventory rows are tiny; deferring the prune policy avoids premature complexity |

## Architecture

```
┌────────────────────────────────────────────────────────────────────┐
│ AIOS repo (this repo)                                              │
│                                                                    │
│  src/aios/homelab/                                                 │
│    ├── inspector/        # Phase 0: Proxmox/ZFS/Ollama queries     │
│    │   ├── proxmox.py    #   Proxmox API client (VMs, storage)     │
│    │   ├── zfs.py        #   ZFS pool metrics via Proxmox API      │
│    │   ├── ollama.py     #   GPU host metrics                      │
│    │   └── snapshot.py   #   persist daily inventory               │
│    ├── orchestrator/     # Phase 5: gated-execution agent          │
│    │   ├── actions/      #   approved Tofu/Ansible action library  │
│    │   └── agent.py      #   pydantic-ai agent w/ approval gate    │
│    ├── reports/          # auto-generated markdown for customers   │
│    └── models.py         # Pydantic schemas, SQLAlchemy ORM        │
│                                                                    │
│  alembic/versions/       # new migration: homelab schema           │
│  tests/homelab/          # mirrors src/aios/homelab/               │
└────────────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────────────┐
│ homelab-iac repo (new)                                             │
│                                                                    │
│  tofu/                                                             │
│    ├── providers.tf      # bpg/proxmox provider config             │
│    ├── modules/                                                    │
│    │   ├── vm/           #   reusable VM module (cloud-init)       │
│    │   ├── nfs-server/   #   Phase 2 NFS service                   │
│    │   └── demo-lab/     #   Phase 4 ephemeral N-VM lab on VLAN    │
│    └── environments/                                               │
│        ├── core/         #   always-on services (NFS, monitoring)  │
│        └── lab/          #   ephemeral demo state                  │
│                                                                    │
│  ansible/                                                          │
│    ├── inventory/        # generated from Tofu outputs             │
│    ├── roles/                                                      │
│    │   ├── base/         #   SSH hardening, users, packages        │
│    │   ├── nfs-client/   #   standardized mounts                   │
│    │   ├── nfs-server/   #   ZFS-backed exports                    │
│    │   └── monitoring/   #   node_exporter, log shipping           │
│    └── playbooks/                                                  │
│                                                                    │
│  templates/              # cloud-init Ubuntu 24.04 base            │
│  README.md               # operator runbook                        │
└────────────────────────────────────────────────────────────────────┘
```

## Phases

| # | Phase | Deliverable | Customer-demo value |
|---|-------|-------------|---------------------|
| 0 | Inventory inspector agent (read-only) | Daily Celery Beat task queries Proxmox API + ZFS + Ollama host, persists to `homelab` schema, regenerates `data/usecases_homelab/*.md` from live data. Flags `fast10 > 90%`, RAM commit, snapshot age, backup status | "Here's an agent that maintains its own situational awareness" |
| 1 | IaC foundation | `homelab-iac` repo bootstrapped with bpg provider, base Ubuntu 24.04 cloud-init template, base Ansible role (SSH, users, packages), Tofu module for a single VM | "Reproducible infrastructure as code, not click-ops" |
| 2 | NFS shared services | Rebuild NFS VM via Phase 1 IaC, exports `/srv/nfs/{db-backups,datasets,artifacts}` from tank10. Standardized mount points via `nfs-client` Ansible role | "Shared storage tier, declaratively defined" |
| 3 | Storage tiering + remediation | Add 1 TB SSD; document hot/warm/cold policy; migrate selected VM disks off fast10; inspector tracks tier compliance | "Capacity managed by policy, not by panic" |
| 4 | Ephemeral demo lab | Tofu module `demo-lab` spins up N VMs from a named template on an isolated VLAN; matching teardown; preserves snapshots optionally | "Customer demo from zero in <10 minutes" |
| 5 | Gated-execution agent | pydantic-ai agent with action library: `create_vm`, `snapshot_vm`, `resize_disk`, `migrate_storage`, `start_demo`, `teardown_demo`. Every action requires explicit approval; all actions invoke Tofu/Ansible (no direct Proxmox writes) | "Agent proposes, human approves, IaC executes" |
| 6 | Reference multi-agent demo | One end-to-end case in Leif's process/energy domain, spun up via Phase 4, agents from Phase 5 orchestrate it | The artifact for a first customer pitch |

## Phase 0 — Inspector (start here)

### Goal
Replace manually-maintained `data/usecases_homelab/homelab_vm_overview.md` and `homelab_disks.md` with auto-generated reports backed by a daily inventory snapshot in Postgres.

### TDD plan

Tests written first, must fail before implementation:

1. `tests/homelab/inspector/test_proxmox_client.py`
   - `test_list_vms_returns_pydantic_models()` — mocked Proxmox API response → list of `VmRecord`
   - `test_list_storages_includes_usage()` — fast10/local-lvm/tank10 with used/free GB
   - `test_handles_proxmox_auth_failure()` — raises specific `ProxmoxAuthError`, logged via `logger.exception`
2. `tests/homelab/inspector/test_zfs_client.py`
   - `test_pool_status_parsed()` — fixture from Proxmox API `/nodes/{node}/disks/zfs` response → list of `ZfsPoolRecord`
   - `test_handles_missing_pool()` — graceful empty-list when no ZFS pools reported
3. `tests/homelab/inspector/test_ollama_probe.py`
   - `test_ollama_health()` — hits `/api/tags` on 192.0.2.16, returns model list + version
   - `test_ollama_unreachable_records_offline()` — probe failure persists `online=False` rather than raising
4. `tests/homelab/inspector/test_snapshot.py`
   - `test_persists_inventory_to_db()` — writes a full snapshot, retrievable by timestamp
   - `test_diff_against_previous()` — flags new/removed VMs and capacity threshold crossings against the **most recent prior snapshot in the DB** (regardless of age)
   - `test_partial_failure_persists_with_nulls()` — when one probe fails, snapshot still commits with the failed component marked `online=False` / `null` and other probes intact
5. `tests/homelab/inspector/test_report_renderer.py`
   - `test_renders_vm_table_matches_legacy_shape()` — output has the same column set, same row order, and a totals row matching the existing manual file (cosmetic drift in spacing/bolding is acceptable)
   - `test_renders_disk_summary()`
   - `test_renders_alerts_when_threshold_crossed()` — generates `homelab_inspector_alerts.md` listing fast10 > 90%, RAM commit, snapshot-age, backup-age breaches
6. `tests/homelab/test_celery_task.py`
   - `test_inspector_task_runs_end_to_end()` — Celery task runs all probes, writes snapshot, regenerates markdown

### Files (Phase 0 only)
- **Create:** `src/aios/homelab/__init__.py`, `src/aios/homelab/inspector/{__init__,proxmox,zfs,ollama,snapshot,renderer}.py`, `src/aios/homelab/models.py`, `src/aios/homelab/tasks.py`, `alembic/versions/<rev>_homelab_schema.py`, mirror tests
- **Modify:** `src/aios/config.py` (Proxmox API URL/user/token-name/token/verify-tls, Ollama URL, inspector cron), `src/aios/worker/beat_schedule.py` (daily inspector task)

### Configuration additions
```python
# src/aios/config.py additions — names match .env keys exactly
PROXMOX_API_BASE_URL: str   # https://192.0.2.11:8006/api2/json (Proxmox host, not the AIOS VM)
PROXMOX_API_USER: str       # api-user@pam (must include @<realm>)
PROXMOX_TOKEN_NAME: str     # homelab-automation
PROXMOX_API_TOKEN: str      # UUID secret; combined into PVEAPIToken=USER!NAME=TOKEN header
PROXMOX_VERIFY_TLS: bool = False  # homelab self-signed cert; see Decision 9
OLLAMA_HEALTH_URL: str      # http://192.0.2.16:11434/api/tags
HOMELAB_INSPECTOR_CRON: str = "0 6 * * *"  # daily 06:00 local
```

### `homelab` schema (initial)
- `homelab.snapshot(id, taken_at)` — one row per inspector run
- `homelab.vm(snapshot_id, vmid, name, status, mem_gb, disk_records jsonb, …)`
- `homelab.storage(snapshot_id, name, type, total_gb, used_gb)`
- `homelab.zfs_pool(snapshot_id, pool, alloc_gb, free_gb, health)`
- `homelab.gpu_host(snapshot_id, host, online, models jsonb)`

### Acceptance criteria
- Daily Beat task succeeds end-to-end against the live homelab.
- `data/usecases_homelab/homelab_vm_overview.md` and `homelab_disks.md` regenerate from the latest snapshot with the same column set, same row order, and totals row as the existing manual versions (cosmetic drift in spacing/bolding acceptable; not byte-identical).
- A new entry `data/usecases_homelab/homelab_inspector_alerts.md` lists current threshold breaches (fast10 > 90%, RAM commit, stale snapshots, stale backups).
- A run with one failing probe (e.g. Ollama unreachable) still commits a snapshot and regenerates markdown — the failed component is marked `online=False` / `null`, not omitted.
- pyright + ruff + pytest clean.

## Open questions / risks

### Resolved 2026-04-30
- ~~**Proxmox API access from AIOS VM.**~~ Token `homelab-automation` for `api-user@pam` provisioned, base URL `https://192.0.2.11:8006/api2/json` reachable from the AIOS VM (192.0.2.28). All four components live in `.env`.
- ~~**ZFS metrics path.**~~ Decision 8: Proxmox API only, no SSH. `pve-readonly` PVE realm user (which has no shell) and the AIOS VM SSH key were dropped from `.env`.
- ~~**TLS verification.**~~ Decision 9: `PROXMOX_VERIFY_TLS=false`. Set in `.env`.

### Still open (deferred to later phases)
- **Postgres `CREATE SCHEMA` privilege.** The `aios` app role needs to create the `homelab` schema once (alembic upgrade). Verify before Phase 0 migration runs; if it fails, grant the privilege as a one-shot DBA step.
- **Operator runbook for the API token.** Capture token-creation steps (Datacenter → Permissions → API Tokens, scopes `VM.Audit` + `Datastore.Audit` + `Sys.Audit`) so the token can be rotated without tribal knowledge.
- **bpg provider auth.** The existing read-only token can serve Tofu read paths, but write actions (Phase 1+) should use a separate token with the necessary write scopes. Defer to Phase 1.
- **`homelab-iac` repo visibility.** Public would be a portfolio asset for the consultancy; private is safer if it grows to include customer-specific demo configs. Decide before Phase 1.
- **State backend for Tofu.** Local file is fine for solo work; if the gated-execution agent ever runs concurrently with manual `tofu apply`, we need a remote state backend (Postgres or S3-compatible). Defer to Phase 1.

## Out of scope (this plan)

- GPU node provisioning (waits on hardware).
- Multi-site / off-prem failover.
- Customer-facing self-service portal.
- Migrating existing VM workloads off the current ad-hoc setup until Phase 3 — Phases 0-2 are additive.
