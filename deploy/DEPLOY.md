# AIOS Production Deployment

## Prerequisites

- Docker + Docker Compose installed
- Domain or Tailscale configured
- Gmail OAuth token pre-authorized

## Quick Start

```bash
# Clone and configure
git clone git@github.com:<your-org>/aios.git /opt/aios
cd /opt/aios
cp .env.example .env
# Edit .env with production values (see below)

# Build and start
docker compose up -d --build

# Register Telegram webhook
bash scripts/register_telegram_webhook.sh https://justresults.no

# Verify
curl https://justresults.no/health
```

## Production .env Changes

```bash
# Required changes from development defaults:
AIOS_ENV=production
DOMAIN=justresults.no
CORS_ORIGINS=https://justresults.no

# POSTGRES_HOST and REDIS_HOST are overridden by docker-compose.yml
# Do NOT change them in .env for Docker deployment.
```

## Gmail OAuth Token

Gmail OAuth requires a one-time browser-based authorization. This cannot
run inside a container.

### Initial Setup

```bash
# On a machine with a browser (or via SSH tunnel):
uv run python scripts/authorize_gmail.py

# This creates credentials/token.json
# The token is mounted into the container as a read-only volume.
```

### Token Refresh

The Gmail service automatically refreshes expired tokens using the
refresh token stored in `credentials/token.json`. If the refresh token
itself expires (rare — typically only if revoked):

1. Stop the service: `docker compose stop app celery-worker`
2. Re-run authorization: `uv run python scripts/authorize_gmail.py`
3. Restart: `docker compose start app celery-worker`

## systemd Service

```bash
# Install the service
sudo cp deploy/aios.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable aios
sudo systemctl start aios

# Check status
sudo systemctl status aios

# View logs
docker compose logs -f

# Rebuild and restart
sudo systemctl reload aios
```

## Rollback

```bash
docker compose down
git checkout <previous-tag>
docker compose up -d --build
```

## Volumes

| Volume | Purpose | Backup? |
|--------|---------|---------|
| `aios_pgdata` | PostgreSQL data | Yes |
| `aios_redisdata` | Redis data (sessions, cache) | Optional |
| `aios_documents` | Downloaded PDFs | Yes |
| `aios_context_hub` | Context hub git clone | Backed by GitHub |
| `aios_beat_schedule` | Celery Beat schedule (SQLite) | No |
| `aios_frontend_build` | Built frontend assets | Rebuilt on deploy |
| `aios_caddy_data` | Caddy TLS certificates | Yes |
