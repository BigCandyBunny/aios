.PHONY: start stop up down logs test lint fmt fix check typecheck migrate shell smoke

start:
	bash scripts/start_aios.sh

stop:
	bash scripts/start_aios.sh --stop

up:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f

test:
	uv run --frozen pytest

# --frozen on every gate target, matching CI's `uv sync --frozen --extra dev`.
# Without it `uv run` resolves afresh: on 2026-08-24 bb had no dev extra synced,
# `uv run ruff` quietly fetched 0.16.1 while the lockfile pinned 0.15.8, and the
# same `make check` reported five unformatted files that CI called clean. One
# command with two answers is the fork this target exists to prevent.
#
# fmt and lint ASK; only `fix` acts. A gate that rewrites the tree makes CI and
# the pre-push hook disagree about what they tested, and it means a formatting
# fault can never fail locally -- it is repaired on the way past, and CI is the
# first thing that can object. Until 2026-08-24 `check` ran `ruff format .` and
# `ruff check . --fix`, so that is exactly what it did.
fmt:
	uv run --frozen ruff format --check .

lint:
	uv run --frozen ruff check .

typecheck:
	uv run --frozen pyright

# THE gate. .github/workflows/ci.yml runs this same command and so does the
# `guard.py ci` hook via [ci] gate in .claude/guard.toml. One list, two callers.
check: fmt lint typecheck test

fix:
	uv run --frozen ruff format .
	uv run --frozen ruff check . --fix

migrate:
	uv run alembic upgrade head

migration:
	uv run alembic revision --autogenerate -m "$(msg)"

shell:
	uv run python

smoke:
	uv run python scripts/smoke_test.py
