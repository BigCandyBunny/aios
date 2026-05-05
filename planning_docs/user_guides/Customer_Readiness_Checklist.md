# AIOS Customer Readiness Checklist

A step-by-step guide for deploying AIOS from scratch. Covers every phase of the system, from infrastructure prerequisites through full AI agent deployment with local LLM support.

---

## What is AIOS?

AIOS is a personal agentic AI system that:

- **Monitors your Gmail** and sends concise email summaries to Telegram
- **Provides a conversational AI assistant** via Telegram and a web interface
- **Delegates complex tasks** to a powerful AI agent (Opus) with budget controls
- **Searches the web** and **queries PDF documents** on your behalf
- **Manages a knowledge store** (Context Hub) that persists across conversations
- **Triggers automation workflows** via n8n
- **Routes tasks to local LLMs** for cost savings when GPU hardware is available

---

## Prerequisites

### Hardware

| Component | Minimum | Recommended |
|-----------|---------|-------------|
| Server/VM | 2 CPU cores, 4 GB RAM | 4+ cores, 8+ GB RAM |
| Storage | 20 GB free | 50+ GB (for PDFs and database) |
| GPU (optional) | 8 GB VRAM (for Ollama) | 96-128 GB unified memory (for 70B models) |
| Network | Internet access | Static local IP, Tailscale VPN |

### Software

| Software | Version | Purpose |
|----------|---------|---------|
| Linux (Ubuntu recommended) | 22.04+ | Operating system |
| Python | 3.13+ | Application runtime |
| uv | Latest | Python package manager |
| Docker + Docker Compose | Latest | PostgreSQL and Redis |
| Node.js | 20+ | Frontend build (web UI) |
| Git | 2.x | Version control, context hub |
| Tailscale | Latest | VPN + Funnel for HTTPS (recommended) |
| Caddy | 2.x | Reverse proxy with HTTPS (optional, alternative to Tailscale) |

### Accounts and API Keys

| Service | What you need | Where to get it |
|---------|--------------|-----------------|
| Anthropic | API key (`sk-ant-...`) | console.anthropic.com |
| Google Cloud | OAuth 2.0 Client ID (Desktop app), Gmail + Drive APIs enabled | console.cloud.google.com |
| Telegram | Bot token | Talk to @BotFather on Telegram |
| GitHub | Repository access (SSH key) | github.com |
| n8n (optional) | Self-hosted instance | n8n.io |

---

## Phase 0: Project Foundation

### What it does
Sets up the project structure, database, Redis, and development tooling.

### Checklist

- [ ] **Clone the repository**
  ```bash
  git clone git@github.com:YOUR_ORG/aios.git
  cd aios
  ```

- [ ] **Run the bootstrap script**
  ```bash
  bash scripts/bootstrap.sh
  ```
  This will:
  - Create `.env` from `.env.example` with generated passwords
  - Set file permissions (`chmod 600 .env`)
  - Install Python dependencies via `uv sync`
  - Start PostgreSQL and Redis via Docker Compose
  - Run database migrations

- [ ] **Verify infrastructure**
  ```bash
  docker compose ps          # PG and Redis should be "healthy"
  make test                  # All tests should pass
  ```

- [ ] **Review .env file**
  Open `.env` and verify:
  - `POSTGRES_PASSWORD` — auto-generated, leave as-is
  - `REDIS_PASSWORD` — auto-generated, leave as-is
  - `POSTGRES_PORT` — default 5435 (change if conflicts with other Docker projects)
  - `REDIS_PORT` — default 6380

### Security notes
- `.env` is gitignored and has `600` permissions
- PostgreSQL and Redis are bound to `127.0.0.1` only (not exposed to network)
- A read-only database role (`aios_readonly`) is created for agent queries

---

## Phase 1: Core Infrastructure

### What it does
Runs the FastAPI web server, Celery workers, workflow engine, and Caddy reverse proxy.

### Checklist

- [ ] **Start all services**
  ```bash
  bash scripts/start_aios.sh --dvlp  # Development: Docker DB + local app services
  ```
  Or without the frontend:
  ```bash
  bash scripts/start_aios.sh --dvlp --no-frontend
  ```
  The startup script will:
  - Stop any existing local AIOS processes
  - Start PostgreSQL and Redis via Docker Compose (leaves other Docker projects untouched)
  - Wait for PostgreSQL to be ready
  - Run database migrations
  - Start FastAPI on port 8000
  - Start Celery worker and Beat
  - Start the frontend dev server (unless `--no-frontend`)

  To stop:
  ```bash
  bash scripts/start_aios.sh --stop
  ```
  In development mode, `--stop` kills local processes but leaves database containers running (they hold state).

- [ ] **Verify health endpoint**
  ```bash
  curl http://localhost:8000/health
  # Expected: {"status": "ok"}
  ```

- [ ] **Set up external HTTPS access** (choose one):

  **Option A: Tailscale Funnel (recommended)**
  ```bash
  curl -fsSL https://tailscale.com/install.sh | sh
  sudo tailscale up
  sudo tailscale funnel --bg 8000
  tailscale funnel status
  ```
  This gives you a public URL like `https://dvlp.<tailnet>.ts.net` with automatic TLS. No domain or Caddy needed.

  **Option B: Caddy reverse proxy**
  ```bash
  sudo cp Caddyfile /etc/caddy/Caddyfile
  sudo systemctl restart caddy
  bash scripts/start_aios.sh --prod --caddy
  ```
  Requires a public domain with DNS pointing to your server.

- [ ] **Configure webhook secret** in `.env`
  ```
  WEBHOOK_SECRET=your-random-secret-here
  ```

### Verification
- `curl http://localhost:8000/health` returns `200`
- Celery worker connects to Redis (check logs)
- Celery Beat starts and shows schedule

---

## Phase 2: Gmail Workflow

### What it does
Periodically checks your Gmail for unread emails, summarizes them with Claude, and sends the summary to your Telegram.

### Checklist

- [ ] **Create Google Cloud project**
  1. Go to console.cloud.google.com
  2. Create a new project (e.g., "AIOS")
  3. Enable the **Gmail API** and **Google Drive API** (APIs & Services > Library)
  4. Configure **OAuth consent screen** (External, add yourself as test user)
  5. Create **OAuth 2.0 Client ID** (type: Desktop app)
  6. Download the JSON file

- [ ] **Place credentials**
  ```bash
  mkdir -p credentials
  cp ~/Downloads/client_secret_*.json credentials/client_secret.json
  ```

- [ ] **Run Gmail authorization**
  This requires a browser. If AIOS runs on a remote server:
  ```bash
  # On your local machine (Mac/PC), open SSH tunnel:
  ssh -L 8085:localhost:8085 user@server-ip

  # On the server:
  uv run python scripts/authorize_gmail.py
  ```
  Visit the printed URL in your browser, grant access, and the token is saved.

