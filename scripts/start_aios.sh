#!/usr/bin/env bash
# start_aios.sh — Start AIOS in development or production mode.
#
# Usage:
#   bash scripts/start_aios.sh --dvlp              # Development mode
#   bash scripts/start_aios.sh --dvlp --no-frontend # Dev without frontend
#   bash scripts/start_aios.sh --prod               # Production (all Docker)
#   bash scripts/start_aios.sh --prod --caddy       # Production with Caddy reverse proxy
#   bash scripts/start_aios.sh --stop               # Stop whatever is running
#
# Development (--dvlp):
#   Starts Postgres and Redis containers, then runs FastAPI, Celery worker,
#   Celery Beat, and frontend locally via uv run / npm. App connects to
#   databases on host ports defined in .env (POSTGRES_PORT, REDIS_PORT).
#   --stop kills local processes but leaves database containers running
#   (they hold state and have restart: unless-stopped).
#
# Production (--prod):
#   Starts ALL services via docker compose (postgres, redis, app,
#   celery-worker, celery-beat, caddy). No local processes.
#   Containers use internal Docker networking (service names, not host ports).
#   --stop runs docker compose down.
#
# Author: Leif Naess

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
PID_DIR="$PROJECT_DIR/tmp/pids"
LOG_DIR="$PROJECT_DIR/tmp/logs"
MODE_FILE="$PROJECT_DIR/tmp/.aios_mode"

MODE=""
NO_FRONTEND=false
STOP=false
WITH_CADDY=false

for arg in "$@"; do
    case $arg in
        --dvlp) MODE="dvlp" ;;
        --prod) MODE="prod" ;;
        --no-frontend) NO_FRONTEND=true ;;
        --caddy) WITH_CADDY=true ;;
        --stop) STOP=true ;;
        *) echo "Unknown option: $arg"; echo "Usage: start_aios.sh {--dvlp|--prod} [--no-frontend] [--caddy] [--stop]"; exit 1 ;;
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

# ---------------------------------------------------------------------------
# Stop helpers
# ---------------------------------------------------------------------------
stop_local_processes() {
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
}

stop_dvlp() {
    log "Stopping development services..."
    stop_local_processes
    # Database containers are NOT stopped — they hold state and are
    # shared infrastructure. Use 'docker compose down' manually if needed.
    log "Local processes stopped. Database containers left running."
}

stop_prod() {
    log "Stopping production services..."
    docker compose -f "$PROJECT_DIR/docker-compose.yml" down 2>/dev/null || true
    log "All containers stopped."
}

# Handle --stop
if [ "$STOP" = true ]; then
    if [ -f "$MODE_FILE" ]; then
        LAST_MODE=$(cat "$MODE_FILE")
    else
        LAST_MODE=""
    fi

    # Use explicit mode if given, else fall back to last recorded mode
    STOP_MODE="${MODE:-$LAST_MODE}"

    case "$STOP_MODE" in
        dvlp) stop_dvlp ;;
        prod) stop_prod ;;
        *)
            log "No mode specified or recorded. Stopping both local processes and containers..."
            stop_local_processes
            docker compose -f "$PROJECT_DIR/docker-compose.yml" down 2>/dev/null || true
            log "All services stopped."
            ;;
    esac
    rm -f "$MODE_FILE"
    exit 0
fi

# Require a mode for start
if [ -z "$MODE" ]; then
    echo "ERROR: Specify --dvlp or --prod"
    echo "Usage: start_aios.sh {--dvlp|--prod} [--no-frontend] [--stop]"
    exit 1
fi

cd "$PROJECT_DIR"

# ---------------------------------------------------------------------------
# Shared prerequisites
# ---------------------------------------------------------------------------
if [ ! -f .env ]; then
    log "ERROR: .env file not found."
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

# ---------------------------------------------------------------------------
# Wait for Postgres to be ready (shared by both modes)
# ---------------------------------------------------------------------------
wait_for_postgres() {
    local cmd="$1"
    log "Waiting for PostgreSQL..."
    for i in $(seq 1 30); do
        if eval "$cmd" >/dev/null 2>&1; then
            log "PostgreSQL is ready."
            return 0
        fi
        if [ "$i" -eq 30 ]; then
            log "ERROR: PostgreSQL did not start in time."
            exit 1
        fi
        sleep 1
    done
}

