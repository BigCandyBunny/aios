#!/usr/bin/env bash
# start_aios.sh — Start all AIOS services
#
# Usage:
#   bash scripts/start_aios.sh              # Start all services
#   bash scripts/start_aios.sh --no-frontend # Skip frontend
#   bash scripts/start_aios.sh --stop        # Stop all services
#
# Author: Leif Naess

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
PID_DIR="$PROJECT_DIR/tmp/pids"
LOG_DIR="$PROJECT_DIR/tmp/logs"

NO_FRONTEND=false
STOP=false

for arg in "$@"; do
    case $arg in
        --no-frontend) NO_FRONTEND=true ;;
        --stop) STOP=true ;;
        *) echo "Unknown option: $arg"; exit 1 ;;
    esac
done

log() { echo "[aios] $(date '+%H:%M:%S') $*"; }

# Source .env so Docker Compose and subprocesses see the variables
if [ -f "$PROJECT_DIR/.env" ]; then
    set -a
    # shellcheck source=/dev/null
    source "$PROJECT_DIR/.env"
    set +a
fi

mkdir -p "$PID_DIR" "$LOG_DIR"

stop_services() {
    log "Stopping AIOS services..."

    for pidfile in "$PID_DIR"/*.pid; do
        if [ -f "$pidfile" ]; then
            pid=$(cat "$pidfile")
            name=$(basename "$pidfile" .pid)
            if kill -0 "$pid" 2>/dev/null; then
                kill "$pid" 2>/dev/null || true
                log "Stopped $name (PID $pid)"
            fi
            rm -f "$pidfile"
        fi
    done

    docker compose -f "$PROJECT_DIR/docker-compose.yml" down 2>/dev/null || true
    log "All services stopped."
}

if [ "$STOP" = true ]; then
    stop_services
    exit 0
fi

# Clean up on exit
trap stop_services EXIT

cd "$PROJECT_DIR"

# Check prerequisites
if [ ! -f .env ]; then
    log "ERROR: .env file not found. Run: bash scripts/bootstrap.sh"
    exit 1
fi

# Generate missing passwords
generate_password() {
    python3 -c "import secrets; print(secrets.token_urlsafe(32))"
}

if [ -z "${POSTGRES_PASSWORD:-}" ]; then
    PG_PASS=$(generate_password)
    sed -i "s/^POSTGRES_PASSWORD=$/POSTGRES_PASSWORD=${PG_PASS}/" .env
    export POSTGRES_PASSWORD="$PG_PASS"
    log "Generated POSTGRES_PASSWORD"
fi

if [ -z "${REDIS_PASSWORD:-}" ]; then
    REDIS_PASS=$(generate_password)
    sed -i "s/^REDIS_PASSWORD=$/REDIS_PASSWORD=${REDIS_PASS}/" .env
    export REDIS_PASSWORD="$REDIS_PASS"
    log "Generated REDIS_PASSWORD"
fi

if [ ! -d .venv ]; then
    log "ERROR: Python venv not found. Run: uv sync --all-extras"
    exit 1
fi

# Stop any existing AIOS processes before starting fresh
log "Stopping any existing AIOS services..."
stop_services 2>/dev/null || true

# 1. Start infrastructure
log "Starting PostgreSQL and Redis..."
docker compose up -d
log "Waiting for PostgreSQL..."
for i in $(seq 1 30); do
    if docker compose exec -T postgres pg_isready -U aios -d aios >/dev/null 2>&1; then
        log "PostgreSQL is ready."
        break
    fi
    if [ "$i" -eq 30 ]; then
        log "ERROR: PostgreSQL did not start in time."
        exit 1
    fi
    sleep 1
done

# 2. Run migrations
log "Running database migrations..."
uv run alembic upgrade head 2>/dev/null || log "WARNING: Migrations skipped (may need DB connection)"

# 3. Start FastAPI
log "Starting FastAPI server..."
uv run uvicorn aios.api.app:create_app --factory --host 127.0.0.1 --port 8000 \
    > "$LOG_DIR/fastapi.log" 2>&1 &
echo $! > "$PID_DIR/fastapi.pid"
log "FastAPI started (PID $(cat "$PID_DIR/fastapi.pid"), log: tmp/logs/fastapi.log)"

# Wait for FastAPI to be ready
for i in $(seq 1 15); do
    if curl -s http://localhost:8000/health >/dev/null 2>&1; then
        log "FastAPI is ready."
        break
    fi
    if [ "$i" -eq 15 ]; then
        log "WARNING: FastAPI may not be ready yet."
    fi
    sleep 1
done

# 4. Start Celery worker
log "Starting Celery worker..."
uv run celery -A aios.worker.celery_app:get_celery_app worker --loglevel=info \
    > "$LOG_DIR/celery-worker.log" 2>&1 &
echo $! > "$PID_DIR/celery-worker.pid"
log "Celery worker started (PID $(cat "$PID_DIR/celery-worker.pid"))"

# 5. Start Celery Beat
log "Starting Celery Beat..."
uv run celery -A aios.worker.celery_app:get_celery_app beat --loglevel=info \
    > "$LOG_DIR/celery-beat.log" 2>&1 &
echo $! > "$PID_DIR/celery-beat.pid"
log "Celery Beat started (PID $(cat "$PID_DIR/celery-beat.pid"))"

# 6. Start frontend (optional)
if [ "$NO_FRONTEND" = false ]; then
    if [ -d "$PROJECT_DIR/frontend/node_modules" ]; then
        log "Starting frontend dev server..."
        npm --prefix "$PROJECT_DIR/frontend" run dev \
            > "$LOG_DIR/frontend.log" 2>&1 &
        echo $! > "$PID_DIR/frontend.pid"
        log "Frontend started (PID $(cat "$PID_DIR/frontend.pid"), http://localhost:5173)"
    else
        log "WARNING: Frontend not installed. Run: npm --prefix frontend install"
    fi
fi

log ""
log "================================================"
log "AIOS is running."
log ""
log "  API:      http://localhost:8000"
log "  Health:   http://localhost:8000/health"
if [ "$NO_FRONTEND" = false ] && [ -d "$PROJECT_DIR/frontend/node_modules" ]; then
log "  Web UI:   http://localhost:5173"
fi
log ""
log "  Logs:     tmp/logs/"
log "  PIDs:     tmp/pids/"
log ""
log "  Stop:     bash scripts/start_aios.sh --stop"
log "  Or:       Ctrl+C"
log "================================================"

# Keep running until Ctrl+C
wait
