"""The FastAPI application. Run it with `uvicorn --factory weather.api.app:create_app`."""

import base64
import hashlib
import logging
import re
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

from anyio import to_thread
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from scalar_fastapi import AgentScalarConfig, Theme, get_scalar_api_reference
from starlette.middleware import Middleware
from starlette.types import ASGIApp

from weather.api.bulkhead import QUEUE_SECONDS, install_bulkheads
from weather.api.http_semantics import HttpSemanticsMiddleware
from weather.api.problems import PROBLEM_MEDIA_TYPE, Problem, install_problem_handlers
from weather.api.rate_limit import SlidingWindowLimiter
from weather.api.routes import cities, collection_runs, health, readings, weather
from weather.api.security import MAX_BODY_BYTES, SecurityHeaders
from weather.attribution import DATA_CREDIT
from weather.collect.adapters.open_meteo import (
    OpenMeteoGeocoder,
    OpenMeteoWeatherProvider,
    open_meteo_client,
)
from weather.collect.collector import WeatherCollector
from weather.config import Settings
from weather.runs import RunsInFlight
from weather.storage.repository import (
    CONNECTION_WAIT_SECONDS,
    TRANSACTION_DEADLINE_SECONDS,
    PostgresWeatherRepository,
    open_pool,
)

OPENAPI_PATH = "/openapi.json"
# uvicorn's graceful shutdown: how long it lets running requests finish on SIGTERM. Must match
# `--timeout-graceful-shutdown` in the API's Dockerfile (a test checks both).
UVICORN_GRACEFUL_SECONDS = 35


def run_budget_seconds(settings: Settings) -> float:
    """The longest a collection can take from its request to its answer: waiting for a thread,
    the first database read, calling Open-Meteo (the time limit, plus the last call's deadline),
    and the save. Each database step has one deadline, a connection's wait plus a transaction's,
    that covers its retries on dead connections and, for the save, the look-up after a lost
    COMMIT (`_Step` in `weather.storage.repository`). With the defaults, 5 + 15 + 20 + 15 = 55 s,
    plus any DNS resolution, which no deadline covers (see connector_sdk.transport)."""
    database_step = CONNECTION_WAIT_SECONDS + TRANSACTION_DEADLINE_SECONDS
    open_meteo = settings.collection_time_limit_seconds + settings.open_meteo_deadline_seconds
    return QUEUE_SECONDS + database_step + open_meteo + database_step


def run_drain_seconds(settings: Settings) -> float:
    """How long the lifespan waits for runs still inside after uvicorn's own wait: what the run
    budget leaves beyond it (20 s with the defaults)."""
    return max(0.0, run_budget_seconds(settings) - UVICORN_GRACEFUL_SECONDS)


DESCRIPTION = """
Collects the **current weather** of any city from [Open-Meteo](https://open-meteo.com), processes it
with **pandas** (°F and mph calculated from °C and m/s), stores it in **PostgreSQL** and serves it
as JSON, as the exercise's `weather_data.csv` and as charts.

## How to use it

1. `POST /v1/collection-runs` collects the 10 predefined cities, or the ones you name.
2. `GET /v1/weather` ranks the latest reading of each city by temperature, humidity or wind.
3. `GET /v1/weather.csv` and `GET /v1/weather/charts/{metric}.png` give the same data as a file.

## Conventions

- **Units.** Every reading has metric values and their imperial conversion, side by side.
- **Time.** Timestamps are ISO 8601 in UTC. Every reading carries its `freshness`, judged at the
  moment of the request: a reading hours old is marked `stale`, never served as current.
- **Cities.** A city is its `id` (GeoNames), not its name: two Springfields are two cities.
  `"Springfield, Illinois"` picks one when collecting; `city_id` picks one when reading.
- **Pagination.** The two histories, readings and collection runs, take `limit` and `offset` and
  return `total`. `/v1/weather` takes `limit`; `/v1/cities` lists every known city at once.
- **Errors.** Every error is an [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) problem
  (`application/problem+json`). A `422` lists each invalid parameter in `invalid_params`. A `503`
  means the database cannot be reached, Open-Meteo's call quota is spent (with `Retry-After` when
  known), or the server is busy or shutting down (with `Retry-After`); a `502`, that Open-Meteo
  failed.
- **City names.** `display_name` names a city the same way in every answer, the CSV and the
  charts: its name alone when that identifies it, otherwise with its region and country.
- **No authentication**, by design for this exercise.

## Data and licence

{credit} Every answer that carries the data, JSON, CSV or chart, says so in a `Link` header
(`rel="license"`, `rel="via"`); every chart also prints it under the bars. The CSV keeps the
exercise's columns, so its credit is that header.
"""