- [ ] **Create a Telegram bot**
  1. Open Telegram, search for `@BotFather`
  2. Send `/newbot`, follow the prompts
  3. Copy the bot token

- [ ] **Discover your Telegram user ID**
  ```bash
  uv run python scripts/smoke_test.py --telegram
  ```
  Send a message to your bot when prompted. The script prints your user ID.

- [ ] **Update `.env`**
  ```
  ANTHROPIC_API_KEY=sk-ant-your-key-here
  TELEGRAM_BOT_TOKEN=your-bot-token
  TELEGRAM_ALLOWED_USER_IDS=your-user-id
  GOOGLE_CLIENT_SECRET_PATH=credentials/client_secret.json
  GMAIL_CHECK_INTERVAL_SECONDS=900
  ```

- [ ] **Run the smoke test**
  ```bash
  uv run python scripts/smoke_test.py --gmail
  ```
  You should receive an email summary in Telegram.

### Security notes
- Only users in `TELEGRAM_ALLOWED_USER_IDS` can interact with the bot
- Email content is sent as a `user` message to Claude, never in the system prompt
- System prompt includes anti-injection instruction
- OAuth token is stored in `credentials/token.json` (gitignored, `600` permissions)
- Optional: set `TOKEN_ENCRYPTION_KEY` in `.env` to encrypt the token at rest

---

## Phase 3: AI Agent Layer

### What it does
Enables conversational AI via Telegram. A lightweight chat agent (Sonnet) handles messages and can delegate complex tasks to a powerful task agent (Opus, $5 budget cap).

### Checklist

- [ ] **Verify identity files exist**
  ```bash
  ls identity/SOUL.md identity/TASK.md
  ```
  These define the agent's personality and capabilities. Edit them to customize.

- [ ] **Test the chat agent via Telegram**
  ```bash
  uv run python scripts/smoke_test.py --telegram
  ```
  Send a message to your bot. The agent should respond.

- [ ] **Test task delegation**
  Send your bot a complex request like: "Research the current state of quantum computing and summarize the key developments."
  The chat agent should delegate to the task agent and send results back.

- [ ] **Set Anthropic budget backstop**
  Go to console.anthropic.com > Settings > Billing
  Set a monthly spend limit (e.g., $20) as a safety net.

### Agent tools available
| Tool | What it does |
|------|-------------|
| `search_web` | Search the web via DuckDuckGo |
| `delegate_complex_task` | Delegate to the Opus task agent |
| `read_context` | Read from the context hub (L0/L1/L2) |
| `write_context` | Write to the context hub |
| `search_articles` | Find ingested articles by keyword/tag — markdown shortlist of IDs |
| `get_article_summary` | Structured card for one article (no body); includes the expanded fence when present |
| `ingest_pdf` | Download and index a PDF |
| `search_pdfs` | Search across indexed PDFs |
| `ask_pdf` | Q&A on a specific PDF |
| `list_pdfs` | List all indexed documents |
| `run_n8n_workflow` | Trigger an n8n automation |
| `list_n8n` | List available n8n workflows |

### Security notes
- Chat agent uses Sonnet (cost-effective for conversation)
- Task agent uses Opus with a $5 hard budget cap per task
- Conversation history uses structured message objects (prevents prompt injection via history)
- All tool outputs are wrapped in XML delimiters with anti-injection warnings
- Database queries from agents use a read-only PostgreSQL role

---

## Phase 4: Context Hub

### What it does
Connects AIOS to a GitHub-hosted markdown knowledge store. Agents can read and write to it with tiered loading to minimize token usage.

### Checklist

- [ ] **Create the context hub repository**
  Create a new GitHub repo (e.g., `your-org/aios-context`).

- [ ] **Seed the hub structure**
  The repository should have this folder structure:
  ```
  0-identity/     # Read-only for agents
  1-inbox/        # Quick captures
  2-areas/        # Ongoing domains (subfolders per area)
  3-projects/     # Active deliverables
  4-knowledge/    # Reference material
  5-archive/      # Completed work
  ```
  Each folder needs `.abstract.md` (one line) and `.overview.md` (50-200 lines).

- [ ] **Configure SSH access — host workers (development)**
  In `--dvlp` mode the Celery worker runs on your host and inherits your SSH agent. Verify the host can reach GitHub:
  ```bash
  ssh -T git@github.com
  # Should say: "Hi username! You've successfully authenticated..."
  ```

- [ ] **Configure deploy key — Docker workers (production)**
  In `--prod` mode the worker runs inside the `aios-celery-worker` container with no access to your host SSH agent. Generate a repo-scoped deploy key, add it to GitHub, and let the existing `docker-compose.yml` mount handle the rest:
  ```bash
  ssh-keygen -t ed25519 -f credentials/aios-context-deploy -N "" -C "aios-celery-worker"
  chmod 600 credentials/aios-context-deploy
  cat credentials/aios-context-deploy.pub
  ```
  Add the public key in GitHub: repo → Settings → Deploy keys → Add deploy key. **Tick "Allow write access"** — `sync_hub` pushes commits.

  The image installs `openssh-client` and pre-seeds `/root/.ssh/known_hosts` via `ssh-keyscan github.com` at build time (`Dockerfile:28-39`). The compose file (`docker-compose.yml:82-93`) mounts the private key read-only at `/root/.ssh/id_ed25519` and persists the ETL clone in the named volume `aios_etl_context_hub` so it survives container restarts.

  Verify after `docker compose up -d --build celery-worker`:
  ```bash
  docker exec aios-celery-worker \
    ssh -T -o StrictHostKeyChecking=accept-new git@github.com
  # expect: "Hi <org>/aios-context! You've successfully authenticated..."
  ```
  If you ever need to force a re-clone (e.g. corrupted volume): `docker volume rm aios_etl_context_hub`.

- [ ] **Update `.env`**
  ```
  CONTEXT_HUB_REPO_URL=git@github.com:your-org/aios-context.git
  CONTEXT_HUB_LOCAL_PATH=data/context-hub
  CONTEXT_HUB_ETL_CLONE_PATH=data/etl-context-hub   # default; matches the volume mount
  ```

- [ ] **Verify access**
  The agent's `read_context` tool should be able to scan the hub. Test via Telegram: "Scan my context hub areas."

### How tiered loading works

| Tier | What loads | Token cost | When used |
|------|-----------|------------|-----------|
| L0 | All `.abstract.md` files (one line each) | ~50-100 | Always first — lets agent decide what's relevant |
| L1 | `.overview.md` for one folder | ~500-2000 | When agent needs more detail on an area |
| L2 | A specific file in full | Up to 8000 | Only when actively working on something |

### Security notes
- `0-identity/` is read-only for agents
- Writes limited to `1-inbox/`, `2-areas/`, `3-projects/`, `4-knowledge/`, `5-archive/`
- Only markdown files under 10KB
- Max 20 writes per hour
- All agent commits include audit metadata (agent name, user ID, task ID)
- Token budget: warn at 20,000 tokens, refuse at 40,000 per conversation

