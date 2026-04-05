# Critique: daily_tool_streamlining_plan.md

Generated 2026-04-05 by plan-challenger agent.

---

## 1. Network Connectivity — The Core Assumption Is Wrong

The plan states: "n8n runs at 192.0.2.30, AIOS at 192.0.2.28" and treats this as a 30-minute connectivity task (3A).

The assumption is false in the production deployment. In `docker-compose.yml`, all AIOS containers run on the isolated `aios` bridge network. PostgreSQL and Redis are bound to `127.0.0.1` on the host. The `app` container listens on `127.0.0.1:8000`. Caddy is the only service with external port exposure (80/443), and only if `DOMAIN` resolves correctly.

Consequences:

- n8n at 192.0.2.30 cannot reach `http://192.0.2.28:8000` directly because the app port is host-loopback only. It can only reach AIOS through Caddy on port 80/443.
- If AIOS is running in dev mode (no Caddy, no domain cert), n8n has no reachable endpoint at all unless port 8000 is re-bound to `0.0.0.0`.
- The reverse direction (AIOS calling n8n at 192.0.2.30:5678) works from the host but requires the Docker containers to egress to the LAN. Bridge networks on Linux default-route through the host, so this should work, but it depends on no `iptables` rules blocking it, which is environment-specific and unverified.

The plan says "verify with N8nService.health_check()" but `health_check()` at `src/aios/services/n8n.py:119` is called from agent context inside a container. Passing the health check from inside the container does not validate that n8n can POST back to AIOS for webhooks. The two directions need separate verification.

**What's missing**: The plan needs to document whether Caddy will be the entry point for n8n-to-AIOS webhooks, and whether the `DOMAIN` cert is live or self-signed. A shared-secret webhook over plain HTTP across LAN machines is also a security gap (see section 4).

---

## 2. Full-Text Search — Index Design Problems

The plan says "PostgreSQL tsvector index on raw_markdown + title columns." Critical problems:

**Index size.** `raw_markdown` is a `deferred` Text column — deferred precisely because full content is large. At 6,308 articles, assuming average article is 3,000 words (~20KB), total raw_markdown is ~120MB uncompressed. A GIN tsvector index on this column will likely be 30-80MB and will slow every INSERT and UPDATE on the articles table for the lifetime of the project. The plan does not mention the index creation cost on an already-populated table (it will lock or cause significant I/O during migration).

**Adding the GIN index to a live table.** `CREATE INDEX CONCURRENTLY` should be used, but Alembic's `op.create_index` does not emit `CONCURRENTLY` by default. Running a blocking GIN index creation on 6,308 rows of large text in a migration that Celery Beat workers also write to is a table-lock risk.

**tsvector on markdown.** Raw markdown contains link URLs, markdown syntax tokens (`##`, `**`, `---`), and code blocks. PostgreSQL's `to_tsvector('english', raw_markdown)` will index all of that noise. A code-heavy article will generate massive lexeme vectors for things like function names and URLs. Relevance will be poor without pre-stripping markdown before indexing.

**The plan's own alternative is better.** Decision Point 4 mentions pgvector semantic search. For 6,308 articles with summaries already generated, searching the `header` + `abstract_line1/2/3` (already indexed or indexable with small btree/gin) would cover 90% of daily-driver use cases with zero new infrastructure. The plan should not bypass this decision and default to raw_markdown tsvector.

**The `search_articles` agent tool bypassing the context hub** is architecturally inconsistent. The context hub is the designed read layer for agent queries (L0/L1/L2 loading). Giving the agent a direct SQL path to raw article content circumvents the injection-safe XML delimiter pattern the system uses and adds a new surface for SQL amplification.

---

## 3. Notion Sync — Incremental Sync Has a Silent Correctness Bug

The plan says: "Query Notion databases by `last_edited_time > last_sync`."

This is the standard approach, but the plan does not address where `last_sync` is stored. If it's stored in a Celery Beat task result or in-memory, it resets on every worker restart — causing full re-sync every restart, which will re-process and re-summarize articles that haven't changed, wasting Ollama capacity and creating duplicate summarize-queue pressure.