TAGS = [
    {
        "name": "Collection runs",
        "description": "Collect the current weather. Each run records its outcome.",
    },
    {"name": "Weather", "description": "The latest reading of each city: JSON, CSV and charts."},
    {"name": "Readings", "description": "The full history of readings, paginated."},
    {
        "name": "Cities",
        "description": "Every known city, the predefined ones, and the lookup of any other.",
    },
    {"name": "Health", "description": "Readiness of the API and its database."},
]


def log_outgoing_calls() -> None:
    """Show this project's and the connector SDK's INFO lines (one per call attempt to
    Open-Meteo) beside uvicorn's own: Python drops them otherwise, as nothing configures the root
    logger.

    Only when nothing else configured logging: a root logger with handlers (a `--log-config`, a
    host application) is left alone, its levels included.
    """
    if logging.getLogger().handlers:
        return
    logging.basicConfig(level=logging.WARNING, format="%(levelname)-9s %(name)s: %(message)s")
    for name in ("weather", "connector_sdk"):
        logging.getLogger(name).setLevel(logging.INFO)


class WeatherApi(FastAPI):
    """FastAPI, plus middleware that wraps the whole application.

    Starlette keeps its `ServerErrorMiddleware`, which answers `500`, "always the outermost
    middleware layer" (starlette.dev/middleware): what `add_middleware` adds never sees that answer.
    `outermost` goes around it, as Starlette's docs recommend for CORS ("wrap the entire Starlette
    application with CORSMiddleware", starlette.dev/middleware/#corsmiddleware), so every answer,
    the `500` included, gets CORS and the security headers; the one exception is the early `413`
    for a declared body over the limit, which the security headers' layer sends itself, outside
    CORS.
    """

    outermost: Sequence[Middleware] = ()

    # Overrides a method of Starlette's (and FastAPI's) that their docs do not describe: a change
    # there would break this silently, so `test_a_500_carries_the_security_headers_and_cors`
    # guards it.
    def build_middleware_stack(self) -> ASGIApp:
        app = super().build_middleware_stack()
        for cls, args, kwargs in reversed(self.outermost):
            app = cls(app, *args, **kwargs)
        return app


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log_outgoing_calls()
        # Both closed at shutdown: the database connections and Open-Meteo's.
        with (
            open_meteo_client(settings) as client,
            open_pool(settings.require_database_url()) as pool,
        ):
            geocoder = OpenMeteoGeocoder(client)
            repository = PostgresWeatherRepository(pool)
            app.state.repository = repository
            app.state.geocoder = geocoder
            app.state.collector = WeatherCollector(
                OpenMeteoWeatherProvider(client),
                geocoder,
                known_cities=repository.known_cities,
            )
            yield
            # uvicorn has already waited for the requests in flight (its graceful shutdown);
            # a collection still running would find the database closed under it: start no
            # more, and wait for those inside.
            await to_thread.run_sync(
                app.state.runs_in_flight.close_and_wait, run_drain_seconds(settings)
            )

    app = WeatherApi(
        title="Weather API",
        version="1.0.0",
        summary="Current weather for any city, from Open-Meteo, processed with pandas.",
        description=DESCRIPTION.replace("{credit}", DATA_CREDIT),
        openapi_tags=TAGS,
        lifespan=lifespan,
        generate_unique_id_function=lambda route: route.name,
        # The reference is served by Scalar at /docs instead of Swagger UI and ReDoc.
        docs_url=None,
        redoc_url=None,
        # Served below, with this server's address added.
        openapi_url=None,
        # Bytes counted as they arrive, chunked or not; reading stops past the limit with a `413`
        # (fastapi.tiangolo.com/advanced/request-body-limits). The largest valid request, 25 city
        # names, is far below it.
        max_body_size=MAX_BODY_BYTES,
    )
    app.state.collection_run_limiter = SlidingWindowLimiter(
        settings.collection_runs_per_minute, window_seconds=60
    )
    app.state.location_search_limiter = SlidingWindowLimiter(
        settings.location_searches_per_minute, window_seconds=60, what="place searches"
    )
    install_bulkheads(app.state)
    app.state.runs_in_flight = RunsInFlight()
    app.state.collection_time_limit_seconds = settings.collection_time_limit_seconds
    install_problem_handlers(app)
    app.add_middleware(HttpSemanticsMiddleware)
    reference_page = _reference_page(app.title)
    app.outermost = [
        Middleware(SecurityHeaders, page_policies={"/docs": reference_policy(reference_page)}),
        # `Location` is exposed, so a browser app can read it after a POST; `Retry-After`, so it
        # can say how long to wait after a 429 or 503.
        Middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type"],
            expose_headers=["Location", "Retry-After"],
        ),
    ]
    for module in (collection_runs, weather, readings, cities, health):
        app.include_router(module.router)

    @app.get("/", include_in_schema=False)
    def redirect_to_docs() -> RedirectResponse:
        return RedirectResponse("/docs")

    @app.get(OPENAPI_PATH, include_in_schema=False)
    def openapi_document(request: Request) -> JSONResponse:
        # The address is the one the caller used, so the examples in the reference, Postman and
        # Insomnia work on whatever port the API took. The committed openapi.json has none.
        server = {"url": str(request.base_url).rstrip("/"), "description": "This server"}
        return JSONResponse({**app.openapi(), "servers": [server]})

    @app.get("/docs", include_in_schema=False)
    def api_reference() -> HTMLResponse:
        return HTMLResponse(reference_page)

    app.openapi = lambda: _openapi_with_problems(app)  # type: ignore[method-assign]
    return app


