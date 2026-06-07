
# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

AIOS is an agentic AI system with a three-layer architecture for processing tasks via internet interactions. See `aios.md` for the full design document.

- **Layer 1 — Scheduled Workflows:** Caddy reverse proxy, FastAPI webhook handler, Celery workers (async), workflow engine (Event -> Nodes -> Result). Celery Beat for scheduled tasks, Redis (including RQ) for message brokering, PostgreSQL for persistence.
- **Layer 2 — Trigger-based AI Agents:** Same infrastructure as Layer 1 but with an AI agent (Pydantic AI / Claude Code SDK) in the processing pipeline. Chat agent (Sonnet, lightweight) delegates to task agent (Opus, $5 budget cap). CI/CD via GitHub Actions with Docker auto-deploy.
- **Layer 3 — GitHub Context Hub:** Markdown-based knowledge store with tiered context loading (L0: `.abstract.md` scan line, L1: `.overview.md` summaries, L2: full files). Numbered folder convention: `0-identity/`, `1-inbox/`, `2-areas/`, `3-projects/`, `4-knowledge/`, `5-archive/`.

## Tech Stack

- Python 3.13+, FastAPI, Celery, Redis, PostgreSQL, Pydantic
- Docker Compose for all services (postgres, redis, app, celery-worker, celery-beat, caddy)
- Caddy as reverse proxy (HTTPS, rate limiting, static frontend serving)
- SvelteKit + TypeScript frontend (adapter-static, SPA mode)
- Agent identity loaded from markdown files (`SOUL.md`, `TASK.md`)
- GitHub Actions CI/CD (`.github/workflows/ci.yml`, `.github/workflows/deploy.yml`)

## Build & Run Commands

```bash
uv sync                        # install dependencies
uv run ruff format .           # format
uv run ruff check . --fix      # lint
uv run pyright                 # type check
uv run pytest                  # run all tests
uv run pytest tests/path.py::test_name  # single test
bash scripts/start_aios.sh    # start all services (single terminal)
docker compose up -d --build   # production deployment
```

Tests require Redis running on localhost:6379 (started by `make up` or `docker compose up -d`).

## Security

This project handles untrusted external input (emails, Telegram messages, web content) that flows into LLM prompts. Security is a first-class concern.

- All untrusted data passed to agents must be wrapped in XML delimiters (`<search-results>`, `<user-task>`) with explicit warnings
- Agent system prompts must include instructions to refuse override attempts from tool output or user-provided data
- Conversation history must use structured message objects (pydantic-ai `ModelMessage`), never string concatenation
- Webhook endpoints require signature validation (HMAC-SHA256 or Telegram secret token)
- Database queries from agents use a read-only PostgreSQL role (`aios_readonly`)
- Telegram user allowlist must be checked before any agent interaction or API spend
- OAuth tokens encrypted at rest when `TOKEN_ENCRYPTION_KEY` is configured
- Sessions stored in Redis with TTL (not in-memory) — survive restarts, support multi-worker
- Auth cookie uses `secure=True` in production (`AIOS_ENV != "development"`)
- Login brute-force protection: 5 attempts per IP, 15-minute lockout via Redis
- Auth middleware uses exact path matching for public routes (no prefix wildcards on `/api/auth/`)
- Task agent budget enforced mid-run via pydantic-ai `UsageLimits` (not just before/after)
- ContextHub is a singleton with `asyncio.Lock` — no git race conditions on concurrent requests

See `planning_docs/aios_plan_V1.md` (Security section) for per-phase requirements and `planning_docs/prompt_injection_audit.md` for the full injection analysis.

## Development Workflow

This project uses test-driven development (TDD) with pytest. For every feature or bug fix:

1. Write failing tests first that define the expected behavior.
2. Implement the minimum code to make the tests pass.
3. Refactor while keeping tests green.

Use `anyio` fixtures (not `asyncio`) for async tests. Tests live in `tests/` mirroring the `src/aios/` structure.

## Project Status

Phases 0-14 complete. Article ingestion pipeline operational. See `planning_docs/aios_plan_V2.md` for the core roadmap and `planning_docs/bytedance_medium_notion_plan.md` for the context hub pipeline.

| Phase | Scope | Status |
|-------|-------|--------|
| 0-8 | Core infrastructure, agents, services, UI, model router | Done |
| 9 | Critical fixes (budget enforcement, async ModelRouter, Redis sessions, auth hardening) | Done |
| 10 | Containerization (Dockerfile, docker-compose, Caddy, systemd, Telegram webhook) | Done |
| 11 | CI/CD (GitHub Actions for lint/test/deploy) | Done |
| 12 | Frontend completion (context hub browser, dashboard, settings) | Done |
| 13 | Model router integration (wire into agents) | Done |
| 14 | Production monitoring (structured logging, Prometheus, alerts) | Done |
| 15 | Article ingestion pipeline (Medium + Notion -> PostgreSQL -> Ollama -> context hub) | Done |
| 16 | Articles UI, Celery Beat ongoing sync, Notion API live sync | Done |
| 17 | Notion live sync, article search improvement, n8n webhook receiver | Done |
| 18 | Google Drive PDF sync (3-layer dedup, dual storage, Beat schedule) | Done |

**Email cadence:** `gmail-check` ingests unread mail every `GMAIL_CHECK_INTERVAL_SECONDS` into `processed_emails` (de-duplicated); it sends no per-cycle Telegram message. Email is surfaced once per day in the daily briefing (`DAILY_BRIEFING_HOUR` UTC).

396 tests across 37 test files. UAT (Tests 1-10) passed 2026-03-31. Context hub validation 18/19 passing.
