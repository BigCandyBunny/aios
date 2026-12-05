# AIOS

Personal agentic AI system with a layered architecture for processing tasks via internet interactions. Monitors Gmail, converses via Telegram and web UI, researches PDFs, ingests and categorizes articles from Medium and Notion (live API sync), manages a knowledge store, triggers automations via n8n, sends daily briefings, inspects a Proxmox homelab on a daily cadence, and routes tasks to local LLMs for cost savings.

## Architecture

- **Layer 1 — Scheduled Workflows:** Caddy reverse proxy, FastAPI webhook handler, Celery workers, workflow engine (Event → Nodes → Result). Celery Beat for scheduled tasks, Redis for message brokering, PostgreSQL for persistence.
- **Layer 2 — AI Agents:** Chat agent (GLM 5.2 via Pydantic AI) handles Telegram and web UI conversations. Delegates complex tasks to task agent ($5 budget cap). Both agents share tools: web search, PDF Q&A, database queries, context hub, n8n automation, task delegation, typed article search and summary retrieval (the chain INDEX.md `[#N]` markers → `get_article_summary` keeps lookup token-cheap).
- **Layer 3 — Context Hub:** GitHub-hosted markdown knowledge store with tiered loading (L0 scan → L1 overview → L2 full file). Agents read and write with audit trail. 8,600+ articles from Medium and Notion categorized across 22 knowledge areas.
- **Layer 4 — Model Router:** Routes tasks to OpenRouter (z.ai GLM 5.2), the Claude API or local Ollama models based on task complexity. Automatic fallback to the configured cloud backend when local models are unavailable.
- **Layer 5 — Article Pipeline:** Crawl4AI downloads Medium articles with cookie auth, Notion API syncs database pages live, Google Drive PDF sync with 3-layer dedup, Ollama qwen3:8b summarizes and categorizes, summary cards published to context hub. Reading-list scraper with binary delta-state for incremental ingestion. Hybrid summary tiering — articles over 2000 words get an additional ~80-token expanded abstract in PostgreSQL. n8n webhook receiver for RSS and external sources. Celery Beat for ongoing sync.
- **Layer 6 — Daily Briefing:** Template-based daily summary at 07:00 UTC covering articles, emails, chat activity, and system events. Delivered via Telegram, stored in database for dashboard access.
- **Layer 7 — Telegram Surface:** Terse output mode (default) keeps chat agent and email summary replies under ~500 chars on iPhone. Slash commands `/more <id>` (summary card) and `/full <id>` (article body) are dispatched directly from the webhook before the agent — zero token cost. `/more` shows the expanded summary when present, silently falls back to the standard 3-line abstract.
- **Layer 8 — Homelab Inspector:** Daily Celery Beat task queries the Proxmox VE API for VM inventory + per-disk attribution, per-storage usage, ZFS pool health, and a remote Ollama host probe. Persists snapshots to a Postgres `homelab` schema, regenerates `data/usecases_homelab/*.md` reports, fires a Telegram summary on every run with breach lines for storages over 90% used, degraded ZFS pools, or an offline GPU host. Partial-failure tolerant — a single failed probe marks that component `online=False` while the rest of the snapshot persists. Read-only in Phase 0; future phases extend to gated-execution Tofu/Ansible orchestration plus a Forward K8s track (Talos + Cilium + Cloudflare Tunnels, no Helm) for SME-grade customer deliverables. Plans: `planning_docs/homelab_agentic_plan.md` for the original gated-execution design, `planning_docs/Future_plans_AIOS_Homelab.md` for the V1 roadmap including the K8s track.

## Quick Start

```bash
# Bootstrap (generates passwords, starts infra, runs migrations)
bash scripts/bootstrap.sh

# Or manually:
cp .env.example .env        # fill in values
chmod 600 .env
uv sync --all-extras
docker compose up -d
uv run alembic upgrade head
```

See `planning_docs/user_guides/Customer_Readiness_Checklist.md` for full deployment instructions covering all 18 phases.

Addresses in the docs, tests and examples (`192.0.2.x`) are documentation placeholders (RFC 5737).
The last octet follows the estate's convention, where a VM's ID ends in its host octet (`.28` is vm-428,
`.30` the n8n host, `.16` the Ollama host). Put your own LAN's addresses in `.env`; nothing in the code
assumes a subnet.

### Gmail Authorization

```bash
# On your local machine, open an SSH tunnel:
ssh -L 8085:localhost:8085 user@server-ip

# On the server:
uv run python scripts/authorize_gmail.py
```

The token is written to `GOOGLE_TOKEN_PATH` through `GmailService`, so it is encrypted whenever
`TOKEN_ENCRYPTION_KEY` is set — the same key the worker decrypts with. A plaintext token left
over from before the key was set is migrated in place on the worker's next load. Workers never
run the browser flow themselves: with no usable token they fail with `GmailAuthError` naming
this script.