---

## Phase 5: PDF Document Tools

### What it does
Agents can download, index, search, and answer questions about PDF documents. Supports academic papers and business reports.

### Checklist

- [ ] **Create the documents directory**
  ```bash
  mkdir -p documents
  ```
  This directory is gitignored. PDFs are stored here after download.

- [ ] **Test PDF ingestion via Telegram**
  Send your bot: "Download and index this PDF: https://example.com/paper.pdf"

- [ ] **Test document search**
  Send: "Search my documents for thermodynamics"

- [ ] **Test document Q&A**
  Send: "What does document 1 say about heat exchangers on pages 5-10?"

### How it works
1. Agent downloads PDF from URL (or you upload via web UI)
2. PyMuPDF extracts text page by page
3. Text chunks stored in PostgreSQL with metadata
4. Search uses PostgreSQL `ILIKE` across all chunks
5. Q&A loads relevant pages and sends them (with your question) to Claude
6. Duplicate PDFs detected by SHA-256 hash — not re-processed

### Limits
- Max file size: 50 MB
- Max pages: 500
- Q&A context: 8000 tokens per query
- Search results: 10 matches max

---

## Phase 6: Web UI

### What it does
Browser-based interface for chatting with agents, managing documents, viewing system status, and browsing the context hub.

### Checklist

- [ ] **Install frontend dependencies**
  ```bash
  npm --prefix frontend install
  ```

- [ ] **Set admin password** in `.env`
  ```
  ADMIN_PASSWORD=your-secure-password
  ```

- [ ] **Start the frontend dev server**
  ```bash
  npm --prefix frontend run dev
  ```
  The UI is available at `http://localhost:5173`

- [ ] **Start FastAPI** (if not already running)
  ```bash
  uv run uvicorn aios.api.app:create_app --factory --host 127.0.0.1 --port 8000
  ```

- [ ] **Log in**
  Open `http://localhost:5173` in your browser. Enter your admin password.

- [ ] **Test the chat**
  Go to `/chat`. Type a message. You should see a streaming response from the agent.

### Pages

| Page | URL | Description |
|------|-----|-------------|
| Dashboard | `/` | System health, stats cards, recent messages |
| Chat | `/chat` | Real-time conversation with the AI agent |
| Documents | `/documents` | Upload, download, search, and browse PDFs |
| Context | `/context` | Browse the context hub (folder tree, L0/L1/L2 viewing) |
| Settings | `/settings` | Model routing, integration status, environment, logout |

### Production deployment
For production, build the frontend and serve it statically:
```bash
npm --prefix frontend run build
```
Configure Caddy to serve the built assets and proxy API requests.

### Security notes
- Session-based authentication stored in Redis with 7-day TTL
- HTTP-only cookies, `SameSite=strict`, `secure=True` in production
- CORS configurable via `CORS_ORIGINS` env var (default: `http://localhost:5173`)
- WebSocket authentication checked on connect (token-based handshake)
- Login brute-force protection: 5 attempts per IP, 15-minute lockout
- Webhook and Telegram routes remain accessible without UI auth (they have their own validation)

---

## Phase 7: n8n Integration

### What it does
Agents can trigger n8n automation workflows as tools. AIOS initiates, n8n executes.

### Checklist

- [ ] **Set up n8n** (if not already running)
  n8n should be accessible on your local network (e.g., `http://192.0.2.30:5678`).

- [ ] **Create a test workflow in n8n**
  1. Open n8n
  2. Create a new workflow
  3. Add a **Webhook** trigger node
  4. Set the webhook path (e.g., `example-hello`)
  5. Add a **Respond to Webhook** node that echoes the input
  6. Activate the workflow

- [ ] **Register the workflow**
  Edit `4-knowledge/n8n-workflows.md` in your context hub:
  ```markdown
  ## your-workflow-name
  - **webhook_path:** example-hello
  - **description:** What this workflow does
  - **inputs:** field1, field2
  ```

- [ ] **Update `.env`**
  ```
  N8N_BASE_URL=http://192.0.2.30:5678
  N8N_API_KEY=your-n8n-api-key     # optional, needed for listing workflows
  ```

- [ ] **Test via Telegram**
  Send: "List my n8n workflows"
  Then: "Run the example-hello workflow with message 'test'"

### Security notes
- Workflow names are validated against the registry before triggering
- Unknown workflow names are rejected
- n8n should only be accessible on your local network (Tailscale recommended)
- Output wrapped in `<n8n-result>` delimiters to prevent prompt injection

---

## Phase 8: Local LLM Support

### What it does
Routes low-complexity tasks to local Ollama models, reducing Claude API costs. Works immediately with Haiku (no local GPU needed) and scales to local 32B-70B models when hardware is available.

### Checklist

- [ ] **Immediate cost optimization (no GPU needed)**
  Update `.env` to use Haiku for email summarization:
  ```
  MODEL_ROUTE_SUMMARIZE=claude:haiku
  MODEL_ROUTE_PDF_QA=claude:haiku
  MODEL_ROUTE_CONTEXT_SCAN=claude:haiku
  ```
  This cuts costs 25x for these tasks vs Sonnet.

- [ ] **Set up Ollama** (when GPU hardware is available)
  ```bash
  # On your inference machine:
  curl -fsSL https://ollama.com/install.sh | sh
  ollama pull qwen3:8b           # For 8GB GPU
  ollama pull qwen3:32b          # For 32GB+ GPU
  ollama pull llama3.3:70b-instruct-q4_K_M  # For 96GB+ GPU
  ```

- [ ] **Configure Ollama endpoint** in `.env`
  ```
  OLLAMA_BASE_URL=http://192.0.2.16:11434
  ```

- [ ] **Route tasks to local models**
  ```
  MODEL_ROUTE_SUMMARIZE=ollama:qwen3:8b
  MODEL_ROUTE_CONTEXT_SCAN=ollama:qwen3:8b
  MODEL_ROUTE_CHAT_SIMPLE=ollama:qwen3:32b      # when 32B available
  MODEL_ROUTE_PDF_QA=ollama:qwen3:32b            # when 32B available
  ```

- [ ] **Verify fallback works**
  Stop Ollama, then trigger email summarization. It should fall back to Claude Haiku automatically.

### Task routing reference

| Task type | Default | Recommended local | Minimum VRAM |
|-----------|---------|-------------------|-------------|
| `MODEL_ROUTE_SUMMARIZE` | `claude:haiku` | `ollama:qwen3:8b` | 8 GB |
| `MODEL_ROUTE_CHAT_SIMPLE` | `claude:sonnet` | `ollama:qwen3:32b` | 24 GB |
| `MODEL_ROUTE_CHAT_COMPLEX` | `claude:sonnet` | Keep on Claude | N/A |
| `MODEL_ROUTE_TASK` | `claude:opus` | Keep on Claude | N/A |
| `MODEL_ROUTE_PDF_QA` | `claude:haiku` | `ollama:qwen3:32b` | 24 GB |
| `MODEL_ROUTE_CONTEXT_SCAN` | `claude:haiku` | `ollama:qwen3:8b` | 8 GB |

