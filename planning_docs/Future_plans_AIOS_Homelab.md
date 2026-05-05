# AIOS Homelab — Future Roadmap V1

**Status anchor:** Phase 0 (inventory inspector) shipped 2026-04-30. Daily 06:00 UTC Beat fires `aios.worker.tasks.homelab.run_inspector` and Telegrams a summary. fast10 was at 94.5% used at Phase 0 ship; manual cleanup and VM consolidation by Leif (2026-05-05) brought it to 69.8% — already below the 80% target Phase 5 was meant to drive toward. Snapshot-driven situational awareness is now the foundation every later phase reasons against.

**Document evolves with each phase.** Decisions are dated and immutable; phases get amended in place. When a decision is overturned, the original entry stays in the table (struck through) and points to its successor — preserves the audit trail of *why* we changed direction.

---

## Strategic shape

Two operating tracks, one shared substrate:

- **Track A — VM-native** (continuation of the existing homelab agentic plan). Tofu/Ansible-provisioned VMs, Proxmox-managed, customer Tier 1 deliverables. AIOS itself lives here permanently.
- **Track B — Kubernetes-as-appliance.** A small k3s-on-Talos cluster running on Proxmox VMs, plain manifests + kustomize + dumb renderer (no Helm), customer Tier 2 deliverables. Built on top of Track A's IaC, never around it.

Both tracks share: the inspector pipe (Phase 0), the IaC repo (Phase 2), the gated-execution agent (Phase 6), the customer-handoff packager (Phase 8). Decisions in one track inform the other; the bifurcation is in *what we deploy*, not *how we manage it*.

Customer Tier 3 (full kubeadm/Cluster-API/Argo CD) is **out of scope.** SMEs neither need it nor want to operate it; enterprises bring their own platform team.

---

## Locked decisions (2026-05-03)

