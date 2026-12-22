# syntax=docker/dockerfile:1.22.0@sha256:4a43a54dd1fedceb30ba47e76cfcf2b47304f4161c0caeac2db1c61804ea3c91
# Build context: the repository root, because the API depends on packages/connector-sdk.

# ---- base: Python plus uv; dependencies go to /opt/venv, outside the synced code ----
FROM python:3.14.6-slim@sha256:7bec7ddcddeff7975d6ba9b4be7dd6f6b2f55e7491539145e2978f7f97ce9144 AS base
COPY --from=ghcr.io/astral-sh/uv:0.11.3@sha256:90bbb3c16635e9627f49eec6539f956d70746c409209041800a0280b93152823 /uv /bin/uv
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
