"""Sync state: where each stream stopped, so the next run fetches only what is new.

A checkpoint is any JSON value per stream: the highest `updated_at` seen, the next cursor...
Advance it only after the items it covers were handed off (written by the sink): a failure then
repeats at most the uncommitted page on the next run, and never skips one (at-least-once).

That holds for a checkpoint that names a position the API keeps stable: a cursor, a `Link` URL,
an `updated_at` watermark. An offset or page number is a position in a list that may have changed
between runs: resuming from one can skip or repeat items.
"""

import json
import os
import tempfile
from pathlib import Path
from typing import Protocol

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
    never half of one. Meant for one writer at a time."""

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._state = self._load()

    def get(self, stream: str) -> JsonValue:
        return self._state.get(stream)

    def set(self, stream: str, checkpoint: JsonValue) -> None:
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
