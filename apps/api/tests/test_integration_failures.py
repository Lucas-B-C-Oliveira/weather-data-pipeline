"""Failure modes, end to end: the real app, the real connector over HTTP, the real PostgreSQL.

Nothing is faked inside the process. Open-Meteo is a local HTTP server this file controls
(`FakeOpenMeteo`), reached by the connector through `WEATHER_OPEN_METEO_*_URL`; the database is
the throwaway one in TEST_DATABASE_URL, reached through a TCP relay (`Relay`) that a test can cut,
as an outage would, after the API has started (it refuses to start without its database).

TEST_DATABASE_URL=postgresql://weather@localhost:5440/weather_test uv run pytest (or `pnpm test`)
"""

import json
import os
import socket
import threading
import time
from collections import Counter
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import uuid7

import anyio
import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.conftest import OBSERVED_AT, reading
from tests.conftest import TOKYO as TOKYO_CITY
from tests.fakes import FakeGeocoder, FakeProvider
from tests.open_meteo_answers import forecast
from weather.api.app import create_app
from weather.api.dependencies import get_collector
from weather.collect.collector import WeatherCollector
from weather.config import Settings
from weather.errors import DatabaseUnavailableError, RunOutcomeUnknownError
from weather.models import City, Collection, CollectionRun
from weather.runs import execute_run
from weather.storage import repository as repository_module
from weather.storage.migrate import downgrade_database, upgrade_database

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.database,
    pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]

ORIGIN = "https://weather.example"
PLACES = {
    "lisbon": {"id": 2267057, "name": "Lisbon", "latitude": 38.71667, "longitude": -9.13333,
               "country_code": "PT", "country": "Portugal", "admin1": "Lisbon District",
               "feature_code": "PPLC"},
}  # fmt: skip


class FakeOpenMeteo:
    """Open-Meteo's forecast and geocoding over real HTTP, answering as told, counting requests.

    `forecast` and `geocoding` set each service's behaviour: "ok", "not-json", "429" (without
    Retry-After), "429-retry-after" (Retry-After: 120, longer than the client waits) or "hang"
    (accepts the request, never answers).
    """

    def __init__(self) -> None:
        self.forecast = "ok"
        self.geocoding = "ok"
        self.requests: Counter[str] = Counter()
        self.release = threading.Event()  # frees the handlers left hanging
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                url = urlsplit(self.path)
                service = "forecast" if url.path.endswith("/forecast") else "geocoding"
                fake.requests[service] += 1
                fake.answer(self, service, parse_qs(url.query))

            def log_message(self, *args: Any) -> None:
                pass  # quiet test output

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, handler: BaseHTTPRequestHandler, service: str, query: dict) -> None:
        mode = getattr(self, service)
        if mode == "hang":
            self.release.wait(10)
            return
        if mode.startswith("429"):
            headers = {"Retry-After": "120"} if mode == "429-retry-after" else {}
            self.send(handler, 429, b'{"error":true,"reason":"Too many requests"}', headers)
            return
        if mode == "not-json":
            self.send(handler, 200, b"<html>maintenance</html>", {"Content-Type": "text/html"})
            return
        body = self.forecasts(query) if service == "forecast" else self.places(query)
        self.send(handler, 200, json.dumps(body).encode())

    @staticmethod
    def forecasts(query: dict) -> Any:
        """One answer per point, as Open-Meteo gives them: valid at the 15-minute step now."""
        now = datetime.now(UTC)
        step = now.replace(minute=now.minute - now.minute % 15, second=0, microsecond=0)
        points = zip(query["latitude"][0].split(","), query["longitude"][0].split(","), strict=True)
        answers = [
            forecast(City("x", "x", float(lat), float(lon)), observed_at=step, location_id=i)
            for i, (lat, lon) in enumerate(points)
        ]
        return answers if len(answers) > 1 else answers[0]

    @staticmethod
    def places(query: dict) -> dict:
        name = query["name"][0].split(",")[0].strip().casefold()
        return {"results": [PLACES[name]]} if name in PLACES else {}

    @staticmethod
    def send(
        handler: BaseHTTPRequestHandler, status: int, body: bytes, headers: dict | None = None
    ) -> None:
        handler.send_response(status)
        for name, value in {"Content-Type": "application/json", **(headers or {})}.items():
            handler.send_header(name, value)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def close(self) -> None:
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


