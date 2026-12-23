import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import responses

from connector_sdk import (
    CursorPaginator,
    HttpClient,
    InvalidResponseError,
    JsonFileStateStore,
    MemoryStateStore,
    RetryPolicy,
    StateStore,
    UpstreamUnavailableError,
    Watermark,
)

URL = "https://api.example.com/tickets"


def client() -> HttpClient:
    return HttpClient(timeout_seconds=1, retry=RetryPolicy(0, backoff_seconds=0))


@pytest.mark.parametrize("make", [MemoryStateStore, "file"])
def test_a_store_starts_empty_and_keeps_each_stream_apart(make, tmp_path):
    store: StateStore = JsonFileStateStore(tmp_path / "state.json") if make == "file" else make()

    assert store.get("tickets") is None
    store.set("tickets", {"updated_at": "2026-12-01T00:00:00Z"})
    store.set("users", "cursor-9")

    assert store.get("tickets") == {"updated_at": "2026-12-01T00:00:00Z"}
    assert store.get("users") == "cursor-9"


def test_the_file_store_survives_a_restart(tmp_path):
    JsonFileStateStore(tmp_path / "state.json").set("tickets", 42)

    assert JsonFileStateStore(tmp_path / "state.json").get("tickets") == 42


def test_a_failed_save_keeps_the_previous_state_and_leaves_no_temporary_file(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    store = JsonFileStateStore(path)
    store.set("tickets", 1)

    def crash(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError, match="disk full"):
        store.set("tickets", 2)

    assert json.loads(path.read_text()) == {"tickets": 1}
    assert store.get("tickets") == 1
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_a_save_syncs_the_file_and_then_its_directory(tmp_path, monkeypatch):
    synced: list[str] = []
    real_fsync = os.fsync

    def fsync(fd: int) -> None:
        synced.append("dir" if os.path.isdir(f"/dev/fd/{fd}") else "file")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fsync)

    JsonFileStateStore(tmp_path / "state.json").set("tickets", "c2")

    # The file's bytes first, then the rename that puts it in place.
    assert synced == ["file", "dir"]


@pytest.mark.parametrize("content", ["{not json", "[1, 2]"])
def test_a_corrupt_state_file_is_refused(tmp_path, content):
    path = tmp_path / "state.json"
    path.write_text(content)

    with pytest.raises(ValueError, match="not a valid state file"):
        JsonFileStateStore(path)


def sync_tickets(store: StateStore, sink: list[str]) -> None:
    """A connector's loop: resume from the checkpoint, and advance it only after each page has
    been handed off to the sink."""
    pages = CursorPaginator(
        client(), URL, items="tickets", next_cursor="next", start=store.get("tickets")
    )
    for page in pages.pages():
        sink.extend(ticket["id"] for ticket in page.items)
        store.set("tickets", page.checkpoint)


@responses.activate
def test_a_sync_that_fails_midway_resumes_from_the_last_committed_page(tmp_path):
    responses.get(URL, json={"tickets": [{"id": "t1"}, {"id": "t2"}], "next": "c2"})
    responses.get(URL, json={"tickets": [{"id": "t3"}], "next": "c3"})
    responses.get(URL, status=503)
    sink: list[str] = []

    with pytest.raises(UpstreamUnavailableError):
        sync_tickets(JsonFileStateStore(tmp_path / "state.json"), sink)
    assert sink == ["t1", "t2", "t3"]

    responses.reset()
    responses.get(URL, json={"tickets": [{"id": "t4"}], "next": None})
    sync_tickets(JsonFileStateStore(tmp_path / "state.json"), sink)

    assert [call.request.params for call in responses.calls] == [{"cursor": "c3"}]
    assert sink == ["t1", "t2", "t3", "t4"]


