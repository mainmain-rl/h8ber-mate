# Stage 1: Build Frontend
FROM node:22 AS frontend-builder
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build



# Stage 2: Install backend dependencies
# Debian trixie with Python 3.13: same glibc and Python minor version as the
# distroless runtime below, so the compiled wheels (asyncpg, bcrypt,
# cryptography, pydantic-core, uvloop...) load as-is there.
FROM python:3.15-slim-trixie AS backend-builder
COPY --from=ghcr.io/astral-sh/uv:0.9.7 /uv /bin/uv
WORKDIR /build
COPY backend/pyproject.toml backend/uv.lock ./
# Dependencies go into a plain directory put on PYTHONPATH rather than into a
# venv: a venv points at the builder's interpreter path, which the runtime lacks.
RUN uv export --locked --no-dev --no-emit-project -o requirements.txt \
 && uv pip install --no-cache --compile-bytecode --target /app/deps -r requirements.txt
# The runtime has no shell to create directories: prepare the SQLite folder here.
RUN mkdir -p /app/data



# Stage 3: Runtime (distroless: no shell, no package manager, runs as uid 65532)
FROM gcr.io/distroless/python3-debian13:nonroot

# Set by the image workflows (.github/workflows/_docker-image.yaml): the release
# version (X.Y.Z, also for its X.Y.Z-rc.N candidate image) or a dev identifier.
ARG VERSION=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"

WORKDIR /app
ENV APP_VERSION=${VERSION} \
    PYTHONPATH=/app/deps \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY --from=backend-builder /app/deps ./deps
COPY backend/src ./src
COPY backend/main.py ./
COPY --from=frontend-builder /app/dist ./static
COPY --from=backend-builder --chown=65532:65532 /app/data ./data

EXPOSE 8000

# Exec form: there is no shell. An unreachable endpoint raises, so python exits non-zero.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["/usr/bin/python3", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"]

ENTRYPOINT ["/usr/bin/python3"]
CMD ["main.py"]
