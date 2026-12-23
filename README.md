# Weather Data Pipeline

A solution to the *Weather Data Scraping Exercise*: it collects the current weather of any city
from [Open-Meteo](https://open-meteo.com), processes it with pandas and exports `weather_data.csv`
and charts. On top of the exercise's script, a REST API serves the data and a web app shows it.

**The exercise's script alone** needs only [uv](#install-uv): no Docker, no database. From the
cloned repository:

```bash
cd apps/api && uv run weather
```

It prints the exercise's 10 cities, hottest first, and writes `apps/api/output/weather_data.csv`
and a chart. That folder is ignored by Git, so running the script never changes the repository; the
sample output the exercise asks for is in [`docs/sample-output`](docs/sample-output). Options: [The script](#use-it).

**Contents.** Every section opens on click.

1. [Run it](#run-it): what you need, start, every other command
2. [Use it](#use-it): the script, the API, the web app
3. [The exercise, item by item](#the-exercise)
4. [Beyond the exercise](#beyond-the-exercise): how it works, integration problems
5. [Architecture](docs/ARCHITECTURE.md): why it is built this way, what is checked in every
   response, connectors, swappable libraries, file names, the web app in depth
6. [Appendix: installing the tools](#installing-the-tools): Git, Docker, Node.js, pnpm, uv

<a name="run-it"></a>

<details>
<summary><h2>1. Run it</h2></summary>

<dl><dd>

<a name="what-you-need"></a>

<details>
<summary><h3>What you need</h3></summary>

<dl><dd>

| Tool | Version | Used for |
|---|---|---|
| [Git](#install-git) | any | Cloning the repository |
| [Docker](#install-docker) | With Compose v2 or newer (tested with Engine 29.8 and Compose 5.1); `pnpm dev` needs `docker compose up --watch` | Running PostgreSQL, the API and the web app |
| [Node.js](#install-node) | 26.15.1 (LTS) | Running the project's commands |
| [pnpm](#install-pnpm) | 10.34.10 | Installing and running the workspaces |
| [uv](#install-uv) (brings Python) | 0.14.0 | The script without Docker, and every Python check: `pnpm test`, `pnpm check`, `pnpm lint`, `pnpm typecheck`, `pnpm openapi` |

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

</dd></dl>

</details>

<details>
<summary><h3>Every other command</h3></summary>

<dl><dd>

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

A name may belong to several cities: Open-Meteo's first populated place of that name is collected, and the script says which one and
how to name the others. Add the state, region or country to pick one (US states also by their
abbreviation):

```bash
uv run weather --cities "Springfield, Illinois" "Springfield, MO" "Cambridge, US"
```

Least humid first:

```bash
uv run weather --sort-by humidity --order asc
```

Each run prints the ranking and saves `output/weather_data.csv` and a chart.

The CSV's columns:

| Column | Meaning |
|---|---|
| `City` | City name; with its region and country whenever the name alone does not say which city it is (a namesake is known, or the city was named with a qualifier): `Paris (Texas, United States)`. The same name as in the API (`display_name`), the charts and the web app |
| `Temperature (C)` | Air temperature 2 m above ground, from Open-Meteo |
| `Temperature (F)` | `°C × 9/5 + 32`, calculated with pandas |
| `Humidity (%)` | Relative humidity 2 m above ground |
| `Wind Speed (m/s)` | Wind speed 10 m above ground, requested in m/s from Open-Meteo |
| `Wind Speed (mph)` | `m/s × 2.236936`, calculated with pandas |
| `Valid At (UTC)` | The time the values are valid for: the start of Open-Meteo's 15-minute model interval (current conditions are weather-model values, not station observations). Added after the exercise's six columns: rows collected at different times must not read as one moment |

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
| `POST /v1/collection-runs` | The new collection run (`201`, with `Location`): status, cities collected, failures and why, and which place each name became (with the other places of that name) | Body `{"cities": ["Lisbon", "Springfield, Illinois"]}`; no body collects the exercise's 10 |
| `GET /v1/collection-runs` | Past collection runs, newest first, paginated | `limit`, `offset` |
| `GET /v1/collection-runs/{id}` | One collection run | `id` |
| `GET /v1/weather` | The latest reading of each city, ranked, with °F and mph, and how old it is now (`freshness`) | `sort_by`, `order`, `limit`, `city`, `city_id`, `max_age_minutes` |
| `GET /v1/weather.csv` | The same ranking, as the exercise's CSV, plus the time each row's values are valid for | As above, plus `temperature_unit`, `wind_speed_unit` |
| `GET /v1/weather/charts/{metric}.{png,svg}` | A bar chart of `temperature`, `humidity` or `wind_speed` | `order`, `limit`, `city`, `city_id`, `max_age_minutes`, `theme`, `temperature_unit`, `wind_speed_unit` |
| `GET /v1/readings` | Every stored reading, newest first, paginated | `city`, `city_id`, `limit`, `offset` |
| `GET /v1/cities` | Every known city, with its id, region, country and coordinates; `predefined` marks the exercise's 10 | None |
| `GET /v1/predefined-cities` | The exercise's 10 cities, with ids and coordinates | None |
| `GET /v1/locations` | Places with that name, with id, region, country and coordinates (Open-Meteo geocoding): cities, towns and villages only, never parks, dams or airports, in Open-Meteo's order; 30 searches a minute (a `HEAD` and an invalid search do not count) | `name` (with a qualifier, `Springfield, IL`), `limit` |
| `GET /health` | Whether the API and its database are up | None |

</dd></dl>

</details>

<details>
<summary><h3>The web app</h3></summary>

<dl><dd>

<http://localhost:3000>. It works on phones, tablets and wide screens, in a dark or a light theme.

- **Collect**: name cities (Lisbon, Nairobi, Springfield, Illinois…), one per Enter, or leave the
  field empty for the exercise's 10. Each collection shows which place every name became.
- **Rank** by temperature, humidity or wind, highest or lowest first; download the CSV or the chart.
- **Units**: °C, °F or both; m/s, mph or both. They apply to the summary, tables, charts and CSV.
- **Click a city** for the 24 hours up to its latest reading; **open a collection** to see what came back and why
  anything failed.

<p>
  <img src="docs/screenshots/web-desktop.png" alt="The web app: the warmest city in one sentence, a spectrum of every city, the ranking and the collections" width="72%">
  <img src="docs/screenshots/web-phone.png" alt="The same page on a phone" width="24%">
</p>

<img src="docs/screenshots/web-city.png" alt="A city's page: its latest reading and the 24 hours up to it as charts" width="72%">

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
| Export `weather_data.csv` | ✅ The example's six columns, same names and order, then `Valid At (UTC)` | `export/csv.py` |
| `dotenv` | ✅ `python-dotenv` reads `WEATHER_*` settings from `apps/api/.env`, wherever the command runs from; the one secret, the database URL, has no default and is never logged | `config.py`, [`apps/api/.env.example`](apps/api/.env.example) |
| Program: user input → retrieve → process and display → save CSV | ✅ `weather --cities Lisbon "New York"` | `cli.py` |
| Submit the CSV | ✅ From a real run | [`docs/sample-output/weather_data.csv`](docs/sample-output/weather_data.csv) |
| Comments and a README | ✅ | Code, this file, [apps/api](apps/api/README.md) |
| Bonus: chart with matplotlib | ✅ One bar per city, coloured by value | `export/charts.py`, `packages/charts`, [`docs/sample-output/weather-chart_2026-12-22_23-35-40_temperature-ranked-desc_a3k3ha.png`](docs/sample-output/weather-chart_2026-12-22_23-35-40_temperature-ranked-desc_a3k3ha.png) |
| Bonus plus: charts over HTTP (FastAPI) | ✅ As an image (PNG) or a plot (SVG) | `GET /v1/weather/charts/{metric}.{png,svg}` |
| Bonus plus: CSV download over HTTP | ✅ | `GET /v1/weather.csv` |

</dd></dl>

</details>

<a name="beyond-the-exercise"></a>

<details>
<summary><h2>4. Beyond the exercise</h2></summary>

<dl><dd>

Each topic opens on click. The rest of the design, and why, is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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
| [`packages/connector-sdk`](packages/connector-sdk) | The reusable base of every connector. It knows HTTP, pagination, incremental sync and OAuth 2.0, not weather |
| [`packages/connector-open-meteo`](packages/connector-open-meteo) | The Open-Meteo connector. It knows Open-Meteo, not this project |
| [`packages/file-naming`](packages/file-naming) | One naming rule for every generated file ([File names](docs/ARCHITECTURE.md#file-names)) |
| [`packages/charts`](packages/charts) | Bar charts behind a port; matplotlib is one adapter ([Swappable libraries](docs/ARCHITECTURE.md#swappable-libraries)) |

</dd></dl>

</details>


<details>
<summary><h3>Integration problems, handled</h3></summary>

<dl><dd>

| Problem | How, and why | Where |
|---|---|---|
| **Rate limits, both ways** | *Calling Open-Meteo:* its terms allow fewer than 600 calls a minute, 5,000 an hour and 10,000 a day, and its pricing 300,000 a month. A request is weighed: Open-Meteo counts each place in it as at least one call, so the weather of 10 cities, fetched in one request, spends 10. Each name not predefined adds one geocoding search, its qualifier sent along, or two when a two-letter qualifier finds nothing as a US state or region and is tried as a country ("Haifa, IL"), each counted as one call, since Open-Meteo states no weight for them. Requests are spaced at 5 a second, and any call that would not fit in the minute, the hour, the day or any 31 days is refused before it is sent (`QuotaExhaustedError`, answered `503` with `Retry-After`): waiting hours inside a request helps no one, and Open-Meteo reserves the right to block clients that misuse it. Every attempt is charged, retries included. The count lives in the process's memory, so a restart or another process on the same address is not counted. `Retry-After` honoured. The free API is for non-commercial use only (Open-Meteo's terms); for commercial use the connector takes an API key, sends forecasts to `customer-api.open-meteo.com`, and counts the plan's quota instead of the free tier's. *Serving:* at most 10 collections and 30 place searches (`/v1/locations`) a minute across all callers, then `429` with `Retry-After`: each one spends Open-Meteo's quota. Only a valid request that will call Open-Meteo takes a slot: a `422` or a `HEAD` does not. Global, not per IP: behind Docker every caller shares one IP; per-client limits belong to a production gateway. Reads of our own data are not limited | `packages/connector-sdk`, `packages/connector-open-meteo`, `api/rate_limit.py` |
| **Timeouts and retries** | Every call has two timeouts: 3.05 s to connect (requests' advice) and the configured one for the answer. Only what can recover is retried (connection errors, timeouts, 429, 500, 502, 503, 504), with exponential backoff or the wait `Retry-After` asks for (up to 30 s), plus a small random delay, which gives the service room instead of hammering it. A 429 still refused at the end, or asking for a longer wait, is a spent quota (`QuotaExhaustedError`, carrying that wait); Open-Meteo answers 429 without `Retry-After` to a client with more than 5 requests in flight, so its connector never sends more than 5 at once. Any other 5xx (501, 505...) is the server's lasting answer and fails at once as unavailable; a 4xx fails at once as rejected. The web app retries its own reads of our API in the same spirit, more briefly: twice at most, on network errors and 429, 502, 503, 504 (a 500 from our own API is a bug, not a blip), waiting at most 5 s for `Retry-After`; never a timeout, a cancelled request or a write, since retrying a collection would collect twice | `packages/connector-sdk`, `apps/web/src/lib/api/resilient-fetch.ts` |
| **API inconsistencies, schema changes** | Every response is checked against the connector's contract; known unit changes are converted, not rejected. See [What is checked in every response](docs/ARCHITECTURE.md#what-is-checked-in-every-response) | `packages/connector-open-meteo`, `collect/quality.py` |
| **Data freshness** | Judged twice. At collection, a reading already old or from the future is flagged in `quality`. On every read, each reading gets its age now (`freshness`: fresh, ageing, stale after 3 hours), so a reading collected fresh is never served as current hours later. `max_age_minutes` ranks only recent readings; the CSV says when each row's values are valid. One row per city and 15-minute interval: Open-Meteo's current conditions are weather-model values, valid at the start of a 15-minute interval (15-minutely model data in Central Europe and North America, interpolated from hourly data elsewhere), and its models run again every 1 to 6 hours | `collect/quality.py`, `process/freshness.py`, `storage/` |
| **Partial failures** | One bad city never sinks the rest: unknown names, invalid data and outages become the run's `failures`, with the reason | `collect/collector.py` |
| **Idempotent loads** | Re-collecting, or retrying a collection, updates the reading instead of duplicating it (`ON CONFLICT` upsert) | `storage/repository.py` |
| **Cities by id, not by name** | Every city has its GeoNames id (one stored before ids existed keeps `legacy:<name>` until a run resolves a place of that name within 25 km and stores its weather, which moves its history to the GeoNames id; while the geocoder is unreachable it is collected under its legacy id): two Springfields are two cities, in the database, the API, the CSV and the web app. A name is geocoded, its qualifier sent along, and Open-Meteo's first populated place that fits it is collected (parks, dams and airports are left out); a name needs 2 characters before any comma, as Open-Meteo finds nothing shorter; the run records which place it became and the other places of that name. "Springfield, Illinois" or "Cambridge, US" picks one. A predefined name skips geocoding, and a geocoded place with a predefined id ("Moskva") is that city | `collect/cities.py`, `collect/collector.py` |
| **Authentication** | The SDK takes any `requests` authentication (API key, bearer token) and has OAuth 2.0 built in: client credentials and refresh token, renewed before expiry and after a 401. Open-Meteo needs none, and this API has none, by design | `packages/connector-sdk` |
| **SQL, structured and semi-structured data** | Plain parameterised SQL: `DISTINCT ON` for each city's latest reading, upserts, `jsonb` for quality issues, `limit`/`offset` pagination | `storage/` |
| **Observability, auditing** | One log line per attempt of every outgoing call, retries included: method, URL (secret parameters masked), status or error, duration, attempt number and the wait before the next one. A failure is reported in a few words: host and path, the status and its standard phrase; never the query, credentials or what the API answered (the first 200 characters of that answer go only to the API server's log). The script prints outcomes, one line per failure reason with how many cities it hit. Every collection records what was asked, what came back and what failed | `packages/connector-sdk`, `GET /v1/collection-runs` |
| **HTTP by the book** | Plural resources, `201` with `Location`, versioned paths (`/v1`), pagination. RFC 9457 errors: `400` malformed JSON, `413` body too large, `415` not JSON, `422` invalid fields (each one listed), `404`, `405` with `Allow`, `429` with `Retry-After`, `502` when Open-Meteo fails, `503` when the database is unreachable or Open-Meteo's quota is spent (with `Retry-After` when the wait is known). `HEAD` wherever `GET` (on `/v1/locations` it calls nothing and takes no rate-limit slot). OpenAPI 3.1 with examples, CORS | `api/` |
| **Tested** | `pnpm test`: pytest for Python (no network; database tests on a real, throwaway PostgreSQL) and Vitest for the web app | `apps/api/tests/`, `packages/*/tests/`, `apps/web` |
| **Security** | No secret in the repository: `.env` (git-ignored) holds the only one, generated on the first run; test databases have none. Every port listens on 127.0.0.1. Security headers on every response of the API, errors included, and of the web app; a Content Security Policy on both; the API reference (`/docs`) gets its own, allowing only Scalar's pinned script (by URL and SRI hash) and its inline start-up script (by hash); request bodies capped at 64 KiB by FastAPI's `max_body_size`, counting the bytes actually received (a chunked body declares no length), and a body declared larger refused at once; parameterised SQL; production containers run as a non-root user (the development ones, `pnpm dev`, as root, to write the mounted source); the API reference's CDN script pinned and checked by hash (SRI). CI fails on any known vulnerability in a dependency, except one, ignored on purpose: GHSA-rr9w-vmjp-9cg9, a Pillow crash when `ImageMath` processes a crafted TIFF, since this project never opens an image (it only writes PNGs) and no fixed Pillow exists yet | `api/security.py`, `apps/web/next.config.ts`, `.github/workflows/ci.yml` |
| **Data licence** | Weather data by Open-Meteo.com and locations from GeoNames, both [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); this project converts units and ranks cities. Every chart prints the credit, every API answer carrying the data links the licence and both sources (`Link`, `rel="license"` and `rel="via"`), the web app's footer says it, and the script prints it. The CSV keeps the exercise's columns only, since a credit row would be read as data: this README is its credit | `attribution.py`, `packages/charts`, `apps/web/src/components/attribution.tsx` |
| **Configuration** | Every setting from the environment, validated at start-up: `WEATHER_*` for the API (pydantic-settings; for an Open-Meteo commercial plan `WEATHER_OPEN_METEO_API_KEY` and its monthly allowance `WEATHER_OPEN_METEO_CALLS_PER_MONTH`, and `WEATHER_OPEN_METEO_FORECAST_URL` / `_GEOCODING_URL` for a self-hosted server), and T3 Env in the web app, which keeps server variables out of the browser | `config.py`, `apps/web/src/env.ts`, `.env.example` |
| **Shipped the same way everywhere** | Docker images, CI running every check | `Dockerfile`s, `.github/workflows/ci.yml` |

</dd></dl>

</details>







</dd></dl>

</details>

<a name="installing-the-tools"></a>

## Appendix: installing the tools

Every version in this repository is pinned: npm and Python packages, Docker images (by version and
digest), GitHub Actions (by commit) and the runtimes. Dependabot proposes updates as pull requests
for npm, Python, Docker images and GitHub Actions; the rest (Node.js, Python, pnpm, uv, the turbo
the web image installs, pip-audit in CI and the API reference's script) is updated by hand. CI runs on GitHub's `ubuntu-latest`, which GitHub
updates.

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

For the script without Docker and for every Python check (`pnpm test`, `pnpm check`, `pnpm lint`,
`pnpm typecheck`, `pnpm openapi`); the containers bring their own Python. uv downloads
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
