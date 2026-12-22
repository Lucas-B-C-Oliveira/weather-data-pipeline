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
| [uv](#uv-and-python) (brings Python 3.14.11) | 0.14.0 | Only for `pnpm test`, `pnpm check` and the script outside Docker |

Each link goes to the install commands for macOS, Linux and Windows, in
[Installing the tools](#installing-the-tools) at the end of this file.

## Run it

```bash
git clone https://github.com/Lucas-B-C-Oliveira/weather-data-pipeline.git
cd weather-data-pipeline
pnpm install
pnpm start
```

`pnpm start` does everything, and is safe to run every time:

1. Creates `.env` from `.env.example` on the first run, with a random database password.
2. Builds the images, rebuilding only what changed.
3. Starts PostgreSQL.
4. Applies the migrations still pending; none, when the database is up to date.
5. Seeds the exercise's 10 cities, only while the database has no data.
6. Starts the API and the web app, each on a free port of this machine only, with hot reload.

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
| `pnpm test` | Every test, database tests included, on a throwaway PostgreSQL that is removed afterwards |
| `pnpm check` | Lint, type check and tests of every workspace (database tests skipped without a database) |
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
**load** it into a CSV and charts (`export/`) and PostgreSQL (`storage/`). The same steps serve two
entry points: the exercise's script and the REST API.

```mermaid
flowchart LR
    OM(["🌐 <b>Open-Meteo</b><br/>weather + geocoding"]):::ext

    subgraph API["apps/api · Python"]
        direction LR
        C["<b>collect</b><br/>extract + validate"]:::collect
        DB[("<b>storage</b><br/>PostgreSQL")]:::storage
        P["<b>process</b><br/>pandas: °F, mph, ranking"]:::process
        X["<b>export</b><br/>CSV · PNG · SVG"]:::export
        R["<b>REST API</b><br/>FastAPI · /v1"]:::api
    end

    FILE[/"📄 <b>weather_data.csv</b><br/>+ chart"/]:::out
    WEB["🖥️ <b>apps/web</b><br/>Next.js"]:::out

    OM --> C
    C -- "script" --> P
    C -- "POST /v1/runs" --> DB
    DB -- "GET /v1/weather…" --> P
    P --> X
    X -- "script" --> FILE
    X -- "API" --> R
    R --> WEB

    classDef ext fill:#475569,stroke:#334155,color:#fff
    classDef collect fill:#2563eb,stroke:#1d4ed8,color:#fff
    classDef storage fill:#0369a1,stroke:#075985,color:#fff
    classDef process fill:#7c3aed,stroke:#6d28d9,color:#fff
    classDef export fill:#0d9488,stroke:#0f766e,color:#fff
    classDef api fill:#059669,stroke:#047857,color:#fff
    classDef out fill:#ea580c,stroke:#c2410c,color:#fff
    style API fill:transparent,stroke:#94a3b8,stroke-dasharray:5 5
```

- **Script** (`uv run weather`): collect → process → export, straight to `weather_data.csv`.
- **API**: `POST /v1/runs` collects and stores; every read ranks the stored readings with pandas,
  and returns them as JSON, CSV or a chart.
- **Web app**: not a step of the pipeline but its consumer, downstream. It reads only the API, and
  starts collections, like the "Sync now" button of a data platform.

| Workspace | What it is |
|---|---|
| [`apps/api`](apps/api) | The exercise's script, the pipeline and the REST API. Details in [its README](apps/api/README.md) |
| [`apps/web`](apps/web) | Ranks the cities, collects new ones, shows each city's history and every collection. It only talks to the API ([below](#the-web-app)) |
| [`packages/connector-sdk`](packages/connector-sdk) | The reusable base of every connector. It knows HTTP, not weather |
| [`packages/connector-open-meteo`](packages/connector-open-meteo) | The Open-Meteo connector. It knows Open-Meteo, not this project |
| [`packages/file-naming`](packages/file-naming) | One naming rule for every generated file (below) |
| [`packages/charts`](packages/charts) | Bar charts behind a port; matplotlib is one adapter (below) |

**File names.** Every file the project generates (CSV, PNG, SVG) is named by one rule, in
`packages/file-naming`, so any file says what made it and when:

```
weather-chart_2026-12-22_15-30-45_humidity-ranked-asc_k3f9x2.png
└─function──┘ └──date──┘ └─time─┘ └──────action─────┘ └─id─┘
```

| Part | Example | Meaning |
|---|---|---|
| function | `weather-chart` | What produced the file |
| date, time | `2026-12-22_15-30-45` | When, in UTC; `-` instead of `:`, which Windows forbids |
| action | `humidity-ranked-asc` | What the file holds |
| id | `k3f9x2` | 6 random characters: two files from the same second never collide |

The one exception is the script's `weather_data.csv`, whose name the exercise sets.

**Swappable libraries.** Each third-party library sits behind one boundary, so replacing it touches
one place:

| Library | Boundary | Replacing it means |
|---|---|---|
| matplotlib | `ChartRenderer` port in `packages/charts`; `MatplotlibRenderer` is the adapter | Writing another adapter |
| pandas | Used only inside `process/report.py` (and `export/csv.py`, which writes the DataFrame as the exercise asks); everything else gets typed `ReportRow`s | Rewriting those two files |
| requests | Used only inside `packages/connector-sdk` | Rewriting the SDK's `HttpClient` |
| PostgreSQL (psycopg) | `WeatherRepository` port; `PostgresWeatherRepository` is the adapter | Writing another repository |

**SDK, connectors and adapters.** Getting data from an external API takes three layers, each
knowing a little more about this project, and nothing about the layer above it:

```mermaid
flowchart LR
    SDK["<b>packages/connector-sdk</b><br/>knows HTTP<br/><i>timeouts · retries · rate limit<br/>logs · typed errors</i>"]:::sdk
    OMC["<b>packages/connector-open-meteo</b><br/>knows Open-Meteo<br/><i>URLs · parameters<br/>response contract · units</i>"]:::conn
    AD["<b>collect/adapters/open_meteo.py</b><br/>knows this project<br/><i>City · WeatherReading<br/>data quality · run failures</i>"]:::adapter
    NEXT["<b>connector-‹next source›</b><br/><i>another weather API</i>"]:::next
    NAD["<b>its adapter</b>"]:::next

    SDK --> OMC --> AD
    SDK -.-> NEXT -.-> NAD

    classDef sdk fill:#475569,stroke:#334155,color:#fff
    classDef conn fill:#2563eb,stroke:#1d4ed8,color:#fff
    classDef adapter fill:#059669,stroke:#047857,color:#fff
    classDef next fill:transparent,stroke:#94a3b8,stroke-dasharray:5 5
```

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
| `dotenv` | ✅ `python-dotenv` reads `WEATHER_*` settings from `.env`; the one secret, the database URL, has no default and is never logged | `config.py`, [`apps/api/.env.example`](apps/api/.env.example) |
| Program: user input → retrieve → process and display → save CSV | ✅ `weather --cities Lisbon "New York"` | `cli.py` |
| Submit the CSV | ✅ From a real run | [`apps/api/output/weather_data.csv`](apps/api/output/weather_data.csv) |
| Comments and a README | ✅ | Code, this file, [apps/api](apps/api/README.md) |
| Bonus: chart with matplotlib | ✅ One bar per city, coloured by value | `export/charts.py`, `packages/charts`, [`output/weather-chart_2026-12-22_15-31-50_temperature-ranked-desc_kiambo.png`](apps/api/output/weather-chart_2026-12-22_15-31-50_temperature-ranked-desc_kiambo.png) |
| Bonus plus: charts over HTTP (FastAPI) | ✅ As an image (PNG) or a plot (SVG) | `GET /v1/weather/charts/{metric}.{png,svg}` |
| Bonus plus: CSV download over HTTP | ✅ | `GET /v1/weather.csv` |

## Why it is built this way

| Decision | Why |
|---|---|
| **Extract, transform and load as separate steps (ETL)** | Each step changes for its own reason: a new source touches only `collect/`, a new metric only `process/`, a new format only `export/`. Each is tested alone |
| **Store what was collected, transform on read** | A new ranking, unit or format works on every past reading, with no need to collect again |
| **SDK → connector → adapter** | HTTP problems are solved once, in the SDK, for every API. A connector knows one API and fits any project. Only the adapter knows ours. A new source is one connector plus one adapter |
| **Every library behind a port** | Swapping matplotlib, pandas, requests or PostgreSQL touches one place; tests use fakes, with no network |
| **PostgreSQL with plain SQL, Alembic migrations** | Every query is visible and tunable, with no ORM in between. Schema changes are versioned and reversible |
| **One OpenAPI contract, typed client generated from it** | The API and the web app cannot drift apart: a breaking change fails the build, not production |
| **Docker for everything, every version pinned** | The same result on every machine and in CI; updates arrive on purpose, through Dependabot |

## Integration problems, handled

| Problem | How, and why | Where |
|---|---|---|
| **Rate limits, both ways** | *Calling Open-Meteo:* at most 5 calls a second, `Retry-After` honoured, every city in one request. *Serving:* at most 10 collections a minute across all callers, then `429` with `Retry-After`: each collection spends Open-Meteo's quota, which refreshes only every 15 minutes. Global, not per IP: behind Docker every caller shares one IP; per-client limits belong to a production gateway. Reads are not limited | `packages/connector-sdk`, `api/rate_limit.py` |
| **Timeouts and retries** | Every call has a timeout. Only what can recover is retried (connection errors, timeouts, 429, 5xx), with exponential backoff, which gives the service room instead of hammering it; a 4xx fails at once. The web app does the same with our API, for reads only: retrying a collection would collect twice | `packages/connector-sdk`, `apps/web/src/lib/api/resilient-fetch.ts` |
| **API inconsistencies, schema changes** | Every response is checked against the connector's contract; known unit changes are converted, not rejected. See [below](#what-is-checked-in-every-response) | `packages/connector-open-meteo`, `collect/quality.py` |
| **Data freshness** | A reading too old, or from the future, is flagged. One row per city and 15-minute observation, Open-Meteo's own refresh rate | `collect/quality.py`, `storage/` |
| **Partial failures** | One bad city never sinks the rest: unknown names, invalid data and outages become the run's `failures`, with the reason | `collect/collector.py` |
| **Idempotent loads** | Re-collecting, or retrying a collection, updates the reading instead of duplicating it (`ON CONFLICT` upsert) | `storage/repository.py` |
| **No duplicate cities** | A known name skips geocoding; a place within 25 km of a known city becomes it | `collect/cities.py` |
| **Authentication** | The SDK takes any `requests` authentication: API key, bearer token, OAuth. Open-Meteo needs none, and this API has none, by design | `packages/connector-sdk` |
| **SQL, structured and semi-structured data** | Plain parameterised SQL: `DISTINCT ON` for each city's latest reading, upserts, `jsonb` for quality issues, `limit`/`offset` pagination | `storage/` |
| **Observability, auditing** | One log line per outgoing call (method, URL, status, duration). Every collection records what was asked, what came back and what failed | `packages/connector-sdk`, `GET /v1/runs` |
| **Easy to integrate** | OpenAPI 3.1 with examples, Scalar reference, RFC 9457 errors listing every invalid field, versioned paths (`/v1`), CORS | `api/` |
| **Tested** | `pnpm test`: pytest for Python (no network; database tests on a real, throwaway PostgreSQL) and Vitest for the web app | `apps/api/tests/`, `packages/*/tests/`, `apps/web` |
| **Security** | No secret in the repository: `.env` (git-ignored) holds the only one, generated on the first run; test databases have none. Every port listens on 127.0.0.1. Security headers and a Content Security Policy on the API and the web app; request bodies capped; parameterised SQL; non-root containers; the API reference's CDN script pinned and checked by hash (SRI). CI fails on any known vulnerability in a dependency | `api/security.py`, `apps/web/next.config.ts`, `.github/workflows/ci.yml` |
| **Configuration** | Every setting from the environment, validated at start-up: `WEATHER_*` for the API (pydantic-settings), and T3 Env in the web app, which keeps server variables out of the browser | `config.py`, `apps/web/src/env.ts`, `.env.example` |
| **Shipped the same way everywhere** | Docker images, CI running every check | `Dockerfile`s, `.github/workflows/ci.yml` |

### What is checked in every response

Open-Meteo is trusted for nothing, but a doubtful value is never silently dropped either. Every
answer lands in one of three cases; none of them stops the other cities or the request.

```mermaid
flowchart LR
    IN(["Open-Meteo answer<br/>for one city"]):::ext --> U{"Usable?<br/>fields, types,<br/>units, one per city"}
    U -- no --> BAD["🔴 <b>Unusable</b><br/>not stored;<br/>listed in the run's failures"]:::bad
    U -- yes --> PL{"Plausible?<br/>range, age,<br/>distance"}
    PL -- no --> SUS["🟡 <b>Suspect</b><br/>stored and served,<br/>with the reasons"]:::warn
    PL -- yes --> OK["🟢 <b>OK</b><br/>stored and served"]:::ok

    classDef ext fill:#475569,stroke:#334155,color:#fff
    classDef bad fill:#dc2626,stroke:#b91c1c,color:#fff
    classDef warn fill:#d97706,stroke:#b45309,color:#fff
    classDef ok fill:#16a34a,stroke:#15803d,color:#fff
```

| Case | Example | What happens |
|---|---|---|
| **OK** | Plausible values, current, for the right place | Stored and served with `quality.status: "ok"` |
| **Suspect** | Humidity 140 %, temperature beyond Earth's records, a reading 5 hours old or in the future, data for a point 300 km away | **Kept**, stored and served with `quality: {"status": "suspect", "issues": [...]}`. The web app marks the row and shows why |
| **Unusable** | A missing field, a value that is not a number, an unknown unit, fewer answers than cities | Not stored: it has no value to show. Reported in the run's `failures`, with the reason |

Known unit changes are converted instead of rejected: °F to °C, km/h, mph and knots to m/s.

## The web app

It reads only the API, with TypeScript types generated from its OpenAPI contract, and shows a clear
page when the API is down.

| What it shows | How |
|---|---|
| **The moment, in one sentence** | The warmest, coldest, most humid and windiest city. A °C/°F toggle changes this summary only; the ranking always shows both units |
| **The ranking** | By temperature, humidity or wind, either order; each city's bar in the colour of its temperature. Suspect readings are marked, with the reason |
| **Freshness** | Every reading's age: fresh up to 30 minutes (two Open-Meteo refreshes), then ageing, then stale after 3 hours, time to collect again |
| **Collections, as audit records** | Open one to see each city it asked for, what came back and why anything failed |
| **A page per city** | The last 24 hours as charts, and every reading behind them |
| **Fast, without hammering the API** | Reads are cached by Next.js (`"use cache"`). A collection from the app expires them at once (`updateTag`); one made elsewhere shows within a minute |
| **Any screen, dark or light** | On a phone the ranked metric keeps its column and the others move under the city. The API draws the matplotlib chart for either theme (`?theme=light`) |

## Using the API

### In the browser

<http://localhost:8000/docs> is the interactive reference (Scalar, a modern take on Swagger UI). It
sends real requests:

1. Open <http://localhost:8000/docs>.
2. In the left menu, pick an endpoint, such as **Runs → Collect the current weather**.
3. Click **Test**: a panel opens with an example request ready.
4. Change what you want: the JSON body (`{"cities": ["Lisbon", "Tokyo"]}`) or the query parameters.
5. Click **Send**. The response shows below, with its status (`201 Created`).
6. Then try **Weather → Rank the latest weather of each city** with `sort_by=humidity`.

### From Postman, Insomnia or the terminal

In **Postman** or **Insomnia**, import <http://localhost:8000/openapi.json> to get every endpoint
ready to call.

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
| `GET /v1/weather/charts/{metric}.{png,svg}` | Chart of `temperature`, `humidity` or `wind_speed`, for a dark or light page (`theme`) |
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