### Security notes
- Ollama should only be accessible on your local network
- Fallback to Claude is automatic — no data loss if Ollama goes down
- Cost tracking reports per-backend usage via `ModelRouter.cost_tracker.summary()`

---

## Phase 15: Article Ingestion Pipeline

### What it does
Ingests articles from Medium bookmark exports and Notion database exports into PostgreSQL, summarizes them with a local LLM (Ollama qwen3:8b), categorizes into 22 context hub areas, and publishes summary cards to the context hub repo. Provides a web UI for browsing, searching, and ingesting articles by URL.

### Checklist

- [ ] **Install browser dependencies for Crawl4AI**
  ```bash
  sudo apt-get install -y libgbm1 libasound2t64 libatk1.0-0 libatk-bridge2.0-0 \
    libcups2t64 libxdamage1 libxrandr2 libpango-1.0-0 libcairo2 libxcomposite1 \
    libnss3 libnspr4 libdbus-1-3 libxfixes3
  uv run patchright install chromium
  ```

- [ ] **Configure Medium cookies** in `.env`
  Export cookies from your browser (logged into Medium):
  ```
  MEDIUM_SID=your-sid-cookie
  MEDIUM_UID=your-uid-cookie
  MEDIUM_CF_CLEARANCE=your-cf-clearance-cookie
  MEDIUM_CFUVID=your-cfuvid-cookie
  ```
  Note: `cf_clearance` expires periodically (~24 hours). Re-export when needed.

- [ ] **Place Medium bookmark exports**
  Export your Medium reading list as HTML (Settings → Security → "Download your information").
  Place the numbered `bookmarks-NNNN.html` files in:
  ```
  data/bookmarks/bookmarks-0001.html
  ```
  (Override with `MEDIUM_BOOKMARKS_DIR` if you prefer a different location.)

- [ ] **Run the full pipeline**
  ```bash
  uv run python scripts/ingest_medium.py download      # Download articles
  uv run python scripts/ingest_medium.py summarize      # Summarize via Ollama
  uv run python scripts/ingest_medium.py recategorize   # Classify into 22 areas
  uv run python scripts/ingest_medium.py generate       # Write summary cards
  uv run python scripts/ingest_medium.py push           # Push to GitHub
  uv run python scripts/ingest_medium.py status         # Check pipeline status
  ```

- [ ] **Reading list delta detection (optional)**
  ```bash
  uv run python scripts/ingest_medium.py bootstrap-state --register
  ```
  Diffs your latest export against the previous run's URL set
  (`data/medium_reading_list.bin`) and registers only new URLs. The
  Celery Beat task `articles-scrape-reading-list` runs the same logic
  every 24 hours when `MEDIUM_SID` is set.

- [ ] **Backfill Notion export** (optional)
  Export your Notion database, place in `data/Notion_Export_*/Inbox/`:
  ```bash
  uv run python scripts/backfill_notion_export.py
  uv run python scripts/ingest_medium.py summarize
  uv run python scripts/ingest_medium.py recategorize
  uv run python scripts/ingest_medium.py generate
  uv run python scripts/ingest_medium.py push
  ```

- [ ] **Verify the articles UI**
  Open `http://localhost:5173/articles` — you should see articles with tag filters, search, and pipeline status.

- [ ] **Verify context hub validation**
  ```bash
  uv run python scripts/test_context_hub.py
  ```
  Expected: 18/19 passing (1 known limitation on cross-area keyword search).

### Ingestion modes (ongoing use)

| Mode | How | When |
|------|-----|------|
| Single URL | Paste in Articles UI or `POST /api/articles/ingest` | Ad-hoc captures |
| Bookmark batch | Re-export reading list, run `ingest_medium.py download` | Periodic catch-up |
| Notion live sync | Celery Beat `sync_notion_pages` (every 6 hours) | Automatic |
| Google Drive sync | Celery Beat `sync_google_drive` (every 6 hours) | Automatic |
| n8n webhook | `POST /webhooks/n8n` with HMAC auth | External automation (RSS, etc.) |
| Celery Beat auto | `summarize_pending` (30 min), `sync_hub` (1 hour), `download_pending` (1 hour) | Always running |

### Security notes
- Medium cookies are stored in `.env` (gitignored)
- Untrusted article content wrapped in XML delimiters for summarization
- Ollama summarization uses `allow_fallback=False` — no silent Claude API spend
- ETL publisher uses a separate git clone to avoid conflicts with the agent's ContextHub

---

## Phase 17: Notion Live Sync, Article Search, n8n Webhook, Daily Briefing

### What it does
Adds four capabilities: (1) live Notion database sync into the article pipeline, (2) enhanced article search across summary fields, (3) n8n webhook receiver for external automation, (4) daily briefing via Telegram at 07:00 UTC.

### Checklist

- [ ] **Configure Notion API** in `.env`
  1. Create an internal integration at notion.so/my-integrations
  2. Connect the integration to your Notion database (database page → `...` menu → Connections → add your integration)
  3. Get the database ID from the database URL (32 hex chars before `?v=`)
  ```
  NOTION_API_KEY=ntn_your-key-here
  NOTION_DATABASE_ID=your-database-id
  ```

- [ ] **Verify Notion sync**
  The Celery Beat task `sync_notion_pages` runs every 6 hours. To trigger manually:
  ```bash
  uv run celery -A aios.worker.celery_app:app call \
    aios.worker.tasks.notion.sync_notion_pages
  ```
  Check article counts: `curl http://localhost:8000/api/articles/status`

- [ ] **Configure n8n webhook** (optional) in `.env`
  ```
  N8N_BASE_URL=http://192.0.2.30:5678
  N8N_WEBHOOK_SECRET=your-random-secret
  ```
  n8n workflows POST to `http://<aios-host>/webhooks/n8n` with HMAC-SHA256 auth.
  See `planning_docs/n8n_workflow_setup.md` for workflow configuration.

- [ ] **Verify daily briefing**
  The briefing runs at 07:00 UTC via Celery Beat. To trigger manually:
  ```bash
  uv run celery -A aios.worker.celery_app:app call \
    aios.worker.tasks.briefing.send_daily_briefing
  ```
  Check Telegram for the briefing message. View stored briefings:
  `curl http://localhost:8000/api/briefings`

- [ ] **Test article search**
  Open `http://localhost:5173/articles` — search now matches title, header, and abstract fields (Type/Solves/Takeaway). Dashboard also has a quick search widget.