### Running the Full Stack

```bash
# Recommended — single command:
bash scripts/start_aios.sh --dvlp  # Development: Docker DB + local app

# Production (all Docker, Tailscale Funnel for HTTPS):
bash scripts/start_aios.sh --prod # Build and start all containers

# Production with Caddy reverse proxy (instead of Tailscale):
bash scripts/start_aios.sh --prod --caddy
```

**Production prerequisite — context hub deploy key.** In `--prod` mode the `celery-worker` container has no host SSH agent, so it can't push to the context hub repo by default. Generate a repo-scoped ed25519 deploy key (`credentials/aios-context-deploy`), add the public half to the context hub repo with write access, and let the existing compose mount handle the rest. Full steps in CRC Phase 4.

**After pulling new task code** (e.g. a new Celery Beat task), rebuild the worker and beat images so the task name registers — otherwise Beat will enqueue tasks the worker can't dispatch:

```bash
docker compose build celery-worker celery-beat app
docker compose up -d celery-worker celery-beat app
```

### Smoke Test

```bash
uv run python scripts/smoke_test.py          # test both Gmail and Telegram
uv run python scripts/smoke_test.py --gmail   # Gmail pipeline only
uv run python scripts/smoke_test.py --telegram # Telegram agent only
```

## Tech Stack

- **Backend:** Python 3.13+, FastAPI, Celery, Redis, PostgreSQL, SQLAlchemy (async), Alembic
- **AI:** Pydantic AI, OpenRouter (z.ai GLM 5.2), Anthropic Claude API, Ollama (local LLMs)
- **Frontend:** SvelteKit, TypeScript, Tailwind CSS
- **Infrastructure:** Docker Compose, Caddy (HTTPS + reverse proxy)
- **Integrations:** Gmail (OAuth2), Google Drive (PDF sync), Telegram Bot API, Notion API (live sync), n8n (webhook triggers), DuckDuckGo (web search), Proxmox VE API (homelab inventory)

## Project Structure

```
src/aios/
  config.py              # pydantic-settings configuration
  database.py            # async SQLAlchemy engine + sessions
  logging_config.py      # JSON (production) / human-readable (dev) logging
  metrics.py             # Prometheus counters, histograms, info
  models/                # ORM: Event, Result, Message, ProcessedEmail, Document, DocumentChunk, Article, Briefing, SyncMetadata
  api/
    auth.py              # Redis-backed session auth middleware
    metrics_middleware.py # HTTP request latency/count recording
    routes/
      health.py          # GET /health, /ready, /api/status, /metrics
      auth.py            # POST /api/auth/login, /logout, GET /check (brute-force protected)
      chat.py            # WebSocket /ws/chat, GET /api/chat/history
      context.py         # GET /api/context/list, /read, /config
      documents.py       # PDF management REST API
      articles.py        # Article pipeline REST API (list, search, ingest, status, /{id}/summary)
      slash_commands.py  # Telegram /more <id> and /full <id> dispatcher
      briefings.py       # Daily briefing REST API (list, detail)
      webhooks.py        # HMAC-validated webhook ingestion (generic + n8n)
      telegram.py        # Telegram webhook → chat agent
  worker/
    celery_app.py        # Celery factory (lazy init)
    beat_schedule.py     # Gmail check, article pipeline, Notion sync, daily briefing schedules
    tasks/               # gmail, notify, agent_task, articles, notion, briefing, google_drive, homelab
  workflows/
    engine.py            # WorkflowEngine — sequential node pipeline
    base.py              # BaseNode, BaseWorkflow ABCs
    gmail_workflow.py     # GmailFetch → Summarize → Notify
  services/
    gmail.py             # OAuth2, fetch unread, encrypted token storage
    claude.py            # Summarization with optional ModelRouter
    telegram.py          # Bot API client, user allowlist
    pdf.py               # PyMuPDF extraction, indexing, search
    n8n.py               # Webhook trigger, workflow listing
    ollama.py            # OpenAI-compatible local LLM client
    model_router.py      # Task-type routing, fallback, cost tracking
    article_scraper.py   # Crawl4AI Medium scraper with cookie auth
    article_summarizer.py # Ollama summarization (Bytedance format)
    article_recategorizer.py # Context hub area classification
    article_publisher.py # Summary card + INDEX.md generation
    article_repository.py # Async article DB access layer
    notion_sync.py       # Notion database sync (direct API + notion2md)
    google_drive_sync.py # Google Drive PDF sync with 3-layer dedup
    briefing.py          # Daily briefing data gathering + formatting
    alerts.py            # Telegram alerts (rate-limited) for errors/budget/degradation
  agents/
    chat_agent.py        # Chat agent (Pydantic AI), model chosen by the router
    task_agent.py        # Task agent ($5 budget cap)
    identity.py          # SOUL.md + TASK.md loader
    budget.py            # Token counting, soft/hard caps
    tools/
      web_search.py      # DuckDuckGo HTML search
      database_query.py  # Read-only SQL (SELECT only)
      delegate_task.py   # Spawn task agent via Celery
      context_read.py    # Tiered context hub reads (L0/L1/L2)
      context_write.py   # Validated context hub writes
      article_lookup.py  # Typed search_articles + get_article_summary for the chat agent
      pdf_query.py       # Download, search, Q&A on PDFs
      n8n_trigger.py     # Workflow registry + trigger
  context/
    hub.py               # Git clone/pull/push manager
    loader.py            # Tiered loader with token budget
frontend/                # SvelteKit + TypeScript + Tailwind CSS
  src/routes/
    +page.svelte         # Dashboard
    chat/                # WebSocket chat with streaming
    documents/           # PDF upload, search, Q&A
    articles/            # Article browser, search, tag filter, URL ingest
    context/             # Context hub browser (folder tree, L0/L1/L2 viewer)
    settings/            # Model routing, integration status, logout
    login/               # Password authentication
identity/
  SOUL.md                # Agent personality and traits
  TASK.md                # Agent capabilities and boundaries
deploy/
  aios.service           # systemd unit for Docker Compose
  DEPLOY.md              # Production deployment guide
planning_docs/
  aios_plan_V2.md        # Implementation plan (Phases 0-14)
  bytedance_medium_notion_plan.md  # Article ingestion pipeline plan
  homelab_agentic_plan.md  # Parallel track: gated-execution agents over Proxmox via Tofu/Ansible
  prompt_injection_audit.md  # Security analysis and mitigations
  user_guides/           # Customer Readiness Checklist, User Test Plan
```

