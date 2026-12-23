"""The matplotlib adapter. To use another library, write another class with the same `render`.

"Matplotlib is not thread-safe [...] it is your responsibility to set up the proper locks to
serialize access to Matplotlib artists" (matplotlib.org/stable/users/faq.html, "Work with
threads"). A web server renders from many threads, so every render, from creating the figure to
encoding the image, holds one lock for the whole process. It uses `Figure` directly, never
`pyplot`, whose global state would be shared across threads too.
"""

import math
import threading
from io import BytesIO

from matplotlib.figure import Figure

from charts.model import BarChart, ImageFormat, Theme

DPI = 150
WIDTH_INCHES = 8
HEIGHT_PER_BAR_INCHES = 0.42

_RENDER_LOCK = threading.Lock()


class MatplotlibRenderer:
    def __init__(self, theme: Theme = Theme()) -> None:  # noqa: B008 - Theme is frozen
        self._theme = theme

    def render(self, chart: BarChart, image_format: ImageFormat) -> bytes:
        """Draw the chart; one render at a time in the process (see the module's docstring)."""
        with _RENDER_LOCK:
            figure = self._draw(chart)
            buffer = BytesIO()
            figure.savefig(buffer, format=image_format.value, dpi=DPI)
        return buffer.getvalue()

    def _draw(self, chart: BarChart) -> Figure:
        theme = self._theme
        figure = Figure(
            figsize=(WIDTH_INCHES, 1.4 + HEIGHT_PER_BAR_INCHES * len(chart.bars)),
            layout="constrained",
            facecolor=theme.background,
        )
        axes = figure.subplots()
        axes.set_facecolor(theme.background)
        # One position per bar, labels set apart: matplotlib draws string categories on one shared
        # position, so two cities with the same label would merge into a single bar.
        positions = range(len(chart.bars))
        bars = axes.barh(
            positions,
            [bar.value for bar in chart.bars],
            height=0.62,
            color=[bar.color for bar in chart.bars],
        )
        # Every text drawn as written: by default matplotlib reads text between two "$" as math
        # (mathtext), and a place named "Mount $\x$" would fail the whole chart. `parse_math` is
        # the Text property that turns it off (matplotlib.org/stable/api/text_api.html).
        axes.set_yticks(
            positions, labels=[_drawable(bar.label) for bar in chart.bars], parse_math=False
        )
        axes.bar_label(
            bars,
            labels=[chart.value_format.format(bar.value) for bar in chart.bars],
            padding=5,
            color=theme.text,
            fontsize=9,
            parse_math=False,
        )
        axes.axvline(0, color=theme.muted, linewidth=0.8)
        axes.set_xlim(*_value_limits([bar.value for bar in chart.bars]))
        axes.invert_yaxis()
        axes.set_title(
            _drawable(chart.title), loc="left", color=theme.text, pad=12, parse_math=False
        )
        axes.tick_params(length=0, colors=theme.muted)
        # Every bar carries its value, so the value axis and the frame would only add noise.
        axes.xaxis.set_visible(False)
        axes.spines[:].set_visible(False)
        if chart.footnote:
            # A figure-level label, so the constrained layout makes room for it under the bars.
            figure.supxlabel(
                _drawable(chart.footnote),
                x=0.01,
                ha="left",
                fontsize=7,
                color=theme.muted,
                parse_math=False,
            )
        return figure


# Room beyond the longest bar, on each side, for its value label.
LABEL_ROOM = 0.12


def _value_limits(values: list[float]) -> tuple[float, float]:
    """The value axis: zero and every bar, plus room for the labels beyond the bars' ends (none
    past zero, where the bars start: what `axes.margins` gives, its sticky edge at zero). The
    margins overflow to infinity for values near the largest float, and matplotlib then refuses
    to draw ("Axis limits cannot be NaN or Inf"); here the room is left out when it would not fit.
    A non-finite value is drawn as a bar of zero."""
    finite = [value for value in values if math.isfinite(value)]
    low, high = min([0.0, *finite]), max([0.0, *finite])
    room = (high - low) * LABEL_ROOM
    left, right = low - room if low < 0 else 0.0, high + room if high > 0 else 0.0
    if not (math.isfinite(room) and math.isfinite(left) and math.isfinite(right)):
        left, right = low, high
    if left == right:  # every bar is zero
        left, right = -1.0, 1.0
    return left, right


def _drawable(text: str) -> str:
    """The text with each lone surrogate (half of a UTF-16 pair, not a character) as "?": the
    font engine refuses one, and a chart should never fail over a label."""
    return text.encode("utf-8", errors="replace").decode("utf-8")
