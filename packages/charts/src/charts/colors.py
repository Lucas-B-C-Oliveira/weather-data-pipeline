"""Colour scales in plain Python, so any renderer can use them."""

from collections.abc import Sequence


class ColorScale:
    """Maps a value to a colour along stops spread evenly between `low` and `high`.

    Values beyond the range take the end colours, so a colour always means the same value.
    """

    def __init__(self, low: float, high: float, stops: Sequence[str]) -> None:
        if high <= low or len(stops) < 2:  # noqa: PLR2004 - two stops make the smallest gradient
            raise ValueError("A scale needs low < high and at least two colours")
        self._low, self._high = low, high
        self._stops = [_rgb(color) for color in stops]

    def color_for(self, value: float) -> str:
        position = min(max((value - self._low) / (self._high - self._low), 0.0), 1.0)
        segment = min(int(position * (len(self._stops) - 1)), len(self._stops) - 2)
        local = position * (len(self._stops) - 1) - segment
        start, end = self._stops[segment], self._stops[segment + 1]
        return _hex(tuple(a + (b - a) * local for a, b in zip(start, end, strict=True)))


def _rgb(color: str) -> tuple[float, float, float]:
    value = color.removeprefix("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def _hex(rgb: tuple[float, ...]) -> str:
    return "#" + "".join(f"{round(channel):02x}" for channel in rgb)
