#!/usr/bin/env bash
# bootstrap.sh — Initialize the AIOS project
#
# Usage:
#   cd ~/projects/aios
#   bash scripts/bootstrap.sh
#
# Author: Leif Naess

set -euo pipefail

log() { echo "[bootstrap] $*"; }

generate_password() {
    python3 -c "import secrets; print(secrets.token_urlsafe(32))"
}

# Create .env from example with generated passwords
if [ ! -f .env ]; then
    cp .env.example .env
    PG_PASS=$(generate_password)
    REDIS_PASS=$(generate_password)
    sed -i "s/^POSTGRES_PASSWORD=$/POSTGRES_PASSWORD=${PG_PASS}/" .env
    sed -i "s/^REDIS_PASSWORD=$/REDIS_PASSWORD=${REDIS_PASS}/" .env
    chmod 600 .env
    log "Created .env with generated passwords (chmod 600)"
else
    log ".env already exists — skipping"
fi

# Verify .env permissions
PERMS=$(stat -c "%a" .env 2>/dev/null || stat -f "%Lp" .env 2>/dev/null)
if [ "$PERMS" != "600" ]; then
    chmod 600 .env
    log "Fixed .env permissions to 600"
fi

# Initialize uv environment
if command -v uv &>/dev/null; then
    uv sync --all-extras
    log "Python environment synced with uv"
else
    ~/.local/bin/uv sync --all-extras
    log "Python environment synced with uv"
fi

# Start infrastructure
docker compose up -d
log "PostgreSQL and Redis started"

# Wait for PostgreSQL to be ready
log "Waiting for PostgreSQL..."
for i in $(seq 1 30); do
    if docker compose exec -T postgres pg_isready -U aios -d aios >/dev/null 2>&1; then
        log "PostgreSQL is ready"
        break
    fi
    if [ "$i" -eq 30 ]; then
        log "ERROR: PostgreSQL did not become ready in time"
        exit 1
    fi
    sleep 1
done

# Run migrations
uv run alembic upgrade head
log "Database migrations applied"

# Initialize git if needed
if [ ! -d .git ]; then
    git init
    git add -A
    git commit -m "feat: initial AIOS project scaffold" \
        --trailer "Reported-by: Leif Naess"
    log "Git repository initialized"
fi

log "================================================"
log "AIOS is ready."
log ""
log "Next steps:"
log "  1. Edit .env — set ANTHROPIC_API_KEY"
log "  2. Run tests: make test"
log "  3. Check everything: make check"
log "================================================"
