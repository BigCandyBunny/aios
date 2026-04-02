# AIOS Implementation Plan — V2

## Context

AIOS is a personal agentic AI system with a layered architecture. V1 delivered the core infrastructure (Phases 0-3): FastAPI, Celery, workflow engine, Gmail summarization, Telegram integration, and a two-tier AI agent system (Sonnet chat + Opus task agent with budget caps). Security hardening and prompt injection mitigations are in place.

V2 extends AIOS with five new capabilities: context hub integration, PDF document tools, a web-based UI, n8n workflow automation, and local LLM support via Ollama.

### Completed (V1)

| Phase | Status | What was built |
|-------|--------|----------------|
| 0 | Done | Project foundation, config, database, Docker Compose, Alembic |
| 1 | Done | FastAPI, Celery + Beat, workflow engine, Caddy, webhooks (HMAC) |
| 2 | Done | Gmail fetch → Claude summarize → Telegram notify |
| 3 | Done | Chat agent (Sonnet), task agent (Opus, $5 cap), tools, identity system |
| Security | Done | Prompt injection audit + fixes, structured history, data delimiters |

### Key Decisions (V2)

- Context hub repo exists at `BigCandyBunny/aios-context` with 23 seeded areas
- DuckDuckGo HTML scraper is sufficient for web search (already implemented as agent tool)
- PDF handling: academic papers + business reports, local files + URLs
- n8n integration: AIOS triggers n8n workflows (one-way for now), lightweight
- Web UI: SvelteKit + TypeScript, communicating with existing FastAPI backend
- Identity files (SOUL.md, TASK.md) remain in AIOS repo `identity/`, not migrated to hub
- Local LLM via Ollama for cost optimization — infrastructure expected summer 2026
- Claude Code 5x subscription does NOT cover programmatic API calls — separate billing
- Build order: Phase 4 → 5 → 6 → 7 → 8

### Cost Optimization Strategy

Claude API is the primary cost driver. The strategy is to build a model routing layer now (Phase 8) so that when local inference hardware arrives (DGX Spark or Apple Studio, 96-128GB), cheaper tasks move to Ollama automatically. Until then, Haiku handles low-complexity tasks at 25x lower cost than Sonnet.

| Task | Current | With local LLM | Rationale |
|------|---------|----------------|-----------|
| Email summarization | Sonnet | Local 8B-32B | Straightforward extraction |
| Chat agent (simple) | Sonnet | Local 32B+ | Needs reliable tool calling |
| Chat agent (complex) | Sonnet | Sonnet (keep) | Needs frontier reasoning |
| Task agent | Opus | Opus (keep) | Complex multi-step tasks |
| PDF Q&A | Sonnet | Local 32B | Context + question answering |
| Context hub scan | N/A | Local 8B | Text matching, relevance scoring |

### Infrastructure

```
┌─────────────────────────────────────────────────────┐
│ Local Network (Tailscale VPN)                       │
│                                                     │
│  192.0.2.28 — Proxmox VM (AIOS)                  │
│    HPE ML 350 Gen.10, 2x Xeon Gold 6148            │
│    314 GB RAM, ~10 Ubuntu VMs                       │
│    No GPU passthrough (unstable with Proxmox)       │
│                                                     │
│  192.0.2.30 — Proxmox VM (n8n)                   │
│    Self-hosted n8n instance                         │
│                                                     │
│  192.0.2.16 — Laptop (Ollama, available now)       │
│    8GB NVIDIA GPU, Ollama + Qwen3                   │
│                                                     │
│  192.0.2.15 — Mac (development client)            │
│                                                     │
│  TBD — Inference server (summer 2026)               │
│    DGX Spark or Apple Studio                        │
│    96-128 GB unified/GPU memory                     │
│    Ollama serving 32B-70B models                    │
│                                                     │
└─────────────────────────────────────────────────────┘
```

---

## Phase 4: Context Hub Integration

**Goal:** AIOS agents can read from and write to the context hub repo. Tiered loading (L0/L1/L2) keeps token usage efficient.