### Notion sync details
- Queries Notion database for pages modified since last sync
- Converts page blocks to markdown via notion2md
- Content hash (MD5) prevents re-summarization when content hasn't changed
- Last sync timestamp persisted in `sync_metadata` table (survives worker restarts)
- Rate limited: 1 concurrent request, 0.5s delay (Notion API limit: 3 req/s)

### n8n webhook details
- Endpoint: `POST /webhooks/n8n`
- Auth: HMAC-SHA256 signature in `X-Signature` header
- Payload: `{"type": "ingest", "urls": ["https://..."]}` (URL-only, no raw content)
- See `planning_docs/n8n_workflow_setup.md` for RSS → AIOS workflow setup

### Daily briefing details
- Template-based (no LLM cost), covers last 24 hours
- Content: article pipeline stats, email activity, chat count, system events
- Idempotent: won't duplicate on Celery Beat restart (UNIQUE constraint on period)
- Fault-tolerant: each data section fails independently
- Stored in `briefings` table, viewable via `GET /api/briefings`

### Celery Beat schedule (complete)

| Task | Schedule | Description |
|------|----------|-------------|
| `gmail-check` | Every 15 min | Check Gmail for unread emails |
| `articles-summarize` | Every 30 min | Summarize downloaded articles via Ollama |
| `articles-sync-hub` | Every 1 hour | Publish summary cards to context hub |
| `articles-download` | Every 1 hour | Download pending articles |
| `articles-scrape-reading-list` | Every 24 hours | Scrape Medium reading-list page, register new URLs |
| `notion-sync` | Every 6 hours | Sync Notion database changes |
| `google-drive-sync` | Every 6 hours | Sync PDFs from Google Drive folders |
| `daily-briefing` | 07:00 UTC daily | Generate and send daily briefing |
| `homelab-inspector` | 06:00 UTC daily | Probe Proxmox/ZFS/Ollama, snapshot homelab inventory, regenerate reports, post Telegram summary |

---

## Phase 18: Google Drive PDF Sync

### What it does
Syncs PDF files from Google Drive folders into the article pipeline. Downloads PDFs, extracts text via PyMuPDF, and stores in both the articles table (for summarization and context hub) and documents/document_chunks tables (for page-level Q&A). 3-layer dedup prevents redundant downloads and processing.

### Checklist

- [ ] **Enable Google Drive API**
  Go to console.cloud.google.com > APIs & Services > Library > Search "Google Drive API" > Enable.
  (Gmail API should already be enabled from Phase 2.)

- [ ] **Re-authorize OAuth** (adds Drive scope)
  ```bash
  rm credentials/token.json
  # SSH tunnel from your local machine:
  ssh -L 8085:localhost:8085 user@server-ip
  # On the server:
  uv run python scripts/authorize_gmail.py
  ```
  The consent screen now requests both Gmail and Drive read-only access.

- [ ] **Get your Google Drive folder ID**
  Open your target folder in Google Drive. The folder ID is the last segment of the URL:
  `https://drive.google.com/drive/folders/<folder-id>`

- [ ] **Update `.env`**
  ```
  GOOGLE_DRIVE_FOLDER_ID=your-folder-id
  ```
  For multiple folders, use comma-separated IDs:
  ```
  GOOGLE_DRIVE_FOLDER_IDS=folder-id-1,folder-id-2
  ```

- [ ] **Trigger manual sync**
  ```bash
  set -a && source .env && set +a
  uv run celery -A aios.worker.celery_app:app call \
    aios.worker.tasks.google_drive.sync_google_drive
  ```

- [ ] **Verify results**
  Check worker log: `tail -20 tmp/logs/celery-worker.log`
  Expected: `sync complete: {'created': N, ...}`

- [ ] **Verify in web UI**
  Open `http://localhost:5173/articles` — filter by source or search for a PDF title.

### How it works
1. Lists PDF files in configured Drive folders via Drive API
2. Checks Drive MD5 checksum against stored value (skips unchanged files)
3. Downloads file, computes SHA-256 of bytes
4. Checks `documents.file_hash` for cross-source dedup (same PDF from web upload reuses existing Document)
5. Checks `articles.content_hash` for content dedup (same text from any source skips Article creation)
6. Extracts text via PyMuPDF, stores in articles + documents/document_chunks tables
7. Downstream summarization and hub sync handled by existing Beat tasks

### Dedup layers

| Layer | What it checks | Effect |
|-------|---------------|--------|
| Drive MD5 | `sync_metadata.gdrive_md5_{file_id}` | Skips download if file unchanged |
| File hash | `documents.file_hash` (SHA-256 of bytes) | Reuses existing Document, still creates Article |
| Content hash | `articles.content_hash` (SHA-256 of text) | Skips entirely if same content exists from any source |

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `accessNotConfigured` | Drive API not enabled | Enable at console.cloud.google.com |
| `insufficient scopes` | Token doesn't have Drive scope | Delete `token.json`, re-authorize |
| `GOOGLE_DRIVE_FOLDER_ID(S) not set` | Missing env var | Set in `.env` |
| Empty text warning | Scanned PDF (images only) | Normal — article created with empty content |

---

## Phase 19: Terse Telegram Output, Slash Commands, and Article Summary Tiering

### What it does
Three coupled features that cut Claude API spend on the iPhone Telegram surface:

1. **Terse output mode** — chat agent and email summarizer emit compact
   replies under ~500 chars by default, with a strict "From: / Summary: /
   Action:" shape for emails. Toggle via `AIOS_OUTPUT_VERBOSITY`.
2. **Slash commands** — `/more <id>` returns an article summary card,
   `/full <id>` returns the article body. Both bypass the chat agent
   entirely (zero API cost) and are dispatched directly from the
   Telegram webhook before agent invocation.
3. **Hybrid summary tiering** — articles longer than `SUMMARY_EXPANDED_WORD_THRESHOLD`
   words (default 2000) get an additional ~80-token expanded abstract
   stored in PostgreSQL only. Hub `INDEX.md` rendering is unchanged.
   `/more <id>` shows the expanded body when present, silently falls
   back to the standard 3-line abstract when NULL.

### Checklist

- [ ] **Set output verbosity** in `.env`
  ```
  AIOS_OUTPUT_VERBOSITY=terse        # or "standard" for previous behavior
  SUMMARY_EXPANDED_WORD_THRESHOLD=2000
  ```

- [ ] **Apply the migration** (adds `summary_expanded` and `summary_expanded_model` to `articles`)
  ```bash
  uv run alembic upgrade head
  ```

- [ ] **Verify slash commands**
  Send your Telegram bot:
  ```
  /more 100        # structured summary card for article id 100
  /full 100        # full body, split across messages if >4096 chars
  ```

- [ ] **Verify the new endpoint**
  ```bash
  curl -H "Authorization: Bearer $TOKEN" \
       http://localhost:8000/api/articles/100/summary
  ```
  Returns 10-key JSON: `id, source_url, header, abstract_line1..3,
  primary_tag, summary_expanded, summarize_status, word_count`. The
  `raw_markdown` body is intentionally omitted.

