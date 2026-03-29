# AIOS

Agentic AI system with a three-layer architecture for processing tasks via internet interactions.

## Architecture

- **Layer 1 — Scheduled Workflows:** Caddy reverse proxy, FastAPI webhook handler, Celery workers, workflow engine (Event → Nodes → Result). Celery Beat for scheduled tasks, Redis for message brokering, PostgreSQL for persistence.
- **Layer 2 — Trigger-based AI Agents:** AI agent (Pydantic AI) in the processing pipeline. Chat agent (Sonnet, lightweight) delegates to task agent (Opus, $5 budget cap).
- **Layer 3 — GitHub Context Hub:** Markdown-based knowledge store with tiered context loading.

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

## Development

```bash
uv sync --all-extras         # install all dependencies
make test                    # run tests
make check                   # format + lint + typecheck + test
make up                      # start PostgreSQL + Redis
make down                    # stop services
make migrate                 # apply database migrations
```

## Tech Stack

- Python 3.13+, FastAPI, Celery, Redis, PostgreSQL
- SQLAlchemy (async), Alembic, Pydantic
- Docker Compose for infrastructure services
- Caddy as reverse proxy with automatic HTTPS

## Project Structure

```
src/aios/
  config.py              # pydantic-settings configuration
  database.py            # async SQLAlchemy engine + sessions
  models/                # ORM models (Event, Result)
  api/                   # FastAPI app, health + webhook routes
  worker/                # Celery app, Beat schedule, tasks
  workflows/             # Workflow engine, BaseNode, BaseWorkflow
```

## Quality

```bash
uv run ruff format .         # format
uv run ruff check . --fix    # lint
uv run pyright               # type check
uv run pytest                # test
```