### Files
- **Create:** `src/aios/context/loader.py`, `src/aios/context/hub.py`, `src/aios/agents/tools/context_read.py`, `src/aios/agents/tools/context_write.py`, tests
- **Modify:** `src/aios/config.py` (add context hub settings), `src/aios/agents/chat_agent.py` (register tools), `src/aios/agents/task_agent.py` (register tools)

### Dependencies
```
gitpython>=3.1
```

### Design Decisions

1. **`ContextHub` class** manages the local clone: `git pull` before reads, `git add/commit/push` after writes. Clone path configurable via `CONTEXT_HUB_REPO_URL` and `CONTEXT_HUB_LOCAL_PATH` in Settings.

2. **Tiered loading:**
   - L0: Scan all `.abstract.md` files (~50-100 tokens). Returns folder names + one-line descriptions.
   - L1: Load `.overview.md` for a specific folder (~500-2000 tokens). Agent decides which folder based on L0.
   - L2: Load a specific file in full (capped at 8000 tokens per read). Agent decides which file based on L1.
   - Agent tool `context_read` exposes all three tiers via a `depth` parameter.

3. **Token budget per read:** L2 reads capped at 8000 tokens. Cumulative reads tracked per conversation — warn at 20,000 tokens, refuse at 40,000.

4. **Write restrictions:**
   - `0-identity/` is read-only for agents.
   - Writable paths: `1-inbox/`, `2-areas/`, `3-projects/`, `5-archive/`.
   - Files must be valid markdown under 10KB. No binary files, no symlinks.
   - Commits include agent name, task ID, and triggering user ID.
   - Max 20 writes per hour per agent.

5. **`context_write` tool** takes path + content, validates constraints, writes file, commits with audit metadata, and pushes.

### Done When
- Agent can scan L0, drill into L1, read specific L2 files
- Agent can write markdown to `1-inbox/` and `2-areas/`
- Writes appear as commits in the GitHub repo with audit trail
- Token budget enforced — excessive reads are refused
- `0-identity/` write attempts are rejected

---

## Phase 5: PDF Document Tools

**Goal:** Agents can download, extract text from, search across, and query PDF documents. Supports academic papers and business reports.

### Files
- **Create:** `src/aios/services/pdf.py`, `src/aios/agents/tools/pdf_query.py`, `src/aios/models/document.py`, tests
- **Modify:** `src/aios/agents/chat_agent.py` (register tool), `src/aios/agents/task_agent.py` (register tool)

### Dependencies
```
pymupdf>=1.25           # PDF text extraction (fast, handles complex layouts)
```

### Design Decisions

1. **PDF lifecycle:**
   - **Download:** From URL via httpx, or from local filesystem path. Stored in `documents/` directory (gitignored).
   - **Extract:** Text extraction via PyMuPDF. Preserves page structure. Metadata (title, author, page count) stored in PostgreSQL.
   - **Index:** Extracted text stored as chunks (by page) in the `documents` table for search.
   - **Query:** Agent tool sends relevant chunks + user question to Claude for answering.

2. **`Document` ORM model:** Tracks downloaded PDFs — URL/path, title, page count, extraction status, file hash for deduplication.

3. **`DocumentChunk` model:** Stores extracted text per page with document FK. Enables text search via PostgreSQL `ILIKE` or `tsvector` full-text search.

4. **Agent tool `pdf_query`:**
   - `download_pdf(url_or_path)` — download/register a PDF, extract text, store chunks.
   - `search_documents(query)` — full-text search across all indexed documents. Returns matching chunks with document metadata.
   - `query_document(document_id, question)` — send relevant pages + question to Claude for targeted Q&A.
   - All tool outputs wrapped in `<pdf-content>` data delimiters (prompt injection mitigation).

5. **Size limits:** Max 50MB per PDF, max 500 pages. Extraction timeout of 60 seconds.

6. **Context hub integration:** Agent can save summaries or key findings to context hub areas via `context_write` tool. This is manual — the agent decides what's worth persisting based on the user's request.