# ---------------------------------------------------------------------------
# Development mode
# ---------------------------------------------------------------------------
start_dvlp() {
    if [ ! -d .venv ]; then
        log "ERROR: Python venv not found. Run: uv sync"
        exit 1
    fi

    # Stop any existing local processes (not containers)
    stop_local_processes 2>/dev/null || true

    # 1. Start database containers only
    log "Starting PostgreSQL and Redis containers..."
    docker compose up -d postgres redis

    wait_for_postgres "docker compose exec -T postgres pg_isready -U ${POSTGRES_USER:-aios} -d ${POSTGRES_DB:-aios}"

    # 2. Run migrations
    log "Running database migrations..."
    uv run alembic upgrade head 2>/dev/null || log "WARNING: Migrations skipped"

    # 3. FastAPI
    log "Starting FastAPI server..."
    uv run uvicorn aios.api.app:create_app --factory --host 0.0.0.0 --port 8000 \
        > "$LOG_DIR/fastapi.log" 2>&1 &
    echo $! > "$PID_DIR/fastapi.pid"
    log "FastAPI started (PID $(cat "$PID_DIR/fastapi.pid"), log: tmp/logs/fastapi.log)"

    for i in $(seq 1 15); do
        if curl -s http://localhost:8000/health >/dev/null 2>&1; then
            log "FastAPI is ready."
            break
        fi
        [ "$i" -eq 15 ] && log "WARNING: FastAPI may not be ready yet."
        sleep 1
    done

    # 4. Celery worker
    log "Starting Celery worker..."
    uv run celery -A aios.worker.celery_app:app worker --loglevel=info \
        > "$LOG_DIR/celery-worker.log" 2>&1 &
    echo $! > "$PID_DIR/celery-worker.pid"
    log "Celery worker started (PID $(cat "$PID_DIR/celery-worker.pid"))"

    # 5. Celery Beat
    log "Starting Celery Beat..."
    uv run celery -A aios.worker.celery_app:app beat --loglevel=info \
        > "$LOG_DIR/celery-beat.log" 2>&1 &
    echo $! > "$PID_DIR/celery-beat.pid"
    log "Celery Beat started (PID $(cat "$PID_DIR/celery-beat.pid"))"

    # 6. Frontend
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
    log "AIOS is running (development mode)."
    log ""
    log "  API:      http://localhost:8000"
    log "  Health:   http://localhost:8000/health"
    if [ "$NO_FRONTEND" = false ] && [ -d "$PROJECT_DIR/frontend/node_modules" ]; then
        log "  Web UI:   http://localhost:5173"
    fi
    log ""
    log "  Postgres: localhost:${POSTGRES_PORT:-5434} (Docker)"
    log "  Redis:    localhost:${REDIS_PORT:-6379} (Docker)"
    log ""
    log "  Logs:     tmp/logs/"
    log "  PIDs:     tmp/pids/"
    log ""
    log "  Stop:     bash scripts/start_aios.sh --stop"
    log "  Or:       Ctrl+C"
    log "================================================"
}

# ---------------------------------------------------------------------------
# Production mode
# ---------------------------------------------------------------------------
start_prod() {
    # Stop any lingering local dev processes
    stop_local_processes 2>/dev/null || true

    log "Starting AIOS in production mode (all Docker)..."
    if [ "$WITH_CADDY" = true ]; then
        log "Including Caddy reverse proxy..."
        docker compose --profile caddy up -d --build
    else
        docker compose up -d --build
    fi

    wait_for_postgres "docker compose exec -T postgres pg_isready -U ${POSTGRES_USER:-aios} -d ${POSTGRES_DB:-aios}"

    # Migrations run inside the app container entrypoint, but verify readiness
    log "Waiting for app container..."
    for i in $(seq 1 30); do
        if curl -s http://localhost:8000/health >/dev/null 2>&1; then
            log "App is ready."
            break
        fi
        [ "$i" -eq 30 ] && log "WARNING: App may not be ready yet."
        sleep 2
    done

    log ""
    log "================================================"
    log "AIOS is running (production mode)."
    log ""
    log "  API:      http://localhost:8000"
    if [ "$WITH_CADDY" = true ]; then
        log "  Caddy:    https://${DOMAIN:-localhost}"
    fi
    log "  Health:   http://localhost:8000/health"
    log ""
    log "  All services running in Docker."
    log "  Logs:     docker compose logs -f [service]"
    log ""
    log "  Stop:     bash scripts/start_aios.sh --stop"
    log "================================================"
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

# Record mode so --stop knows what to tear down
echo "$MODE" > "$MODE_FILE"

# Clean up local processes on Ctrl+C / SIGTERM (dvlp only)
if [ "$MODE" = "dvlp" ]; then
    trap 'stop_dvlp; exit 0' INT TERM
fi

case "$MODE" in
    dvlp) start_dvlp ;;
    prod) start_prod ;;
esac

# Keep running until Ctrl+C (dvlp foreground processes)
if [ "$MODE" = "dvlp" ]; then
    # Wait for any child to exit; re-enter wait to keep script alive
    while true; do
        wait -n 2>/dev/null || break
    done
fi