## Security

See `planning_docs/prompt_injection_audit.md` for the full injection analysis.

- **Auth:** Redis-backed sessions with TTL, login brute-force protection (5 attempts/IP/15 min), `secure` cookies in production
- **Prompt injection:** Untrusted data wrapped in XML delimiters, structured message history, system prompt hardening
- **Database:** Agent queries via read-only PostgreSQL role, parameterized only
- **Budget:** Mid-run enforcement via pydantic-ai `UsageLimits`, soft cap (80%), hard cap (100%), provider dashboard backstop
- **Credentials:** OAuth tokens encrypted at rest (Fernet), `.env` at `600` permissions
- **Context hub:** `0-identity/` read-only, write rate limits, singleton with `asyncio.Lock`, commit audit trail
- **PDF:** Size limits (50MB/500 pages), file hash deduplication, output delimiters
- **Google Drive:** Read-only scope, 3-layer dedup (Drive MD5 → file SHA-256 → content SHA-256), rate limited
- **n8n:** Workflow registry validation, local-network-only access
- **Network:** Docker services bound to localhost, Tailscale Funnel for HTTPS (Caddy optional via `--caddy` flag)
- **Monitoring:** Prometheus metrics at `/metrics`, structured JSON logging in production, Telegram alerts.
  A scheduled task that cannot authenticate (`gmail-check`, `google-drive-sync`, `notion-sync`,
  `twitter-bookmarks-sync` — Google, X or Notion credentials) sends one Telegram alert per task per
  day to every allowed user, then fails without autoretry.

## Model Routing

Tasks are routed to the cheapest capable model via `.env` configuration:

Route values are `provider:model`, where provider is `openrouter`, `claude` or
`ollama`. OpenRouter model IDs are used verbatim.

| Task | Default | Can route to local |
|------|---------|-------------------|
| Email summarization | `openrouter:z-ai/glm-5.2` | `ollama:qwen3:8b` |
| Simple chat | `openrouter:z-ai/glm-5.2` | `ollama:qwen3:32b` |
| Complex chat | `openrouter:z-ai/glm-5.2` | Keep on the cloud backend |
| Task agent | `openrouter:z-ai/glm-5.2` | Keep on the cloud backend |
| PDF Q&A | `openrouter:z-ai/glm-5.2` | `ollama:qwen3:32b` |
| Context scan | `openrouter:z-ai/glm-5.2` | `ollama:qwen3:8b` |

Switching is a `.env` change — no code modification needed. Automatic fallback to
the configured cloud backend when Ollama is unavailable.

### Checking that routing works

`scripts/kh_routing_canary.sh` makes one real agent call and asserts the agent
called `search_articles` — read from the `aios_tool_calls_total` metric, so a
fluent answer that never touched the corpus cannot pass. It resets its own
conversation thread first, so the result never depends on a previous run.

## Development

```bash
uv sync --all-extras         # install all dependencies
make test                    # run tests (522 tests)
make check                   # format + lint + typecheck + test
make up                      # start PostgreSQL + Redis
make down                    # stop services
make migrate                 # apply database migrations
```

## Quality

```bash
uv run ruff format .         # format
uv run ruff check . --fix    # lint
uv run pyright               # type check (0 errors on touched files)
uv run pytest                # 522 tests
```