### Done When
- Agent can download a PDF from a URL and extract its text
- Agent can search across indexed documents by keyword
- Agent can answer questions about a specific document
- Documents are deduplicated by file hash
- Large/malformed PDFs are handled gracefully

---

## Phase 6: Web UI

**Goal:** Browser-based interface for AIOS. Chat with agents, view email summaries, manage documents, monitor system status.

### Architecture

```
┌─────────────────┐     ┌──────────────────┐
│   SvelteKit      │────▶│   FastAPI         │
│   TypeScript     │◀────│   (existing)      │
│   Port 5173      │ WS  │   Port 8000       │
└─────────────────┘     └──────────────────┘
        │                        │
        │                   ┌────┴─────┐
        │                   │ PostgreSQL│
        │                   │ Redis     │
        │                   └──────────┘
        │
   Caddy (HTTPS)
   proxies both
```

### Files (new `frontend/` directory)
- **Create:** `frontend/` SvelteKit project with TypeScript
- **Create:** `src/aios/api/routes/chat.py` (WebSocket endpoint for streaming agent responses)
- **Create:** `src/aios/api/routes/documents.py` (PDF management REST endpoints)
- **Modify:** `src/aios/api/routes/health.py` (add system status details), `Caddyfile` (proxy frontend), `docker-compose.yml` (optional frontend container)

### Dependencies (frontend)
```
svelte, sveltekit, typescript, tailwindcss
```

### Design Decisions

1. **SvelteKit + TypeScript** — minimal boilerplate, TypeScript-first, compiles to lean JS. No React ceremony. Tailwind CSS for utility-first styling without fighting a design system.

2. **Pages:**
   - `/` — Dashboard: system health, recent email summaries, agent activity, budget usage.
   - `/chat` — Chat interface: real-time conversation with the chat agent via WebSocket. Message history loaded from PostgreSQL. Streaming responses (tokens appear as they arrive).
   - `/documents` — PDF manager: upload/download PDFs, view extracted text, search, Q&A.
   - `/context` — Context hub browser: navigate the hub folder structure, view/edit `.overview.md` files.
   - `/settings` — Configuration: Telegram allowlist, Gmail schedule, budget limits.

3. **WebSocket for chat:** New FastAPI WebSocket endpoint at `/ws/chat`. Sends agent response tokens as they stream from Claude. SvelteKit connects on page load, reconnects on drop.

4. **Authentication:** Session-based auth with a single admin password (configured in `.env`). No user registration — this is a personal system. Auth middleware on all API routes except `/health`.

5. **API design:** REST for CRUD operations (documents, settings), WebSocket for real-time chat. All endpoints return JSON. Frontend calls FastAPI directly — no BFF layer.

6. **Responsive:** Mobile-friendly layout via Tailwind. Chat interface works on phone browsers.

### Done When
- Chat page sends messages, receives streaming responses from Sonnet agent
- Dashboard shows system health, email summaries, budget status
- Documents page can upload PDFs and run Q&A
- Context hub browser can navigate and view area overviews
- Auth gate prevents unauthorized access
- Caddy proxies both frontend and API under the same domain

---

## Phase 7: n8n Integration

**Goal:** AIOS agents can trigger n8n workflows as tools. Lightweight integration — AIOS initiates, n8n executes.

### Files
- **Create:** `src/aios/services/n8n.py`, `src/aios/agents/tools/n8n_trigger.py`, tests
- **Modify:** `src/aios/config.py` (add n8n settings), `src/aios/agents/chat_agent.py` (register tool)

### Design Decisions

1. **n8n webhook triggers.** Each n8n workflow exposes a webhook URL. AIOS calls these via httpx POST with a JSON payload. No n8n API token needed for webhook-triggered workflows.

2. **`N8nService` class:** Thin httpx client. Takes base URL (`N8N_BASE_URL=http://192.0.2.30:5678`) and optional API key. Methods: `trigger_workflow(webhook_path, payload)` and `list_workflows()` (via n8n REST API if API key is configured).