@responses.activate
def test_a_finished_sync_leaves_a_checkpoint_so_the_next_run_does_not_start_over(tmp_path):
    responses.get(URL, json={"tickets": [{"id": "t1"}], "next": "c2"})
    responses.get(URL, json={"tickets": [{"id": "t2"}], "next": None})
    sink: list[str] = []
    sync_tickets(JsonFileStateStore(tmp_path / "state.json"), sink)

    responses.reset()
    responses.get(URL, json={"tickets": [{"id": "t2"}, {"id": "t3"}], "next": None})
    sync_tickets(JsonFileStateStore(tmp_path / "state.json"), sink)

    # Not from the first page: from the last one, which is where new tickets appeared.
    assert [call.request.params for call in responses.calls] == [{"cursor": "c2"}]
    assert sink == ["t1", "t2", "t2", "t3"]  # at least once: the last page is read again


def ticket(ticket_id: str, updated_at: str) -> dict[str, str]:
    return {"id": ticket_id, "updated_at": updated_at}


def watermark(store: StateStore) -> Watermark:
    return Watermark(store, "tickets", value=lambda t: t["updated_at"], key=lambda t: t["id"])


def sync_since(store: StateStore, sink: list[str]) -> None:
    """Asks for tickets updated at or after the watermark, oldest first, a page at a time."""
    mark = watermark(store)
    params = {"updated_since": mark.start or "1970-01-01T00:00:00Z", "sort": "updated_at"}
    pages = CursorPaginator(client(), URL, items="tickets", next_cursor="next", params=params)
    for page in pages.pages():
        new = mark.new_items(page.items)
        sink.extend(t["id"] for t in new)
        mark.commit(new)


@responses.activate
def test_a_watermark_asks_only_for_what_changed_and_never_delivers_an_item_twice():
    store = MemoryStateStore()
    sink: list[str] = []
    responses.get(
        URL,
        json={
            "tickets": [ticket("t1", "2026-12-01T10:00:00Z"), ticket("t2", "2026-12-01T10:00:00Z")]
        },
    )
    sync_since(store, sink)

    # The filter is inclusive: t2 comes again, and t3 shares its updated_at without being lost.
    responses.reset()
    responses.get(
        URL,
        json={
            "tickets": [
                ticket("t2", "2026-12-01T10:00:00Z"),
                ticket("t3", "2026-12-01T10:00:00Z"),
                ticket("t4", "2026-12-02T09:00:00Z"),
            ]
        },
    )
    sync_since(store, sink)

    assert responses.calls[0].request.params["updated_since"] == "2026-12-01T10:00:00Z"
    assert sink == ["t1", "t2", "t3", "t4"]
    assert store.get("tickets") == {"value": "2026-12-02T09:00:00Z", "keys": ["t4"]}


@responses.activate
def test_a_watermark_saves_only_what_the_sink_has_and_resumes_there_after_a_failure(tmp_path):
    path = tmp_path / "state.json"
    sink: list[str] = []
    responses.get(URL, json={"tickets": [ticket("t1", "2026-12-01T10:00:00Z")], "next": "c2"})
    responses.get(URL, status=503)

    with pytest.raises(UpstreamUnavailableError):
        sync_since(JsonFileStateStore(path), sink)

    assert JsonFileStateStore(path).get("tickets") == {
        "value": "2026-12-01T10:00:00Z",
        "keys": ["t1"],
    }
    responses.reset()
    responses.get(
        URL,
        json={
            "tickets": [ticket("t1", "2026-12-01T10:00:00Z"), ticket("t2", "2026-12-01T11:00:00Z")]
        },
    )
    sync_since(JsonFileStateStore(path), sink)
    assert sink == ["t1", "t2"]


def test_new_items_alone_saves_nothing():
    store = MemoryStateStore()

    watermark(store).new_items([ticket("t1", "2026-12-01T10:00:00Z")])

    assert store.get("tickets") is None