class Relay:
    """A TCP relay to PostgreSQL. `cut()` closes it and every connection through it: from then
    on, the API's database is gone, as in an outage (connections refused)."""

    def __init__(self, host: str, port: int) -> None:
        self.target = (host, port)
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.sockets: list[socket.socket] = []
        self.frozen = False
        # Once set, the connection that sends these bytes to the server is dropped right after
        # they reach it (the listener stays open: new connections still work).
        self.drop_after: bytes | None = None
        # The server gets these bytes, and that connection's answers stop (it stays open)...
        self.silence_after: bytes | None = None
        # ...or the whole relay freezes right after them.
        self.freeze_after: bytes | None = None
        self.silenced: set[socket.socket] = set()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self.listener.accept()
            except OSError:
                return  # cut
            upstream = socket.create_connection(self.target)
            self.sockets += [client, upstream]
            for source, sink in ((client, upstream), (upstream, client)):
                threading.Thread(
                    target=self._pump, args=(source, sink, source is client), daemon=True
                ).start()

    def _pump(self, source: socket.socket, sink: socket.socket, to_server: bool) -> None:
        try:
            while data := source.recv(65536):
                if to_server and self.drop_after and self.drop_after in data:
                    # The server gets it and acts on it; its answer never comes back.
                    self.drop_after = None
                    self.silenced.add(sink)
                    sink.sendall(data)
                    time.sleep(0.3)
                    for end in (source, sink):
                        with suppress(OSError):
                            end.shutdown(socket.SHUT_RDWR)
                    return
                if to_server and self.silence_after and self.silence_after in data:
                    self.silence_after = None
                    self.silenced.add(sink)
                    sink.sendall(data)
                    continue
                if to_server and self.freeze_after and self.freeze_after in data:
                    self.freeze_after = None
                    sink.sendall(data)
                    self.frozen = True
                    continue
                if not self.frozen and source not in self.silenced:
                    sink.sendall(data)
        except OSError:
            pass
        finally:
            for end in (source, sink):
                end.close()

    def freeze(self) -> None:
        """The server stops answering while TCP still does: bytes are taken, nothing comes
        back, as from a server whose process is stopped (`docker pause`)."""
        self.frozen = True

    def cut(self) -> None:
        # On Linux, closing a listening socket does not wake a thread blocked in `accept()`, which
        # then goes on accepting: shut it down first (macOS refuses either way).
        with suppress(OSError):
            self.listener.shutdown(socket.SHUT_RDWR)
        self.listener.close()
        for each in self.sockets:
            with suppress(OSError):
                each.shutdown(socket.SHUT_RDWR)
            each.close()