3. **Agent tool `trigger_n8n`:**
   - Input: workflow name/ID + JSON payload.
   - Calls the n8n webhook, waits for response (sync) or returns immediately (async).
   - Output wrapped in `<n8n-result>` data delimiters.
   - Agent describes available workflows from a configured registry (markdown file in context hub or Settings).

4. **Workflow registry:** Simple YAML or markdown file listing available n8n workflows with name, webhook path, description, and expected input schema. Agent reads this to know what workflows are available. Stored in `4-knowledge/n8n-workflows.md` in the context hub.

5. **Security:** n8n instance is on the local network (192.0.2.30), accessible only via Tailscale. No public exposure. AIOS validates workflow names against the registry before triggering.

### Done When
- Agent can list available n8n workflows
- Agent can trigger a workflow with parameters and return the result
- Unknown workflow names are rejected
- n8n webhook responses are returned to the user via Telegram or web UI

---

## Phase 8: Local LLM Support (Ollama)

**Goal:** Route low-complexity tasks to local Ollama models, reducing Claude API costs. Designed now, activated when inference hardware arrives (expected summer 2026).

### Files
- **Create:** `src/aios/services/model_router.py`, `src/aios/services/ollama.py`, tests
- **Modify:** `src/aios/config.py` (model routing settings), `src/aios/services/claude.py` (implement router interface), `src/aios/agents/chat_agent.py` (use router), `src/aios/agents/task_agent.py` (use router), `src/aios/workflows/gmail_workflow.py` (use router for summarization)

### Design Decisions

1. **`ModelRouter` — central model selection.** Every LLM call goes through `ModelRouter.complete()` instead of calling Claude or Ollama directly. The router picks the backend based on task type and model availability.

    ```python
    router = ModelRouter(settings)
    response = await router.complete(
        task_type="summarize",      # determines which model tier
        messages=[...],
        max_tokens=512,
    )
    ```

2. **Task type → model mapping** configured in Settings:

    ```
    # .env
    MODEL_ROUTE_SUMMARIZE=ollama:llama3.3:70b      # or claude:haiku
    MODEL_ROUTE_CHAT_SIMPLE=ollama:qwen3:32b
    MODEL_ROUTE_CHAT_COMPLEX=claude:sonnet
    MODEL_ROUTE_TASK=claude:opus
    MODEL_ROUTE_PDF_QA=ollama:qwen3:32b
    MODEL_ROUTE_CONTEXT_SCAN=ollama:llama3.3:8b
    ```

    If a configured local model is unavailable (Ollama down, model not pulled), the router falls back to the cheapest Claude model that can handle the task (Haiku for simple, Sonnet for complex).

3. **`OllamaService` class:** Thin httpx client wrapping Ollama's OpenAI-compatible API (`/v1/chat/completions`). Configurable via `OLLAMA_BASE_URL`. Health check via `/api/tags` endpoint. Connection pooled.

4. **Immediate value (before local hardware):** Even without a local GPU, the router enables switching email summarization and simple chat from Sonnet to **Haiku** — same API, 25x cheaper. The routing config is a `.env` change, not a code change.

5. **Pydantic-ai integration:** Pydantic-ai supports `openai:model-name` provider strings. Ollama exposes an OpenAI-compatible API. The chat and task agents can use the router to select the pydantic-ai model string dynamically based on conversation complexity.

6. **Complexity detection for chat:** Simple heuristic to classify incoming chat messages:
   - **Simple:** Short messages, greetings, factual questions, single-step requests.
   - **Complex:** Multi-step reasoning, tool use likely needed, references to prior context, explicit delegation requests.
   - Classification itself can run locally (8B model) or use a keyword/length heuristic to avoid an extra LLM call.

### Rollout Strategy

| Timeline | Action | Hardware |
|----------|--------|----------|
| Now | Build `ModelRouter` with Claude + Ollama backends | Existing API + 192.0.2.16 |
| Now | Route email summarization to Haiku or Qwen3 (8B) | Existing API / laptop GPU |
| Now | Route context hub scanning to Qwen3 via Ollama | 192.0.2.16 (8GB GPU) |
| Summer 2026 | Pull 32B-70B models, route more tasks locally | DGX Spark or Apple Studio |
| Summer 2026 | Route simple chat, PDF Q&A to local 32B+ models | Local inference |
| Ongoing | Tune task-type routing based on quality observations | — |