### Behavioural notes
- Existing 8,900+ rows have `summary_expanded = NULL` until they are
  naturally re-summarised (Notion edit) or explicitly backfilled.
- The expanded fence is generated only above the word-count threshold —
  short think-pieces skip it to avoid filler and to spare the
  bb-laptop GPU bottleneck.
- `summary_expanded_model` records the producing model (e.g.
  `ollama:qwen3:8b`) so a future selective regeneration can target
  rows by generator: `WHERE summary_expanded_model = 'ollama:qwen3:8b'`.

### Phase 3 agent retrieval (Phase 19, continued)
Two typed agent tools wrap the new endpoint so both the chat agent
**and** the task agent (Opus, $5 cap) can discover and read articles
without burning tokens on full bodies:

- `search_articles(query, tag, limit)` — markdown shortlist of
  matching IDs and headers, scoped to completed summaries.
- `get_article_summary(article_id)` — structured card with the
  abstract, the expanded fence when present, and source URL.

Both agents' system prompts nudge the model toward the pattern
("search → pick IDs → fetch summaries"). Task agent gets the same
tool descriptions so research delegations also avoid raw_markdown
spend.

INDEX.md entries in the context hub now embed `[#N]` markers so a
`read_context` scan can chain to `get_article_summary(N)`. Run once
after the migration:

```bash
uv run python scripts/regenerate_indexes.py            # dry run
uv run python scripts/regenerate_indexes.py --push     # commit + push
```

This rewrites every area's `INDEX.md` and `INDEX-*.md` sub-indexes in
the context hub repo, leaving per-article summary cards untouched.

### Phase 6 — pgvector / semantic article retrieval (deferred indefinitely)
Considered and dropped. Leif's *seed-then-web* RAG pattern (query
AIOS for seeds, then ask an LLM to reason over them with web grounding)
makes embedding-based recall duplicative — the downstream LLM does the
semantic mapping for free at the next hop, web grounding launders
staleness, and self-curated corpora have a muted vocabulary-mismatch
problem. Revisit only if a specific need surfaces (find-similar,
clustering, or vocabulary-loss queries) that keyword cannot serve.

---

## Phase 20: Homelab Inspector

### What it does
Daily Celery Beat task queries the Proxmox VE API for VM inventory + per-disk attribution, per-storage usage, ZFS pool health, and a remote Ollama host probe. Persists snapshots to the Postgres `homelab` schema, regenerates `data/usecases_homelab/{homelab_vm_overview,homelab_disks,homelab_inspector_alerts}.md`, and posts a one-line Telegram summary on every run with breach lines for storages over 90% used, degraded ZFS pools, or an offline GPU host. Read-only in this phase — future phases extend to gated-execution Tofu/Ansible orchestration (see `planning_docs/homelab_agentic_plan.md`).

### Prerequisites
- Proxmox VE 8.x or 9.x reachable from the AIOS host
- `aios` Postgres role must be able to `CREATE SCHEMA` (the migration provisions `homelab.*`)

### Checklist

- [ ] **Create the Proxmox API token**
  In the Proxmox web UI: **Datacenter → Permissions → API Tokens → Add**.
  - User: an account dedicated to inventory (e.g. `api-user@pam`)
  - Token ID: a descriptive name (e.g. `homelab-automation`)
  - Privilege Separation: **leave checked** (recommended; safer blast radius)
  - Copy the secret UUID — it's shown only once

- [ ] **Grant the token PVEAuditor**
  **Datacenter → Permissions → Add → API Token Permission**:
  - Path: `/`
  - API Token: `<user>@<realm>!<token-id>` (e.g. `api-user@pam!homelab-automation`)
  - Role: `PVEAuditor`
  - Propagate: ✓
  Also grant `PVEAuditor` to the **user** at `/` (User Permission), since Privilege Separation intersects user perms with token perms.

  Or via the Proxmox shell:
  ```bash
  pveum acl modify / --tokens 'api-user@pam!homelab-automation' --roles PVEAuditor --propagate 1
  pveum acl modify / --users 'api-user@pam' --roles PVEAuditor --propagate 1
  ```

- [ ] **Configure `.env`**
  ```
  PROXMOX_API_BASE_URL=https://<proxmox-host>:8006/api2/json
  PROXMOX_API_USER=api-user@pam
  PROXMOX_TOKEN_NAME=homelab-automation
  PROXMOX_API_TOKEN=<UUID secret>
  PROXMOX_VERIFY_TLS=false                 # homelab self-signed cert; set true if you trust the CA
  OLLAMA_HEALTH_URL=                        # leave blank to derive from OLLAMA_BASE_URL + /api/tags
  HOMELAB_INSPECTOR_CRON=0 6 * * *          # 5-field cron (UTC); default = daily 06:00
  ```

- [ ] **Smoke-test the token**
  ```bash
  curl -sk -w "HTTP %{http_code}\n" \
    -H "Authorization: PVEAPIToken=$PROXMOX_API_USER!$PROXMOX_TOKEN_NAME=$PROXMOX_API_TOKEN" \
    "$PROXMOX_API_BASE_URL/access/permissions" | jq '.data | keys'
  ```
  Expected: HTTP 200, with paths like `/`, `/nodes`, `/storage`, `/vms` each carrying `Datastore.Audit`, `Sys.Audit`, `VM.Audit`, ….
  An empty `data: {}` means the ACL didn't land — re-do the previous step.

- [ ] **Apply the migration**
  ```bash
  uv run alembic upgrade head
  ```
  Creates the `homelab` schema with five tables: `snapshot`, `vm`, `storage`, `zfs_pool`, `gpu_host`.

- [ ] **Run the inspector once manually**
  ```bash
  uv run python -c "
  import asyncio
  from aios.homelab.tasks import configure_from_settings, run_inspector
  async def main():
      configure_from_settings()
      return await run_inspector()
  print(asyncio.run(main()))
  "
  ```
  Expected: `{'snapshot_id': N, 'vm_count': ..., 'storage_count': ..., 'zfs_pool_count': ..., 'gpu_host_online': True, 'alerts': [...]}`.

- [ ] **Verify persistence**
  ```bash
  docker compose exec -T postgres psql -U aios -d aios \
    -c "SELECT id, taken_at FROM homelab.snapshot ORDER BY id DESC LIMIT 3;" \
    -c "SELECT name, total_bytes, used_bytes FROM homelab.storage WHERE snapshot_id = (SELECT max(id) FROM homelab.snapshot);"
  ```

- [ ] **Verify report files**
  ```bash
  ls -la data/usecases_homelab/
  cat data/usecases_homelab/homelab_inspector_alerts.md
  ```

