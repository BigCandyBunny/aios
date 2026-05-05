# AIOS — multi-stage build for FastAPI + Celery + frontend
#
# Usage:
#   docker compose up -d              (build + run all services)
#   docker compose up -d --build      (force rebuild)
#
# The same image is used for FastAPI, Celery worker, and Celery Beat
# with different entrypoint commands in docker-compose.yml.
#
# Author: Leif Naess

# ---------------------------------------------------------------------------
# Stage 1: Frontend build
# ---------------------------------------------------------------------------
FROM node:20-slim AS frontend-build

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* frontend/.npmrc* ./
RUN npm ci --ignore-scripts
COPY frontend/ ./
RUN npm run build

# ---------------------------------------------------------------------------
# Stage 2: Python application
# ---------------------------------------------------------------------------
FROM python:3.13-slim AS app

# System dependencies for psycopg2, git (context hub), and PyMuPDF
# openssh-client + pre-seeded known_hosts let GitPython clone/push the
# context hub via the SSH deploy key mounted at /root/.ssh/id_ed25519.
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    openssh-client \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /root/.ssh \
    && ssh-keyscan -t rsa,ecdsa,ed25519 github.com >> /root/.ssh/known_hosts \
    && chmod 700 /root/.ssh \
    && chmod 600 /root/.ssh/known_hosts

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Install Python dependencies (cached unless pyproject.toml or uv.lock changes)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-editable

# Install Playwright Chromium and its system dependencies (article scraper)
RUN uv run playwright install --with-deps chromium

# Copy application code
COPY src/ src/
COPY alembic/ alembic/
COPY alembic.ini ./
COPY identity/ identity/
COPY scripts/ scripts/

# Copy built frontend for Caddy to serve
COPY --from=frontend-build /app/frontend/build /app/frontend/build

# Create directories for runtime data
RUN mkdir -p documents data/context-hub tmp/logs tmp/pids

# Entrypoint script runs migrations then starts the requested service
COPY scripts/docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod +x /app/docker-entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["api"]
