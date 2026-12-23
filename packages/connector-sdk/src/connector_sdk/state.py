"""Sync state: where each stream stopped, so the next run asks the API only for what is new.

Two kinds of checkpoint, both saved only after the items they cover were handed off (written by
the sink): a failure then repeats work instead of losing it (at-least-once), as Singer and dlt do.

- A position: a paginator's `Page.checkpoint` (a cursor, a `Link` URL, an offset, a page number).
  It survives the end of a run: the next one starts after the last item, re-reading at most the
  last page. A cursor or `Link` URL names a position the API keeps stable. An offset or page number
  is a place in a list that may have changed since: resuming from one can skip or repeat items.
- A watermark (`Watermark`): the highest value of a field such as `updated_at` already handed off.
  The next run asks for items at or after it (an inclusive filter, `>=`) and drops the ones it
  already delivered at that exact value, by their key. It never skips an item only when the API
  filters inclusively and returns items in ascending order of that field, which `Watermark`
  checks; paging by offset while items change can still skip one, so page by cursor, or re-query
  from the watermark for each page.
"""

import json
import math
import os
import tempfile
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Protocol, TypeGuard

from connector_sdk.errors import InvalidResponseError, printable

type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None


class StateStore(Protocol):
    def get(self, stream: str) -> JsonValue:
        """The stream's checkpoint, or None if it never ran."""
        ...

    def set(self, stream: str, checkpoint: JsonValue) -> None:
        """Save the checkpoint. It is durable when this returns."""
        ...


class MemoryStateStore:
    """For tests, and for runs that always start from scratch."""

    def __init__(self) -> None:
        self._state: dict[str, JsonValue] = {}

    def get(self, stream: str) -> JsonValue:
        return self._state.get(stream)

    def set(self, stream: str, checkpoint: JsonValue) -> None:
        self._state[stream] = checkpoint


