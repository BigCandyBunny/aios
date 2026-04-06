# AIOS Daily Tool Streamlining Plan (Revised)

Revised 2026-04-05 after plan-challenger critique. See `critique_daily_streamlining.md` for the full review.

## Status Assessment (2026-04-05)

### What works today
- **Article pipeline**: 6,308 Medium articles ingested, Celery Beat automating download/summarize/sync
- **Chat agent**: WebSocket + Telegram, Sonnet with 10 tools (web search, context hub, PDFs, n8n)
- **Task agent**: Opus with $5 budget, delegated from chat agent
- **Context hub**: L0/L1/L2 tiered loading, 23 areas, article summary cards synced
- **Dashboard**: Status-oriented (pipeline counts, recent messages, events)
- **n8n service code**: Wired in AIOS (trigger webhooks, list workflows, agent tools) but **not deployed**
- **Notion**: Enum value in Article model only — no API integration exists

### What's missing for daily-driver usage
1. No daily briefing or proactive knowledge delivery
2. Dashboard is monitoring-focused, not action-focused
3. Notion content isn't flowing in
4. n8n is not deployed or connected (lives on 192.0.2.30 but AIOS doesn't reach it)
5. No way to capture knowledge from arbitrary sources (RSS, newsletters, bookmarks) beyond Medium
6. Chat agent can't query articles by content — only context hub summary cards

---

## Decisions (2026-04-05)

1. **Notion scope**: BigCandyBunny database only, for `leif.naess@justresults.no`
2. **Notion approach**: Direct API client in AIOS (Track 3) — not via n8n. n8n's purpose is general-purpose explorative automation, not a Notion proxy.
3. **n8n purpose**: General automation platform. First workflow: RSS → AIOS ingest. Future: any agentic automation that benefits from n8n's visual workflow builder.
4. **Execution**: Track 1 (search) and Track 2 (n8n networking) start in parallel. Track 3 (Notion direct API) also starts in parallel.

## Architecture: Three Independent Tracks

Each track is self-contained with its own prerequisites, verification, and can be paused without blocking others.

---

## Track 1: Article Search Improvement

**Goal**: Make existing 6,308 articles searchable by content, not just title.

### 1.1 Search on summary fields first (not raw_markdown)

The critique correctly identifies that a GIN index on `raw_markdown` (deferred column, ~120MB total) is expensive, noisy (markdown syntax, URLs, code blocks), and unnecessary for daily use. Articles already have `summary_header`, `summary_abstract` (3 lines), and `primary_tag` — searching these covers 90% of queries with zero new infrastructure.

**Implementation:**
- Add `GET /api/articles/search?q=...&tag=...&limit=20` that does:
  - `WHERE summary_header ILIKE '%query%' OR summary_abstract ILIKE '%query%'`
  - Optional `AND primary_tag = :tag` filter
  - Ordered by relevance (exact title match first, then abstract match)
- Add a btree index on `primary_tag` if not already present (lightweight)
- If ILIKE proves too slow at scale, add `tsvector` on `summary_header + summary_abstract` only (~3KB per article vs ~20KB for raw_markdown). Use `CREATE INDEX CONCURRENTLY` in a raw SQL migration step.

**What NOT to do:**
- No GIN index on `raw_markdown` — defer until proven insufficient
- No new `search_articles` agent tool that bypasses context hub. The existing L0/L1/L2 pattern is the correct read path for agents. Instead, improve the search endpoint for the **web UI** only. Agent article access stays through context hub summary cards + `GET /api/articles/{id}` for full content (the existing L2 equivalent).

**Frontend:**
- Enhance the existing articles page search to use the new endpoint
- Add search to the dashboard as a quick action

**Tests:**
- `tests/api/test_articles_search.py` — query matching, tag filtering, empty results, pagination

**Verification:** Search "pgvector" on the articles page, get relevant results from summary fields.

---

## Track 2: n8n as General Automation Platform

**Goal**: Establish bidirectional communication between AIOS (192.0.2.28) and n8n (192.0.2.30). Use n8n for explorative, general-purpose agentic automation — not as a Notion proxy.

### 2.1 Prerequisites — Resolve networking first (no code until verified)

The critique correctly identifies that the Docker bridge network isolates AIOS. The `app` container binds to `127.0.0.1:8000` on the host — n8n at 192.0.2.30 cannot reach it directly.

**Step 1: Verify AIOS → n8n (outbound)**
- Set `N8N_BASE_URL=http://192.0.2.30:5678` in `.env`
- From inside the `aios-app` container: `curl http://192.0.2.30:5678/healthz`
- This tests Docker bridge → host → LAN routing. Should work on Linux bridge networks but depends on iptables rules.
- If blocked: add `network_mode: host` to the app container (breaks container isolation) or add an iptables rule. Document whichever works.

**Step 2: Verify n8n → AIOS (inbound)**
- n8n must reach AIOS through **Caddy** (ports 80/443), not the app port directly.
- Requires `DOMAIN` to resolve from 192.0.2.30 to 192.0.2.28, or n8n uses `http://192.0.2.28` with Caddy configured for that.
- Test: from n8n VM, `curl https://{DOMAIN}/api/health` (or `http://192.0.2.28/api/health` if using IP).
- If TLS is self-signed: n8n HTTP Request node needs "Allow Unauthorized Certs" or use plain HTTP on LAN (acceptable for LAN-only traffic behind firewall, but document the trade-off).

**Step 3: AIOS health check from inside container**
- `N8nService.health_check()` validates outbound only. Add a separate verification for inbound by having n8n POST to a test endpoint.

**Gate**: Do NOT proceed to 2.2 until both directions are verified with actual HTTP requests.

### 2.2 n8n Webhook Receiver — HMAC, not shared secret

The critique correctly identifies that a plain `X-N8N-Webhook-Secret` header is weaker than the existing HMAC-SHA256 pattern. Use the same security model.

**Implementation:**
- New endpoint: `POST /api/webhooks/n8n` — reuse the existing `_verify_signature()` from `webhooks.py`
- n8n sends `X-Signature: sha256=HMAC(body, secret)` header (n8n's "Header Auth" credential type supports custom headers; compute HMAC in a Code node before the HTTP Request node)
- Accepted payload types — **URL ingest only** for v1:
  ```json
  {"type": "ingest", "urls": ["https://...", "..."]}
  ```
- **No raw content payloads in v1.** The critique identifies the prompt injection escalation path: external RSS content → n8n → AIOS → article pipeline → context hub → agent. Until content sanitization is in place, n8n can only send URLs. AIOS downloads and processes the content itself through the existing pipeline (which already handles untrusted web content via Crawl4AI).
- The endpoint triggers `download_urls` Celery task (existing) — non-blocking.

**Auth for n8n calling `/api/webhooks/n8n`:**
- The webhook routes are already in `PUBLIC_PREFIXES` (they use signature validation instead of session auth). Verify this for the new `/api/webhooks/n8n` path. If not, add it — webhook endpoints are public by design, secured by HMAC.

**Config additions:**
- `n8n_webhook_secret: str = ""` in `Settings` (separate from `webhook_secret` so n8n has its own key)

**Tests:**
- `tests/api/test_n8n_webhook.py` — valid HMAC, invalid HMAC, missing header, URL ingest triggers task, raw content rejected

**Verification:** From n8n, POST a URL ingest payload with correct HMAC to `https://{DOMAIN}/api/webhooks/n8n`. Article appears in AIOS articles table within 1 minute.

### 2.3 n8n Workflow: RSS → AIOS ingest (first workflow)

After 2.1 and 2.2 are verified, build the first n8n workflow:

- **Trigger**: n8n RSS Feed node (configure 2-3 tech blogs)
- **Code node**: Extract article URLs from RSS entries, compute HMAC signature
- **HTTP Request node**: POST to `https://{DOMAIN}/api/webhooks/n8n` with `{"type": "ingest", "urls": [...]}`
- **Schedule**: Every 6 hours

This is the simplest possible n8n → AIOS workflow. Validates the full path before building Notion workflows.

**Deferred (Track 2, future):**
- AIOS → n8n write-back workflows (agent triggers n8n via existing tools)
- WorkflowRegistry config file + agent discovery
- `{type: "content", ...}` payloads (requires content sanitization pipeline)
- Additional n8n workflows: newsletter ingestion, social bookmarks, etc.

---

## Track 3: Notion Direct API Sync

**Goal**: Periodic sync of the BigCandyBunny Notion database (`leif.naess@justresults.no`) into the AIOS article pipeline via direct Notion API.

This is the primary Notion integration path. n8n is reserved for general-purpose automation (RSS, etc.), not Notion-specific workflows.

### 3.1 Notion API Client

**Critique corrections applied:**

1. **Markdown conversion**: `notion-client` does NOT convert blocks to markdown. Use `notion2md` library (`uv add notion2md`) which handles block traversal, or write custom conversion for the block types we care about (paragraph, heading, code, bulleted_list, numbered_list, quote, callout — skip embeds, databases, synced blocks).

2. **`last_sync` persistence**: Store in `sync_metadata` table (key-value with timestamps), not in Celery task state. Schema:
   ```sql
   CREATE TABLE sync_metadata (
       key VARCHAR(100) PRIMARY KEY,
       value TEXT NOT NULL,
       updated_at TIMESTAMPTZ DEFAULT now()
   );
   ```
   Key: `notion_sync_{database_id}`, value: ISO 8601 UTC timestamp.

3. **Content change detection**: Compare `md5(raw_markdown)` of fetched content against stored hash. Only reset `summarize_status` if content hash differs. Add `content_hash: str` column to articles table.

4. **Rate limiting**: Notion API limit is 3 req/s per integration. Use `asyncio.Semaphore(2)` (leave headroom) with exponential backoff on 429 responses. Log rate limit headers.

5. **Timezone handling**: Store and compare all timestamps as UTC `datetime` objects. Parse Notion's `last_edited_time` string with `datetime.fromisoformat()` (Python 3.11+ handles the Z suffix).

**Implementation:**
- `uv add notion2md` (or `notion-client` + custom block-to-markdown if notion2md is insufficient)
- `src/aios/services/notion_sync.py` — `NotionSyncService`
- Config: `NOTION_API_KEY`, `NOTION_DATABASE_IDS` (comma-separated)
- Celery Beat task: `sync_notion_pages` — every 6 hours
- Migration: `sync_metadata` table + `content_hash` column on articles

**Tests:** Mock Notion API responses, verify upsert with content hash comparison, rate limit backoff

---

## Deferred to Future Plans

These items from the original plan are deferred because they have unresolved dependencies or insufficient value relative to complexity right now.

### Daily Briefing (was 1A)
Deferred because:
- Git clone contention: briefing task and `sync_hub` would share ETL clone path. Need a third clone or a read-only approach.
- Partial failure handling (Gmail OAuth expired, Ollama down) needs design.
- Value is lower than search improvement — you can't get a useful briefing without good search and content flow first.
- **Revisit after** Tracks 1-3 are validated and daily usage patterns emerge.

### Dashboard Redesign (was 1A)
Deferred because:
- Redesigning before daily usage patterns are established means guessing at what matters.
- Quick capture (URL input) can be added to the existing dashboard without a full redesign.
- **Revisit after** 2-3 weeks of daily use with improved search and n8n content flow.

### Re-summarization (was 2C)
Deferred because:
- Race condition: resetting `summarize_status` while `summarize_pending` is mid-flight causes double-queue. Fix requires adding a `WHERE summarize_status = 'completed'` guard and a `resummarize_requested` flag (separate from `pending`).
- Low urgency — the "other" bucket can be manually reviewed first to see if the taxonomy needs expansion before re-running.

### Knowledge Gap Detection (was 2D)
Deferred because:
- Requires query logging infrastructure that doesn't exist (no table, no Redis key, no log parser).
- Build this after daily usage generates enough query data to analyze.

### Conversation Continuity (was 1D)
Deferred — already partially works via Redis sessions. Evaluate if more is needed after daily use.

---

## Implementation Status (2026-04-05)

```
Track 1 (Search)     Track 2 (n8n)              Track 3 (Notion API)
─────────────────    ───────────────────────     ────────────────────
1.1 Summary search   2.1 Network verification    3.1 Notion API client
     DONE                 DONE                        DONE
     │                    │                           │
     v                    v                           v
  Frontend search    2.2 Webhook receiver         Celery Beat task
     DONE                 DONE                        DONE
     │                    │                           │
     v                    v                           v
  Quick capture      2.3 RSS workflow             Hub sync pipeline
  on dashboard            READY (build in n8n UI)     DONE (automatic)
     DONE
```

### Track 1: DONE
- Search endpoint extended to abstract fields + source filter
- Dashboard quick search widget
- 7 new tests

### Track 2: DONE (code + infra), RSS workflow ready to build
- Webhook receiver with HMAC-SHA256 auth — implemented and tested (8 tests)
- Network verified 2026-04-06: AIOS↔n8n bidirectional over LAN
  - AIOS→n8n: `http://192.0.2.30:5678` (direct Docker port)
  - n8n→AIOS: `http://192.0.2.28/health` (via Caddy HTTP on port 80)
- Caddy fixed: separate LAN HTTP block (no TLS) + public HTTPS block (full security)
- `N8N_BASE_URL` and `N8N_WEBHOOK_SECRET` configured in `.env`
- RSS workflow: documented in `n8n_workflow_setup.md`, ready to build in n8n UI

### Track 3: DONE
- NotionSyncService: direct httpx calls to Notion API + notion2md for markdown conversion
- notion-client v3.0.0 SDK has broken URL construction — bypassed with raw httpx
- 4,589 Notion articles synced (0 failures on second pass)
- Celery Beat: sync_notion_pages every 6 hours
- content_hash dedup: only re-summarizes when content actually changes
- sync_metadata table persists last_sync (survives worker restarts)
- 17 new tests

### Automatic downstream (no action needed)
- ~4,500 new Notion articles queued for Ollama summarization (articles-summarize, every 30 min)
- Summarized articles auto-sync to context hub (articles-sync-hub, every hour)
- Estimated processing time: ~24 hours via Beat schedule

