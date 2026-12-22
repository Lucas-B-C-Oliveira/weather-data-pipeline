# Weather Data Pipeline

A solution to the *Weather Data Scraping Exercise*: it collects the current weather of any city
from [Open-Meteo](https://open-meteo.com), processes it with pandas and exports `weather_data.csv`
and charts. On top of the exercise's script, a REST API serves the data and a web app shows it.

**Contents.** Every section opens on click.

1. [Run it](#run-it): what you need, start
2. [Use it](#use-it): the script, the API, the web app
3. [The exercise, item by item](#the-exercise)
4. [Beyond the exercise](#beyond-the-exercise): how it works, why it is built this way,
   integration problems, what is checked in every response, the web app in depth, connectors,
   swappable libraries, file names, every command
5. [Appendix: installing the tools](#installing-the-tools): Git, Docker, Node.js, pnpm, uv

<a name="run-it"></a>

<details>
<summary><h2>1. Run it</h2></summary>

<dl><dd>

<details>
<summary><h3>What you need</h3></summary>

<dl><dd>

| Tool | Version | Used for |
|---|---|---|
| [Git](#install-git) | any | Cloning the repository |
| [Docker](#install-docker) | 24 or newer, with Compose | Running PostgreSQL, the API and the web app |
| [Node.js](#install-node) | 26.15.1 (LTS) | Running the project's commands |
| [pnpm](#install-pnpm) | 10.34.10 | Installing and running the workspaces |
| [uv](#install-uv) (brings Python) | 0.14.0 | Only for `pnpm test` and for the script without Docker |

Each tool links to its install commands for macOS, Linux and Windows, at the end.

</dd></dl>

</details>

<details>
<summary><h3>Start</h3></summary>

<dl><dd>

```bash
git clone https://github.com/Lucas-B-C-Oliveira/weather-data-pipeline.git
cd weather-data-pipeline
cp .env.example .env
pnpm install
pnpm start
```

On Windows (PowerShell), copy the file with:

```powershell
Copy-Item .env.example .env
```

`.env` holds the database password and never reaches Git: leave `POSTGRES_PASSWORD` empty and
`pnpm start` fills in a random one.

Start everything, in production mode. It builds the production images, starts PostgreSQL, applies
the migrations, collects the exercise's 10 cities when the database is empty, then starts the API and
the web app. Safe to run every time:

```bash
pnpm start
```

It prints where everything is; usually:

| Open | URL |
|---|---|
| Web app | <http://localhost:3000> |
| API reference | <http://localhost:8000/docs> |

Stop everything:

```bash
pnpm down
```

Develop with hot reload (the same services; every code change reloads the API or the web app):

```bash
pnpm dev
```

Run every test, on a throwaway database:

```bash
pnpm test
```

**Only the exercise's script**, without Docker or a database:

```bash
cd apps/api && uv run weather
```

</dd></dl>

</details>

</dd></dl>

</details>

<a name="use-it"></a>

<details>
<summary><h2>2. Use it</h2></summary>

<dl><dd>

<details>
<summary><h3>The script</h3></summary>

<dl><dd>

No Docker or database needed. Go to the API's folder:

```bash
cd apps/api
```

Collect the exercise's 10 cities, hottest first:

```bash
uv run weather
```

Any city, located by name:

```bash
uv run weather --cities Lisbon "New York" Nairobi
```

Least humid first:

```bash
uv run weather --sort-by humidity --order asc
```

Each run prints the ranking and saves `output/weather_data.csv` and a chart.

</dd></dl>

</details>

<details>
<summary><h3>The API</h3></summary>

<dl><dd>

**In the browser**, at <http://localhost:8000/docs> (Scalar, an interactive reference like Swagger
UI):

1. Pick an endpoint in the left menu, such as **Collection runs → Collect the current weather**.
2. Click **Test**, change the body or the parameters if you like, and click **Send**.
3. The response shows below, with its status (`201 Created`).

<img src="docs/screenshots/api-reference.jpg" alt="The API reference: POST /v1/collection-runs with its example request and responses" width="72%">

**In Postman or Insomnia**, import <http://localhost:8000/openapi.json>.

**From a terminal.** Collect the exercise's 10 cities:

```bash
curl -X POST localhost:8000/v1/collection-runs
```

Rank them, least humid first:

```bash
curl 'localhost:8000/v1/weather?sort_by=humidity&order=asc'
```

Download the same ranking as the exercise's CSV:

```bash
curl -OJ localhost:8000/v1/weather.csv
```

Download it as a chart:

```bash
curl -OJ localhost:8000/v1/weather/charts/temperature.png
```

| Endpoint | Returns | Main parameters |
|---|---|---|
| `POST /v1/collection-runs` | The new collection run (`201`, with `Location`): status, cities collected, failures and why | Body `{"cities": ["Lisbon"]}`; no body collects the exercise's 10 |
| `GET /v1/collection-runs` | Past collection runs, newest first, paginated | `limit`, `offset` |
| `GET /v1/collection-runs/{id}` | One collection run | `id` |
| `GET /v1/weather` | The latest reading of each city, ranked, with °F and mph | `sort_by`, `order`, `limit`, `city` |
| `GET /v1/weather.csv` | The same ranking, as the exercise's CSV | As above, plus `temperature_unit`, `wind_speed_unit` |
| `GET /v1/weather/charts/{metric}.{png,svg}` | A bar chart of `temperature`, `humidity` or `wind_speed` | `order`, `limit`, `city`, `theme`, `temperature_unit`, `wind_speed_unit` |
| `GET /v1/readings` | Every stored reading, newest first, paginated | `city`, `limit`, `offset` |
| `GET /v1/cities` | The exercise's 10 cities, with coordinates | None |
| `GET /v1/locations` | Places matching a name, with coordinates (Open-Meteo geocoding) | `name`, `limit` |
| `GET /health` | Whether the API and its database are up | None |

</dd></dl>

</details>

<details>
<summary><h3>The web app</h3></summary>

<dl><dd>

<http://localhost:3000>. It works on phones, tablets and wide screens, in a dark or a light theme.

- **Collect**: name cities (Lisbon, Nairobi…) or leave the field empty for the exercise's 10.
- **Rank** by temperature, humidity or wind, highest or lowest first; download the CSV or the chart.
- **Units**: °C, °F or both; m/s, mph or both. They apply to the summary, tables, charts and CSV.
- **Click a city** for its last 24 hours; **open a collection** to see what came back and why
  anything failed.

<p>
  <img src="docs/screenshots/web-desktop.png" alt="The web app: the warmest city in one sentence, a spectrum of every city, the ranking and the collections" width="72%">
  <img src="docs/screenshots/web-phone.png" alt="The same page on a phone" width="24%">
</p>

<img src="docs/screenshots/web-city.png" alt="A city's page: its latest reading and the last 24 hours as charts" width="72%">

</dd></dl>

</details>

</dd></dl>

</details>

<a name="the-exercise"></a>

<details>
<summary><h2>3. The exercise, item by item</h2></summary>

<dl><dd>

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

</dd></dl>

</details>

<a name="beyond-the-exercise"></a>

<details>
<summary><h2>4. Beyond the exercise</h2></summary>

<dl><dd>

Each topic opens on click.

<details>
<summary><h3>How it works</h3></summary>

<dl><dd>

An ETL pipeline: **extract** the weather (`collect/`), **transform** it with pandas (`process/`),
**load** it into a CSV and charts (`export/`) and PostgreSQL (`storage/`).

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
    C -- "POST /v1/collection-runs" --> DB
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

- **Script**: collect → process → export, straight to `weather_data.csv`.
- **API**: `POST /v1/collection-runs` collects and stores; every read ranks the stored readings with pandas.
- **Web app**: not a step of the pipeline but its consumer, downstream. It reads only the API.

| Workspace | What it is |
|---|---|
| [`apps/api`](apps/api) | The exercise's script, the pipeline and the REST API. Details in [its README](apps/api/README.md) |
| [`apps/web`](apps/web) | Ranks the cities, collects new ones, shows each city's history and every collection. It only talks to the API |
| [`packages/connector-sdk`](packages/connector-sdk) | The reusable base of every connector. It knows HTTP, not weather |
| [`packages/connector-open-meteo`](packages/connector-open-meteo) | The Open-Meteo connector. It knows Open-Meteo, not this project |
| [`packages/file-naming`](packages/file-naming) | One naming rule for every generated file (below) |
| [`packages/charts`](packages/charts) | Bar charts behind a port; matplotlib is one adapter (below) |

</dd></dl>

</details>

<details>
<summary><h3>Why it is built this way</h3></summary>

<dl><dd>

| Decision | Why |
|---|---|
| **Extract, transform and load as separate steps (ETL)** | Each step changes for its own reason: a new source touches only `collect/`, a new metric only `process/`, a new format only `export/`. Each is tested alone |
| **Store what was collected, transform on read** | A new ranking, unit or format works on every past reading, with no need to collect again |
| **SDK → connector → adapter** | HTTP problems are solved once, in the SDK, for every API. A connector knows one API and fits any project. Only the adapter knows ours. A new source is one connector plus one adapter |
| **Every library behind a port** | Swapping matplotlib, pandas, requests or PostgreSQL touches one place; tests use fakes, with no network |
| **PostgreSQL with plain SQL, Alembic migrations** | Every query is visible and tunable, with no ORM in between. Schema changes are versioned and reversible |
| **One OpenAPI contract, typed client generated from it** | The web app's types are generated from the API's OpenAPI document, and CI fails if either is out of date: a breaking API change breaks the build, never production |
| **Docker for everything, every version pinned** | The same result on every machine and in CI; updates arrive on purpose, through Dependabot |

</dd></dl>

</details>

<details>
<summary><h3>Integration problems, handled</h3></summary>

<dl><dd>

| Problem | How, and why | Where |
|---|---|---|
| **Rate limits, both ways** | *Calling Open-Meteo:* at most 5 calls a second, `Retry-After` honoured, every city in one request. *Serving:* at most 10 collections a minute across all callers, then `429` with `Retry-After`: each collection spends Open-Meteo's quota, which refreshes only every 15 minutes. Global, not per IP: behind Docker every caller shares one IP; per-client limits belong to a production gateway. Reads are not limited | `packages/connector-sdk`, `api/rate_limit.py` |
| **Timeouts and retries** | Every call has a timeout. Only what can recover is retried (connection errors, timeouts, 429, 5xx), with exponential backoff, which gives the service room instead of hammering it; a 4xx fails at once. The web app does the same with our API, for reads only: retrying a collection would collect twice | `packages/connector-sdk`, `apps/web/src/lib/api/resilient-fetch.ts` |
| **API inconsistencies, schema changes** | Every response is checked against the connector's contract; known unit changes are converted, not rejected. See *What is checked in every response* | `packages/connector-open-meteo`, `collect/quality.py` |
| **Data freshness** | A reading too old, or from the future, is flagged. One row per city and 15-minute observation, Open-Meteo's own refresh rate | `collect/quality.py`, `storage/` |
| **Partial failures** | One bad city never sinks the rest: unknown names, invalid data and outages become the run's `failures`, with the reason | `collect/collector.py` |
| **Idempotent loads** | Re-collecting, or retrying a collection, updates the reading instead of duplicating it (`ON CONFLICT` upsert) | `storage/repository.py` |
| **No duplicate cities** | A known name skips geocoding; a place within 25 km of a known city becomes it | `collect/cities.py` |
| **Authentication** | The SDK takes any `requests` authentication: API key, bearer token, OAuth. Open-Meteo needs none, and this API has none, by design | `packages/connector-sdk` |
| **SQL, structured and semi-structured data** | Plain parameterised SQL: `DISTINCT ON` for each city's latest reading, upserts, `jsonb` for quality issues, `limit`/`offset` pagination | `storage/` |
| **Observability, auditing** | One log line per outgoing call (method, URL, status, duration). Every collection records what was asked, what came back and what failed | `packages/connector-sdk`, `GET /v1/collection-runs` |
| **HTTP by the book** | Plural resources, `201` with `Location`, versioned paths (`/v1`), pagination. RFC 9457 errors: `400` malformed JSON, `413` body too large, `415` not JSON, `422` invalid fields (each one listed), `404`, `405` with `Allow`, `429` with `Retry-After`. `HEAD` wherever `GET`. OpenAPI 3.1 with examples, CORS | `api/` |
| **Tested** | `pnpm test`: pytest for Python (no network; database tests on a real, throwaway PostgreSQL) and Vitest for the web app | `apps/api/tests/`, `packages/*/tests/`, `apps/web` |
| **Security** | No secret in the repository: `.env` (git-ignored) holds the only one, generated on the first run; test databases have none. Every port listens on 127.0.0.1. Security headers and a Content Security Policy on the API and the web app; request bodies capped; parameterised SQL; non-root containers; the API reference's CDN script pinned and checked by hash (SRI). CI fails on any known vulnerability in a dependency | `api/security.py`, `apps/web/next.config.ts`, `.github/workflows/ci.yml` |
| **Configuration** | Every setting from the environment, validated at start-up: `WEATHER_*` for the API (pydantic-settings), and T3 Env in the web app, which keeps server variables out of the browser | `config.py`, `apps/web/src/env.ts`, `.env.example` |
| **Shipped the same way everywhere** | Docker images, CI running every check | `Dockerfile`s, `.github/workflows/ci.yml` |

</dd></dl>

</details>

<details>
<summary><h3>What is checked in every response</h3></summary>

<dl><dd>

Open-Meteo is trusted for nothing, but a doubtful value is never silently dropped either.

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

</dd></dl>

</details>

<details>
<summary><h3>The web app, in depth</h3></summary>

<dl><dd>

| What | How |
|---|---|
| **Units** | °C, °F or both; m/s, mph or both, kept in cookies so pages render in them from the first byte. The API draws the chart and writes the CSV in them; the exercise's `weather_data.csv` always keeps its six columns |
| **Freshness** | Every reading's age: fresh up to 30 minutes (two Open-Meteo refreshes), ageing, then stale after 3 hours |
| **Collections, as audit records** | Each city a collection asked for, what came back and why anything failed |
| **Fast, without hammering the API** | Reads are cached by Next.js (`"use cache"`). A collection from the app expires them at once (`updateTag`); one made elsewhere shows within a minute |
| **Any screen, dark or light** | On a phone the ranked metric keeps its column and the others move under the city. The API draws the chart for either theme |

</dd></dl>

</details>

<details>
<summary><h3>SDK, connectors and adapters</h3></summary>

<dl><dd>

Getting data from an external API takes three layers, each knowing a little more about this
project, and nothing about the layer above it. A new source is one connector plus one adapter.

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

</dd></dl>

</details>

<details>
<summary><h3>Swappable libraries</h3></summary>

<dl><dd>

| Library | Boundary | Replacing it means |
|---|---|---|
| matplotlib | `ChartRenderer` port in `packages/charts`; `MatplotlibRenderer` is the adapter | Writing another adapter |
| pandas | Used only inside `process/report.py` (and `export/csv.py`, which writes the DataFrame as the exercise asks); everything else gets typed `ReportRow`s | Rewriting those two files |
| requests | Used only inside `packages/connector-sdk` | Rewriting the SDK's `HttpClient` |
| PostgreSQL (psycopg) | `WeatherRepository` port; `PostgresWeatherRepository` is the adapter | Writing another repository |

</dd></dl>

</details>

<details>
<summary><h3>File names</h3></summary>

<dl><dd>

Every generated file (CSV, PNG, SVG) is named by one rule, in `packages/file-naming`:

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

</dd></dl>

</details>

<details>
<summary><h3>Every command</h3></summary>

<dl><dd>

Every service, production images (what CI builds):

```bash
pnpm start
```

Every service, with hot reload:

```bash
pnpm dev
```

Stop every service:

```bash
pnpm down
```

Every test, database tests included, on a throwaway PostgreSQL:

```bash
pnpm test
```

Lint, type check and tests (database tests skipped without a database):

```bash
pnpm check
```

Apply the pending migrations:

```bash
pnpm db:migrate
```

Undo the last migration:

```bash
pnpm db:rollback
```

Show the migration the database is at:

```bash
pnpm db:status
```

Collect the exercise's 10 cities again:

```bash
pnpm db:seed
```

Delete every row and table, then migrate again:

```bash
pnpm db:reset
```

Open `psql` on the database:

```bash
pnpm db:shell
```

</dd></dl>

</details>

</dd></dl>

</details>

<a name="installing-the-tools"></a>

## Appendix: installing the tools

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

<a name="install-git"></a>

<details>
<summary><h3>Git</h3></summary>

<dl><dd>

macOS:

```bash
xcode-select --install
```

Linux (Debian, Ubuntu):

```bash
sudo apt update && sudo apt install -y git
```

Linux (Fedora):

```bash
sudo dnf install -y git
```

Windows:

```powershell
winget install --id Git.Git -e
```

</dd></dl>

</details>

<a name="install-docker"></a>

<details>
<summary><h3>Docker</h3></summary>

<dl><dd>

Every option below includes Docker Compose. Docker must be running before `pnpm start`.

macOS, [OrbStack](https://orbstack.dev/download) (lighter):

```bash
brew install --cask orbstack
```

or [Docker Desktop](https://www.docker.com/products/docker-desktop/):

```bash
brew install --cask docker
```

No Homebrew? Get it at <https://brew.sh>, or download either app from its site.

Linux, then log out and in again:

```bash
curl -fsSL https://get.docker.com | sh
```

```bash
sudo usermod -aG docker $USER
```

Windows: install WSL, restart, then Docker Desktop:

```powershell
wsl --install
```

```powershell
winget install -e --id Docker.DockerDesktop
```

</dd></dl>

</details>

<a name="install-node"></a>

<details>
<summary><h3>Node.js</h3></summary>

<dl><dd>

Through [fnm](https://github.com/Schniz/fnm), which keeps Node versions apart per project. npm comes
with Node.

macOS:

```bash
brew install fnm
```

Linux:

```bash
curl -fsSL https://fnm.vercel.app/install | bash
```

Windows:

```powershell
winget install Schniz.fnm
```

Then, on every system, in a new terminal:

```bash
fnm install 26.15.1
```

```bash
fnm default 26.15.1
```

Using [asdf](https://asdf-vm.com) instead? Run this in the repository; it reads `.tool-versions`:

```bash
asdf install
```

</dd></dl>

</details>

<a name="install-pnpm"></a>

<details>
<summary><h3>pnpm</h3></summary>

<dl><dd>

On every system, once Node is installed:

```bash
npm install --global pnpm@10.34.10
```

</dd></dl>

</details>

<a name="install-uv"></a>

<details>
<summary><h3>uv and Python</h3></summary>

<dl><dd>

Only for `pnpm test` and for the script without Docker: Docker brings its own Python. uv downloads
the right Python (3.14.11, from `.python-version`) by itself the first time it runs.

macOS, Linux:

```bash
curl -LsSf https://astral.sh/uv/0.14.0/install.sh | sh
```

Windows:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/0.14.0/install.ps1 | iex"
```

</dd></dl>

</details>
