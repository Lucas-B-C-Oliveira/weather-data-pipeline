"""Colour scales in plain Python, so any renderer can use them."""

from collections.abc import Sequence


class ColorScale:
    """Maps a value to a colour along stops: spread evenly between `low` and `high`, or placed at
    the values `at` gives.

    Values beyond the range take the end colours, so a colour always means the same value.
    """

    def __init__(
        self,
        low: float,
        high: float,
        stops: Sequence[str],
        at: Sequence[float] | None = None,
    ) -> None:
        if high <= low or len(stops) < 2:  # noqa: PLR2004 - two stops make the smallest gradient
            raise ValueError("A scale needs low < high and at least two colours")
        if at is None:
            at = [low + (high - low) * i / (len(stops) - 1) for i in range(len(stops))]
        if len(at) != len(stops) or at[0] != low or at[-1] != high or list(at) != sorted(set(at)):
            raise ValueError("`at` needs one increasing value per stop, from `low` to `high`")
        self._at = list(at)
        self._stops = [_rgb(color) for color in stops]

    def color_for(self, value: float) -> str:
        if value <= self._at[0]:
            return _hex(self._stops[0])
        if value >= self._at[-1]:
            return _hex(self._stops[-1])
        upper = next(i for i, stop in enumerate(self._at) if stop >= value)
        local = (value - self._at[upper - 1]) / (self._at[upper] - self._at[upper - 1])
        start, end = self._stops[upper - 1], self._stops[upper]
        return _hex(tuple(a + (b - a) * local for a, b in zip(start, end, strict=True)))


def _rgb(color: str) -> tuple[float, float, float]:
    value = color.removeprefix("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def _hex(rgb: tuple[float, ...]) -> str:
    return "#" + "".join(f"{round(channel):02x}" for channel in rgb)
