# syntax=docker/dockerfile:1
# IDRT — production image (API + built-in public frontend), multi-stage, non-root, no secrets baked in.
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python deps into a virtualenv
COPY services/requirements.txt /app/services/requirements.txt
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r /app/services/requirements.txt

# ---- production stage ----
FROM python:3.12-slim

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libpq5 curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -r appuser && useradd -r -g appuser appuser

# Virtualenv from builder
COPY --from=builder /opt/venv /opt/venv

# Application code (read-only) + built-in frontend
COPY --chown=appuser:appuser services /app/services
COPY --chown=appuser:appuser frontend /app/frontend
COPY --chown=appuser:appuser pyproject.toml /app/pyproject.toml

# Contracts artifacts are NOT baked in; ABI path configured at runtime if used.
USER appuser

EXPOSE 8000

ENV GUNICORN_CONTROL_SOCKET=/tmp/gunicorn-control.sock

# Liveness probe
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/api/v1/health/live || exit 1

# API is served from the services.api package; frontend dir defaults to /app/frontend
ENV FRONTEND_DIR=/app/frontend
CMD gunicorn services.api.main:app \
     --bind 0.0.0.0:${PORT} \
     --workers 4 --worker-class uvicorn.workers.UvicornWorker \
     --access-logfile - --error-logfile - \
     --timeout 60 --graceful-timeout 30 \
     --control-socket /tmp/gunicorn-control.sock
