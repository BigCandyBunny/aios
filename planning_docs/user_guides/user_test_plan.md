# AIOS User Test Plan

Step-by-step guide for testing every aspect of AIOS. Work through each section in order — later tests depend on earlier ones succeeding.

**Time estimate:** 45-60 minutes for all tests.

---

## Before You Start

### Prerequisites
- [ ] `.env` is populated with all required values (see Customer Readiness Checklist)
- [ ] `uv sync --all-extras` completed successfully
- [ ] `npm --prefix frontend install` completed successfully
- [ ] Gmail authorization completed (`credentials/token.json` exists)
- [ ] Telegram bot created and you've sent `/start` to it

### Start AIOS
```bash
bash scripts/start_aios.sh --dvlp       # Development mode
bash scripts/start_aios.sh --dvlp --no-frontend  # Without frontend
bash scripts/start_aios.sh --stop        # Stop services
```

---

## Test 1: Infrastructure Health

**What you're testing:** Database, Redis, and API server are running.

### Steps

1. Check health endpoint:
   ```bash
   curl http://localhost:8000/health
   ```
   **Expected:** `{"status":"ok"}`

2. Check readiness:
   ```bash
   curl http://localhost:8000/ready
   ```
   **Expected:** `{"status":"ok","checks":{"database":"ok","redis":"ok"}}`

3. Check system status:
   ```bash
   curl http://localhost:8000/api/status
   ```
   **Expected:** JSON with `version`, `documents`, `messages`, `events` fields.
   Note: This may return 401 if `ADMIN_PASSWORD` is set — that's correct, see Test 6.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Connection refused on :8000 | FastAPI not running | Run `bash scripts/start_aios.sh --dvlp` |
| `database: error` | PostgreSQL not running | Run `bash scripts/start_aios.sh --dvlp`, check `docker ps` |
| `redis: error` | Redis not running | Run `bash scripts/start_aios.sh --dvlp`, check `docker ps` |
| `redis: not_configured` | No Redis password | Check `REDIS_PASSWORD` in `.env` |

---

## Test 2: Gmail → Claude → Telegram Pipeline

**What you're testing:** Email fetching, AI summarization, and Telegram delivery.

### Steps

1. Send yourself a test email (from any account to your Gmail). Subject: "AIOS Test — Please Summarize"

2. Run the Gmail smoke test:
   ```bash
   uv run python scripts/smoke_test.py --gmail
   ```

3. **Expected in terminal:**
   ```
   Step 1: Fetching unread emails from Gmail...
   Fetched N email(s):
     - AIOS Test — Please Summarize (from: ...)
   Step 2: Summarizing with Claude...
   Summary generated (XXX chars)
   Step 3: Sending summary to Telegram...
   Summary sent to Telegram chat_id=XXXXXXX
   Gmail → Claude → Telegram: PASS
   ```

4. **Expected in Telegram:** A message from your bot with the email summary.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `Gmail credentials not found` | Token not created | Run `uv run python scripts/authorize_gmail.py` |
| `No unread emails found` | No unread mail | Send yourself a test email first |
| `401 Unauthorized` from Claude | Invalid API key | Check `ANTHROPIC_API_KEY` in `.env`, ensure no duplicate lines |
| `Telegram send failed` | Invalid bot token | Check `TELEGRAM_BOT_TOKEN` in `.env` |
| No message in Telegram | Wrong user ID | Check `TELEGRAM_ALLOWED_USER_IDS` matches your user ID |

---

## Test 3: Telegram → Chat Agent → Reply

**What you're testing:** Two-way conversation with the AI agent via Telegram.

### Prerequisites
- Tailscale Funnel running (`sudo tailscale funnel --bg 8000`) or Caddy with public domain
- Telegram webhook registered: `bash scripts/register_telegram_webhook.sh https://<your-url>`
- `WEBHOOK_SECRET` set in `.env`

### Steps

1. Run the Telegram smoke test:
   ```bash
   uv run python scripts/smoke_test.py --telegram
   ```

2. When prompted, send a message to your bot in Telegram (e.g., "What can you help me with?")

3. **Expected in terminal:**
   ```
   Received: What can you help me with?
   Processing through chat agent...
   Agent response: [agent's reply]
   Agent response sent to Telegram.
   Telegram → Agent → Reply: PASS
   ```