Additional correctness issues:

- Notion's `last_edited_time` uses UTC but is string-formatted. Off-by-one on timezone boundaries can cause missed updates at the sync boundary.
- The plan says "resets `summarize_status` on content changes." How does the sync service determine content has changed vs. just metadata changed? Notion's block API requires a separate call per page to get content hash; `last_edited_time` alone cannot distinguish. Resetting `summarize_status` to PENDING on every metadata edit will re-queue articles for Ollama unnecessarily.
- Notion rate limits are 3 requests/second per integration. Syncing a large database (hundreds of pages) at 6-hour intervals with no rate-limit backoff will hit 429s. The plan says nothing about retry/backoff.
- The plan says "notion-client handles markdown conversion." The `notion-client` Python library does not convert blocks to markdown — that's a separate concern. The Notion API returns block objects (paragraphs, headings, toggles, code blocks, tables). Markdown conversion requires custom traversal or a separate library like `notion2md`. This is a non-trivial implementation step that the plan glosses over.

---

## 4. Webhook Security — The n8n Receiver Is Weaker Than Existing Webhooks

The plan proposes: `POST /api/webhooks/n8n` — validates `X-N8N-Webhook-Secret` header (shared secret).

The existing webhook handler at `src/aios/api/routes/webhooks.py` uses HMAC-SHA256 signature verification — a proper timing-safe MAC. The proposed n8n receiver downgrades this to a plain shared secret in a header, which is:

- A static bearer token, not a message MAC. Anyone who captures one valid n8n request has an indefinite credential.
- Not replay-protected. The same payload can be replayed at any time.
- Weaker than what AIOS already uses for other webhooks.

The `{type: "content", title, body, source}` payload type is particularly dangerous: it accepts raw content from n8n (which itself may have received content from RSS feeds or external webhooks) and inserts it into the article pipeline. That content will eventually flow into Ollama summaries and potentially into context hub entries — without any of the XML delimiter isolation that protects the agent tools. This is a prompt injection escalation path: external RSS content -> n8n -> AIOS webhook -> article pipeline -> context hub -> agent reads context hub -> agent acts on injected instructions.

---

## 5. Daily Briefing — Failure Modes Are Unaddressed

The plan says `generate_daily_briefing` runs at 07:00 and "aggregates new articles, Gmail highlights, pending tasks, queries context hub."