### Infrastructure Requirements (Summer 2026)

- **DGX Spark** (NVIDIA): 128GB unified memory, runs 70B Q4 models natively via Ollama. CUDA-accelerated. Best raw inference throughput.
- **Apple Studio** (M-series Ultra): 96-192GB unified memory, runs 70B via `mlx` or Ollama. Better power efficiency, quieter.
- Either connects to the local network and runs Ollama on a fixed IP. AIOS connects via `OLLAMA_BASE_URL`.

### Done When
- `ModelRouter` selects backend based on task type config
- Email summarization runs on Haiku (or local model when available)
- Ollama health check detects availability, falls back to Claude on failure
- Switching a task from Claude to local is a `.env` change only
- Cost tracking reports per-backend spend

---

## Cross-Cutting: Security (V2 Additions)

All V1 security requirements remain in effect. V2 adds:

| Phase | Requirement |
|-------|-------------|
| 4 | Context hub write path allowlist, `0-identity/` read-only, commit audit trail, write rate limit |
| 5 | PDF size limits (50MB, 500 pages), extraction timeout, file hash deduplication, `<pdf-content>` delimiters |
| 6 | Web UI session auth (admin password), CSRF protection, WebSocket origin validation, API auth middleware |
| 7 | n8n workflow registry validation, local-network-only access, `<n8n-result>` delimiters |
| 8 | Ollama endpoint on local network only (Tailscale), no auth tokens in model routing config, fallback-to-cloud audit logging |

---

## User Acceptance Testing (2026-03-31)

Tests 1-10 passed. During testing, integration bugs were found and fixed (not yet committed):

1. **ChatDeps wiring** — `context_hub`, `context_loader`, `pdf_service` not passed in `telegram.py`, `chat.py`, `smoke_test.py`
2. **WebSocket auth** — Frontend never sent auth token; added handshake protocol
3. **Database migrations** — No Alembic migration files existed; generated initial schema, added `psycopg2-binary`

A plan-challenger critique then identified critical architectural and security issues (see below).

---

## Phase 9: Critical Fixes & Commit

**Goal:** Address all critical/high issues found by plan-challenger audit and UAT, commit everything.

### Critical Issues

#### 9.1 Budget enforcement is decorative (Critical)
- `task_agent.py:231` checks budget once before `agent.run()`, records usage once after
- During multi-turn tool calls the $5 cap is never enforced mid-run
- **Fix:** Add pydantic-ai `AfterModelRequestHookFunc` that checks cumulative cost after each API call and raises `BudgetExceededError` mid-run
- **Files:** `src/aios/agents/task_agent.py`, `src/aios/agents/budget.py`

#### 9.2 ModelRouter blocks the event loop (High)
- `model_router.py:319` calls sync `anthropic.Anthropic.messages.create()` inside an `async def`
- Blocks all concurrent WebSocket/HTTP requests under uvicorn
- **Fix:** Replace `anthropic.Anthropic` with `anthropic.AsyncAnthropic`, `await` the call
- **Files:** `src/aios/services/model_router.py`

#### 9.3 ContextHub created per-request with no git locking (High)
- `telegram.py:74-76` and `chat.py` create a new `ContextHub` on every request
- Concurrent requests race on the same git repo; write rate limit resets per-instance (`hub.py:47`)
- **Fix:** Create a singleton `ContextHub` instance at app startup (store on `app.state`), pass through to routes. Add `asyncio.Lock` for git operations.
- **Files:** `src/aios/api/app.py`, `src/aios/api/routes/telegram.py`, `src/aios/api/routes/chat.py`, `src/aios/context/hub.py`

#### 9.4 In-memory sessions with no expiry or persistence (High)
- `auth.py:25` uses a process-local `dict`. No TTL. No persistence across restarts.
- **Fix:** Move sessions to Redis (already initialized in `app.py:36`). Add TTL matching `SESSION_MAX_AGE` (7 days). Store session data as JSON with `SETEX`.
- **Files:** `src/aios/api/auth.py`

