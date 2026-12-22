# syntax=docker/dockerfile:1

# ---- base: Python plus uv; dependencies go to /opt/venv, outside the synced code ----
FROM python:3.14-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    MPLCONFIGDIR=/tmp/matplotlib
WORKDIR /app

# ---- dev: every dependency; `docker compose watch` syncs the code and uvicorn reloads it ----
FROM base AS dev
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-install-project
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked
EXPOSE 8000
CMD ["uvicorn", "--factory", "weather.api.app:create_app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "src"]

# ---- runtime: production dependencies only, as a non-root user ----
FROM base AS runtime
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY README.md alembic.ini ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable
USER nobody
EXPOSE 8000
CMD ["uvicorn", "--factory", "weather.api.app:create_app", "--host", "0.0.0.0", "--port", "8000"]