- If Gmail OAuth tokens are expired, the briefing fails partially. Does it generate a partial briefing or fail entirely? The plan is silent.
- If Ollama is unavailable (it's on a separate machine), the summarization call fails. The task has `max_retries=1` as the pattern, but a 07:00 task that fails at 07:01 and retries at 07:32 will deliver a briefing an hour late with no user notification.
- The briefing "queries context hub for recently updated areas." ContextHub is a singleton with `asyncio.Lock`. A Celery task using `asyncio.run()` creates a new event loop and cannot share the FastAPI app's singleton. The Celery task will need its own git-pull, which means a separate git clone — but `context_hub_etl_clone_path` is already used by `sync_hub`. Concurrent git operations on the same clone path between `sync_hub` (runs hourly) and `generate_daily_briefing` (runs at 07:00) will corrupt the working tree if they overlap.
- "Pushes to Telegram" — the briefing task assumes a single target user. If `telegram_allowed_user_ids` has multiple users, who gets the briefing?

---

## 6. The `/api/articles/ingest` Endpoint Has No Auth From n8n's Perspective

The plan repeatedly directs n8n to POST to `/api/articles/ingest`. This endpoint is under `/api/articles/`, which is not in `PUBLIC_PATHS` and not in `PUBLIC_PREFIXES`. The auth middleware will reject any unauthenticated request from n8n with 401.

The plan does not address how n8n authenticates to AIOS for article ingest calls. Options are: add `/api/articles/` to public prefixes (bad), use a Bearer token in n8n HTTP requests (requires a persistent session token that doesn't expire, or a dedicated API key mechanism that doesn't exist), or route through the n8n webhook receiver (which is public). This is a blocking implementation detail that Phase C will hit immediately.

---

## 7. Phasing and Dependencies — Phase A Will Block on Unresolved Decisions

Phase A is: full-text search + n8n connectivity + webhook receiver. All three have blockers:

- Full-text search: Decision Point 4 (tsvector vs pgvector) is explicitly deferred. Building the GIN index migration before deciding on the search approach wastes migration bandwidth and may need to be reverted.
- n8n connectivity: Requires resolving the Docker networking question (section 1) before any code is useful.
- Webhook receiver: Requires resolving the auth bypass path for ingest (section 6) and the security model downgrade (section 4).

Phase B (Notion) depends on "notion-client handles markdown conversion" — which is false (section 3). Phase B will stall when the implementer discovers the block conversion gap.

Phase C (n8n workflows) front-loads the assumption that n8n is deployed and reachable, which is Phase A's unverified prerequisite.

Phase E (intelligence layer) introduces `suggest_knowledge_gaps` as an agent tool that "analyzes context hub coverage vs recent queries." There is no query logging infrastructure in AIOS today — no table, no Redis key, no log parser for "unanswered questions." Phase E implicitly requires a Phase E-minus to instrument query logging before any gap analysis is possible.

---

## 8. Scope — The Plan Is Doing Too Much at Once

Counting actual deliverables:
- 1 new database table (briefings)
- 1 new migration (tsvector GIN index, and eventually briefings table)
- 1 new service (NotionSyncService, ~200 lines)
- 1 new FastAPI endpoint (n8n webhook receiver)
- 1 new FastAPI endpoint (or modified search)
- 3 new Celery Beat tasks (briefing, Notion sync, re-summarization)
- 1 new agent tool (search_articles)
- 1 new agent tool (suggest_knowledge_gaps)
- Dashboard redesign (SvelteKit)
- Quick capture UI component
- Conversation history UI
- Unified search UI
- 4 n8n workflow definitions (external, but need AIOS contract docs)
- WorkflowRegistry config file format
- Knowledge gap logging infrastructure

This is 5-8 separate features spanning every layer of the stack.

---

## 9. Re-summarization Task — Status Transition Is Unsafe

Phase 2C: "`rescan_uncategorized` — weekly, re-queue articles older than 90 days with `primary_tag=other`."

For the re-summarization task, there's no "content changed" gate — it blindly resets `summarize_status` to PENDING. This creates a race condition with the existing `summarize_pending` Beat task (runs every 30 minutes): if `rescan_uncategorized` runs while `summarize_pending` is mid-flight, articles that are currently `PROCESSING` could have their status reset to PENDING and get double-queued. The existing `summarize_pending` query filters only `SummarizeStatus.PENDING`, not `PROCESSING`, so a status reset while processing is in-flight would cause a second worker to pick up the same article.

---

## Summary of Highest-Priority Issues

| Risk | Severity | Section |
|---|---|---|
| Docker networking means n8n cannot reach AIOS app port directly | Blocker | 1 |
| n8n ingest calls will 401 — no auth mechanism designed | Blocker | 6 |
| n8n webhook receiver has weaker security than existing webhook handler | Security | 4 |
| Prompt injection escalation via n8n content payload | Security | 4 |
| notion-client does not convert blocks to markdown | Implementation gap | 3 |
| `last_sync` timestamp not persisted — full re-sync on worker restart | Correctness | 3 |
| GIN index on raw_markdown: migration blocking, index bloat, markdown noise | Performance | 2 |
| Briefing task and sync_hub share ETL clone path — git corruption risk | Race condition | 5 |
| `rescan_uncategorized` can reset PROCESSING articles — double-queue | Race condition | 9 |
| Query logging infrastructure doesn't exist — Phase E is unimplementable | Hidden dependency | 7 |
| Scope covers 15+ deliverables across all layers — single plan, no partials | Project risk | 8 |

## Recommendation

Split the plan into three independent tracks — (a) search improvement, (b) Notion sync, (c) n8n connectivity — and treat each as a self-contained phase with its own blocking checklist before the next starts. Resolve the network/auth questions for n8n empirically before writing any n8n code.
