 Here is Claude's plan:                                                                                                                   
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
 AIOS Development Status & Next Implementation Phases                                                                                     
                                            
 Context                             

 AIOS is a three-layer personal agentic AI system. User acceptance testing (Tests 1-10) was completed on 2026-03-31 with all functional
 tests passing. During testing, several integration bugs were discovered and fixed but not yet committed. The project is transitioning
 from "feature complete in code" to "production hardened and deployed."

 ---
 Current Status: V2 Phases 0-8 Code Complete

 ┌──────────┬───────────────────────────────────────────────────┬────────────┐
 │  Phase   │                       Scope                       │   Status   │
 ├──────────┼───────────────────────────────────────────────────┼────────────┤
 │ 0        │ Foundation (config, DB, Docker)                   │ Done       │
 ├──────────┼───────────────────────────────────────────────────┼────────────┤
 │ 1        │ Infrastructure (FastAPI, Celery, Caddy, webhooks) │ Done       │
 ├──────────┼───────────────────────────────────────────────────┼────────────┤
 │ 2        │ Gmail → Claude → Telegram pipeline                │ Done       │
 ├──────────┼───────────────────────────────────────────────────┼────────────┤
 │ 3        │ AI agents (Sonnet chat + Opus task, $5 cap)       │ Done       │
 ├──────────┼───────────────────────────────────────────────────┼────────────┤
 │ 4        │ Context hub (tiered loading, read/write)          │ Done       │
 ├──────────┼───────────────────────────────────────────────────┼────────────┤
 │ 5        │ PDF tools (download, extract, search, Q&A)        │ Done       │
 ├──────────┼───────────────────────────────────────────────────┼────────────┤
 │ 6        │ Web UI (SvelteKit, chat, documents, auth)         │ Done (95%) │
 ├──────────┼───────────────────────────────────────────────────┼────────────┤
 │ 7        │ n8n workflow integration                          │ Done (95%) │
 ├──────────┼───────────────────────────────────────────────────┼────────────┤
 │ 8        │ Model router + Ollama support                     │ Done (95%) │
 ├──────────┼───────────────────────────────────────────────────┼────────────┤
 │ Security │ Prompt injection audit + hardening                │ Done       │
 └──────────┴───────────────────────────────────────────────────┴────────────┘

 Uncommitted Fixes from UAT (14 files changed)

 These bugs were found and fixed during testing but need to be committed:

 1. ChatDeps wiring gap — context_hub, context_loader, and pdf_service were not passed to ChatDeps in three places:
   - src/aios/api/routes/telegram.py — Telegram webhook
   - src/aios/api/routes/chat.py — WebSocket chat
   - scripts/smoke_test.py — Smoke test
 2. WebSocket auth handshake — Frontend never sent auth token on connect; server closed connection immediately:
   - frontend/src/routes/chat/+page.svelte — Added auth message on connect, handle auth_ok/response/error types
   - frontend/src/lib/stores/auth.ts — Store token from login
   - frontend/src/routes/login/+page.svelte — Persist token on login
   - frontend/src/lib/api.ts — Return token from checkAuth
   - src/aios/api/routes/auth.py — Return token in /api/auth/check response
 3. Database migrations missing — No Alembic migration files existed; tables were never created:
   - Generated alembic/versions/91d7705f891f_initial_schema.py
   - Added psycopg2-binary dependency for sync Alembic driver
 4. Minor fixes — src/aios/api/auth.py, src/aios/api/routes/health.py, src/aios/api/routes/documents.py, tests/test_n8n.py

 ---
 What Remains at 95%

 These are coded but have minor gaps found during testing:

 ┌─────────────────────────────────────────────────────────┬───────────────────────────────────────────────────────────┬───────────┐
 │                           Gap                           │                           Where                           │  Effort   │
 ├─────────────────────────────────────────────────────────┼───────────────────────────────────────────────────────────┼───────────┤
 │ Context hub browser UI is a placeholder                 │ frontend/src/routes/context/+page.svelte                  │ 4-6 hours │
 ├─────────────────────────────────────────────────────────┼───────────────────────────────────────────────────────────┼───────────┤
 │ Model router not wired into agent model selection       │ chat_agent.py:83, task_agent.py:33 hardcode Claude models │ 2-3 hours │
 ├─────────────────────────────────────────────────────────┼───────────────────────────────────────────────────────────┼───────────┤
 │ n8n workflow registry loaded from code, not context hub │ src/aios/agents/tools/n8n_trigger.py                      │ 2-3 hours │
 ├─────────────────────────────────────────────────────────┼───────────────────────────────────────────────────────────┼───────────┤
 │ Frontend dashboard is basic (no charts/activity feed)   │ frontend/src/routes/+page.svelte                          │ 4-6 hours │
 ├─────────────────────────────────────────────────────────┼───────────────────────────────────────────────────────────┼───────────┤
 │ Settings page only has logout (no config editing)       │ frontend/src/routes/settings/+page.svelte                 │ 3-4 hours │
 └─────────────────────────────────────────────────────────┴───────────────────────────────────────────────────────────┴───────────┘

 ---
 Next Implementation Phases

 Phase 9: Stabilize & Ship (Immediate Priority)

 Goal: Commit UAT fixes, add CI/CD, prepare for production deployment.

 1. Commit all UAT fixes (the 14 uncommitted files above)
 2. CI/CD via GitHub Actions:
   - .github/workflows/ci.yml — On PR: ruff format --check, ruff check, pyright, pytest
   - .github/workflows/deploy.yml — On merge to main: Docker rebuild + deploy to Proxmox VM
 3. Containerize the application:
   - Dockerfile for FastAPI + Celery (single image, different entrypoints)
   - Add frontend build stage to Docker or serve via Caddy
   - Update docker-compose.yml to include app + frontend containers
 4. Production hardening:
   - Verify Caddy HTTPS with real domain or Tailscale certs
   - Test start_aios.sh as a systemd service for auto-restart
   - Validate .env permissions (600) and secret rotation process
 5. Register Telegram webhook so the bot receives messages continuously (not just during smoke tests)

 Key files to create/modify:
 - .github/workflows/ci.yml (new)
 - .github/workflows/deploy.yml (new)
 - Dockerfile (new)
 - docker-compose.yml (modify — add app/frontend services)
 - scripts/register_telegram_webhook.sh (new)

 Phase 10: Frontend Completion

 Goal: Fill the remaining UI gaps from Phase 6.

 1. Context hub browser — Folder tree navigation, L0/L1/L2 viewing, markdown rendering
   - Add REST endpoints: GET /api/context/list?path=, GET /api/context/read?path=&depth=
   - Implement Svelte components for tree view and file viewer
 2. Dashboard enhancements — Recent activity feed, budget usage chart, email summary history
 3. Settings page — Edit Telegram allowlist, view/change model routing, budget limits display
 4. PDF preview — Render extracted text with page navigation instead of plain text
 5. Toast notifications — Error/success feedback on async operations

 Key files to modify:
 - frontend/src/routes/context/+page.svelte
 - frontend/src/routes/+page.svelte (dashboard)
 - frontend/src/routes/settings/+page.svelte
 - src/aios/api/routes/context.py (new REST endpoints)

 Phase 11: Model Router Integration

 Goal: Wire the existing ModelRouter into agent model selection so .env changes actually switch models.

 1. Chat agent — Replace hardcoded claude-sonnet-4-20250514 with router-selected model
 2. Task agent — Replace hardcoded claude-opus-4-20250514 with router-selected model
 3. Gmail workflow — Route summarization through ModelRouter instead of direct Claude call
 4. Complexity detection — Simple heuristic (message length + keyword matching) to choose CHAT_SIMPLE vs CHAT_COMPLEX

 Key files to modify:
 - src/aios/agents/chat_agent.py
 - src/aios/agents/task_agent.py
 - src/aios/workflows/gmail_workflow.py
 - src/aios/services/claude.py

 Phase 12: Production Monitoring

 Goal: Observability for a deployed system.

 1. Structured JSON logging — Replace Python logging format with JSON for machine parsing
 2. Prometheus metrics — Request latency, agent call count, budget usage, Ollama fallback rate
 3. Health dashboard — Grafana board (or simple custom page) showing system health over time
 4. Alert integration — Telegram notification on agent errors, budget threshold, service degradation

 Future (Summer 2026 — When GPU Hardware Arrives)

 - Pull 32B-70B Ollama models to DGX Spark or Apple Studio
 - Activate ModelRouter for local task routing (Phase 11 makes this a .env change)
 - Tune task-type routing based on quality observations
 - Expand context hub areas with real content

 ---
 Verification

 After Phase 9 (commit + CI/CD):
 - GitHub Actions pass on push
 - bash scripts/start_aios.sh starts all services cleanly
 - Re-run Tests 1-10 from planning_docs/user_guides/user_test_plan.md
 - Telegram bot receives messages without running smoke test (webhook registered)

 After Phase 10 (frontend):
 - Context hub browser navigates folders and displays markdown
 - Dashboard shows recent activity
 - Settings page displays current configuration

 After Phase 11 (model router):
 - Change MODEL_ROUTE_SUMMARIZE=claude:haiku in .env, restart, verify Gmail uses Haiku
 - Change MODEL_ROUTE_CHAT_SIMPLE=ollama:qwen3:8b, verify chat routes to Ollama
 - Stop Ollama, verify fallback to Claude