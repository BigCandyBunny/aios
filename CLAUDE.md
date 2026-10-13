@~/.claude/house/python.md        uv-only, ruff/pyright/pytest, style, the silent-success bug class
@~/.claude/house/git.md           commit format, never mention AI, README sync
@~/.claude/house/verification.md  evidence before assertions
@~/.claude/house/typescript.md    the SvelteKit frontend under frontend/
@~/.claude/house/sdd.md           sprint specs under specs/ -- the log rule the commit guard enforces
@~/.claude/house/enforcement.md   the hooks behind .claude/guard.toml
@~/.claude/house/ci.md            the gate contract

# aios

## 1. What this repo is

An agentic AI system that processes tasks via internet interactions, in three layers. `aios.md`
holds the full design document; `planning_docs/aios_plan_V2.md` holds the roadmap.

- **Layer 1 — Scheduled workflows.** Caddy reverse proxy, FastAPI webhook handler, async Celery
  workers, workflow engine (Event → Nodes → Result). Celery Beat for schedules, Redis (incl. RQ)
  for brokering, PostgreSQL for persistence.
- **Layer 2 — Trigger-based agents.** Layer 1's infrastructure with an agent (Pydantic AI / Claude
  Agent SDK) in the pipeline. A lightweight chat agent delegates to a task agent under a $5 budget
  cap. CI/CD via GitHub Actions with Docker auto-deploy.
- **Layer 3 — GitHub context hub.** Markdown knowledge store with tiered loading (L0 `.abstract.md`
  scan line, L1 `.overview.md` summaries, L2 full files) over a numbered folder convention:
  `0-identity/`, `1-inbox/`, `2-areas/`, `3-projects/`, `4-knowledge/`, `5-archive/`.

"Done" here means the tests are green **and** the change survives a real run — several subsystems
(voice, caching, ingestion) can pass their tests while behaving wrongly in production.

## 2. Layout and commands

Code in `src/aios/`, tests in `tests/` mirroring it, SvelteKit frontend in `frontend/`.

```bash
uv sync                                      # install
uv run --frozen pytest                       # 396 tests, 37 files
uv run --frozen pytest tests/path.py::test_x # one test
uv run --frozen ruff format . && uv run --frozen ruff check . --fix
uv run --frozen pyright
bash scripts/start_aios.sh                   # all services, one terminal
docker compose up -d --build                 # production
```

Python 3.13+. Tests need Redis on `localhost:6379` — `docker compose up -d` starts it. Async tests
use **`anyio` fixtures, not `asyncio`**.

Stack: FastAPI, Celery, Redis, PostgreSQL, Pydantic · Docker Compose (postgres, redis, app,
celery-worker, celery-beat, caddy) · Caddy for HTTPS, rate limiting and static serving · SvelteKit +
TypeScript (adapter-static, SPA mode) · agent identity from `SOUL.md` / `TASK.md` · GitHub Actions
(`.github/workflows/ci.yml`, `deploy.yml`).

## 3. Security — untrusted input reaches LLM prompts

This is the repo's defining constraint, not a checklist. Emails, Telegram messages and web content
flow into prompts, so prompt injection is a live threat and every one of these is load-bearing.
Per-phase requirements: `planning_docs/aios_plan_V1.md`; full analysis:
`planning_docs/prompt_injection_audit.md`.

- Untrusted data reaching an agent is wrapped in XML delimiters (`<search-results>`, `<user-task>`)
  with explicit warnings; system prompts instruct refusal of override attempts from tool output.
- Conversation history uses structured pydantic-ai `ModelMessage` objects — **never** string
  concatenation.
- Webhooks validate signatures (HMAC-SHA256, or the Telegram secret token).
- Agent database access goes through the read-only `aios_readonly` role.
- A Telegram allowlist is checked before any agent interaction or API spend.
- Task-agent budget is enforced **mid-run** via pydantic-ai `UsageLimits`, not only before/after.
- OAuth tokens encrypted at rest when `TOKEN_ENCRYPTION_KEY` is set.
- Sessions live in Redis with a TTL — they survive restarts and support multiple workers.
- Auth: `secure=True` cookies when `AIOS_ENV != "development"`; 5 login attempts per IP then a
  15-minute Redis lockout; middleware matches public routes **exactly** (no prefix wildcard on
  `/api/auth/`).
- ContextHub is a singleton behind an `asyncio.Lock`, so concurrent requests cannot race on git.

## 4. Status

Phases 0–18 complete: core infrastructure and agents, critical fixes (budget, async ModelRouter,
Redis sessions, auth hardening), containerization, CI/CD, frontend, model router, production
monitoring, article ingestion (Medium + Notion → PostgreSQL → Ollama → context hub), articles UI
and Beat sync, Notion live sync and n8n receiver, Google Drive PDF sync (3-layer dedup, dual
storage). UAT 1–10 passed 2026-03-31; context hub validation 18/19.

**Email cadence.** `gmail-check` ingests unread mail every `GMAIL_CHECK_INTERVAL_SECONDS` into
`processed_emails`, de-duplicated, and sends **no** per-cycle Telegram message. Email surfaces once
a day in the briefing at `DAILY_BRIEFING_HOUR` (UTC).

## 5. Deviations from the house rules

None.