def closed_port() -> int:
    """A port nothing listens on: connections to it are refused."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def never_accepting() -> Iterator[int]:
    """A port whose listen queue is full: a new connection is never accepted, so connecting
    times out (refused would be another failure). 300 unaccepted connections fill any backlog."""
    with socket.create_server(("127.0.0.1", 0), backlog=0) as server:
        port = server.getsockname()[1]
        fillers = []
        for _ in range(300):
            filler = socket.socket()
            filler.setblocking(False)
            with suppress(BlockingIOError):
                filler.connect(("127.0.0.1", port))
            fillers.append(filler)
        try:
            yield port
        finally:
            for filler in fillers:
                filler.close()


@pytest.fixture
def open_meteo() -> Iterator[FakeOpenMeteo]:
    fake = FakeOpenMeteo()
    yield fake
    fake.close()


@pytest.fixture
def database_url(monkeypatch) -> str:
    assert DATABASE_URL
    downgrade_database(DATABASE_URL)
    upgrade_database(DATABASE_URL)
    # A request waits this long for a connection before the database counts as down: half a
    # second keeps the outage tests fast (the API's own value is 5 s).
    monkeypatch.setattr(repository_module, "CONNECTION_WAIT_SECONDS", 0.5)
    return DATABASE_URL


def settings(
    database_url: str,
    open_meteo: FakeOpenMeteo,
    *,
    forecast_url: str | None = None,
    geocoding_url: str | None = None,
) -> Settings:
    return Settings(
        _env_file=None,
        database_url=database_url,
        open_meteo_forecast_url=forecast_url or f"{open_meteo.url}/v1/forecast",
        open_meteo_geocoding_url=geocoding_url or f"{open_meteo.url}/v1/search",
        request_timeout_seconds=0.5,
        connect_timeout_seconds=0.3,
        max_retries=1,
        cors_origins=[ORIGIN],
    )


@contextmanager
def running(app_settings: Settings) -> Iterator[TestClient]:
    """The app with its lifespan: pool opened, Open-Meteo client built, both closed after."""
    with TestClient(create_app(app_settings)) as client:
        yield client


def assert_problem_with_headers(response, status: int) -> dict:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert response.headers["access-control-allow-origin"] == ORIGIN
    return response.json()


class TestDatabaseDown:
    """The database goes away after start-up: every connection is cut, new ones are refused."""

    @pytest.fixture
    def relay(self, database_url) -> Iterator[tuple[Relay, str]]:
        url = urlsplit(database_url)
        relay = Relay(url.hostname or "localhost", url.port or 5432)
        yield relay, url._replace(netloc=f"{url.username}@127.0.0.1:{relay.port}").geturl()
        relay.cut()

    def test_a_read_answers_503_with_the_usual_headers(self, relay, open_meteo):
        cut, url = relay
        with running(settings(url, open_meteo)) as client:
            assert client.get("/v1/weather").status_code == 200
            cut.cut()

            response = client.get("/v1/weather", headers={"Origin": ORIGIN})

        problem = assert_problem_with_headers(response, 503)
        assert problem["detail"] == "The database is unavailable. Try again shortly."

    def test_a_collection_is_refused_before_open_meteo_hears_of_it(self, relay, open_meteo):
        cut, url = relay
        with running(settings(url, open_meteo)) as client:
            cut.cut()

            response = client.post(
                "/v1/collection-runs", json={"cities": ["Lisbon"]}, headers={"Origin": ORIGIN}
            )

        assert_problem_with_headers(response, 503)
        assert open_meteo.requests == Counter()

    def test_a_frozen_database_is_given_up_on_not_waited_for(self, relay, open_meteo, monkeypatch):
        monkeypatch.setattr(repository_module, "TRANSACTION_DEADLINE_SECONDS", 1)
        frozen, url = relay
        with running(settings(url, open_meteo)) as client:
            assert client.get("/v1/weather").status_code == 200
            frozen.freeze()

            started = time.monotonic()
            response = client.get("/v1/weather", headers={"Origin": ORIGIN})
            waited = time.monotonic() - started

        assert_problem_with_headers(response, 503)
        assert waited < 3  # the 1 s deadline, not until the server thaws

    def test_a_database_frozen_at_the_commit_is_given_up_on_too(
        self, database_url, open_meteo, monkeypatch
    ):
        """Frozen after the last statement, before COMMIT: the commit is under the deadline too."""
        monkeypatch.setattr(repository_module, "TRANSACTION_DEADLINE_SECONDS", 1)
        url = urlsplit(database_url)
        relay = Relay(url.hostname or "localhost", url.port or 5432)
        relayed = url._replace(netloc=f"{url.username}@127.0.0.1:{relay.port}").geturl()
        try:
            with repository_module.open_pool(relayed) as pool:
                repository = repository_module.PostgresWeatherRepository(pool)

                def freeze_before_commit() -> None:
                    with repository._connect() as connection:
                        connection.execute("SELECT 1").fetchone()
                        relay.freeze()  # the server stops answering just before COMMIT

                started = time.monotonic()
                with pytest.raises(DatabaseUnavailableError, match="answered nothing"):
                    freeze_before_commit()
                waited = time.monotonic() - started
        finally:
            relay.cut()

        assert waited < 3

    def test_a_dead_connection_then_a_frozen_server_is_given_up_on_within_the_deadline(
        self, database_url, open_meteo, monkeypatch
    ):
        """One pooled connection was dropped, then the server froze: the read meets the dead
        one, moves on, and the next try is cut by the watchdog. Nothing talks to the server
        without a deadline (a pool-wide check would, on every idle connection)."""
        monkeypatch.setattr(repository_module, "TRANSACTION_DEADLINE_SECONDS", 1)
        url = urlsplit(database_url)
        relay = Relay(url.hostname or "localhost", url.port or 5432)
        relayed = url._replace(netloc=f"{url.username}@127.0.0.1:{relay.port}").geturl()
        try:
            with repository_module.open_pool(relayed) as pool:
                first, second = pool.getconn(), pool.getconn()
                dropped = first.info.backend_pid
                pool.putconn(first)
                pool.putconn(second)
                with psycopg.connect(database_url, autocommit=True) as admin:
                    admin.execute("SELECT pg_terminate_backend(%s)", [dropped])
                time.sleep(0.3)
                relay.freeze()
                repository = repository_module.PostgresWeatherRepository(pool)

                started = time.monotonic()
                with pytest.raises(DatabaseUnavailableError):
                    repository.known_cities()
                waited = time.monotonic() - started
        finally:
            relay.cut()

        assert waited < 4


class TestOpenMeteoFails:
    def test_unreachable_the_run_records_why_each_city_failed(self, database_url, open_meteo):
        refused = f"http://127.0.0.1:{closed_port()}/v1/forecast"
        with running(settings(database_url, open_meteo, forecast_url=refused)) as client:
            response = client.post("/v1/collection-runs", json={"cities": ["Tokyo", "London"]})

        run = response.json()
        assert (response.status_code, run["status"], run["readings_collected"]) == (
            201,
            "failed",
            0,
        )
        assert {f["reason"] for f in run["failures"]} == {
            f"Could not reach {urlsplit(refused).netloc}: connection failed (after 1 retry)"
        }

    def test_a_spent_quota_is_503_with_retry_after_on_a_search(self, database_url, open_meteo):
        open_meteo.geocoding = "429-retry-after"
        with running(settings(database_url, open_meteo)) as client:
            response = client.get(
                "/v1/locations", params={"name": "Lisbon"}, headers={"Origin": ORIGIN}
            )

        assert_problem_with_headers(response, 503)
        assert response.headers["retry-after"] == "120"
        # Retry-After (120 s) is longer than the client waits (30 s): not retried.
        assert open_meteo.requests["geocoding"] == 1

    def test_a_spent_quota_fails_the_run_s_cities(self, database_url, open_meteo):
        open_meteo.forecast = "429-retry-after"
        with running(settings(database_url, open_meteo)) as client:
            run = client.post("/v1/collection-runs", json={"cities": ["Tokyo"]}).json()

        (failure,) = run["failures"]
        assert "429 (Too Many Requests)" in failure["reason"]
        assert open_meteo.requests["forecast"] == 1

    def test_a_429_without_retry_after_is_retried_then_unavailable(self, database_url, open_meteo):
        open_meteo.geocoding = "429"
        with running(settings(database_url, open_meteo)) as client:
            response = client.get("/v1/locations", params={"name": "Lisbon"})

        assert response.status_code == 502
        assert open_meteo.requests["geocoding"] == 2  # the first try and its one retry

    def test_a_connection_never_accepted_times_out_connecting(self, database_url, open_meteo):
        with never_accepting() as port:
            stuck = f"http://127.0.0.1:{port}/v1/forecast"
            with running(settings(database_url, open_meteo, forecast_url=stuck)) as client:
                run = client.post("/v1/collection-runs", json={"cities": ["Tokyo"]}).json()

        (failure,) = run["failures"]
        assert failure["reason"].endswith("timed out connecting (after 1 retry)")

    def test_an_answer_that_never_comes_times_out_waiting(self, database_url, open_meteo):
        open_meteo.forecast = "hang"
        with running(settings(database_url, open_meteo)) as client:
            run = client.post("/v1/collection-runs", json={"cities": ["Tokyo"]}).json()

        (failure,) = run["failures"]
        assert failure["reason"].endswith("timed out waiting for the answer")
        # Not retried: the first may still be in Open-Meteo's queue, and its docs ask not to send
        # duplicates of requests still waiting.
        assert open_meteo.requests["forecast"] == 1

    def test_a_call_never_outlasts_its_deadline(self, database_url, open_meteo):
        open_meteo.forecast = "hang"
        patient = settings(database_url, open_meteo).model_copy(
            update={"request_timeout_seconds": 5, "open_meteo_deadline_seconds": 0.5}
        )
        with running(patient) as client:
            started = time.monotonic()
            run = client.post("/v1/collection-runs", json={"cities": ["Tokyo"]}).json()
            waited = time.monotonic() - started

        (failure,) = run["failures"]
        # The deadline, 0.5 s, not the 5 s read timeout, ended the call.
        assert failure["reason"].endswith("gave no answer within 0.5 s")
        assert waited < 2

    def test_an_answer_that_is_not_json_fails_the_run_s_cities(self, database_url, open_meteo):
        open_meteo.forecast = "not-json"
        with running(settings(database_url, open_meteo)) as client:
            run = client.post("/v1/collection-runs", json={"cities": ["Tokyo"]}).json()

        (failure,) = run["failures"]
        assert failure["reason"].endswith("did not answer with JSON")

    def test_without_the_geocoder_a_predefined_city_is_still_collected(
        self, database_url, open_meteo
    ):
        refused = f"http://127.0.0.1:{closed_port()}/v1/search"
        with running(settings(database_url, open_meteo, geocoding_url=refused)) as client:
            run = client.post("/v1/collection-runs", json={"cities": ["Tokyo", "Lisbon"]}).json()

        assert (run["status"], run["readings_collected"]) == ("partial", 1)
        assert run["resolutions"][0]["city"]["name"] == "Tokyo"
        assert run["failures"] == [
            {
                "city": "Lisbon",
                "reason": f"Could not reach {urlsplit(refused).netloc}: connection failed "
                "(after 1 retry)",
            }
        ]


async def asgi_post(app: Any, path: str, body: dict) -> tuple[int, dict[bytes, bytes]]:
    """One POST straight through the ASGI app, in the caller's event loop: its status and
    headers. (A TestClient runs requests in a loop of its own, so it cannot share the lifespan's
    shutdown with a request in flight.)"""
    payload = json.dumps(body).encode()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", b"application/json"), (b"host", b"test")],
        "server": ("test", 80),
        "client": ("test", 1),
        "state": {},
    }
    sent = False
    start: dict = {}

    async def receive() -> dict:
        nonlocal sent
        if sent:
            await anyio.sleep_forever()
        sent = True
        return {"type": "http.request", "body": payload, "more_body": False}

    async def send(message: dict) -> None:
        if message["type"] == "http.response.start":
            start.update(message)

    await app(scope, receive, send)
    return start["status"], dict(start["headers"])


class TestShutdown:
    @pytest.fixture
    def slow_app(self, database_url, open_meteo):
        entered, release = threading.Event(), threading.Event()

        class Slow:
            def fetch_current(self, asked: Sequence[City]) -> Collection:
                entered.set()
                release.wait(10)
                return Collection([reading(city, 10, 50, 3) for city in asked])

        app = create_app(settings(database_url, open_meteo))
        app.dependency_overrides[get_collector] = lambda: WeatherCollector(Slow(), FakeGeocoder())
        return app, entered, release

    def test_a_collection_running_at_shutdown_is_stored_before_the_database_closes(
        self, database_url, slow_app
    ):
        """The app shuts down while a POST /v1/collection-runs waits on Open-Meteo: its lifespan
        waits for the run the route registered before it closes the database."""
        app, entered, release = slow_app
        outcome: dict[str, Any] = {}

        async def shut_down_during_a_run() -> None:
            lifespan = app.router.lifespan_context(app)
            await lifespan.__aenter__()
            async with anyio.create_task_group() as requests:

                async def post() -> None:
                    outcome["status"], _ = await asgi_post(
                        app, "/v1/collection-runs", {"cities": ["Tokyo"]}
                    )

                requests.start_soon(post)
                assert await anyio.to_thread.run_sync(entered.wait, 5)
                threading.Timer(0.3, release.set).start()
                await lifespan.__aexit__(None, None, None)  # waits for the run, then closes

        anyio.run(shut_down_during_a_run)

        assert outcome["status"] == 201
        with repository_module.open_pool(database_url) as pool:
            stored = repository_module.PostgresWeatherRepository(pool).list_runs(limit=5, offset=0)
        assert stored.total == 1

    def test_no_collection_starts_once_shutdown_has_begun(self, slow_app):
        app, entered, release = slow_app
        release.set()

        async def post_while_closing() -> tuple[int, dict[bytes, bytes]]:
            lifespan = app.router.lifespan_context(app)
            await lifespan.__aenter__()
            app.state.runs_in_flight.close_and_wait(0)  # what the lifespan does on shutdown
            try:
                return await asgi_post(app, "/v1/collection-runs", {"cities": ["Tokyo"]})
            finally:
                await lifespan.__aexit__(None, None, None)

        status, headers = anyio.run(post_while_closing)

        assert status == 503
        assert headers[b"retry-after"] == b"30"
        assert not entered.is_set()  # Open-Meteo was never called


class TestLostCommit:
    def test_a_save_lost_at_commit_is_never_repeated_and_answered_by_what_was_stored(
        self, database_url
    ):
        """The connection drops right after COMMIT reached the server, which stored the run.
        The save is not sent again (a second INSERT of the same run would fail, or store it
        twice); asked on another connection, the run is there, so the save succeeds."""
        url = urlsplit(database_url)
        relay = Relay(url.hostname or "localhost", url.port or 5432)
        relayed = url._replace(netloc=f"{url.username}@127.0.0.1:{relay.port}").geturl()
        try:
            with repository_module.open_pool(relayed) as pool:
                repository = repository_module.PostgresWeatherRepository(pool)

                class ThenDropTheSavesCommit(FakeProvider):
                    def fetch_current(self, cities: Sequence[City]) -> Collection:
                        relay.drop_after = b"COMMIT"  # the next COMMIT is the save's
                        return super().fetch_current(cities)

                provider = ThenDropTheSavesCommit([reading(TOKYO_CITY, 15, 60, 3)])
                collector = WeatherCollector(provider, FakeGeocoder())

                run = execute_run(collector, repository, ["Tokyo"]).run

                assert relay.drop_after is None  # the COMMIT was cut
                assert repository.get_run(run.id) == run
        finally:
            relay.cut()
        with psycopg.connect(database_url) as admin:
            (rows,) = admin.execute("SELECT count(*) FROM collection_runs").fetchone()
        assert rows == 1

    @pytest.fixture
    def relayed_repository(self, database_url, monkeypatch):
        monkeypatch.setattr(repository_module, "CONNECTION_WAIT_SECONDS", 1)
        monkeypatch.setattr(repository_module, "TRANSACTION_DEADLINE_SECONDS", 1)
        url = urlsplit(database_url)
        relay = Relay(url.hostname or "localhost", url.port or 5432)
        relayed = url._replace(netloc=f"{url.username}@127.0.0.1:{relay.port}").geturl()
        with repository_module.open_pool(relayed) as pool:
            yield relay, repository_module.PostgresWeatherRepository(pool)
        relay.cut()

    @staticmethod
    def collector_arming(relay: Relay, mode: str) -> WeatherCollector:
        class ThenStopTheSavesCommit(FakeProvider):
            def fetch_current(self, cities: Sequence[City]) -> Collection:
                setattr(relay, mode, b"COMMIT")  # the next COMMIT is the save's
                return super().fetch_current(cities)

        return WeatherCollector(
            ThenStopTheSavesCommit([reading(TOKYO_CITY, 15, 60, 3)]), FakeGeocoder()
        )

    def test_a_commit_whose_answer_never_comes_is_looked_up_and_found(
        self, database_url, relayed_repository
    ):
        """The server stores the run, its reply to COMMIT never arrives, the watchdog cuts the
        wait: the save asks on another connection, finds the run and succeeds."""
        relay, repository = relayed_repository

        run = execute_run(self.collector_arming(relay, "silence_after"), repository, ["Tokyo"]).run

        assert repository.get_run(run.id) == run
        with psycopg.connect(database_url) as admin:
            assert admin.execute("SELECT count(*) FROM collection_runs").fetchone() == (1,)

    def test_a_commit_that_cannot_be_confirmed_says_the_run_may_be_stored(
        self, database_url, relayed_repository
    ):
        """The server froze right after COMMIT reached it: neither the reply nor the look-up
        comes back within the step. The answer says the run may be stored, and which run."""
        relay, repository = relayed_repository

        with pytest.raises(RunOutcomeUnknownError) as unknown:
            execute_run(self.collector_arming(relay, "freeze_after"), repository, ["Tokyo"])

        with psycopg.connect(database_url) as admin:
            (stored,) = admin.execute("SELECT id FROM collection_runs").fetchone()
        assert unknown.value.run_id == stored

    @pytest.fixture
    def slow_commit(self, database_url, monkeypatch):
        """Every save's COMMIT stalls in a deferred constraint trigger, which PostgreSQL runs at
        COMMIT; then it ends as `outcome` says. The transaction deadline is 1 s, the step 3 s."""
        monkeypatch.setattr(repository_module, "CONNECTION_WAIT_SECONDS", 2)
        monkeypatch.setattr(repository_module, "TRANSACTION_DEADLINE_SECONDS", 1)

        def stall(seconds: float, *, then_fail: bool = False) -> None:
            ending = "RAISE EXCEPTION 'refused at commit';" if then_fail else "RETURN NULL;"
            with psycopg.connect(database_url, autocommit=True) as admin:
                admin.execute(
                    "CREATE OR REPLACE FUNCTION stall_commit() RETURNS trigger LANGUAGE plpgsql"
                    f" AS $$ BEGIN PERFORM pg_sleep({seconds}); {ending} END $$"
                )
                admin.execute(
                    "CREATE CONSTRAINT TRIGGER stall_commit AFTER INSERT ON collection_runs"
                    " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION stall_commit()"
                )

        yield stall
        with psycopg.connect(database_url, autocommit=True) as admin:
            admin.execute("DROP TRIGGER IF EXISTS stall_commit ON collection_runs")
            admin.execute("DROP FUNCTION IF EXISTS stall_commit()")

    @staticmethod
    def stored_runs(database_url: str) -> list[object]:
        with psycopg.connect(database_url) as admin:
            return [row[0] for row in admin.execute("SELECT id FROM collection_runs")]

    @staticmethod
    def a_run() -> CollectionRun:
        now = datetime.now(UTC)
        return CollectionRun(uuid7(), ["Tokyo"], 0, [], now, now)

    def test_a_slow_commit_that_finishes_within_the_step_is_a_success(
        self, database_url, slow_commit
    ):
        """The watchdog cuts the wait at 1 s; the COMMIT, still in progress on the server, ends
        at 2 s; asked again until then, its transaction reads committed."""
        slow_commit(2)
        run = self.a_run()
        with repository_module.open_pool(database_url) as pool:
            repository_module.PostgresWeatherRepository(pool).save_run(run, [])

        assert self.stored_runs(database_url) == [run.id]

    def test_a_commit_still_in_progress_when_the_step_ends_may_be_stored(
        self, database_url, slow_commit
    ):
        """Not yet visible to a look-up by id, and yet it commits afterwards: "not stored"
        would invite a second collection. The answer is "unknown", naming the run."""
        slow_commit(4)
        run = self.a_run()
        with repository_module.open_pool(database_url) as pool:
            repository = repository_module.PostgresWeatherRepository(pool)
            with pytest.raises(RunOutcomeUnknownError) as unknown:
                repository.save_run(run, [])

            assert unknown.value.run_id == run.id
            time.sleep(2)
        assert self.stored_runs(database_url) == [run.id]

    def test_a_commit_that_fails_after_its_answer_was_lost_is_not_stored(
        self, database_url, slow_commit
    ):
        """Its transaction reads aborted: nothing stored, a plain `503`; collecting again is
        safe."""
        slow_commit(1.5, then_fail=True)
        with repository_module.open_pool(database_url) as pool:
            repository = repository_module.PostgresWeatherRepository(pool)
            with pytest.raises(DatabaseUnavailableError) as error:
                repository.save_run(self.a_run(), [])

        assert not isinstance(error.value, RunOutcomeUnknownError)
        assert self.stored_runs(database_url) == []


class TestDatabaseRestartsDuringARun:
    def test_a_run_is_stored_when_the_database_is_back_before_the_save(self, database_url):
        """Every pooled connection is dropped while the run waits on Open-Meteo (a restart does
        that); the save meets dead connections before COMMIT, moves on, and stores the run."""

        class DropsTheConnections:
            def fetch_current(self, asked: Sequence[City]) -> Collection:
                with psycopg.connect(database_url, autocommit=True) as admin:
                    admin.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                        " WHERE datname = current_database() AND pid <> pg_backend_pid()"
                    )
                return Collection([reading(city, 10, 50, 3) for city in asked])

        with repository_module.open_pool(database_url) as pool:
            repository = repository_module.PostgresWeatherRepository(pool)
            collector = WeatherCollector(DropsTheConnections(), FakeGeocoder())

            run = execute_run(collector, repository, ["Tokyo"]).run

            assert repository.get_run(run.id) == run
            assert [r.city.name for r in repository.latest_readings()] == ["Tokyo"]


class TestConcurrency:
    def test_two_runs_of_the_same_cities_in_opposite_orders_both_succeed(
        self, database_url, open_meteo
    ):
        """Two collections of the same 25 cities, named in opposite orders, reach the database
        together: a barrier holds each run's provider until the other's arrives too. Rows are
        written in key order, so one waits for the other's commit instead of deadlocking."""
        cities = [
            City(f"geonames:{n}", f"Town {n}", 0, n / 10, "US", "United States", "Ohio")
            for n in range(1, 26)
        ]
        together = threading.Barrier(2)

        class Together:
            def __init__(self, observed_at: datetime) -> None:
                self.observed_at = observed_at

            def fetch_current(self, asked: Sequence[City]) -> Collection:
                together.wait(timeout=10)
                return Collection([reading(c, 10, 50, 3, self.observed_at) for c in asked])

        app = create_app(settings(database_url, open_meteo))
        with TestClient(app) as client:
            for attempt in range(5):
                provider = Together(OBSERVED_AT + timedelta(minutes=15 * attempt))
                app.dependency_overrides[get_collector] = lambda p=provider: WeatherCollector(
                    p, FakeGeocoder(*cities)
                )
                names = [city.name for city in cities]
                with ThreadPoolExecutor(2) as pool:
                    answers = list(
                        pool.map(
                            lambda order: client.post(
                                "/v1/collection-runs", json={"cities": order}
                            ),
                            [names, names[::-1]],
                        )
                    )
                assert [answer.status_code for answer in answers] == [201, 201]
            history = client.get("/v1/readings", params={"limit": 1}).json()

        # Each city's reading per step is stored once, whichever run wrote it last.
        assert history["total"] == len(cities) * 5

    def test_charts_drawn_in_parallel_are_all_whole(self, database_url, open_meteo):
        """16 charts asked at once through the API all come back whole and each shows what was
        asked. It does not prove that matplotlib draws one at a time (these overlap too little to
        break without the lock): `packages/charts` `test_renders_one_at_a_time_across_threads`
        guards the render lock."""
        variants = [
            (metric, chart_format, theme, unit)
            for metric in ("temperature", "humidity", "wind_speed")
            for chart_format in ("png", "svg")
            for theme in ("dark", "light")
            for unit in ("celsius", "fahrenheit")
        ][:16]
        with running(settings(database_url, open_meteo)) as client:
            client.post("/v1/collection-runs", json={})
            with ThreadPoolExecutor(16) as pool:
                charts = list(
                    pool.map(
                        lambda v: client.get(
                            f"/v1/weather/charts/{v[0]}.{v[1]}",
                            params={"theme": v[2], "temperature_unit": v[3]},
                        ),
                        variants,
                    )
                )

        assert [chart.status_code for chart in charts] == [200] * len(variants)
        for (_, chart_format, _, _), chart in zip(variants, charts, strict=True):
            if chart_format == "png":
                assert chart.content.startswith(b"\x89PNG\r\n\x1a\n")
            else:
                assert b"<svg" in chart.content[:600]
                assert chart.content.rstrip().endswith(b"</svg>")
        # No chart was mixed up with another: each shows its own metric in its own unit, and the
        # PNGs (byte-for-byte reproducible) differ exactly where what they show differs.
        titles = {"humidity": "Humidity (%)", "wind_speed": "Wind Speed (m/s)"}
        for (metric, chart_format, _, unit), chart in zip(variants, charts, strict=True):
            if chart_format == "svg":
                title = titles.get(metric) or f"Temperature ({unit[0].upper()})"
                assert f"{title} by city".encode() in chart.content
        pngs = {
            (v[0], v[2], v[3] if v[0] == "temperature" else None): chart.content
            for v, chart in zip(variants, charts, strict=True)
            if v[1] == "png"
        }
        assert len(set(pngs.values())) == len(pngs)
