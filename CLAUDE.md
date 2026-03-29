# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

AIOS is an agentic AI system with a three-layer architecture for processing tasks via internet interactions. See `aios.md` for the full design document.

- **Layer 1 — Scheduled Workflows:** Caddy reverse proxy, FastAPI webhook handler, Celery workers (async), workflow engine (Event -> Nodes -> Result). Celery Beat for scheduled tasks, Redis (including RQ) for message brokering, PostgreSQL for persistence.
- **Layer 2 — Trigger-based AI Agents:** Same infrastructure as Layer 1 but with an AI agent (Pydantic AI / Claude Code SDK) in the processing pipeline. Chat agent (Sonnet, lightweight) delegates to task agent (Opus, $5 budget cap). CI/CD via GitHub Actions with Docker auto-deploy.
- **Layer 3 — GitHub Context Hub:** Markdown-based knowledge store with tiered context loading (L0: `.abstract.md` scan line, L1: `.overview.md` summaries, L2: full files). Numbered folder convention: `0-identity/`, `1-inbox/`, `2-areas/`, `3-projects/`, `4-knowledge/`, `5-archive/`.

## Tech Stack

- Python 3.13+, FastAPI, Celery, Redis, PostgreSQL, Pydantic
- Docker Compose for services
- Caddy as reverse proxy
- Agent identity loaded from markdown files (`SOUL.md`, `TASK.md`)

## Build & Run Commands

```bash
uv sync                        # install dependencies
uv run ruff format .           # format
uv run ruff check . --fix      # lint
uv run pyright                 # type check
uv run pytest                  # run all tests
uv run pytest tests/path.py::test_name  # single test
```

## Development Workflow

This project uses test-driven development (TDD) with pytest. For every feature or bug fix:

1. Write failing tests first that define the expected behavior.
2. Implement the minimum code to make the tests pass.
3. Refactor while keeping tests green.

Use `anyio` fixtures (not `asyncio`) for async tests. Tests live in `tests/` mirroring the `src/aios/` structure.

## Project Status

This project is in the design phase. `aios.md` contains the architecture specification. No application code has been written yet.
