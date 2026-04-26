  ---
  Critical Issues (Fix Before Phase 9)

  Budget enforcement is decorative. budget.py checks budget once before agent.run() and records
   usage once after. During multi-turn tool calls, the $5 cap is never enforced mid-run.
  Registering the Telegram webhook in Phase 9 opens this to real spend with no guard.
  (task_agent.py:231)

  ModelRouter._call_claude is synchronous inside async. model_router.py:319 calls the sync
  Anthropic SDK from an async def method, blocking the event loop under uvicorn. This will
  degrade all concurrent WebSocket/HTTP requests in production.

  In-memory sessions have no expiry and no persistence. auth.py:25 uses a process-local dict.
  Multi-worker deployments get separate session stores. Any restart wipes all sessions. The
  plan never addresses session persistence.

  CORS hardcoded to localhost:5173. app.py:69 will reject all browser requests once the
  frontend is served by Caddy in production.

  POSTGRES_HOST defaults to localhost. Inside Docker, the container's localhost != the host
  machine. Without POSTGRES_HOST=postgres in the Docker .env, the app can't reach the database.

  High-Severity Architectural Risks

  - Telegram webhook creates a new ContextHub per request (telegram.py:74-76), triggering git
  pull on every call. Concurrent Telegram messages will race on the same git repo with no
  locking.
  - Context hub write rate limit is per-instance, not per-repo (hub.py:47). Fresh ContextHub
  objects get a fresh timestamp list, making the 20-writes/hour cap ineffective.
  - alembic.ini may be missing and no alembic upgrade head step is listed in Phase 9
  deployment.
  - celerybeat-schedule is not persisted across container restarts -- Beat will re-fire all
  schedules immediately on restart.

  Security Gaps

  - Auth cookie missing secure=True flag (routes/auth.py:51)
  - No brute-force protection on /api/auth/login
  - /api/auth/ prefix allowlist means any future route under that prefix is accidentally public
  - n8n webhook_path is unsanitized free-form string

  Missing Steps the Plan Omits

  1. No Alembic migration run step in Phase 9 deployment procedure
  2. No rollback plan if Docker deployment fails
  3. Gmail OAuth will break in a container -- run_local_server() needs a browser, which doesn't
   exist in Docker. No automated recovery if the refresh token expires.
  4. n8n is not in docker-compose.yml -- unreachable after containerization
  5. No alembic stamp head strategy for databases created outside Alembic

  Estimate Concerns

  The "95% complete" phases are likely closer to 50% -- the remaining gaps are integration work
   (the hard part). The 2-3 hour estimate for Phase 11 doesn't account for the sync/async
  mismatch in ModelRouter that must be fixed first.

  Severity Summary

  ┌────────────────────────────────────────────┬──────────┐
  │                   Issue                    │ Severity │
  ├────────────────────────────────────────────┼──────────┤
  │ Budget enforcement doesn't work mid-run    │ Critical │
  ├────────────────────────────────────────────┼──────────┤
  │ _call_claude sync in async context         │ High     │
  ├────────────────────────────────────────────┼──────────┤
  │ ContextHub per-request with no git locking │ High     │
  ├────────────────────────────────────────────┼──────────┤
  │ In-memory sessions, no persistence         │ High     │
  ├────────────────────────────────────────────┼──────────┤
  │ CORS hardcoded to localhost                │ High     │
  ├────────────────────────────────────────────┼──────────┤
  │ POSTGRES_HOST inside Docker                │ High     │
  ├────────────────────────────────────────────┼──────────┤
  │ Alembic .ini / migration run step missing  │ High     │
  ├────────────────────────────────────────────┼──────────┤
  │ Write rate limit per-instance              │ Medium   │
  ├────────────────────────────────────────────┼──────────┤
  │ celerybeat-schedule not persisted          │ Medium   │
  ├────────────────────────────────────────────┼──────────┤
  │ Gmail OAuth in container                   │ Medium   │
  └────────────────────────────────────────────┴──────────┘