#### 9.5 CORS hardcoded to localhost:5173 (High)
- `app.py:70` — breaks when frontend is served by Caddy in production
- **Fix:** Add `cors_origins` setting to `config.py` (comma-separated, default `http://localhost:5173`)
- **Files:** `src/aios/config.py`, `src/aios/api/app.py`

#### 9.6 Auth cookie missing `secure=True` (Medium)
- `routes/auth.py:51-57` — cookie transmitted over plain HTTP
- **Fix:** Set `secure=True` when `AIOS_ENV != "development"`
- **Files:** `src/aios/api/routes/auth.py`

#### 9.7 `/api/auth/` prefix allowlist too broad (Low)
- `auth.py:29` — any future route under `/api/auth/` is automatically public
- **Fix:** Switch from prefix matching to exact path set
- **Files:** `src/aios/api/auth.py`

#### 9.8 No brute-force protection on login (Medium)
- **Fix:** Per-IP counter with lockout after 5 failed attempts in 15 minutes, stored in Redis
- **Files:** `src/aios/api/routes/auth.py`

### Done When
- All tests pass
- Budget exceeded mid-run in a test with low cap ($0.01)
- WebSocket chat stays connected and streams responses
- Sessions survive FastAPI restart (stored in Redis)
- ContextHub git operations don't race under concurrent requests
- Re-run Tests 1, 3, 5, 6, 9 from `planning_docs/user_guides/user_test_plan.md`

---

## Phase 10: Containerize & Deploy

**Goal:** Production deployment on Proxmox VM.

### Files
- **Create:** `Dockerfile`, `scripts/register_telegram_webhook.sh`, systemd unit file
- **Modify:** `docker-compose.yml`, `Caddyfile`, `.env.example`

### Design Decisions

1. **Single Docker image** for FastAPI + Celery (different entrypoints via command override).

2. **Frontend build:** `npm run build` stage in Dockerfile, serve static files via Caddy.

3. **docker-compose.yml additions:**
   - `app` service (FastAPI), `celery-worker`, `celery-beat`
   - Volume mounts: `celerybeat-schedule` (SQLite persistence), `credentials/` (Gmail OAuth), `documents/` (PDF storage), `data/context-hub/` (git clone)
   - `POSTGRES_HOST=postgres` in app service environment

4. **Alembic migration** in startup entrypoint: `alembic upgrade head` before uvicorn starts.

5. **Gmail OAuth strategy:** Pre-authorize locally with SSH tunnel (`scripts/authorize_gmail.py`), mount `credentials/token.json` into container. Document refresh token expiry recovery.

6. **Telegram webhook registration** — `scripts/register_telegram_webhook.sh` so bot receives messages without polling.

7. **Caddy production config** — Tailscale certs or real domain, proxy API + built frontend under same origin.

8. **systemd service** for `docker compose up -d` with restart policy.

9. **n8n** runs on separate VM (192.0.2.30), reachable over local network. Not in docker-compose.

### Done When
- `docker compose up -d` starts all services
- `curl https://<domain>/health` returns ok
- Telegram bot responds without smoke test running
- Gmail OAuth token works from inside container
- Alembic migrations run automatically on startup

---

## Phase 11: CI/CD

**Goal:** Automated quality gates and deployment.

### Files
- **Create:** `.github/workflows/ci.yml`, `.github/workflows/deploy.yml`

### Design Decisions

1. **CI workflow** — On PR: `ruff format --check`, `ruff check`, `pyright`, `pytest` (with PostgreSQL service container for integration tests).

2. **Deploy workflow** — On merge to main: SSH to Proxmox VM, `git pull`, rebuild containers, run migrations, restart services.

3. **Rollback procedure:** `docker compose down && git checkout <prev-tag> && docker compose up -d`

### Done When
- PRs blocked on failing CI
- Merges to main trigger automatic deployment
- Rollback tested and documented

---

## Phase 12: Frontend Completion

**Goal:** Fill remaining UI gaps from Phase 6.

