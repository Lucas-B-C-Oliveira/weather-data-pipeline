# syntax=docker/dockerfile:1.22.0@sha256:4a43a54dd1fedceb30ba47e76cfcf2b47304f4161c0caeac2db1c61804ea3c91
# Build context: the repository root, because the API depends on packages/.

# ---- base: Python plus uv; dependencies go to /opt/venv, outside the synced code ----
FROM python:3.15.3-slim@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f AS base
COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /bin/uv
ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    MPLCONFIGDIR=/tmp/matplotlib
WORKDIR /repo/apps/api
COPY packages /repo/packages

# ---- dev: every dependency; `docker compose watch` syncs the code and uvicorn reloads it ----
FROM base AS dev
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-install-project
COPY apps/api ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked
EXPOSE 8000
CMD ["uvicorn", "--factory", "weather.api.app:create_app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "src", "--reload-dir", "/repo/packages"]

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