| # | Decision | Rationale |
|---|----------|-----------|
| 12 | **Right-sizing precedes K8s.** Phase 1 surfaces VMs to shrink, retire, or consolidate before any new K8s VMs land. | Frees ~50–100 GB RAM. Without it, the K8s cluster competes with existing workloads on a 244/315 GB-allocated host. |
| 13 | ~~**KTHW is the curriculum, not the runtime.** Leif walks through "Kubernetes the Hard Way on Proxmox" once for first-principles understanding; the resulting cluster is throwaway.~~ **Superseded by Decision 24 (2026-05-05).** | Production K8s on a hand-built KTHW cluster has no upgrade story, no HA control plane, no sane lifecycle. KTHW exists to teach, not to operate. |
| 14 | **Production K8s = k3s on Talos Linux.** Three nodes (1 control plane + 2 workers, quorum traded for hardware budget). | k3s is single-binary, upgrade-safe, ~1 GB RAM per node. Talos is immutable, API-managed, no SSH — eliminates a class of misconfiguration. Best fit for SME-grade ops. |
| 15 | **Helm: out.** Plain manifests + kustomize for environment overlays + a thin renderer (Python or Jinja2 reading a YAML/CSV table) where templating is genuinely needed. | Per `ditch_helm.md`: data → dumb renderer → flat YAML beats nested templated complexity. Auditable, fast, reasonable under pressure. |
| 16 | **AIOS stays on docker-compose** indefinitely. | AIOS is the agent platform that *orchestrates* everything else; migrating it adds risk for no operator gain. The cluster runs *customer* and *demo* workloads, not infrastructure. |
| 17 | **Customer tiers in scope: T1 (VM-only) and T2 (K8s-as-appliance).** T3 (full K8s with operators/Cluster-API/GitOps) is out of scope. | T1 covers most SMEs; T2 covers the K8s-curious without exposing them to platform-team complexity. T3 customers have their own ops teams. |
| 18 | **AIOS becomes the K8s tutor during the learning sprint.** A `k8s_lab` chat-agent mode (thin wrapper first iteration) + curriculum stored in the context hub + lab-notebook capture in Obsidian. | Learning happens once and should be durable. AIOS is uniquely positioned to be the persistent companion. |
| 19 | **Lab notebook lives in Obsidian**, not the context hub. Vault is git-tracked (Obsidian Git plugin) and exposed to AIOS as a second read-only context source so the `k8s_lab` mode can reference it during sessions. | Leif has scattered personal notes that need a second-brain home anyway; Obsidian's daily-notes + bidirectional links outperform context-hub UX for this. Context hub keeps its role as the *shared, agent-writable* knowledge store. |
| 20 | ~~**k3s networking = Flannel** (k3s default), not Cilium.~~ **Superseded by Decision 25 (2026-05-05).** | Simplicity over feature surface for the SME track. NetworkPolicies via Cilium would be a great consultancy-demo angle but at the cost of CNI-internals learning load during the sprint. Revisit if a customer engagement specifically needs eBPF observability. |
| 21 | **k3s storage = OpenEBS, ZFS engine.** Replicated PV via OpenEBS's ZFS-LocalPV driver, sitting on top of tank10. Engine sub-choice (Mayastor vs ZFS-LocalPV vs Hostpath) confirmed before Phase 4. | tank10 is HDD ZFS; Mayastor is wasted there. ZFS-LocalPV pairs cleanly with the existing storage substrate and gives ZFS-native snapshots/clones to K8s PVs — better than Longhorn's filesystem-agnostic approach for *this* hardware. |
| 22 | **KTHW sprint cadence: concentrated weekends.** Each weekend covers one or two chapters; expected 4–6 weekends total for the sprint. | Matches Leif's preferred learning rhythm; bounded enough that each weekend ships a measurable outcome (chapter complete + notebook entry + cluster passes that chapter's smoke test). |
| 23 | **Phase 4 production-K8s priority depends on May 11 meeting.** If a real T2 engagement lands, Phase 4 jumps ahead of Phase 5 (NFS rebuild). If not, Phase 4 happens after Phase 5 as written. | First customer deployment shapes the entire demo-lab wizard's UX; better to know the target before committing the cluster's first workload. |
| 24 | **Forward K8s curriculum replaces KTHW.** Phase 3 covers control-plane mental model + Talos cluster on the existing edge + workload patterns + modern networking + storage on tank10 + Workspace OIDC; GitOps, security baseline, and observability are progressive into Phase 4+. | KTHW spends 80% of its time building substrate (CA, etcd, kubelet certs, cluster DNS, pod networking) that is exactly what Talos manages declaratively and what Leif's homelab already provides differently via Cloudflare/OPNSense/Workspace. Working through KTHW chapter-by-chapter would mean learning to do things Leif has already chosen not to do. |
| 25 | **CNI = Cilium**, not Flannel. eBPF data path, NetworkPolicy out of the box, Hubble flow observability. | "Forward-looking" is exactly the case Cilium serves. eBPF observability is also a consultancy demo asset that Flannel cannot match. Operational cost: more concepts in week 1 of Phase 3, but they're all current-default concepts worth knowing. |
| 26 | **Edge model = Cloudflare Tunnels.** No public IP on the cluster; `cloudflared` runs in-cluster as a Deployment, exposes Services via Cloudflare's edge. cert-manager + Let's Encrypt is dropped from the cluster ingress path (Cloudflare handles edge TLS). | Removes the exposed-IP attack surface, removes the OPNSense port-forward dance, leverages the existing Cloudflare account that already fronts the homelab DNS. Cost: hard runtime dependency on Cloudflare. Leif looked at Tunnels six months ago and stepped back — the Phase 3 curriculum's Tunnels section will surface the operational tradeoffs that drove that decision so the choice is made on current information, not stale impressions. |
| 27 | **Lab strategy starts at option (c)**: prod cluster only, all destructive learning happens *before* the cluster carries any prod workloads. Move to option (b) (separate scratch cluster) once the fast10 SSD expansion lands and the RAM budget allows. | Cheapest in RAM and operationally simplest to start. Scratch cluster becomes worth running only when there's both the headroom and a recurring need to break-and-rebuild — which arrives naturally during Phase 6 (gated-execution agent) and Phase 7 (demo labs). |

