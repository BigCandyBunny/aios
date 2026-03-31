.PHONY: start stop up down logs test lint format check migrate shell smoke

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
	uv run pytest

lint:
	uv run ruff check . --fix

format:
	uv run ruff format .

typecheck:
	uv run pyright

check: format lint typecheck test

migrate:
	uv run alembic upgrade head

migration:
	uv run alembic revision --autogenerate -m "$(msg)"

shell:
	uv run python

smoke:
	uv run python scripts/smoke_test.py
