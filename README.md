# AIOS

Agentic AI system with a three-layer architecture for processing tasks via internet interactions.

## Architecture

- **Layer 1 — Scheduled Workflows:** Caddy reverse proxy, FastAPI webhook handler, Celery workers, workflow engine (Event → Nodes → Result). Celery Beat for scheduled tasks, Redis for message brokering, PostgreSQL for persistence.
- **Layer 2 — Trigger-based AI Agents:** Chat agent (Sonnet via Pydantic AI) handles Telegram conversations. Delegates complex tasks to task agent (Opus, $5 budget cap). Tools: web search, read-only database queries, task delegation.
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

### Gmail Authorization

```bash
# On your Mac, open an SSH tunnel:
ssh -L 8085:localhost:8085 user@vm-ip

# On the VM:
uv run python scripts/authorize_gmail.py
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
- Pydantic AI for agent orchestration, Anthropic Claude API
- SQLAlchemy (async), Alembic, Pydantic
- Docker Compose for infrastructure services
- Caddy as reverse proxy with automatic HTTPS

## Project Structure

```
src/aios/
  config.py              # pydantic-settings configuration
  database.py            # async SQLAlchemy engine + sessions
  models/                # ORM models (Event, Result, Message, ProcessedEmail)
  api/                   # FastAPI app, health + webhook + Telegram routes
  worker/                # Celery app, Beat schedule, tasks
  workflows/             # Workflow engine, Gmail summary workflow
  services/              # Gmail (OAuth2), Claude (summarization), Telegram
  agents/                # Chat agent (Sonnet), Task agent (Opus, budget-capped)
    tools/               # web_search, database_query, delegate_task
identity/                # SOUL.md + TASK.md — agent personality and guidelines
```

## Security

See `planning_docs/prompt_injection_audit.md` for the full injection analysis.

- Untrusted data (web results, task descriptions) wrapped in XML delimiters with anti-injection warnings
- Conversation history uses structured message objects, not string concatenation
- Webhook endpoints require HMAC-SHA256 or Telegram secret token validation
- Agent database queries use a read-only PostgreSQL role
- Telegram user allowlist enforced before any agent interaction
- Budget enforcement: soft cap (80%), hard cap (100%), Anthropic dashboard backstop
- OAuth tokens encrypted at rest with Fernet

## Quality

```bash
uv run ruff format .         # format
uv run ruff check . --fix    # lint
uv run pyright               # type check
uv run pytest                # test
```