### Files
- **Create:** `src/aios/api/routes/context.py`
- **Modify:** `frontend/src/routes/context/+page.svelte`, `frontend/src/routes/+page.svelte`, `frontend/src/routes/settings/+page.svelte`

### Design Decisions

1. **Context hub browser** — Tree navigation with L0/L1/L2 tier viewing, markdown rendering.
   - REST endpoints: `GET /api/context/list?path=`, `GET /api/context/read?path=&depth=`
   - Svelte components: folder tree, file viewer, breadcrumb navigation

2. **Dashboard enhancements** — Activity feed (recent events/messages), budget usage display, email summary history.

3. **Settings page** — Display model routing config, Telegram allowlist, budget limits. Read-only initially; editing via `.env` and restart.

4. **Toast notifications** — Error/success feedback on async operations (upload, download, search).

### Done When
- Context hub browser navigates folders and displays markdown
- Dashboard shows recent activity and budget usage
- Settings page displays current configuration

---

## Phase 13: Model Router Integration

**Goal:** Wire the existing `ModelRouter` into agent model selection so `.env` changes actually switch models.

**Prerequisite:** Phase 9.2 (ModelRouter async fix)

### Files
- **Modify:** `src/aios/agents/chat_agent.py`, `src/aios/agents/task_agent.py`, `src/aios/workflows/gmail_workflow.py`, `src/aios/services/claude.py`

### Design Decisions

1. **Chat agent** — Replace hardcoded `claude-sonnet-4-20250514` with router-selected model based on task type.

2. **Task agent** — Replace hardcoded `claude-opus-4-20250514` with router selection.

3. **Gmail workflow** — Route summarization through `ModelRouter` instead of direct Claude call.

4. **Complexity detection** — Simple heuristic (message length + keyword matching) to choose `CHAT_SIMPLE` vs `CHAT_COMPLEX` routing.

### Done When
- `MODEL_ROUTE_SUMMARIZE=claude:haiku` in `.env` → Gmail uses Haiku
- `MODEL_ROUTE_CHAT_SIMPLE=ollama:qwen3:8b` → chat routes to Ollama
- Stop Ollama → fallback to Claude confirmed
- Switching a task from Claude to local is a `.env` change only

---

## Phase 14: Production Monitoring

**Goal:** Observability for a deployed system.

### Design Decisions

1. **Structured JSON logging** — Replace Python logging format with JSON for machine parsing (e.g., `python-json-logger`).

2. **Prometheus metrics** — Request latency, agent call count, budget usage, Ollama fallback rate (via `prometheus-fastapi-instrumentator` or custom).

3. **Health dashboard** — Grafana board or simple custom page showing system health over time.

4. **Alert integration** — Telegram notification on agent errors, budget threshold breaches, service degradation.

### Done When
- Logs are structured JSON, parseable by Loki or similar
- Prometheus endpoint at `/metrics`
- Alerts fire on budget threshold and agent errors

---

## Future (Summer 2026 — When GPU Hardware Arrives)

- Pull 32B-70B Ollama models to DGX Spark or Apple Studio
- Activate `ModelRouter` for local task routing (Phase 13 makes this a `.env` change)
- Tune task-type routing based on quality observations
- Expand context hub areas with real content

---

## Verification

After each phase, run:
```bash
uv run ruff format .
uv run ruff check . --fix
uv run pyright
uv run pytest
```

Smoke tests:
- Phase 4: Agent reads context hub L0/L1/L2, writes to `1-inbox/`, commit appears on GitHub.
- Phase 5: Agent downloads a PDF, answers a question about it.
- Phase 6: Open browser, chat with agent, see streaming response.
- Phase 7: Agent triggers an n8n workflow, result returned.
- Phase 8: Email summarization runs on Haiku, router falls back to Claude when Ollama is down.
- Phase 9: Budget enforced mid-run, sessions persist in Redis, no git races.
- Phase 10: `docker compose up -d` starts everything, Telegram webhook works.
- Phase 13: Model routing switches via `.env` change, Ollama fallback works.