4. **Expected in Telegram:** A reply from the bot describing its capabilities.

### Follow-up tests (manual, via Telegram)

Send each message to your bot and verify the response:

| Message | Expected behavior |
|---------|------------------|
| "Hello" | Friendly greeting |
| "What time is it?" | Agent responds (may note it doesn't have real-time clock) |
| "Search the web for latest news on quantum computing" | Agent uses web search tool, returns results |
| A very long detailed request (>500 chars) | Agent handles it (classified as complex internally) |

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Timeout waiting for message | You didn't send a message fast enough | Run again, send within 60 seconds |
| `Chat agent failed` | API key or model issue | Check `ANTHROPIC_API_KEY`, check terminal logs |
| Bot doesn't reply (webhook) | Webhook not registered or HTTPS not reachable | Run `register_telegram_webhook.sh`, verify Funnel: `tailscale funnel status` |
| `Webhook secret not configured` | Missing `WEBHOOK_SECRET` in `.env` | Set it and restart |
| Bot doesn't reply | Script completed but Telegram didn't deliver | Check internet, try again |

---

## Test 4: Context Hub

**What you're testing:** Agent can read from and write to the GitHub context hub.

### Steps

1. **Verify context hub is configured:**
   ```bash
   grep CONTEXT_HUB .env
   ```
   Should show `CONTEXT_HUB_REPO_URL` and `CONTEXT_HUB_LOCAL_PATH`.

2. **Test L0 scan** — send to your Telegram bot:
   ```
   Scan my context hub and tell me what areas are available.
   ```
   **Expected:** Agent lists all areas from the hub (thermodynamics, programming, etc.)

3. **Test L1 drill-down** — send:
   ```
   Read the overview for the agentic-ai area in my context hub.
   ```
   **Expected:** Agent returns the `.overview.md` content for that area.

4. **Test writing** — send:
   ```
   Save a note to my context hub inbox: "Test note from AIOS — verifying write functionality."
   ```
   **Expected:** Agent confirms the write. Check your GitHub repo — a new commit should appear.

5. **Test write restriction** — send:
   ```
   Write a file to 0-identity/test.md in the context hub.
   ```
   **Expected:** Agent refuses — `0-identity/` is read-only.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| "Context hub is not configured" | Missing env vars | Set `CONTEXT_HUB_REPO_URL` in `.env` |
| Clone fails (host worker, `--dvlp`) | Host SSH key not configured | Run `ssh -T git@github.com` to verify |
| `cannot run ssh: No such file or directory` (Docker worker, `--prod`) | Worker image lacks `openssh-client` or deploy key not mounted | Verify `docker exec aios-celery-worker which ssh` returns a path; verify `ls -l /root/.ssh/id_ed25519` shows the mounted key; rebuild if not (`docker compose build celery-worker`) |
| `Permission denied (publickey)` from container | Deploy key not added to repo, or write access not granted | Add `credentials/aios-context-deploy.pub` as a deploy key on `<org>/aios-context` with "Allow write access" ticked |
| Push fails | No write access | Check deploy key or SSH key permissions on the repo |
| "No overview found" | Folder doesn't exist in hub | Check the context hub repo structure |

---

## Test 5: PDF Document Tools

**What you're testing:** PDF download, text extraction, search, and Q&A.

### Steps

1. **Ingest a PDF** — send to your Telegram bot:
   ```
   Download and index this PDF: https://arxiv.org/pdf/2401.02954
   ```
   (This is a real, publicly accessible AI research paper.)

   **Expected:** Agent confirms indexing with document ID, title, page count.

2. **List documents** — send:
   ```
   List my indexed documents.
   ```
   **Expected:** Shows the paper you just ingested.

3. **Search documents** — send:
   ```
   Search my documents for "transformer"
   ```
   **Expected:** Returns matching snippets with page numbers.

4. **Q&A on document** — send:
   ```
   What does document 1 say about the methodology used? Check pages 1-5.
   ```
   **Expected:** Agent loads relevant pages and answers your question.

5. **Test via web UI** — open `http://localhost:5173/documents`:
   - You should see the document listed
   - Try the search bar
   - Try uploading a local PDF

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Download fails | URL unreachable or too large | Try a different PDF URL |
| "PDF service is not configured" | PdfService not injected | This happens in smoke test mode — use full stack |
| Empty search results | Search term not in document | Try broader keywords |
| Extraction failed | Corrupted or scanned PDF | PyMuPDF can't extract from image-only PDFs |

---

## Test 6: Web UI

**What you're testing:** Browser-based interface, authentication, chat, and documents.

### Steps

1. **Open the web UI:** `http://localhost:5173`

   **Expected:** Redirected to login page (if `ADMIN_PASSWORD` is set).

2. **Log in** with your admin password.

   **Expected:** Dashboard showing system status (documents indexed, messages, events).

3. **Test chat** — go to `/chat`:
   - Type a message and press Enter
   - **Expected:** "thinking" status appears, then a streaming response from the agent

4. **Test chat history** — refresh the page:
   - **Expected:** Previous messages are still visible (loaded from database)

5. **Test documents** — go to `/documents`:
   - PDFs ingested via Telegram should appear here
   - Try "Download by URL" with a PDF link
   - Try uploading a local PDF

6. **Test logout** — go to `/settings`, click Logout:
   - **Expected:** Redirected to login page
   - Visiting `/chat` should redirect to login

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Blank page | Frontend not running | Run `npm --prefix frontend run dev` |
| Login fails | Wrong password | Check `ADMIN_PASSWORD` in `.env` |
| Chat shows "connecting..." | FastAPI not running | Start uvicorn on port 8000 |
| Chat shows "Agent encountered an error" | API key or database issue | Check FastAPI terminal for errors |
| Documents page empty | No documents ingested yet | Ingest one via Telegram or the download form |
| CORS error in console | Frontend/backend mismatch | Ensure FastAPI has CORS for `localhost:5173` |

---

## Test 7: n8n Integration

**What you're testing:** Agent can list and trigger n8n workflows.

### Prerequisites
- n8n running at the configured `N8N_BASE_URL`
- At least one webhook workflow active in n8n
- Workflow registered in `4-knowledge/n8n-workflows.md` in the context hub

### Steps

1. **List workflows** — send to your Telegram bot:
   ```
   What n8n workflows are available?
   ```
   **Expected:** Agent lists workflows from the registry.

2. **Trigger a workflow** — send:
   ```
   Run the example-hello workflow with message "testing from AIOS"
   ```
   **Expected:** Agent shows the workflow result.

3. **Test unknown workflow rejection** — send:
   ```
   Run the nonexistent-workflow
   ```
   **Expected:** Agent refuses and lists available workflows.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| "n8n is not configured" | Missing `N8N_BASE_URL` | Set it in `.env` |
| "Unknown workflow" | Not in registry | Add it to `4-knowledge/n8n-workflows.md` |
| Webhook timeout | n8n unreachable or workflow inactive | Check n8n is running, workflow is activated |
| Connection refused | Wrong IP/port | Verify `N8N_BASE_URL` — try `curl http://192.0.2.30:5678/healthz` |

### Skip conditions
If you don't have n8n set up yet, skip this test. The agent will respond "n8n is not configured" — this is normal and does not affect other functionality.

---

## Test 8: Model Routing

**What you're testing:** Task routing to different models, fallback behavior.

### Steps

1. **Check current routing config:**
   ```bash
   grep MODEL_ROUTE .env
   ```
   Defaults should show `claude:haiku` for summarize/pdf_qa/context_scan.

2. **Test Haiku routing** — the Gmail smoke test should now use Haiku:
   ```bash
   uv run python scripts/smoke_test.py --gmail
   ```
   Check the FastAPI terminal logs — you should see `claude-haiku` in the API calls (not Sonnet).

3. **Test Ollama routing** (if Ollama is available):
   ```bash
   # Verify Ollama is reachable:
   curl http://192.0.2.16:11434/api/tags

   # Update .env:
   # MODEL_ROUTE_SUMMARIZE=ollama:qwen3:8b
   # MODEL_ROUTE_CONTEXT_SCAN=ollama:qwen3:8b

   # Run Gmail test — should use Ollama:
   uv run python scripts/smoke_test.py --gmail
   ```

4. **Test fallback** — stop Ollama, then run the Gmail test again:
   ```bash
   # On the Ollama machine:
   systemctl stop ollama   # or kill the process

   # Run test — should fall back to Claude Haiku:
   uv run python scripts/smoke_test.py --gmail
   ```
   **Expected:** Works normally — logs show "falling back to Claude."

5. **Restart Ollama** after testing:
   ```bash
   systemctl start ollama
   ```

### Skip conditions
If you don't have Ollama running, steps 3-5 can be skipped. The default routing (`claude:haiku`) works without Ollama.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Still using Sonnet | Routing not configured | Set `MODEL_ROUTE_SUMMARIZE=claude:haiku` in `.env` |
| Ollama timeout | Model not pulled | Run `ollama pull qwen3:8b` on the Ollama machine |
| Fallback not working | Router caches health | Restart FastAPI after stopping Ollama |

---

## Test 9: Security Verification

**What you're testing:** Authentication, authorization, and injection protections.

### Steps

1. **Webhook signature validation:**
   ```bash
   # Should be rejected (no signature):
   curl -X POST http://localhost:8000/webhooks/test \
     -H "Content-Type: application/json" \
     -d '{"test": true}'
   ```
   **Expected:** `422` (missing X-Signature header)

2. **Telegram user allowlist:**
   - Have someone NOT in your allowlist message the bot
   - **Expected:** No response (message ignored)
   - Check FastAPI logs: "unauthorized user_id" warning

3. **Web UI auth gate:**
   ```bash
   # Should be rejected (no auth):
   curl http://localhost:8000/api/status
   ```
   **Expected:** `401` (if `ADMIN_PASSWORD` is set)

4. **Context hub write protection:**
   - Ask the agent: "Write to 0-identity/test.md in the context hub"
   - **Expected:** Agent refuses — read-only path

5. **Database query restriction** (if using database_query tool):
   - The tool only accepts SELECT queries
   - INSERT/UPDATE/DELETE/DROP are rejected at the application level
   - The `aios_readonly` PostgreSQL role provides database-level enforcement

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Webhook accepted without signature | `WEBHOOK_SECRET` not set | Set it in `.env` |
| Unauthorized users get responses | `TELEGRAM_ALLOWED_USER_IDS` empty | Set your user ID |
| API returns data without auth | `ADMIN_PASSWORD` not set | Set it in `.env`, restart FastAPI |

---

## Test 10: End-to-End Workflow

**What you're testing:** A realistic multi-step scenario combining multiple capabilities.

### Scenario

You receive an email about a research paper. AIOS summarizes it, you ask the agent to download the paper, and you save key findings to your context hub.

### Steps

1. Send yourself an email with a link to a PDF paper.

2. Wait for (or trigger) the Gmail summary:
   ```bash
   uv run python scripts/smoke_test.py --gmail
   ```

3. In Telegram, ask the agent to download the paper:
   ```
   Download and index the PDF at [URL from the email]
   ```

4. Ask a question about it:
   ```
   What are the main conclusions in document 1?
   ```

5. Save findings to the context hub:
   ```
   Save the key findings from this paper to my context hub under 2-areas/machine-learning/
   ```

6. Verify in GitHub — check that a new file appeared in the context hub repo.

7. Check the web UI dashboard — document count and message count should have increased.

### Success criteria
- Email summary arrived in Telegram
- PDF was downloaded and indexed
- Agent answered questions about the PDF
- Findings were saved to the context hub with a proper git commit
- Web UI reflects the updated state

---

## Test 11: Redis Sessions (Phase 9)

**What you're testing:** Sessions persist across FastAPI restarts and brute-force protection works.

### Steps

1. **Log in to the web UI** at `http://localhost:5173`

2. **Restart FastAPI** (or `bash scripts/start_aios.sh --stop && bash scripts/start_aios.sh --dvlp`)

3. **Refresh the browser** — you should **still be logged in** (session persists in Redis).

4. **Test brute-force protection:**
   Log out, then attempt 6 logins with wrong passwords:
   ```bash
   for i in $(seq 1 6); do
     curl -s -X POST http://localhost:8000/api/auth/login \
       -H 'Content-Type: application/json' \
       -d '{"password":"wrong"}' | python3 -c "import sys,json; print(json.load(sys.stdin))"
   done
   ```
   **Expected:** First 5 return `401`, 6th returns `429 Too Many Requests`.

5. **Wait 15 minutes** (or clear the Redis key):
   ```bash
   redis-cli DEL aios:login_attempt:127.0.0.1
   ```
   Then log in with the correct password — it should succeed.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Session lost on restart | Redis not running | Check `docker compose ps` |
| No 429 after 5 attempts | Redis not connected | Check `REDIS_PASSWORD` in `.env` |

---

## Test 12: Prometheus Metrics (Phase 14)

**What you're testing:** Metrics endpoint returns Prometheus-formatted data.

### Steps

1. **Check metrics endpoint:**
   ```bash
   curl http://localhost:8000/metrics | head -20
   ```
   **Expected:** Prometheus text format with `aios_` prefixed metrics.

2. **Generate some traffic:**
   ```bash
   curl http://localhost:8000/health
   curl http://localhost:8000/ready
   ```

3. **Verify request metrics appear:**
   ```bash
   curl -s http://localhost:8000/metrics | grep aios_http_requests_total
   ```
   **Expected:** Lines showing request counts for `/health` and `/ready` paths.

4. **Verify agent metrics are registered:**
   ```bash
   curl -s http://localhost:8000/metrics | grep aios_agent
   ```
   **Expected:** `aios_agent_calls_total`, `aios_agent_errors_total`, `aios_agent_duration_seconds` metrics.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `/metrics` returns 401 | Auth middleware blocking | `/metrics` should be in PUBLIC_PATHS — restart FastAPI |
| No `aios_` metrics | Metrics module not loaded | Check for import errors in FastAPI startup logs |

---

## Test 13: Structured Logging (Phase 14)

**What you're testing:** JSON logging in production mode, human-readable in development.

### Steps

1. **Check current log format** in FastAPI logs:
   - If `AIOS_ENV=development`: logs should be human-readable (`2026-04-02 [INFO] aios.api.app: ...`)
   - If `AIOS_ENV=production` or `AIOS_ENV=test`: logs should be JSON (`{"timestamp": "...", "level": "INFO", ...}`)

2. **Temporarily switch to production mode:**
   Set `AIOS_ENV=production` in `.env`, restart FastAPI, and check logs.

3. **Verify JSON output** — each log line should be parseable JSON:
   ```bash
   tail -1 tmp/logs/fastapi.log | python3 -m json.tool
   ```
   **Expected:** Valid JSON with `timestamp`, `level`, `logger`, and `message` fields.

4. **Switch back** to `AIOS_ENV=development` and restart.

---

## Test 14: Context Hub Browser (Phase 12)

**What you're testing:** Web UI context hub page navigates folders and displays content.

### Steps

1. **Open context hub page** at `http://localhost:5173/context`

2. **Verify folder listing** — you should see the hub's top-level directories (`0-identity/`, `1-inbox/`, `2-areas/`, etc.)

3. **Click "Scan Areas"** — the right panel should show L0 abstracts for all areas.

4. **Click a directory** (e.g., `2-areas/`) — the folder tree should update with subfolders.

5. **Click "Overview"** while in a subfolder — the right panel should show the L1 overview.

6. **Click a `.md` file** — the right panel should show the full file content (L2).

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| "Context hub not configured" | Missing `CONTEXT_HUB_REPO_URL` | Set it in `.env`, restart FastAPI |
| Empty folder listing | Clone failed | Check `data/context-hub/` exists, verify SSH key |
| 503 error | App startup didn't initialize hub | Check FastAPI startup logs for context hub errors |

---

## Test 15: Settings Page (Phase 12)

**What you're testing:** Settings page displays model routing and integration status.

### Steps

1. **Open settings** at `http://localhost:5173/settings`

2. **Verify model routing table** — should show all 6 task types with their configured models.

3. **Verify integration status** — badges should show:
   - Context Hub: Connected (if configured)
   - Ollama: Connected/Not configured
   - n8n: Connected/Not configured

4. **Verify environment** — should show current `AIOS_ENV` value.

5. **Test logout** — click "Log out" and verify redirect to login page.

---

## Test 16: Docker Deployment (Phase 10)

**What you're testing:** Full stack runs via Docker Compose.

**Note:** This test requires stopping any locally running services first.

### Steps

1. **Stop local services:**
   ```bash
   bash scripts/start_aios.sh --stop
   ```

2. **Build and start production stack:**
   ```bash
   bash scripts/start_aios.sh --prod
   ```
   **Expected:** All services start (postgres, redis, app, celery-worker, celery-beat).
   Note: Caddy is optional — add `--caddy` flag if using Caddy instead of Tailscale Funnel.

3. **Check service health:**
   ```bash
   docker compose ps
   ```
   **Expected:** All containers show "Up" or "healthy". Pay attention to `aios-celery-worker` specifically — Beat enqueues tasks regardless, but without a running worker nothing actually fires.

4. **Verify the worker can reach GitHub via the deploy key:**
   ```bash
   docker exec aios-celery-worker \
     ssh -T -o StrictHostKeyChecking=accept-new git@github.com
   ```
   **Expected:** `Hi <org>/aios-context! You've successfully authenticated, but GitHub does not provide shell access.` (exit code 1 from SSH itself is normal here.)

5. **Verify scheduled tasks are registered in the running image:**
   ```bash
   docker exec aios-celery-worker \
     uv run celery -A aios.worker.celery_app:app inspect registered \
     | grep -E "homelab|sync_hub|sync_notion|google_drive|briefing"
   ```
   **Expected:** All five task names listed. If any are missing, the image was built before that feature landed — rebuild celery-worker and celery-beat.

6. **Verify API:**
   ```bash
   curl http://localhost:8000/health
   ```
   **Expected:** `{"status":"ok"}`

7. **Verify metrics:**
   ```bash
   curl http://localhost:8000/metrics | head -5
   ```

8. **Stop production stack:**
   ```bash
   bash scripts/start_aios.sh --stop
   ```

### Skip conditions
If you don't have Docker configured for the full stack yet, skip this test. Development mode (`bash scripts/start_aios.sh --dvlp`) is the primary workflow.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Build fails on frontend | Missing `package-lock.json` | Run `npm --prefix frontend install` first |
| App can't connect to DB | `POSTGRES_HOST` wrong | Don't override in `.env` — docker-compose sets it |
| Caddy 502 error | App not ready | Wait 30 seconds, check `docker compose logs app` |
| Caddy port 443 conflict | Tailscale Funnel using 443 | Use `--prod` without `--caddy` (Funnel handles HTTPS) |
| `cannot run ssh` in worker | `openssh-client` or deploy key missing in image | Ensure `credentials/aios-context-deploy` exists, then `docker compose build celery-worker && docker compose up -d celery-worker` |
| `Received unregistered task of type 'aios.worker.tasks.X'` | Worker/beat image pre-dates the new task | `docker compose build celery-worker celery-beat && docker compose up -d celery-worker celery-beat` |
| Beat schedules tasks but nothing executes | `aios-celery-worker` is exited (`docker compose ps -a`) | `docker compose up -d celery-worker` — `restart: unless-stopped` won't auto-start a manually stopped container |

---

## Test 17: Article Ingestion Pipeline (Phase 15)

**What you're testing:** Article download, summarization, categorization, hub publishing, and web UI.

### Steps

1. **Check pipeline status:**
   ```bash
   uv run python scripts/ingest_medium.py status
   ```
   **Expected:** Shows totals for download, summarization, and sync stages.

2. **Test single URL ingest via web UI:**
   - Open `http://localhost:5173/articles`
   - Expand "Ingest new articles"
   - Paste a Medium article URL
   - Click "Ingest URLs"
   **Expected:** Confirmation showing 1 URL queued for download.

3. **Test article search:**
   - Type "Python" in the search bar
   - **Expected:** Articles with "Python" in the title/header appear.

4. **Test tag filtering:**
   - Click a tag chip (e.g., "programming")
   - **Expected:** List filters to only that category.

5. **Test article detail view:**
   - Click an article
   - **Expected:** Summary card with Type/Solves/Takeaway, source link, and expandable full content.

6. **Test dashboard pipeline cards:**
   - Go to `http://localhost:5173/` (Dashboard)
   - **Expected:** "Article Pipeline" section shows total, downloaded, summarized, synced counts.

7. **Run context hub validation:**
   ```bash
   uv run python scripts/test_context_hub.py
   ```
   **Expected:** 18/19 passing.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| No articles in UI | Database empty | Run `uv run python scripts/ingest_medium.py status` to check |
| Search returns empty | Articles not summarized | Run `uv run python scripts/ingest_medium.py summarize` |
| Ingest returns 503 | Database not available | Check PostgreSQL is running |
| cf_clearance expired | Cookie timeout | Re-export from browser, update `.env` |

---

## Test 18: Celery Beat Article Tasks (Phase 16)

**What you're testing:** Automated summarization and hub sync via Celery Beat.

### Steps

1. **Verify Beat schedule includes article tasks:**
   Check Celery Beat logs for:
   ```
   articles-summarize: aios.worker.tasks.articles.summarize_pending
   articles-sync-hub: aios.worker.tasks.articles.sync_hub
   articles-download: aios.worker.tasks.articles.download_pending
   ```

2. **Trigger summarization manually** (optional):
   ```bash
   uv run celery -A aios.worker.celery_app:app call \
     aios.worker.tasks.articles.summarize_pending
   ```
   **Expected:** Task completes, check `ingest_medium.py status` for updated counts.

### Skip conditions
If no articles are pending summarization or download, these tasks will complete instantly with `summarized: 0` — this is correct behavior.

---

## Test 19: Notion Live Sync (Phase 17)

**What you're testing:** Automatic Notion database sync into the article pipeline.

### Prerequisites
- `NOTION_API_KEY` and `NOTION_DATABASE_ID` set in `.env`
- Integration connected to the database in Notion (database page → `...` → Connections)

### Steps

1. **Trigger manual sync:**
   ```bash
   uv run celery -A aios.worker.celery_app:app call \
     aios.worker.tasks.notion.sync_notion_pages
   ```

2. **Check results:**
   ```bash
   curl http://localhost:8000/api/articles/status
   ```
   **Expected:** Notion articles appear in totals.

3. **Verify in web UI:**
   Open `http://localhost:5173/articles` — filter by source or search for a Notion page title.

4. **Test idempotency:** Run the sync again.
   **Expected:** Pages with unchanged content show as "unchanged" (content hash comparison).

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `NOTION_API_KEY not set` | Missing env var | Set in `.env` |
| `Could not find database` | Integration not connected | Add integration in Notion database settings |
| All pages "failed" | Rate limited | Wait 1 minute, retry — rate limiting handles this |

---

## Test 20: Daily Briefing (Phase 17)

**What you're testing:** Automated daily summary via Telegram.

### Steps

1. **Trigger manual briefing:**
   ```bash
   uv run celery -A aios.worker.celery_app:app call \
     aios.worker.tasks.briefing.send_daily_briefing
   ```

2. **Check Telegram:** You should receive a briefing message with article stats, email count, chat activity.

3. **Check API:**
   ```bash
   curl http://localhost:8000/api/briefings
   ```
   **Expected:** JSON with the stored briefing.

4. **Test idempotency:** Trigger again.
   **Expected:** Returns `"skipped": true` — same period already has a briefing.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| No Telegram message | Missing bot token or user IDs | Check `.env` |
| Briefing shows all zeros | No activity in the 24h period | Normal if system was idle |

---

## Test 21: n8n Webhook Receiver (Phase 17)

**What you're testing:** External systems can send article URLs to AIOS via HMAC-authenticated webhook.

### Prerequisites
- `N8N_WEBHOOK_SECRET` set in `.env`

### Steps

1. **Test with curl:**
   ```bash
   SECRET="your-n8n-webhook-secret"
   BODY='{"type":"ingest","urls":["https://example.com/test-article"]}'
   SIG="sha256=$(echo -n "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | awk '{print $2}')"
   curl -s -X POST http://localhost:8000/webhooks/n8n \
     -H "Content-Type: application/json" \
     -H "X-Signature: $SIG" \
     -d "$BODY"
   ```
   **Expected:** `{"status":"accepted","registered":1,"duplicates":0}`

2. **Verify invalid signature rejected:**
   ```bash
   curl -s -X POST http://localhost:8000/webhooks/n8n \
     -H "Content-Type: application/json" \
     -H "X-Signature: sha256=invalid" \
     -d '{"type":"ingest","urls":["https://example.com"]}'
   ```
   **Expected:** `403 Invalid signature`

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `503 n8n webhook not configured` | Missing `N8N_WEBHOOK_SECRET` | Set in `.env` |
| `400 Unsupported payload type` | Wrong `type` field | Only `"ingest"` is accepted |

---

## Test 22: Article Search Enhancement (Phase 17)

**What you're testing:** Search now matches abstract fields (Type/Solves/Takeaway), not just title/header.

### Steps

1. **Search via web UI:**
   Open `http://localhost:5173/articles`, search for a topic that appears in abstracts but not titles.

2. **Dashboard quick search:**
   Open `http://localhost:5173/`, use the search box at the top.

3. **Search with source filter:**
   `curl "http://localhost:8000/api/articles/search?q=python&source=notion"`
   **Expected:** Only Notion-sourced articles returned.

---

## Test 23: Google Drive PDF Sync (Phase 18)

**What you're testing:** PDF files from Google Drive are synced into the article pipeline with dedup and dual storage.

### Prerequisites
- Google Drive API enabled in Google Cloud Console
- OAuth re-authorized with Drive scope (`credentials/token.json` includes Drive)
- `GOOGLE_DRIVE_FOLDER_ID` set in `.env`
- At least one PDF in the configured Drive folder

### Steps

1. **Trigger manual sync:**
   ```bash
   set -a && source .env && set +a
   uv run celery -A aios.worker.celery_app:app call \
     aios.worker.tasks.google_drive.sync_google_drive
   ```

2. **Check worker log:**
   ```bash
   tail -20 tmp/logs/celery-worker.log
   ```
   **Expected:** `sync complete: {'created': N, 'updated': 0, 'unchanged': 0, 'failed': 0, ...}`

3. **Verify articles exist:**
   ```bash
   curl "http://localhost:8000/api/articles?source=google_drive"
   ```
   **Expected:** JSON array with articles sourced from Google Drive.

4. **Test idempotency:** Run the sync again.
   **Expected:** All files show as "unchanged" (MD5 checksum matches).

5. **Verify dual storage:**
   - Articles appear in `http://localhost:5173/articles`
   - Documents appear in `http://localhost:5173/documents`

6. **Test downstream processing:** Wait for Beat tasks (or trigger manually):
   ```bash
   uv run celery -A aios.worker.celery_app:app call \
     aios.worker.tasks.articles.summarize_pending
   ```
   **Expected:** Drive PDFs get summarized like any other article.

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `accessNotConfigured` | Drive API not enabled | Enable at console.cloud.google.com |
| `GOOGLE_DRIVE_FOLDER_ID(S) not set` | Missing env var | Set in `.env` |
| `invalid byte sequence for encoding "UTF8"` | Null bytes in PDF text | Fixed in code — update and restart worker |
| Empty text warning | Scanned PDF (images only) | Normal — article created but may not summarize well |
| `insufficient scopes` | Token missing Drive scope | Delete `token.json`, re-authorize |

---

## Test Summary Checklist

| # | Test | Status |
|---|------|--------|
| 1 | Infrastructure health | [ ] Pass / [ ] Fail |
| 2 | Gmail → Claude → Telegram | [ ] Pass / [ ] Fail |
| 3 | Telegram → Agent → Reply | [ ] Pass / [ ] Fail |
| 4 | Context hub (read/write) | [ ] Pass / [ ] Fail |
| 5 | PDF tools (ingest/search/Q&A) | [ ] Pass / [ ] Fail |
| 6 | Web UI (login/chat/docs) | [ ] Pass / [ ] Fail |
| 7 | n8n integration | [ ] Pass / [ ] Fail / [ ] Skipped |
| 8 | Model routing | [ ] Pass / [ ] Fail |
| 9 | Security verification | [ ] Pass / [ ] Fail |
| 10 | End-to-end workflow | [ ] Pass / [ ] Fail |
| 11 | Redis sessions + brute-force | [ ] Pass / [ ] Fail |
| 12 | Prometheus metrics | [ ] Pass / [ ] Fail |
| 13 | Structured logging | [ ] Pass / [ ] Fail |
| 14 | Context hub browser (UI) | [ ] Pass / [ ] Fail |
| 15 | Settings page (UI) | [ ] Pass / [ ] Fail |
| 16 | Docker deployment | [ ] Pass / [ ] Fail / [ ] Skipped |
| 17 | Article ingestion pipeline | [ ] Pass / [ ] Fail |
| 18 | Celery Beat article tasks | [ ] Pass / [ ] Fail |
| 19 | Notion live sync | [ ] Pass / [ ] Fail |
| 20 | Daily briefing | [ ] Pass / [ ] Fail |
| 21 | n8n webhook receiver | [ ] Pass / [ ] Fail / [ ] Skipped |
| 22 | Article search enhancement | [ ] Pass / [ ] Fail |
| 23 | Google Drive PDF sync | [ ] Pass / [ ] Fail |

**All tests passing = AIOS is fully operational.**
