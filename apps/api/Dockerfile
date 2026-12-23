# syntax=docker/dockerfile:1.22.0@sha256:4a43a54dd1fedceb30ba47e76cfcf2b47304f4161c0caeac2db1c61804ea3c91
# Build context: the repository root, because the API depends on packages/.

# ---- base: Python plus uv; dependencies go to /opt/venv, outside the synced code ----
FROM python:3.14.11-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS base
COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /bin/uv
ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=0 \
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

# ---- build: production dependencies and the API, installed (not linked) into /opt/venv ----
# psycopg's C implementation is compiled here against the system libpq ("Local installation [...]
# is the preferred way to install Psycopg for a production site": it needs a C compiler, the
# libpq headers and pg_config, psycopg.org/psycopg3/docs/basic/install.html). Debian's packages are
# not pinned: their security updates replace old versions on the mirrors, and the image digest
# above fixes the release.
FROM base AS build
RUN apt-get update \
    && apt-get install --yes --no-install-recommends gcc libc6-dev libpq-dev \
    && rm -rf /var/lib/apt/lists/*
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --group production --no-install-project --no-editable
COPY apps/api/README.md ./
COPY apps/api/src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --group production --no-editable
# Fails the build unless psycopg loads its C implementation.
RUN PSYCOPG_IMPL=c /opt/venv/bin/python -c "import psycopg; assert psycopg.pq.__impl__ == 'c'"

# ---- runtime: only the environment, as a non-root user: no uv, no source, no build cache ----
# The pattern of docs.astral.sh/uv/guides/integration/docker ("Non-editable installs"). The same
# Python image as the build, so the environment's interpreter link points to the same Python.
FROM python:3.14.11-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS runtime
ENV PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    MPLCONFIGDIR=/tmp/matplotlib
# The C implementation links to libpq at run time: the library alone, no headers, no compiler.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /opt/venv /opt/venv
USER nobody
EXPOSE 8000
# On SIGTERM, uvicorn stops accepting and lets running requests finish for up to 35 s
# (UVICORN_GRACEFUL_SECONDS in weather.api.app). The longest a collection can take is 55 s,
# plus any DNS resolution, which no deadline covers (run_budget_seconds): up to 5 s waiting for a thread (a request that waits longer is refused,
# 503), its first database read (5 s for a connection, 10 s for the transaction), up to 10 s
# calling Open-Meteo (WEATHER_COLLECTION_TIME_LIMIT_SECONDS) plus the last call's 10 s
# (WEATHER_OPEN_METEO_DEADLINE_SECONDS), and its save (5 + 10 s). So the app then starts no new
# run and waits up to 20 s more for those inside before it closes the database
# (run_drain_seconds), and Compose waits 60 s before killing it (stop_grace_period in
# docker-compose.prod.yml). Normally a collection takes a few seconds.
# Proxy headers are trusted only from the addresses in $FORWARDED_ALLOW_IPS (uvicorn's default:
# 127.0.0.1, ::1): no proxy runs in front of this API, so none is trusted; set it when one does.
CMD ["uvicorn", "--factory", "weather.api.app:create_app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "35"]