- [ ] **Restart Celery Beat** so the new schedule entry is picked up:
  ```bash
  bash scripts/start_aios.sh --stop
  bash scripts/start_aios.sh --dvlp
  ```

### What you'll see

A Telegram summary like the following lands every day at 06:00 UTC (or whenever `HOMELAB_INSPECTOR_CRON` fires) and after every manual run:

```
*Homelab Inspector* — snapshot #12 · 15 VMs · 5 storages · 2 ZFS · GPU online
- fast10: 94.5% used
```

If the inspector itself fails, the summary becomes `*Homelab Inspector — FAILED*` with the exception class and truncated message — Telegram outages never fail the task itself.

### Security notes
- Token uses `PVEAuditor` only — read-only across the whole cluster
- `.env` has the secret at `600` permissions; never commit the token
- `PROXMOX_VERIFY_TLS=false` is intended for homelab self-signed certs; set to `true` if you trust the CA on the AIOS host
- Each probe runs in its own try/except — a partial failure (e.g. Ollama offline) marks that component `online=False` and the rest of the snapshot persists
- Snapshot retention is unbounded in this phase (rows are tiny); revisit pruning when volume becomes meaningful

---

## Phase 9-14: Production Hardening, Deployment, and Monitoring

These phases were completed post-UAT based on a security audit. They are included in the codebase — no additional setup steps required unless deploying to Docker.

### Phase 9: Security Hardening (Automatic)

The following are built into the application:
- Budget enforcement mid-run via pydantic-ai `UsageLimits` (task agent stops before exceeding $5)
- Redis-backed sessions with 7-day TTL (survive restarts, support multi-worker)
- Login brute-force protection (5 attempts per IP, 15-minute lockout)
- Auth cookie `secure=True` in production
- CORS origins configurable via `CORS_ORIGINS` env var
- ContextHub singleton with `asyncio.Lock` (no git race conditions)

### Phase 10: Docker Deployment (Optional)

For production deployment via Docker:

- [ ] **Review `deploy/DEPLOY.md`** for full instructions
- [ ] **Set production `.env` values**
  ```
  AIOS_ENV=production
  DOMAIN=justresults.no
  CORS_ORIGINS=https://justresults.no
  ```
- [ ] **Provision the context hub deploy key** (one-time, see Phase 4 for full steps)
  The `celery-worker` container needs `credentials/aios-context-deploy` present *before* the first build, and the corresponding public key must be added to the context hub repo with write access. Skipping this surfaces as `cannot run ssh: No such file or directory` in `articles.sync_hub` runs.
- [ ] **Build and start**
  ```bash
  docker compose up -d --build
  ```
  After pulling new task code into a running stack, you must rebuild the worker and beat images for the new tasks to register:
  ```bash
  git pull origin main
  docker compose build celery-worker celery-beat app
  docker compose up -d celery-worker celery-beat app
  ```
  Skipping the rebuild surfaces as `Received unregistered task of type 'aios.worker.tasks.X'` in `docker logs aios-celery-worker`. Verify the new task is registered:
  ```bash
  docker exec aios-celery-worker \
    uv run celery -A aios.worker.celery_app:app inspect registered | grep <new_task_name>
  ```
- [ ] **Register Telegram webhook**
  ```bash
  # With Tailscale Funnel:
  bash scripts/register_telegram_webhook.sh https://dvlp.<tailnet>.ts.net
  # With Caddy + domain:
  bash scripts/register_telegram_webhook.sh https://justresults.no
  ```
- [ ] **Install systemd service** (optional)
  ```bash
  sudo cp deploy/aios.service /etc/systemd/system/
  sudo systemctl enable --now aios
  ```

### Phase 11: CI/CD (Automatic)

GitHub Actions workflows are included:
- **CI** (`.github/workflows/ci.yml`) — lint, type check, test on every PR and push
- **Deploy** (`.github/workflows/deploy.yml`) — SSH deploy on merge to main (requires `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY` secrets in GitHub)

### Phase 12: Frontend Completion (Automatic)

All UI pages are functional:
- Dashboard with stats cards and recent messages
- Context hub browser with folder tree and L0/L1/L2 viewing
- Settings page with model routing table and integration status
- Configuration endpoint at `GET /api/context/config`

### Phase 13: Model Router Integration (Automatic)

Model routing is wired into all agents:
- Chat agent selects model per-message based on complexity classification
- Task agent resolves model and pricing from router
- Gmail workflow routes summarization through `ModelRouter`
- Switching models is a `.env` change — no code modifications needed

### Phase 14: Production Monitoring (Automatic)

- **Structured logging:** JSON format in production (parseable by Loki/ELK), human-readable in development
- **Prometheus metrics:** Available at `GET /metrics` (public endpoint)
  - HTTP request latency and count
  - Agent calls, errors, and duration
  - Model routing decisions and fallbacks
  - Telegram message counts
- **Telegram alerts:** `AlertService` sends notifications on agent errors, budget thresholds, and service degradation (rate-limited to prevent spam)

---

## Post-Deployment

### Running the full stack

**Development:**
```bash
bash scripts/start_aios.sh --dvlp   # Docker DB + local app services
bash scripts/start_aios.sh --stop    # Stop local processes (DB containers kept running)
```

**Production (all Docker):**
```bash
bash scripts/start_aios.sh --prod          # Build and start all containers
bash scripts/start_aios.sh --prod --caddy  # Include Caddy reverse proxy
bash scripts/start_aios.sh --stop          # docker compose down
```

### Monitoring

- **Health:** `GET /health` (liveness), `GET /ready` (readiness)
- **System status:** `GET /api/status` (document count, messages, events)
- **Prometheus:** `GET /metrics` (request latency, agent calls, budget, routing)
- **Logs:** JSON in production (stdout), `tmp/logs/` in development
- **Alerts:** Telegram notifications for errors and budget thresholds
- **Context hub audit:** `git log` in the context hub repo shows all agent writes

### Updating

```bash
git pull origin main
uv sync --all-extras
uv run alembic upgrade head      # Apply any new migrations
npm --prefix frontend install    # Update frontend deps
npm --prefix frontend run build  # Rebuild frontend
# Restart all services
```

### Backup

- **Database:** `pg_dump` the PostgreSQL database regularly
- **Context hub:** Git repo on GitHub (already backed up)
- **Credentials:** Back up `credentials/` directory securely (not in git)
- **`.env`:** Back up securely (contains all secrets)

---

## Complete `.env` Reference