(Earlier decisions 1–11 are locked in `homelab_agentic_plan.md`.)

---

## Phase plan

### Phase 1 — Right-sizing & consolidation *(operator value, blocks K8s)*

Build feature **#1 (VM right-sizing recommender)** on top of the existing inspector. New Beat task time-series the per-VM `cur_mem_bytes`, `cur_disk_bytes`, `maxmem` over ≥7 days; outputs a markdown report and weekly Telegram summary classifying every VM into one of:

- **Right-sized** — actual usage within 50–80% of allocation. Leave alone.
- **Shrink** — allocated 4× or more headroom. Recommended new allocation specified.
- **Retire** — running but unused for ≥30 days. Move to backup, delete the VM.
- **Consolidate** — workload could be merged into another VM (e.g. small project VM_X → dvlp).

Leif decides what to act on. No autonomous changes — Phase 6 hasn't shipped yet.

**Acceptance:** First weekly report identifies ≥3 candidate actions. After Leif acts on them, fast10 *RAM* allocation drops below 200 GB, freeing ≥40 GB headroom for the K8s cluster. (Storage utilization on fast10 is no longer the binding constraint — Leif's manual cleanup on 2026-05-05 already took it from 94.5% to 69.8%. RAM allocation is the remaining K8s blocker.)

**Tests:** TDD per usual. `tests/homelab/inspector/test_rightsizing.py`.

### Phase 2 — IaC foundation *(parallel with Phase 3)*

Stand up `homelab-iac` repo per the existing homelab plan. Two Tofu modules:

- `vm` — generic Ubuntu 24.04 VM (used for everything in Track A; cloud-init bootstraps SSH + Ansible)
- `talos_node` — Talos Linux VM (immutable, API-managed; no SSH, no cloud-init beyond machine config). Used for the production K8s cluster.

The `k8s_node` flavor that earlier drafts of this plan included is dropped — Talos handles all the kubelet/containerd/CNI prerequisites declaratively, and KTHW (the only consumer of a hand-built K8s node) is no longer in scope (Decision 24).

Tofu state backend: Postgres (reuses AIOS's existing instance). Ansible inventory: generated from Tofu outputs (Track A only — Talos is configured exclusively via `talosctl` against machine configs in the IaC repo, not via Ansible).

**Acceptance:** A single `tofu apply` from a clean state produces 3 Talos VMs (1 control plane + 2 workers, on tank10), each in `maintenance` mode awaiting `talosctl apply-config`, and a separate `vm`-flavored test VM that serves as the IaC pattern's smoke test.

### Phase 3 — Forward K8s learning sprint *(concurrent with Phase 2; ~3 weekends of concentrated time)*

**What this is, and what it isn't.** Not KTHW. The KTHW substrate work — building a CA, configuring etcd, hand-crafting kubelet certs, standing up cluster-internal DNS, wiring pod networking from scratch — is exactly what your homelab already does *differently* via Cloudflare, OPNSense, Google Workspace, Proxmox, and Talos. Working through it would mean learning to do things you've already chosen not to do (Decision 24). What you actually need is K8s-the-system: how the control plane reasons, how workloads describe themselves, how traffic and storage flow through the cluster on top of a substrate that's already there.

The deliverable scaffolding (curriculum in context hub + Obsidian lab notebook + `k8s_lab` chat-agent mode) is unchanged from the prior draft — only the content of the curriculum changes.

**The six-section sprint** (each section = roughly half a weekend; one Obsidian notebook entry per section):

1. **Control-plane mental model.** What api-server / controller-manager / scheduler / etcd actually do; the reconciliation loop; declarative state as source of truth; how a `kubectl apply` propagates from intent to running pod. Concepts only — no building anything from source.
2. **Talos cluster on the existing edge.** Provision the 3 Talos VMs from Phase 2; apply machine config via `talosctl`; bootstrap the control plane; join the workers. DNS records for the cluster API auto-published to Cloudflare via `external-dns`. Skip etcd/CA internals entirely — Talos owns them.
3. **Workload patterns.** Deployment, StatefulSet, DaemonSet, Job, CronJob — when each applies. Readiness vs liveness probes. PodDisruptionBudgets. Resource requests and limits. The "what shape is this workload?" decision tree.
4. **Modern networking.** Cilium installed (replaces k3s default Flannel — Decision 25). Services, NetworkPolicy via Cilium, Hubble flow observability. Gateway API (replaces Ingress for new clusters in 2026). End-to-end flow: Cloudflare Tunnel → cluster `cloudflared` → Service → Pod (Decision 26). Surface and resolve the operational tradeoffs that drove the earlier Let's Encrypt choice.
5. **Storage on tank10.** OpenEBS ZFS-LocalPV (Decision 21). PV / PVC / StorageClass mental model. ZFS snapshots as first-class K8s operations. StatefulSet storage lifecycle. The replication question (Decision 21 sub-decision) gets answered here, with hands-on context.
6. **Identity and RBAC via Workspace OIDC.** Dex as OIDC broker against Google Workspace; mapping Workspace groups to ClusterRoleBindings; default-deny stance. No K8s-internal users.

**Progressive content** (woven into Phase 4+ as you actually run workloads, not as upfront sprint material):

- **GitOps** — Argo CD or Flux on top of Decision 15's dumb-renderer + kustomize templating layer. Choice deferred until Phase 4 has a workload to deploy.
- **Modern security baseline** — Kyverno admission policies, sigstore/cosign image signing, Pod Security Standards default-restricted.
- **Observability** — Prometheus Operator + Grafana + OpenTelemetry, reusing the AIOS Prometheus stack.

**Lab cluster strategy.** Per Decision 27, the production Talos cluster *is* the curriculum's lab. All destructive learning (forced node failures, Cilium re-installs, deliberately broken NetworkPolicies, snapshot-rollback drills) happens during Phase 3, before any production workload lands. The cluster carries its first real workload only when the sprint exit-interview passes. Once the fast10 SSD expansion lands, a separate small Talos scratch cluster becomes affordable and the destructive-learning surface moves there.

**Obsidian lab notebook.** Same shape as the prior draft, just renamed:

```
~/ObsidianVault/
  k8s-forward/
    2026-05-W2/
      01-control-plane-model.md
      02-talos-on-edge.md
      ...
    index.md           # auto-updated dataview table of all section notes
```

Vault is git-tracked (Obsidian Git plugin, auto-commit every 30 min). AIOS reads `~/ObsidianVault/k8s-forward/` as a secondary context path so the `k8s_lab_explain` tool can reference Leif's prior notes during a session.

**`k8s_lab` chat-agent mode** — same three tools as the prior draft (`show_section`, `explain`, `capture_note`), pointed at the new curriculum. v2 enhancements (Socratic prediction-then-run, quizzing, progress tracking) deferred until 1–2 sections have run and gaps surface.

**Acceptance.** Leif can, without notes:
- Walk through how a `kubectl apply` of a Deployment YAML reaches a running container, naming each control-plane component touched.
- Explain how a Cloudflare Tunnel routes external traffic to a specific Pod via Gateway API, including where TLS terminates and where Cilium's eBPF programs sit in the path.
- Describe how a StatefulSet's PVC lifecycle interacts with ZFS snapshots on tank10.
- Sketch the Workspace OIDC → Dex → ClusterRoleBinding chain and explain why a homelab cluster does not need its own user database.

Verified by walking the agent through the curriculum's exit-interview questions.

### Phase 4 — Production K8s on k3s + Talos

The cluster Phase 3 builds *is* the production cluster. There is no KTHW dismantle gate — destructive learning happens before any prod workload lands (Decision 27), and once the sprint's exit interview passes, the same cluster carries the first deployment.

- 3 Talos VMs (1 control plane + 2 workers) provisioned via Tofu (`talos_node` module — see Phase 2)
- Talos config (machine config) stored in IaC repo, applied via `talosctl`
- k3s installed via Talos extensions (Decision 14 stands)
- **Cluster networking: Cilium** (Decision 25). eBPF data path; NetworkPolicy out of the box; Hubble for flow observability. Replaces k3s default Flannel.
- **Ingress: Gateway API** (the K8s-blessed Ingress successor; cleaner separation of routing intent from controller config). Traefik is dropped from the prior plan.
- **Edge: Cloudflare Tunnels** (Decision 26). `cloudflared` runs in-cluster as a Deployment; no public IP, no OPNSense port-forward into the cluster, no cluster-side cert-manager for public TLS. Cloudflare terminates edge TLS and tunnels traffic to the in-cluster Service. cert-manager may still appear for *internal* cert needs (e.g. mTLS between services) — that's a separate decision when it arises.
- **Storage: OpenEBS ZFS-LocalPV** on tank10 (Decision 21). ZFS-native snapshots and clones become first-class K8s PV operations.

This cluster is the runtime for everything in Track B going forward.

**Engine sub-decision still required before Phase 4 starts:** confirm OpenEBS ZFS-LocalPV (per-node ZFS, manual replication) vs Replicated PV (cross-node automatic failover, more components). For a 3-node cluster, ZFS-LocalPV with periodic ZFS send/receive is operationally simpler; Replicated PV is the right choice if customer demos need automatic failover. Default to ZFS-LocalPV; revisit if a Phase 8 customer engagement specifically requires demonstrable HA.

**Cloudflare Tunnels operator sub-decision:** in-cluster `cloudflared` can run either as a hand-rolled Deployment (one config per tunnel) or via a community operator like `STRRL/cloudflare-tunnel-ingress-controller` that maps Gateway API routes to tunnel ingress rules automatically. Default to the operator path — it's how the dumb-renderer pattern stays clean. Revisit if the operator's release cadence proves unreliable.

**Acceptance:** AIOS chat agent can deploy a sample workload via the dumb renderer (`aios.k8s.deploy(service_table_row)` returns "rolled out" within 30 s). External traffic reaches the workload through a Cloudflare Tunnel (no public IP on the cluster). The cluster survives a single-node power-down without dropping the workload (Replicated PV) or with a documented manual-recovery procedure (ZFS-LocalPV).

### Phase 5 — Original plan Phases 2–3 (NFS shared services + storage tiering)

Inherits from the existing homelab plan unchanged:

- **NFS rebuild via IaC** — validates the Tofu/Ansible pattern on a non-critical service. Confirmed safe to repurpose the existing NFS VM 108: a backup of the current NFS data is in place, so the rebuild can decommission and re-provision without preserving the old VM.
- **Storage tier policy + feature #3 (auto-tiering proposer)** — propose fast10 → tank10 migrations based on inspector data + ZFS arc stats + in-guest mtimes (collected via Ansible).

The auto-tiering proposer's *urgency* dropped on 2026-05-05 once Leif's manual cleanup brought fast10 from 94.5% to 69.8% — the proposer is now a hygiene/automation play rather than a pressure-relief play, and the order of operations in Phase 5 is purely sequencing of the IaC pattern rollout.

### Phase 6 — Gated-execution agent + Self-healing watchdog

Original plan Phase 5: pydantic-ai agent with a fixed action library, every action gated through Telegram approval. Then build feature **#10 (self-healing watchdog)** on top:

- Reads inspector deltas every 15 min
- Whitelist of conditions → proposed actions: VM stopped → restart with snapshot rollback option; storage > 95% → propose tier migration; backup missed → re-trigger
- Telegram approval before any mutation
- K8s side: leverage native reconciliation (we don't reinvent it); the watchdog handles VM-level events Kubernetes doesn't see

This is the moment where the homelab transitions from "agent that observes" to "agent that proposes" — and it's the demo that sells the consultancy.

### Phase 7 — Demo labs (two tracks)

Two parallel deliverables, sharing #8 (test-dataset library) underneath:

**Track A — VM demo lab.** Tofu module `demo-lab` per the existing plan: spins N VMs from cloud-init template on isolated VLAN, tears down on schedule. For T1 customers and any demo where K8s is overkill.

**Track B — K8s demo lab.** Namespace per demo, plain manifests rendered from a service table (the dumb-renderer pattern). Spin-up in seconds, not minutes. For T2 customers and any multi-service demo.

Feature **#4 (backup health auditor)** uses Track A as its restore-test target — the throwaway VM is exactly what's needed.

### Phase 8 — Customer-facing showpieces

Three coupled features:

- **#7 Demo-lab wizard** — natural language → spin-up. Routes to Track A or B based on the workload description and customer tier.
- **#8 Test-dataset library** — curated, versioned datasets in a git LFS repo (or simple S3-compatible store). Provenance metadata per dataset.
- **#9 Customer-handoff packager** — at engagement end, forks `homelab-iac` for the customer (T1 fork = VM modules only; T2 fork = +K8s manifests via the renderer), strips your secrets, generates operator runbook + walkthrough video.

This is the consultancy product, packaged.

### Phase 9 — Drift detector, patch orchestrator, CPU pinning *(can run in any order; all unblocked once Phases 2 + 4 + 6 land)*

The remaining three features from the original 10:

- **#2 Drift detector.** Two flavors: VM-level drift via Ansible facts diff against IaC; K8s-level drift is mostly handled by the reconciliation loop (we just surface unexpected `kubectl apply` from outside the IaC pipeline).
- **#5 Patch/upgrade orchestrator.** VM-side: Ansible facts + CVE feed + staged upgrade plan with snapshot+rollback. K8s-side: rolling deployment of new image tags is native — we just need to track what's running where and propose updates.
- **#6 CPU pinning + NUMA advisor.** Pure VM-side; K8s `cpuManagerPolicy` is rarely used. Profiles VM CPU patterns, proposes pinning matrix.

---

## How the 10 features map to phases

| # | Feature | Phase | Track | Notes |
|---|---|---|---|---|
| 1 | Right-sizing recommender | 1 | A | **Blocks K8s** — frees the RAM budget |
| 2 | Drift detector | 9 | A + B | Different mechanisms per track |
| 3 | Auto-tiering proposer | 5 | A | VM-only; PV migration in K8s is too painful |
| 4 | Backup health auditor | 7 | A | Uses Track A demo lab as restore target |
| 5 | Patch orchestrator | 9 | A + B | K8s side dramatically simpler |
| 6 | CPU pinning + NUMA | 9 | A | Pure VM-side |
| 7 | Demo-lab wizard | 8 | A + B | Routes to track based on workload |
| 8 | Test-dataset library | 8 | A + B | Track-agnostic |
| 9 | Customer-handoff packager | 8 | A + B | Different fork shape per tier |
| 10 | Self-healing watchdog | 6 | A | K8s reconciles itself; this catches VM-level events |

---

## Cross-cutting concerns

- **Outage resilience.** Per memory `project_homelab_outage_resilience.md` (2026-04-25 power cut): every VM provisioned in Phase 2+ gets *Start at boot = Yes*, every Docker stack uses `restart: unless-stopped`, every long-running service is monitored by a heartbeat task. Bake into the Ansible base role so it's not a per-VM retrofit. Talos VMs get `Start at boot = Yes` at the Proxmox layer; the cluster's own self-healing reconciliation handles workload restart inside the cluster.
- **Edge dependency.** Decision 26 makes Cloudflare a hard runtime dependency for cluster ingress. Mitigations: keep DNS records and tunnel configs in IaC so the edge is reproducible; document the fall-back path (revert to public IP + cert-manager + OPNSense port-forward) so a Cloudflare outage or account loss is recoverable in hours, not days.
- **Security**: Same posture as AIOS today. K8s-side: NetworkPolicies default-deny (Cilium makes this cheap — Decision 25), no privileged containers, RBAC default-deny via Workspace OIDC (no internal users), Pod Security Standards `restricted` profile, Kyverno admission policies for image provenance and resource hygiene. Per Leif's stated DevOps skepticism, RBAC misconfiguration is the #1 risk to mitigate; OIDC against Workspace removes the largest source of it.
- **Documentation cadence**: Each phase ends with a checklist update in `Customer_Readiness_Checklist.md` and a memory note for any non-obvious decisions.
- **Testing**: TDD throughout. Each phase has its own test directory under `tests/homelab/`.

---

## Open questions / decisions still needed

1. **Obsidian vault location and AIOS read path.** Need the absolute path on the dvlp VM where the vault lives (`~/ObsidianVault/`? something else?) before we wire AIOS's secondary context loader. Also: vault syncs across devices via — Obsidian Sync, iCloud, Syncthing? Affects whether AIOS's read path is stable. (Same question as the prior draft; not yet answered.)
2. **OpenEBS engine sub-choice (Phase 4).** Confirm OpenEBS ZFS-LocalPV (per-node, simpler) vs Replicated PV (cross-node automatic failover, more components). Default = ZFS-LocalPV; revisit if a Phase 8 customer engagement specifically needs demonstrable HA. (Carried over from prior draft; arrives during Phase 3 §5 with hands-on context.)
3. **Cloudflare Tunnels operator vs hand-rolled `cloudflared`.** Default to the operator path (`STRRL/cloudflare-tunnel-ingress-controller` or equivalent) so Gateway API routes map cleanly to tunnel ingress. Revisit if the operator's release cadence proves unreliable. Validated during Phase 3 §4 / Phase 4 setup.
4. **GitOps tool: Argo CD vs Flux.** Deferred until Phase 4 has a workload to deploy. Argo CD's UI is a consultancy-demo asset; Flux is more native (CRDs only). Decide when the first manifest set is ready, not before.

T2 engagement clarity arrives 2026-05-11 (Decision 23) — Phase 4 priority pivots on that meeting's outcome.

---

## Out of scope (this plan)

- Migrating AIOS itself to K8s (Decision 16)
- T3 customer tier — full kubeadm/Cluster-API/Argo CD (Decision 17)
- Multi-cluster federation, service mesh (Istio/Linkerd), GitOps tooling (Argo CD/Flux) — none of these serve T1 or T2
- GPU node provisioning (waits on hardware)
- Anything Helm-shaped (Decision 15)

---

## Decision log

- 2026-04-27: Original homelab agentic plan locked (Decisions 1–7 in `homelab_agentic_plan.md`)
- 2026-04-30: Phase 0 implementation amendments (Decisions 8–11 in `homelab_agentic_plan.md`)
- 2026-05-03: Roadmap V1 — K8s track added, right-sizing prioritized, customer tiering, learning-sprint design (Decisions 12–18 above)
- 2026-05-03: V1 amendments — Obsidian as lab notebook with git-tracked AIOS read path, Flannel over Cilium, OpenEBS ZFS-LocalPV over Longhorn, weekend-sprint cadence, Phase 4 priority gated on May 11 meeting (Decisions 19–23 above)
- 2026-05-05: Forward K8s pivot — KTHW retired (Decision 24 supersedes 13), Cilium chosen over Flannel (Decision 25 supersedes 20), Cloudflare Tunnels chosen as edge model (Decision 26), lab-cluster strategy starts at option (c) and flips to (b) when fast10 SSD expansion lands (Decision 27). Triggered by Leif's hands-on weekend with KTHW: pure-K8s content is small relative to the substrate work, and the substrate work conflicts with how the homelab is already run.
