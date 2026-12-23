# Weather Data Pipeline

A solution to the *Weather Data Scraping Exercise*: a Python script collects the current weather of
any city from [Open-Meteo](https://open-meteo.com), processes it with pandas and saves
`weather_data.csv` and a chart. Beyond the exercise, a REST API stores and serves the data and a web
app shows it, to show the problems an integration team meets every day.

1. [Try it in 5 minutes](#try-it)
2. [The script](#the-script): where it is in the code, its options, its CSV
3. [The exercise, item by item](#the-exercise)
4. [Beyond the exercise](#beyond-the-exercise)
5. [The API, the web app and every command](#use-it)
6. [Common problems](#common-problems)
7. [Appendix: installing the tools](#installing-the-tools)

More detail on every design choice: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

<a name="try-it"></a>

## 1. Try it in 5 minutes

<a name="what-you-need"></a>

**0. Install the tools for the script:** [Git](#install-git) and [uv](#install-uv) (uv 0.14.0
brings Python 3.14 by itself). Each link opens the install commands for Windows, macOS and Linux.

**1. Clone the repository.**

```bash
git clone https://github.com/Lucas-B-C-Oliveira/weather-data-pipeline.git
```

```bash
cd weather-data-pipeline
```

**2. Run the exercise's script.**

```bash
cd apps/api
```

```bash
uv run weather
```

The first run downloads Python and the dependencies (about a minute). Then it prints the 10 cities
of the exercise, hottest first, and ends with:

```
INFO Saved output/weather_data.csv and output/weather-chart_2026-12-23_18-03-09_temperature-ranked-desc_w51xib.png
INFO Weather data by Open-Meteo.com (https://open-meteo.com/), locations from GeoNames ...
```

Any city works too: `uv run weather --cities Lisbon "Springfield, IL" Tokyo`.

**3. Look at the output.**

```bash
cat output/weather_data.csv
```

Seven columns: the exercise's six, then `Valid At (UTC)`. The chart is the PNG next to it. A
sample of both is in [`docs/sample-output`](docs/sample-output). The `output` folder is ignored by
Git.

Where each part of the script is in the code, and every option: [The script](#the-script).

**4. Start the API, the database and the web app.** This needs more tools:
[Docker](#install-docker) (Compose v2 or newer, running), [Node.js 26.15.1 with npm, and pnpm
10.34.10](#install-node). Open Docker Desktop and wait until it says the engine is running.
Back at the repository's root:

```bash
cd ../..
```

```bash
pnpm install
```

```bash
pnpm start
```

The first run builds the images (a few minutes). It prints where each service is, then keeps running
in this terminal, showing the services' logs. It is ready when the log shows `Ready` from `web-1`.

```
Web app     http://localhost:3000/
API docs    http://localhost:8000/docs
PostgreSQL  postgresql://localhost:5432 (user and password in .env)
```

A port already taken moves to the next free one; the printed address is the one to use. When the
database is empty, it first collects the exercise's 10 cities, so there is data to see.

**5. Open the API reference** at <http://localhost:8000/docs>. Pick **Collection runs → Collect
the current weather**, click **Test**, then **Send**: the answer is `201 Created`, with the cities
collected.

**6. Open the web app** at <http://localhost:3000>. Type `Lisbon`, press Enter, then **Collect weather**:
Lisbon appears in the ranking, marked "Just collected".

**7. Stop everything.** Press `Ctrl+C` in the terminal running `pnpm start`, then:

```bash
pnpm down
```

The data stays in a Docker volume for the next `pnpm start`.

<a name="the-script"></a>

## 2. The script

`uv run weather`, from `apps/api`. No Docker or database needed.

**Read it in 5 minutes.** These five places are the whole exercise:

1. [`main()`](apps/api/src/weather/cli.py#L48): the four steps in order (input, retrieve, process and display, save). The
   module's docstring explains each one.
2. [`retrieve()`](apps/api/src/weather/cli.py#L107): finds each city, then gets the weather of all of them in one request.
3. [`current_conditions()`](packages/connector-open-meteo/src/open_meteo/client.py#L227): the request to Open-Meteo, made with `requests`
   ([the call](packages/connector-open-meteo/src/open_meteo/client.py#L238)).
4. [`process()`](apps/api/src/weather/cli.py#L123): pandas converts °C to °F and m/s to mph
   ([`report.py`](apps/api/src/weather/process/report.py#L24)) and ranks the cities ([`rank_cities()`](apps/api/src/weather/process/report.py#L137)).
5. [`save()`](apps/api/src/weather/cli.py#L138): writes `weather_data.csv` ([`to_csv()`](apps/api/src/weather/export/csv.py#L45)) and the chart.

What sits under these calls (the connector SDK: timeouts, retries, quotas) goes beyond the
exercise and is not needed to evaluate it: [Beyond the exercise](#beyond-the-exercise).

Options:

| Command | Does |
|---|---|
| `uv run weather` | The exercise's 10 cities, hottest first |
| `uv run weather --cities Lisbon "New York"` | Any city, located by name |
| `uv run weather --cities "Springfield, IL"` | One of several namesakes |
| `uv run weather --sort-by humidity --order asc` | Least humid first |
| `uv run weather --limit 3` | The first 3 only |
| `uv run weather --output-dir results` | Saves somewhere else |
| `uv run weather --help` | Every option |

In a terminal the ranking is a coloured table, each temperature in its colour from cold to hot;
redirected to a file or piped, it is plain text. Colours also go with `NO_COLOR=1`.

<img src="docs/screenshots/script-terminal.svg" alt="uv run weather in a terminal: the 10 cities ranked, hottest first, temperatures coloured" width="72%">

A name shared by several cities prints which one was taken and how to name the others. An invalid
setting or output folder stops the script in one line, an invalid option with argparse's usage
and error, all before any call to Open-Meteo.

The CSV's columns:

| Column | Meaning |
|---|---|
| `City` | The name, with region and country when the name alone is ambiguous |
| `Temperature (C)` | Air temperature 2 m above ground, from Open-Meteo |
| `Temperature (F)` | `°C × 9/5 + 32`, calculated with pandas, rounded to 1 decimal |
| `Humidity (%)` | Relative humidity 2 m above ground, a whole number |
| `Wind Speed (m/s)` | Wind speed 10 m above ground, from Open-Meteo |
| `Wind Speed (mph)` | `m/s × 2.236936`, calculated with pandas, rounded to 1 decimal |
| `Valid At (UTC)` | The time the values are valid for |

Every measurement has 1 decimal, humidity none. `Valid At (UTC)` comes after the exercise's six
columns: rows collected at different times must not read as one moment.

<a name="the-exercise"></a>

## 3. The exercise, item by item

Each link opens the line that does it.

| Asked | Done | Where |
|---|---|---|
| Temperature, wind and humidity from Open-Meteo | ✅ One request for every city | [`client.py:227`](packages/connector-open-meteo/src/open_meteo/client.py#L227), called by [`open_meteo.py:107`](apps/api/src/weather/collect/adapters/open_meteo.py#L107) |
| Use `requests` | ✅ Through the connector | [`client.py:238`](packages/connector-open-meteo/src/open_meteo/client.py#L238) (the call); [`http.py:43`](packages/connector-sdk/src/connector_sdk/http.py#L43) (the SDK that wraps `requests`) |
| At least 10 cities, from the attached list | ✅ The 10 attached cities, same coordinates | [`cities.py:18`](apps/api/src/weather/collect/cities.py#L18) |
| Bonus: lat/long from the city name | ✅ Open-Meteo geocoding, for any other city | [`client.py:262`](packages/connector-open-meteo/src/open_meteo/client.py#L262), used by [`collector.py:240`](apps/api/src/weather/collect/collector.py#L240) |
| pandas DataFrame | ✅ | [`report.py:159`](apps/api/src/weather/process/report.py#L159) |
| °F and mph | ✅ `celsius_to_fahrenheit()`, `mps_to_mph()` | [`report.py:24`](apps/api/src/weather/process/report.py#L24), [`report.py:28`](apps/api/src/weather/process/report.py#L28) |
| Filter or rank cities | ✅ By temperature, humidity or wind, either order, top N | [`report.py:137`](apps/api/src/weather/process/report.py#L137) |
| Export `weather_data.csv` | ✅ The example's six columns, then `Valid At (UTC)` | [`csv.py:56`](apps/api/src/weather/export/csv.py#L56) |
| `dotenv` | ✅ `WEATHER_*` settings from `apps/api/.env` | [`config.py:20`](apps/api/src/weather/config.py#L20), [`.env.example`](apps/api/.env.example) |
| Input → retrieve → process and display → save | ✅ Four small steps | [`cli.py:48`](apps/api/src/weather/cli.py#L48): [input](apps/api/src/weather/cli.py#L66), [retrieve](apps/api/src/weather/cli.py#L107), [process](apps/api/src/weather/cli.py#L123), [save](apps/api/src/weather/cli.py#L138) |
| Submit the CSV | ✅ From a real run | [`docs/sample-output/weather_data.csv`](docs/sample-output/weather_data.csv) |
| Comments and a README | ✅ The script's docstring walks its four steps | [`cli.py:1`](apps/api/src/weather/cli.py#L1), this file |
| Bonus: matplotlib chart | ✅ One bar per city, coloured by value | [`matplotlib_renderer.py:29`](packages/charts/src/charts/matplotlib_renderer.py#L29), [`charts.py:58`](apps/api/src/weather/export/charts.py#L58), [sample](docs/sample-output) |
| Bonus plus: charts over HTTP | ✅ PNG or SVG | `GET /v1/weather/charts/{metric}.{png,svg}` |
| Bonus plus: CSV over HTTP | ✅ | `GET /v1/weather.csv` |

<a name="beyond-the-exercise"></a>

## 4. Beyond the exercise

The script stands alone: `uv run weather` needs neither Docker nor the database. Everything else
was added to show, on a small case, what a team that maintains many connectors deals with.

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

**Cities with the same name.** There are a dozen Springfields. Every city is stored by its GeoNames
id, never by its name. A name becomes Open-Meteo's first populated place for it, or the first
bearing exactly that name when it is not far smaller, and every run records which place it
became and up to 4 other places it could have meant. "Springfield, IL" or
"Paris, US" picks one, and a city whose name is ambiguous is always shown with its region and
country, in the CSV, the API, the charts and the web app.

**How fresh the data is.** Open-Meteo's current values are model values for a 15-minute step. Each
reading carries the time it is valid for, and the API judges its age on every read: fresh, ageing,
or stale after 3 hours. The web app ranks only the last 3 hours by default, and marks older
readings when it shows them.

**Quotas and retries.** Open-Meteo counts one call per city in a request and allows fewer than
10,000 a day. The connector weighs every request, refuses one that would not fit before sending
it, and sends one at a time, as the free API asks. Timeouts, a deadline per call, and retries with
backoff and `Retry-After` handle a slow or failing Open-Meteo. The API limits collections per
minute, so its callers cannot spend the quota.

**A connector SDK.** [`packages/connector-sdk`](packages/connector-sdk) is what every connector
repeats, written once and tested: the HTTP client above, typed errors that leak no secret, a log
line per attempt, pagination, incremental sync and OAuth 2.0. The Open-Meteo connector uses only
the HTTP client; the rest is covered by the SDK's tests against fake APIs.

**Failures handled.** One bad city never sinks the rest: an unknown name, an invalid answer or an
outage becomes a failure of that city, with the reason, recorded in the run. Every answer from
Open-Meteo is validated; a doubtful value is kept and flagged, an unusable one is refused. A
database that restarts or freezes mid-collection is retried or given up on within a bound, never
waited for forever.

Each of these in depth, with where it lives in the code: [Integration problems, in
depth](docs/ARCHITECTURE.md#integration-problems-in-depth).

<a name="known-limitations"></a>

**Known limitations.**

- The values are a weather model's, not station measurements.
- Open-Meteo's free API is for non-commercial use; a commercial key is supported.
- The quota is counted in the process's memory: a restart starts the count again.
- The API has no authentication, and its rate limits are global, not per client.
- Without a qualifier, a name becomes Open-Meteo's first populated place (or the first bearing
  exactly that name, when not far smaller), which may not be the one meant; the run says which
  it took and how to pick another.
- The CSV keeps the exercise's columns, so it carries no data credit; this README does.
- The SDK's own limits are in [its README](packages/connector-sdk/README.md#known-limitations).

All of them, explained: [Known limitations, in depth](docs/ARCHITECTURE.md#known-limitations-in-depth).

<a name="use-it"></a>

## 5. The API, the web app and every command

### The API

After `pnpm start`. In the browser: <http://localhost:8000/docs> (Scalar, an interactive reference
like Swagger UI). In Postman or Insomnia: import <http://localhost:8000/openapi.json>.

<img src="docs/screenshots/api-reference.jpg" alt="The API reference: POST /v1/collection-runs with its example request and responses" width="72%">

From a terminal:

```bash
curl -X POST localhost:8000/v1/collection-runs
```

```bash
curl 'localhost:8000/v1/weather?sort_by=humidity&order=asc'
```

```bash
curl -OJ localhost:8000/v1/weather.csv
```

```bash
curl -OJ localhost:8000/v1/weather/charts/temperature.png
```

| Endpoint | Returns |
|---|---|
| `POST /v1/collection-runs` | A new collection (`201`): body `{"cities": ["Lisbon"]}`, or none for the 10 |
| `GET /v1/collection-runs` | Past collections, newest first, paginated |
| `GET /v1/collection-runs/{id}` | One collection: what was asked, collected and failed |
| `GET /v1/weather` | Each city's latest reading, ranked, with its age |
| `GET /v1/weather.csv` | The same ranking, as the exercise's CSV |
| `GET /v1/weather/charts/{metric}.{png,svg}` | A bar chart of `temperature`, `humidity` or `wind_speed` |
| `GET /v1/readings` | Every stored reading, newest first, paginated |
| `GET /v1/cities` | Every known city, with id, region, country and coordinates |
| `GET /v1/predefined-cities` | The exercise's 10 cities |
| `GET /v1/locations` | Places with a name, from Open-Meteo's geocoding |
| `GET /health` | Whether the API and its database are up |

Every parameter, answer and error is described in the reference.

### The web app

<http://localhost:3000>, on phones, tablets and wide screens, dark or light.

- **Collect** any city by name, or the exercise's 10 with the field empty.
- **Rank** by temperature, humidity or wind, either order. "Last 3 hours" by default; "All" shows
  every city, each with its age.
- **Download** the CSV or the chart. **Units**: °C, °F or both; m/s, mph or both.
- **Click a city** for its latest readings; **open a collection** to see what came back and why
  anything failed.

<p>
  <img src="docs/screenshots/web-desktop.png" alt="The web app: the warmest city in one sentence, a spectrum of every city, the ranking and the collections" width="72%">
  <img src="docs/screenshots/web-phone.png" alt="The same page on a phone" width="24%">
</p>

### Every command

From the repository's root. They need [Node.js and pnpm](#install-node); the tests and checks
also need [uv](#install-uv) and, for `pnpm test`, [Docker](#install-docker). `pnpm install`
(step 4) comes first.

| Command | Does |
|---|---|
| `pnpm start` | Everything, production images |
| `pnpm down` | Stops everything |
| `pnpm dev` | Everything; a change under `apps/api/src`, `apps/web/src` or `packages` reloads (config files need a restart) |
| `pnpm install` | Installs the workspaces' dependencies, for the commands below |
| `pnpm test` | Every test, on a throwaway database |
| `pnpm check` | Lint, type check and tests (database tests skipped without one) |
| `pnpm build` | Builds the web app (the only workspace with a build step) |
| `pnpm openapi` | Regenerates the OpenAPI document and the web app's types |
| `pnpm db:migrate` | Applies pending migrations |
| `pnpm db:rollback` | Undoes the last migration |
| `pnpm db:status` | Shows the migration the database is at |
| `pnpm db:seed` | Collects the exercise's 10 cities again |
| `pnpm db:reset` | Deletes every table, then migrates again |
| `pnpm db:shell` | Opens `psql` on the database |

<a name="common-problems"></a>

## 6. Common problems

| Problem | Fix |
|---|---|
| `Docker is not running` | Open Docker Desktop or OrbStack, wait until it is up, run the command again |
| Port 3000, 8000 or 5432 taken | Nothing to do: `pnpm start` moves to the next free port and prints it |
| A port must be fixed | `WEB_PORT=4000 pnpm start` (also `API_PORT`, `POSTGRES_PORT`) |
| Windows | Use PowerShell; run one command per line, as above; Docker Desktop needs WSL 2 |
| Windows (cmd, not PowerShell): `cat` not found | `type output\weather_data.csv` |
| Windows: `npm` or `pnpm` says running scripts is disabled | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned -Force`, then run the command again |
| Windows: `node` or `npm` not found | Close the terminal and open a new one after installing Node |
| Apple Silicon | Nothing to do: every image runs natively on arm64 |
| The script says `Invalid setting` | Fix or remove that `WEATHER_*` variable, in the shell or `apps/api/.env` |

<a name="installing-the-tools"></a>

## Appendix: installing the tools

Run the commands in a terminal: Terminal on macOS, your shell on Linux, PowerShell on Windows. Open
a new terminal after installing, then check with:

```bash
git --version
```

```bash
uv --version
```

```bash
docker compose version
```

```bash
node --version
```

```bash
pnpm --version
```

<a name="install-git"></a>

### Git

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

<a name="install-uv"></a>

### uv and Python

uv downloads the right Python (3.14.11, from `.python-version`) the first time it runs.

macOS, Linux:

```bash
curl -LsSf https://astral.sh/uv/0.14.0/install.sh | sh
```

Windows:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/0.14.0/install.ps1 | iex"
```

<a name="install-docker"></a>

### Docker

Every option includes Docker Compose. Docker must be running before `pnpm start`.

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

<a name="install-node"></a>
<a name="install-pnpm"></a>

### Node.js and pnpm

npm comes with Node.js; pnpm is installed with npm.

Windows (PowerShell; accept the permission prompt):

```powershell
winget install -e --id OpenJS.NodeJS.LTS --version 26.15.1
```

Close the terminal, open a new one, then let PowerShell run npm's and pnpm's scripts (it blocks
them by default; this applies to your user only):

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned -Force
```

```powershell
npm install --global pnpm@10.34.10
```

macOS:

```bash
curl -fsSLO https://nodejs.org/dist/v26.15.1/node-v26.15.1.pkg
```

```bash
sudo installer -pkg node-v26.15.1.pkg -target /
```

```bash
sudo npm install --global pnpm@10.34.10
```

Linux (x64):

```bash
curl -fsSL https://nodejs.org/dist/v26.15.1/node-v26.15.1-linux-x64.tar.xz | sudo tar -xJ -C /usr/local --strip-components=1
```

```bash
sudo npm install --global pnpm@10.34.10
```

### Versions

Every version in this repository is pinned: npm and Python packages, Docker images (by version and
digest), GitHub Actions (by commit) and the runtimes. Dependabot proposes updates for npm, Python,
Docker images and GitHub Actions; Node.js, Python, pnpm, uv, the turbo the web image installs,
pip-audit in CI and the API reference's script are updated by hand. CI runs on GitHub's
`ubuntu-latest`. A security fix to a Python library shared by several packages arrives as one pull
request per package, and pnpm installs no version younger than a day unless it is named in
`minimumReleaseAgeExclude`.

Weather data by [Open-Meteo.com](https://open-meteo.com/) and locations from
[GeoNames](https://www.geonames.org/), both [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/);
for the UK and Ireland, UK Met Office models, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
This project converts units and ranks cities.