def test_a_watermark_refuses_items_out_of_ascending_order():
    store = MemoryStateStore()
    mark = watermark(store)
    mark.commit(mark.new_items([ticket("t1", "2026-12-01T10:00:00Z")]))

    with pytest.raises(InvalidResponseError, match="not in ascending order"):
        mark.new_items([ticket("t3", "2026-12-01T12:00:00Z"), ticket("t2", "2026-12-01T11:00:00Z")])

    # Nothing past the first page was committed: t2 and t3 come again next run.
    assert store.get("tickets") == {"value": "2026-12-01T10:00:00Z", "keys": ["t1"]}


def test_a_watermark_drops_items_from_before_it():
    store = MemoryStateStore()
    store.set("tickets", {"value": 10, "keys": [1]})
    mark = Watermark(store, "tickets", value=lambda t: t["v"], key=lambda t: t["id"])

    assert mark.start == 10
    assert mark.new_items([{"id": 0, "v": 9}, {"id": 1, "v": 10}, {"id": 2, "v": 10}]) == [
        {"id": 2, "v": 10}
    ]


@pytest.mark.parametrize(
    ("items", "message"),
    [
        ([{"id": 1}], "without a watermark"),
        ([{"id": 1, "v": True}], "without a watermark"),
        ([{"id": 1, "v": 1}, {"id": 2, "v": "2"}], "mixes text and numbers"),
    ],
)
def test_a_watermark_refuses_items_it_cannot_order(items, message):
    mark = Watermark(MemoryStateStore(), "s", value=lambda t: t.get("v"), key=lambda t: t["id"])

    with pytest.raises(InvalidResponseError, match=message):
        mark.new_items(items)


@pytest.mark.parametrize("saved", ["c2", {"value": None, "keys": []}, {"value": 1, "keys": "x"}])
def test_a_watermark_refuses_a_checkpoint_that_is_not_one(saved):
    store = MemoryStateStore()
    store.set("s", saved)

    with pytest.raises(ValueError, match="not a watermark"):
        Watermark(store, "s", value=lambda t: t, key=lambda t: t)


def test_threads_saving_different_streams_keep_every_one(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    store = JsonFileStateStore(path)
    real_write = JsonFileStateStore._write

    def slow_write(self: JsonFileStateStore, state: dict[str, object]) -> None:
        time.sleep(0.02)  # widens the gap between reading the state and replacing the file
        real_write(self, state)  # type: ignore[arg-type]

    monkeypatch.setattr(JsonFileStateStore, "_write", slow_write)
    streams = [f"stream-{i}" for i in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda stream: store.set(stream, stream), streams))

    assert json.loads(path.read_text()) == {stream: stream for stream in streams}


def test_asking_again_after_a_failed_write_is_not_taken_for_disorder():
    store = MemoryStateStore()
    mark = watermark(store)
    page = [ticket("t1", "2026-12-01T10:00:00Z"), ticket("t2", "2026-12-01T11:00:00Z")]

    mark.start  # noqa: B018 - reading `start` begins a query
    mark.new_items(page)  # ...and the sink fails: nothing committed

    mark.start  # noqa: B018 - the same query again, from the same place
    assert mark.new_items(page) == page


def test_an_out_of_order_message_quotes_upstream_values_safely():
    mark = watermark(MemoryStateStore())

    with pytest.raises(InvalidResponseError) as raised:
        mark.new_items([ticket("t1", "b\u0000" * 50), ticket("t2", "a\ud800")])

    message = str(raised.value)
    assert message.isprintable()
    assert message.encode("utf-8")


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_watermark_value_that_is_not_a_finite_number_is_refused(value):
    mark = Watermark(MemoryStateStore(), "s", value=lambda t: t["v"], key=lambda t: t["id"])

    with pytest.raises(InvalidResponseError, match="without a watermark"):
        mark.new_items([{"id": 1, "v": value}])


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_a_saved_watermark_that_is_not_a_finite_number_is_refused(value):
    store = MemoryStateStore()
    store.set("s", {"value": value, "keys": [1]})

    with pytest.raises(ValueError, match="not a watermark"):
        Watermark(store, "s", value=lambda t: t["v"], key=lambda t: t["id"])
