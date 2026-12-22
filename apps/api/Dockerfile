# syntax=docker/dockerfile:1
# Build context: the repository root, because the API depends on packages/connector-sdk.

# ---- base: Python plus uv; dependencies go to /opt/venv, outside the synced code ----
FROM python:3.14-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    MPLCONFIGDIR=/tmp/matplotlib
WORKDIR /repo/apps/api
COPY packages/connector-sdk /repo/packages/connector-sdk

# ---- dev: every dependency; `docker compose watch` syncs the code and uvicorn reloads it ----
FROM base AS dev
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-install-project
COPY apps/api ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked
EXPOSE 8000
CMD ["uvicorn", "--factory", "weather.api.app:create_app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "src", "--reload-dir", "/repo/packages/connector-sdk/src"]

# ---- runtime: production dependencies only, as a non-root user ----
FROM base AS runtime
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project --no-editable
COPY apps/api/README.md apps/api/alembic.ini ./
COPY apps/api/src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable
USER nobody
EXPOSE 8000
CMD ["uvicorn", "--factory", "weather.api.app:create_app", "--host", "0.0.0.0", "--port", "8000"]
