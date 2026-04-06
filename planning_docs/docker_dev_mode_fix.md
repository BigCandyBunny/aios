# Docker vs Dev Mode — Root Cause and Fix

## Problem

`start_aios.sh` has conflicting behavior:

1. **Line 106**: `docker compose up -d` — starts ALL 6 Docker containers (postgres, redis, app, caddy, celery-worker, celery-beat)
2. **Lines 126-155**: Starts local uvicorn, celery-worker, celery-beat on the host

Result:
- Docker `aios-app` grabs port 8000 before the local uvicorn can bind
- Docker celery-worker/beat compete with local celery-worker/beat for Redis tasks
- Docker `aios-app` uses a named volume for `data/context-hub` that is empty (never cloned)
- `restart: unless-stopped` in docker-compose.yml means containers restart even after manual stop
- Context page shows 404 because Docker's empty volume shadows the host's cloned repo

## Fix — Two steps

### Step 1: Fix `start_aios.sh` to only start infra from Docker

Change line 106 from:
```bash
docker compose up -d
```
to:
```bash
docker compose up -d postgres redis
```

This starts only the database and cache. The script's own local processes handle:
- FastAPI (uvicorn, lines 126-128)
- Celery worker (lines 145-148)
- Celery Beat (lines 152-155)
- Frontend dev server (lines 158-168)

### Step 2: Fix docker-compose.yml context-hub volume (already done)

Changed `aios_context_hub:/app/data/context-hub` to `./data/context-hub:/app/data/context-hub`
so Docker containers use the host's cloned repo when running in full-Docker mode.

### Expected outcome after fix

- `bash scripts/start_aios.sh` starts postgres+redis in Docker, everything else locally
- Port 8000 is owned by local uvicorn (no conflict)
- `data/context-hub` is accessed only by local processes (no volume shadowing)
- Context page works (reads from host's cloned git repo)
- `bash scripts/start_aios.sh --stop` cleanly stops everything
- Full-Docker mode (`docker compose up -d`) still works for production deployment

### Verification

1. `bash scripts/start_aios.sh --stop` — stop everything
2. `docker ps` — only postgres and redis running
3. `ss -tlnp | grep 8000` — local uvicorn owns port 8000
4. `curl http://localhost:8000/health` — returns `{"status":"ok"}`
5. Context page at `http://localhost:5173` — shows hub folder structure, no 404
