"""What a chart is, independent of the library that draws it."""

from dataclasses import dataclass
from enum import StrEnum


class ImageFormat(StrEnum):
    PNG = "png"  # an image, for anywhere
    SVG = "svg"  # a scalable plot, sharp at any size

    @property
    def media_type(self) -> str:
        return {ImageFormat.PNG: "image/png", ImageFormat.SVG: "image/svg+xml"}[self]


@dataclass(frozen=True, slots=True)
class Bar:
    label: str
    value: float
    color: str  # "#rrggbb"


@dataclass(frozen=True, slots=True)
class BarChart:
    """Horizontal bars, drawn top to bottom in the given order, each labelled with its value."""

    title: str
    bars: tuple[Bar, ...]
    value_format: str = "{:.1f}"
    # A small line under the chart: where the data comes from, its licence (a credit the data's
    # licence may require), what was done to it.
    footnote: str | None = None


@dataclass(frozen=True, slots=True)
class Theme:
    """The colours around the bars. Dark by default; `LIGHT` for light pages."""

    background: str = "#0c1020"
    text: str = "#e9edf7"
    muted: str = "#8e97b0"


DARK = Theme()
LIGHT = Theme(background="#ffffff", text="#0c1020", muted="#5d6680")