class JsonFileStateStore:
    """One JSON file, replaced atomically on every save: a crash leaves the old or the new state,
    never half of one. Threads sharing one store save one at a time, so none loses another's
    stream; separate processes writing one file are not coordinated: one writer process."""

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._state = self._load()
        self._lock = threading.Lock()

    def get(self, stream: str) -> JsonValue:
        return self._state.get(stream)

    def set(self, stream: str, checkpoint: JsonValue) -> None:
        # Read, change and write as one step: two threads saving at once would otherwise each
        # write the state they read, without the other's stream.
        with self._lock:
            state = {**self._state, stream: checkpoint}
            self._write(state)
            self._state = state

    def _load(self) -> dict[str, JsonValue]:
        if not self._path.exists():
            return {}
        try:
            state = json.loads(self._path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ValueError(f"{self._path} is not a valid state file") from error
        if not isinstance(state, dict):
            raise ValueError(f"{self._path} is not a valid state file")
        return state

    def _write(self, state: dict[str, JsonValue]) -> None:
        # The temporary file sits next to the target, so os.replace never crosses filesystems.
        fd, temporary = tempfile.mkstemp(
            dir=self._path.parent, prefix=f".{self._path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(state, file, indent=2, sort_keys=True)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self._path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        _sync_directory(self._path.parent)


def _sync_directory(directory: Path) -> None:
    """Make the rename itself durable: until the directory is synced, a power loss can undo it.
    Windows cannot open a directory, and its renames need no such step."""
    if os.name != "posix":
        return
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


type Ordered = str | int | float


class Watermark:
    """Incremental sync on a field that grows with every change, such as `updated_at`.

    ```
    watermark = Watermark(store, "tickets", value=lambda t: t["updated_at"], key=lambda t: t["id"])
    for page in api_pages(updated_since=watermark.start):  # inclusive: updated_at >= start
        new = watermark.new_items(page)
        sink.write(new)
        watermark.commit(new)  # saved only once the sink has them
    ```

    `value` must compare in the API's own order: numbers, or timestamps in one fixed format (same
    zone and precision) so that comparing the strings compares the instants.
    """

    def __init__(
        self,
        store: StateStore,
        stream: str,
        *,
        value: Callable[[Any], Ordered],
        key: Callable[[Any], str | int],
        initial: Ordered | None = None,
    ) -> None:
        self._store = store
        self._stream = stream
        self._value = value
        self._key = key
        saved = store.get(stream)
        if saved is None:
            self._current: Ordered | None = initial
            self._delivered: set[str | int] = set()
        else:
            self._current, self._delivered = _parse_watermark(saved, stream)
        # The highest value seen since the query began, to check the API sends items in order.
        self._last_seen: Ordered | None = None

    @property
    def start(self) -> Ordered | None:
        """Ask the API for items whose value is at or after this one; None: from the beginning.

        Reading it begins a query: the ascending-order check starts over, so asking again from
        here after a failed write (the same items, from the top) is not taken for disorder."""
        self._last_seen = None
        return self._current

    def new_items(self, items: Iterable[Any]) -> list[Any]:
        """The items not yet delivered: drops those before the watermark, and those at it already
        handed off. Raises `InvalidResponseError` if they come out of ascending order, since
        committing past an item that is still to come would skip it."""
        new = []
        for item in items:
            value = self._value_of(item)
            if self._last_seen is not None and self._compare(value, self._last_seen) < 0:
                seen, before = printable(repr(value), 40), printable(repr(self._last_seen), 40)
                raise InvalidResponseError(
                    f"Stream {self._stream!r} is not in ascending order of its watermark: "
                    f"{seen} came after {before}"
                )
            self._last_seen = value
            if self._current is not None:
                order = self._compare(value, self._current)
                if order < 0 or (order == 0 and self._key(item) in self._delivered):
                    continue
            new.append(item)
        return new

    def commit(self, delivered: Iterable[Any]) -> None:
        """Advance past items the sink has written, and save. Durable when this returns."""
        current, keys = self._current, set(self._delivered)
        for item in delivered:
            value = self._value_of(item)
            order = 1 if current is None else self._compare(value, current)
            if order > 0:
                current, keys = value, set()
            if order >= 0:
                keys.add(self._key(item))
        if current == self._current and keys == self._delivered:
            return
        self._store.set(self._stream, {"value": current, "keys": sorted(keys, key=str)})
        self._current, self._delivered = current, keys

    def _compare(self, a: Ordered, b: Ordered) -> int:
        """-1, 0 or 1. Numbers compare with numbers, strings with strings; a mix is a broken
        contract, not an order."""
        if isinstance(a, str) and isinstance(b, str):
            return (a > b) - (a < b)
        if not isinstance(a, str) and not isinstance(b, str):
            return (a > b) - (a < b)
        raise InvalidResponseError(f"Stream {self._stream!r} mixes text and numbers as watermark")

    def _value_of(self, item: Any) -> Ordered:
        value = self._value(item)
        if not _orderable(value):
            raise InvalidResponseError(f"Stream {self._stream!r} has an item without a watermark")
        return value


def _orderable(value: Any) -> TypeGuard[Ordered]:
    """Text, or a finite number. Not a bool, and not NaN or infinity: JSON parsers accept `NaN`,
    and NaN compares neither below nor above anything, so a watermark at NaN would never move and
    the order check would never fire."""
    if isinstance(value, bool):
        return False
    if isinstance(value, float):
        return math.isfinite(value)
    return isinstance(value, str | int)


def _parse_watermark(saved: JsonValue, stream: str) -> tuple[Ordered | None, set[str | int]]:
    if isinstance(saved, dict):
        value, keys = saved.get("value"), saved.get("keys")
        if (
            _orderable(value)
            and isinstance(keys, list)
            and all(isinstance(k, str | int) and not isinstance(k, bool) for k in keys)
        ):
            return value, {k for k in keys if isinstance(k, str | int)}
    raise ValueError(f"The saved state of {stream!r} is not a watermark")
