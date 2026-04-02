#!/usr/bin/env bash
# docker-entrypoint.sh — Run migrations then start the requested service.
#
# Usage (set as CMD in docker-compose):
#   docker-entrypoint.sh api            # FastAPI + Alembic migrate
#   docker-entrypoint.sh celery-worker  # Celery worker
#   docker-entrypoint.sh celery-beat    # Celery Beat scheduler
#
# Author: Leif Naess

set -euo pipefail

SERVICE="${1:-api}"

case "$SERVICE" in
    api)
        echo "[entrypoint] Running Alembic migrations..."
        uv run alembic upgrade head || echo "[entrypoint] WARNING: Migration failed — database may not be ready yet"
        echo "[entrypoint] Starting FastAPI..."
        exec uv run uvicorn aios.api.app:create_app \
            --factory \
            --host 0.0.0.0 \
            --port 8000
        ;;
    celery-worker)
        echo "[entrypoint] Starting Celery worker..."
        exec uv run celery -A aios.worker.celery_app:app worker \
            --loglevel="${LOG_LEVEL:-info}"
        ;;
    celery-beat)
        echo "[entrypoint] Starting Celery Beat..."
        exec uv run celery -A aios.worker.celery_app:app beat \
            --loglevel="${LOG_LEVEL:-info}" \
            --schedule=/app/data/celerybeat-schedule
        ;;
    *)
        echo "[entrypoint] Unknown service: $SERVICE"
        echo "  Usage: docker-entrypoint.sh {api|celery-worker|celery-beat}"
        exit 1
        ;;
esac
