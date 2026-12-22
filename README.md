# Weather Data Pipeline

Collects the current weather of any city from [Open-Meteo](https://open-meteo.com), processes it
with pandas and exports it as `weather_data.csv` and charts. A REST API serves it, a web app uses
the API.

## What you need

| Tool | Version | Used for |
|---|---|---|
| [Git](#git) | any | Cloning the repository |
| [Docker](#docker) | 24 or newer, with Compose | Running PostgreSQL, the API and the web app |
| [Node.js](#nodejs) (with npm) | 26.15.1, LTS (in `.node-version`) | Running the monorepo scripts |
| [pnpm](#pnpm) | 10.34.10 | Installing and running the workspaces |
| [uv](#uv-and-python) (brings Python 3.14.11) | 0.14.0 | Only to run the script or the API checks outside Docker |

Each link goes to the install commands for macOS, Linux and Windows, in
[Installing the tools](#installing-the-tools) at the end of this file.

## Run it

```bash
git clone <this repository> weather-data-pipeline
cd weather-data-pipeline
pnpm install
pnpm start
```

`pnpm start` does everything, and is safe to run every time:

1. Builds the images, rebuilding only what changed.
2. Starts PostgreSQL.
3. Applies the migrations still pending; none, when the database is up to date.
4. Seeds the exercise's 10 cities, only while the database has no data.
5. Starts the API and the web app, each on a free port, with hot reload.

It prints where everything is; usually:

| Service | URL |
|---|---|
| Web app | <http://localhost:3000> |
| API reference (Scalar) | <http://localhost:8000/docs> |
| OpenAPI document | <http://localhost:8000/openapi.json> |

| Command | What it does |
|---|---|
| `pnpm dev` | Same as `pnpm start` |
| `pnpm down` | Stops every service |
| `pnpm --filter api dev` | Starts only the API and its database |
| `pnpm check` | Lint, type check and tests of every workspace |
| `pnpm db:migrate` | Applies pending migrations (`pnpm start` already does) |
| `pnpm db:rollback` | Undoes the last migration |
| `pnpm db:status` | Shows the migration the database is at |
| `pnpm db:seed` | Collects the exercise's 10 cities again: real, current readings |
| `pnpm db:reset` | Deletes every row and table, then migrates again |
| `pnpm db:shell` | Opens `psql` on the database |

Every command runs in Docker and finds the services on whatever ports they took.

Only the exercise's script, without Docker or a database ([uv](https://docs.astral.sh/uv/) needed):

```bash
cd apps/api && uv run weather
```

## Overview

An ETL pipeline: **extract** the weather (`collect/`), **transform** it with pandas (`process/`),
**load** it into a CSV, charts (`export/`) and PostgreSQL (`storage/`). A REST API serves the result.

```
                 ┌────────────────────────── apps/api (Python) ──────────────────────────┐
 Open-Meteo ────▶│ collect ──────▶ process ──────▶ export ──▶ CSV, charts (PNG/SVG)      │
 (weather,       │ Open-Meteo      pandas          └──▶ storage (PostgreSQL)             │
  geocoding)     │ connector                             └──▶ REST API (FastAPI) ────────┼──▶ apps/web
                 │   │                                                                   │   (Next.js)
                 └───┼───────────────────────────────────────────────────────────────────┘
                     └─ adapter → packages/connector-open-meteo → packages/connector-sdk
```

| Workspace | What it is |
|---|---|
| [`apps/api`](apps/api) | The exercise's script, the pipeline and the REST API. Details in [its README](apps/api/README.md) |
| [`apps/web`](apps/web) | Ranks the cities, collects new ones and shows the charts. It only talks to the API |
| [`packages/connector-sdk`](packages/connector-sdk) | The reusable base of every connector. It knows HTTP, not weather |
| [`packages/connector-open-meteo`](packages/connector-open-meteo) | The Open-Meteo connector. It knows Open-Meteo, not this project |
| [`packages/file-naming`](packages/file-naming) | One naming rule for every generated file (below) |
| [`packages/charts`](packages/charts) | Bar charts behind a port; matplotlib is one adapter (below) |

**File names.** Every file the project generates (CSV, PNG, SVG) is named by one rule, in
`packages/file-naming`: `<function>_<date>_<time>_<action>_<id>.<ext>`, for example
`weather-chart_2026-12-22_15-30-45_humidity-ranked-asc_k3f9x2.png`. The time is UTC, with `-`
instead of `:` (Windows forbids it). The one exception is the script's `weather_data.csv`, whose
name the exercise sets.

**Swappable libraries.** Each third-party library sits behind one boundary, so replacing it touches
one place:

| Library | Boundary | Replacing it means |
|---|---|---|
| matplotlib | `ChartRenderer` port in `packages/charts`; `MatplotlibRenderer` is the adapter | Writing another adapter |
| pandas | Used only inside `process/report.py` (and `export/csv.py`, which writes the DataFrame as the exercise asks); everything else gets typed `ReportRow`s | Rewriting those two files |
| requests | Used only inside `packages/connector-sdk` | Rewriting the SDK's `HttpClient` |
| PostgreSQL (psycopg) | `WeatherRepository` port; `PostgresWeatherRepository` is the adapter | Writing another repository |

**SDK, connectors and adapters.** Getting data from an external API takes three layers, each
knowing a little more about this project:

```
connector-sdk ─────────▶ connector-open-meteo ────────▶ adapters (apps/api)
HTTP: timeouts, retries,  Open-Meteo: URLs, parameters,  our models: City, WeatherReading;
rate limit, logs, errors  response contract, units       data quality; failures of a run
```

| Layer | Knows | Does not know |
|---|---|---|
| `packages/connector-sdk` | HTTP | Any particular API |
| `packages/connector-open-meteo` | Open-Meteo | This project |
| `apps/api/.../collect/adapters/open_meteo.py` | This project's models and ports | HTTP |

A new data source is one connector package plus one adapter; the rest of the pipeline is unchanged.

## The exercise, item by item

All paths are under `apps/api/src/weather/`.

| Asked | Done | Where |
|---|---|---|
| Current temperature, wind speed and humidity from Open-Meteo | ✅ | `packages/connector-open-meteo`, `collect/adapters/open_meteo.py` |
| Use `requests` | ✅ Through the connector SDK | `packages/connector-sdk/src/connector_sdk/http.py` |
| At least 10 cities, from the attached list | ✅ The 10 attached cities, same coordinates | `collect/cities.py` |
| Bonus: lat/long from the city name with an external API | ✅ Open-Meteo geocoding, for any city not in the list | `collect/collector.py` |
| pandas DataFrame | ✅ | `process/report.py` |
| Temperature in °F, wind in mph | ✅ `celsius_to_fahrenheit()`, `mps_to_mph()` | `process/report.py` |
| Filter or rank cities (highest temperature, lowest humidity…) | ✅ By temperature, humidity or wind, either order, top N | `process/report.py` |
| Export `weather_data.csv` | ✅ The example's exact columns | `export/csv.py` |
| `dotenv` | ✅ Settings read from `.env`; no key needed | `config.py` |
| Program: user input → retrieve → process and display → save CSV | ✅ `weather --cities Lisbon "New York"` | `cli.py` |
| Submit the CSV | ✅ From a real run | [`apps/api/output/weather_data.csv`](apps/api/output/weather_data.csv) |
| Comments and a README | ✅ | Code, this file, [apps/api](apps/api/README.md) |
| Bonus: chart with matplotlib | ✅ One bar per city, coloured by value | `export/charts.py`, `packages/charts`, [`output/weather-chart_2026-12-22_15-31-50_temperature-ranked-desc_kiambo.png`](apps/api/output/weather-chart_2026-12-22_15-31-50_temperature-ranked-desc_kiambo.png) |
| Bonus plus: charts over HTTP (FastAPI) | ✅ As an image (PNG) or a plot (SVG) | `GET /v1/weather/charts/{metric}.{png,svg}` |
| Bonus plus: CSV download over HTTP | ✅ | `GET /v1/weather.csv` |

## What makes the backend production-grade

| Concern | How | Where |
|---|---|---|
| Timeout, retries with backoff | Every call has a timeout. Only what can recover is retried (connection errors, timeouts, 429, 5xx), with exponential backoff; a 4xx fails at once | `packages/connector-sdk` |
| Rate limits | A client-side limit, `Retry-After` on 429, and every city fetched in one request | `packages/connector-sdk`, `packages/connector-open-meteo` |
| Response validation | See [the table below](#what-is-checked-in-every-response) | `packages/connector-open-meteo`, `collect/quality.py` |
| One bad city never sinks the rest | Unknown names, invalid data and outages become `failures` on the run | `collect/collector.py` |
| Collect, process and export apart | One package per step, as the exercise orders them | `collect/`, `process/`, `export/` |
| New data sources are cheap | A connector package on the shared SDK, plus one adapter behind a port | `packages/connector-*`, `collect/adapters/` |
| No duplicate cities | A known name skips geocoding; a place within 25 km of a known city becomes it | `collect/cities.py` |
| Idempotent storage | One row per city and 15-minute observation: re-collecting updates it | `storage/repository.py` |
| Migrations | Alembic, versioned and reversible; `pnpm db:*` commands | `storage/migrations/`, `storage/cli.py` |
| Auditable runs | Every collection records what was asked, what came back and what failed | `POST /v1/runs`, `GET /v1/runs` |
| Consistent errors | RFC 9457 problem details, with every invalid field listed | `api/problems.py` |
| Easy to integrate | OpenAPI 3.1 with examples, Scalar reference, CORS, versioned paths (`/v1`), pagination | `api/` |
| Tested | 80+ tests, no network; database tests on a real PostgreSQL | `apps/api/tests/` |
| Shipped the same way everywhere | Docker images, CI running every check | `Dockerfile`s, `.github/workflows/ci.yml` |

### What is checked in every response

Open-Meteo is trusted for nothing, but a doubtful value is never silently dropped either. Every
answer lands in one of three cases; none of them stops the other cities or the request.

| Case | Example | What happens |
|---|---|---|
| **OK** | Plausible values, current, for the right place | Stored and served with `quality.status: "ok"` |
| **Suspect** | Humidity 140 %, temperature beyond Earth's records, a reading 5 hours old or in the future, data for a point 300 km away | **Kept**, stored and served with `quality: {"status": "suspect", "issues": [...]}`. The web app marks the row and shows why |
| **Unusable** | A missing field, a value that is not a number, an unknown unit, fewer answers than cities | Not stored: it has no value to show. Reported in the run's `failures`, with the reason |

Known unit changes are converted instead of rejected: °F to °C, km/h, mph and knots to m/s.

The web app reads only this API, whose responses follow its OpenAPI contract, with TypeScript types
generated from it. It shows each failed city and its reason, and a clear page when the API is down.

## Using the API

Interactive reference: <http://localhost:8000/docs>. In **Postman** or **Insomnia**, import
<http://localhost:8000/openapi.json> to get every endpoint ready to call.

```bash
# Collect the 10 cities from the exercise (or name others: {"cities": ["Lisbon", "Tokyo"]})
curl -X POST localhost:8000/v1/runs

# The latest weather of each city, least humid first
curl 'localhost:8000/v1/weather?sort_by=humidity&order=asc'

# The same as a CSV and as a chart, saved under the names the API gives them
curl -OJ localhost:8000/v1/weather.csv
curl -OJ localhost:8000/v1/weather/charts/temperature.png
```

| Method and path | What it does |
|---|---|
| `POST /v1/runs` | Collect the current weather of the named cities, or of the 10 predefined ones |
| `GET /v1/runs`, `GET /v1/runs/{id}` | Past collections: status, cities, failures and why |
| `GET /v1/weather` | Latest reading of each city, ranked (`sort_by`, `order`, `limit`, `city`) |
| `GET /v1/weather.csv` | The same ranking as `weather_data.csv` |
| `GET /v1/weather/charts/{metric}.{png,svg}` | Chart of `temperature`, `humidity` or `wind_speed` |
| `GET /v1/readings` | Every stored reading, newest first, paginated |
| `GET /v1/cities`, `GET /v1/locations?name=` | The predefined cities; any city's coordinates |
| `GET /health` | API and database readiness |

## Installing the tools

Every version in this repository is pinned: npm and Python packages, Docker images (by version and
digest), GitHub Actions (by commit) and the runtimes. Dependabot proposes updates as pull requests.

Run the commands in a terminal: Terminal on macOS, your shell on Linux, PowerShell on Windows.
Open a new terminal after installing, then check everything with:

```bash
git --version
docker compose version
node --version
pnpm --version
```

### Git

| System | Command |
|---|---|
| macOS | `xcode-select --install` |
| Linux (Debian, Ubuntu) | `sudo apt update && sudo apt install -y git` |
| Linux (Fedora) | `sudo dnf install -y git` |
| Windows | `winget install --id Git.Git -e` |

### Docker

Every option below includes Docker Compose. Docker must be running before `pnpm start`.

| System | Command |
|---|---|
| macOS | `brew install --cask orbstack` (lighter), or `brew install --cask docker` (Docker Desktop) |
| Linux | `curl -fsSL https://get.docker.com \| sh`, then `sudo usermod -aG docker $USER` and log in again |
| Windows | `wsl --install`, restart, then `winget install -e --id Docker.DockerDesktop` |

No Homebrew on macOS? Get it at <https://brew.sh>, or download
[OrbStack](https://orbstack.dev/download) or
[Docker Desktop](https://www.docker.com/products/docker-desktop/) directly.

### Node.js

Through [fnm](https://github.com/Schniz/fnm), which keeps Node versions apart per project. npm comes
with Node.

| System | Command |
|---|---|
| macOS | `brew install fnm` |
| Linux | `curl -fsSL https://fnm.vercel.app/install \| bash` |
| Windows | `winget install Schniz.fnm` |

Then, on every system, in a new terminal:

```bash
fnm install 26.15.1
fnm default 26.15.1
```

Using [asdf](https://asdf-vm.com) instead? `asdf install` in the repository reads `.tool-versions`.

### pnpm

On every system, once Node is installed:

```bash
npm install --global pnpm@10.34.10
```

### uv and Python

Only to run the exercise's script or the Python checks on your machine: Docker brings its own Python.
uv downloads the right Python (3.14.11, from `.python-version`) by itself the first time it runs.

| System | Command |
|---|---|
| macOS, Linux | `curl -LsSf https://astral.sh/uv/0.14.0/install.sh \| sh` |
| Windows | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/0.14.0/install.ps1 \| iex"` |
