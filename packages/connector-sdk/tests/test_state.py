import json
import os

import pytest
import responses

from connector_sdk import (
    CursorPaginator,
    HttpClient,
    JsonFileStateStore,
    MemoryStateStore,
    OffsetPaginator,
    RetryPolicy,
    StateStore,
    UpstreamUnavailableError,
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
        store.set("tickets", page.next)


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
    store = JsonFileStateStore(tmp_path / "state.json")
    sync_tickets(store, sink)

    assert [call.request.params for call in responses.calls] == [{"cursor": "c3"}]
    assert sink == ["t1", "t2", "t3", "t4"]
    assert store.get("tickets") is None


@responses.activate
def test_an_incremental_sync_asks_only_for_what_changed_since_the_highest_updated_at():
    store = MemoryStateStore()

    def sync() -> list[str]:
        since = store.get("tickets") or "1970-01-01T00:00:00Z"
        pages = OffsetPaginator(
            client(), URL, items="tickets", limit=2, params={"updated_since": str(since)}
        )
        seen = []
        for page in pages.pages():
            seen.extend(ticket["id"] for ticket in page.items)
            if page.items:
                store.set("tickets", max(ticket["updated_at"] for ticket in page.items))
        return seen

    responses.get(URL, json={"tickets": [{"id": "t1", "updated_at": "2026-12-01T10:00:00Z"}]})
    assert sync() == ["t1"]

    responses.reset()
    responses.get(URL, json={"tickets": [{"id": "t2", "updated_at": "2026-12-02T09:00:00Z"}]})
    assert sync() == ["t2"]
    assert responses.calls[0].request.params["updated_since"] == "2026-12-01T10:00:00Z"
    assert store.get("tickets") == "2026-12-02T09:00:00Z"