# The reference's script, pinned like every other dependency and checked by the browser against
# its hash (Subresource Integrity): a changed file on the CDN is refused, not run.
SCALAR_VERSION = "1.89.0"
SCALAR_JS_URL = f"https://cdn.jsdelivr.net/npm/@scalar/api-reference@{SCALAR_VERSION}/dist/browser/standalone.js"
SCALAR_JS_INTEGRITY = "sha384-xe2T/vWpnA8/GyHv6E94/qAF/Ajwj9UzVI2Q5fRon0voFzu5RRIIc+3+XDsFp5zB"
# Inline, so opening the reference asks no third party for an icon.
THERMAL_COLORS = ("5aa9ff", "79d3e6", "a8e6b5", "ffc766", "ff7a59")
FAVICON = (
    "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 5 4'>"
    + "".join(
        f"<rect x='{i}' width='1' height='4' fill='%23{color}'/>"
        for i, color in enumerate(THERMAL_COLORS)
    )
    + "</svg>"
)


def _reference_page(title: str) -> str:
    """The Scalar reference, rendered once: the page never changes while the API runs."""
    body = get_scalar_api_reference(
        openapi_url=OPENAPI_PATH,
        title=f"{title} reference",
        scalar_js_url=SCALAR_JS_URL,
        scalar_favicon_url=FAVICON,
        theme=Theme.DEEP_SPACE,
        dark_mode=True,
        hide_dark_mode_toggle=True,
        # A reference to read: no deploy toolbar, no AI chat, no tracking.
        show_developer_tools="never",
        agent=AgentScalarConfig(disabled=True),
        telemetry=False,
    ).body
    page = bytes(body).decode()
    script = f'src="{SCALAR_JS_URL}"'
    if page.count(script) != 1:
        raise RuntimeError("The Scalar page changed shape: its script tag was not found.")
    return page.replace(
        script, f'{script} integrity="{SCALAR_JS_INTEGRITY}" crossorigin="anonymous"'
    )


def reference_policy(page: str) -> str:
    """The reference page's Content Security Policy: exactly what it loads, nothing more.

    Its script from the pinned CDN URL (its integrity hash is checked too), its inline start-up
    script by hash (CSP level 3 hash sources: w3.org/TR/CSP3/#grammardef-hash-source), styles
    (Scalar inserts its own at run time), `data:` images and fonts, and requests to this server
    only: the OpenAPI document, and "Try it" calls.
    """
    inline_hashes = " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"
        for script in re.findall(r"<script>(.*?)</script>", page, flags=re.DOTALL)
    )
    return "; ".join(
        (
            "default-src 'none'",
            f"script-src {SCALAR_JS_URL} {inline_hashes}",
            "style-src 'unsafe-inline'",
            "img-src 'self' data:",
            "font-src 'self' data:",
            "connect-src 'self'",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        )
    )


def _openapi_with_problems(app: FastAPI) -> dict[str, Any]:
    """FastAPI documents `422` as its own JSON body; this API answers with a problem instead."""
    if app.openapi_schema:
        return app.openapi_schema

    schema = get_openapi(
        title=app.title,
        version=app.version,
        summary=app.summary,
        description=app.description,
        routes=app.routes,
        tags=app.openapi_tags,
    )
    problem_schema = Problem.model_json_schema(ref_template="#/components/schemas/{model}")
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    components.update(problem_schema.pop("$defs"))
    components["Problem"] = problem_schema
    for unused in ("HTTPValidationError", "ValidationError"):
        components.pop(unused, None)

    validation_problem = {
        "description": "The request is invalid; `invalid_params` says where.",
        "content": {PROBLEM_MEDIA_TYPE: {"schema": {"$ref": "#/components/schemas/Problem"}}},
    }
    for operation in (op for path in schema["paths"].values() for op in path.values()):
        if "422" in operation.get("responses", {}):
            operation["responses"]["422"] = validation_problem

    app.openapi_schema = schema
    return schema