```bash
# Database
POSTGRES_HOST=localhost
POSTGRES_PORT=5435
POSTGRES_DB=aios
POSTGRES_USER=aios
POSTGRES_PASSWORD=                  # Generated by bootstrap

# Redis
REDIS_HOST=localhost
REDIS_PORT=6380
REDIS_PASSWORD=                     # Generated by bootstrap

# Anthropic
ANTHROPIC_API_KEY=                  # From console.anthropic.com

# Telegram
TELEGRAM_BOT_TOKEN=                 # From @BotFather
TELEGRAM_ALLOWED_USER_IDS=          # Comma-separated user IDs

# Gmail
GOOGLE_CLIENT_SECRET_PATH=credentials/client_secret.json
GOOGLE_TOKEN_PATH=credentials/token.json
TOKEN_ENCRYPTION_KEY=               # Optional: Fernet key for token encryption
GMAIL_CHECK_INTERVAL_SECONDS=900    # 15 minutes

# Context Hub
CONTEXT_HUB_REPO_URL=              # git@github.com:org/repo.git
CONTEXT_HUB_LOCAL_PATH=data/context-hub

# Ollama (optional)
OLLAMA_BASE_URL=                    # http://192.0.2.16:11434

# Model routing
MODEL_ROUTE_SUMMARIZE=claude:haiku
MODEL_ROUTE_CHAT_SIMPLE=claude:sonnet
MODEL_ROUTE_CHAT_COMPLEX=claude:sonnet
MODEL_ROUTE_TASK=claude:opus
MODEL_ROUTE_PDF_QA=claude:haiku
MODEL_ROUTE_CONTEXT_SCAN=claude:haiku

# Google Drive (PDF sync)
GOOGLE_DRIVE_FOLDER_ID=             # Folder ID from Drive URL
GOOGLE_DRIVE_FOLDER_IDS=            # Comma-separated for multiple folders

# Notion (for live database sync)
NOTION_API_KEY=                     # From notion.so/my-integrations
NOTION_DATABASE_ID=                 # 32 hex chars from database URL

# n8n (optional)
N8N_BASE_URL=                       # http://192.0.2.30:5678
N8N_API_KEY=                        # For listing workflows
N8N_WEBHOOK_SECRET=                 # HMAC secret for /webhooks/n8n
N8N_WEBHOOK_TIMEOUT=30

# Medium cookies (for article ingestion)
MEDIUM_SID=                         # Session cookie from medium.com
MEDIUM_UID=                         # User ID cookie
MEDIUM_CF_CLEARANCE=                # Cloudflare clearance (expires ~24h)
MEDIUM_CFUVID=                      # Cloudflare visitor ID
MEDIUM_BOOKMARKS_DIR=data/bookmarks
MEDIUM_READING_LIST_STATE=data/medium_reading_list.bin

# Context Hub ETL
CONTEXT_HUB_ETL_CLONE_PATH=data/etl-context-hub

# Auth
ADMIN_PASSWORD=                     # For web UI login

# Webhooks
WEBHOOK_SECRET=                     # For Telegram webhook validation

# Celery Beat schedule intervals (seconds, all optional — defaults shown)
GMAIL_CHECK_INTERVAL_SECONDS=900       # 15 minutes
SCHEDULE_ARTICLES_SUMMARIZE=1800       # 30 minutes
SCHEDULE_ARTICLES_SYNC_HUB=3600        # 1 hour
SCHEDULE_ARTICLES_DOWNLOAD=3600        # 1 hour
SCHEDULE_ARTICLES_READING_LIST=86400   # 24 hours
SCHEDULE_NOTION_SYNC=21600             # 6 hours
SCHEDULE_GOOGLE_DRIVE_SYNC=21600       # 6 hours

# Telegram output verbosity and summary tiering
AIOS_OUTPUT_VERBOSITY=terse            # "terse" (compact iPhone replies) or "standard"
SUMMARY_EXPANDED_WORD_THRESHOLD=2000   # min word count to emit ~80-token expanded summary

# Daily briefing timing (UTC, optional — defaults shown)
DAILY_BRIEFING_HOUR=7
DAILY_BRIEFING_MINUTE=0

# Homelab inspector (Proxmox VE API)
PROXMOX_API_BASE_URL=                  # https://<proxmox-host>:8006/api2/json
PROXMOX_API_USER=                      # e.g. api-user@pam (must include realm)
PROXMOX_TOKEN_NAME=                    # token ID/name from Datacenter → API Tokens
PROXMOX_API_TOKEN=                     # UUID secret shown once on token creation
PROXMOX_VERIFY_TLS=false               # homelab self-signed cert; set true if you trust the CA
OLLAMA_HEALTH_URL=                     # leave blank to derive from OLLAMA_BASE_URL + /api/tags
HOMELAB_INSPECTOR_CRON=0 6 * * *       # 5-field cron in UTC; default = daily 06:00

# CORS (comma-separated origins for production)
CORS_ORIGINS=http://localhost:5173  # Add production domain

# Domain (used by Caddy for HTTPS, not needed with Tailscale Funnel)
DOMAIN=localhost                    # Set to your domain if using Caddy

# Application
AIOS_ENV=development                # Set to "production" for JSON logs, secure cookies
LOG_LEVEL=INFO

# Tailscale Funnel (no env vars needed — managed at OS level)
# Setup: sudo tailscale funnel --bg 8000
# Status: tailscale funnel status
# URL: https://<machine>.<tailnet>.ts.net
```

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| `uv sync` fails | Ensure Python 3.13+ is installed: `python3 --version` |
| Docker containers won't start | Check ports aren't in use: `lsof -i :5435` and `lsof -i :6380` |
| Gmail auth fails with redirect | Use SSH tunnel: `ssh -L 8085:localhost:8085 user@server` |
| Telegram bot doesn't respond | Verify `TELEGRAM_ALLOWED_USER_IDS` contains your numeric user ID |
| Claude returns 401 | Check `ANTHROPIC_API_KEY` — ensure no duplicate entries in `.env` |
| Agent won't write to context hub | Verify SSH key has push access to the hub repo |
| Ollama fallback not working | Check `OLLAMA_BASE_URL` is reachable: `curl http://host:11434/api/tags` |
| Frontend shows blank page | Run `npm --prefix frontend install` then `npm --prefix frontend run dev` |
| WebSocket chat disconnects | Ensure FastAPI is running on port 8000 before starting frontend |
| Login returns 429 | Too many failed attempts — wait 15 minutes or clear Redis key `aios:login_attempt:*` |
| `/metrics` returns empty | Metrics populate after first request — hit `/health` first |
| Docker app can't reach database | Ensure `POSTGRES_HOST` is not overridden in `.env` — docker-compose sets it to `postgres` |
| Caddy returns 502 | App container not ready yet — check `docker compose logs app` |
| `cannot run ssh: No such file or directory` in worker logs | Worker image pre-dates `openssh-client`; `docker compose build celery-worker && docker compose up -d celery-worker` |
| `Received unregistered task of type 'aios.worker.tasks.X'` | Worker image pre-dates the new task code; rebuild celery-worker AND celery-beat (the schedule entry on beat resolves the task name) |
| Inspector / sync_hub never fires despite Beat scheduling it | `aios-celery-worker` is stopped (`docker compose ps -a`); `docker compose up -d celery-worker` |
