# Stage 1: Build Frontend
FROM node:22 AS frontend-builder
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

# Stage 2: Build Python dependencies (creates virtual env with all packages)
FROM ghcr.io/astral-sh/uv:python3.13-alpine AS python-builder
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --no-dev --frozen

# Stage 3: Minimal runtime image
FROM python:3.13-alpine

WORKDIR /app

# Copy virtual env from builder (contains all Python packages)
COPY --from=python-builder /app/.venv ./.venv

# Copy application code
COPY backend/src ./src
COPY backend/main.py ./

# Copy frontend static files
COPY --from=frontend-builder /app/dist ./static

# Create data directory for SQLite
RUN mkdir -p /data

# Use venv python directly (no uv needed in final image)
ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" || exit 1

CMD ["python", "main.py"]
