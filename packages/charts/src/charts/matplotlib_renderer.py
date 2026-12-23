"""The matplotlib adapter. To use another library, write another class with the same `render`.

"Matplotlib is not thread-safe [...] it is your responsibility to set up the proper locks to
serialize access to Matplotlib artists" (matplotlib.org/stable/users/faq.html, "Work with
threads"). A web server renders from many threads, so every render, from creating the figure to
encoding the image, holds one lock for the whole process. It uses `Figure` directly, never
`pyplot`, whose global state would be shared across threads too.
"""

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
        axes.set_yticks(positions, labels=[bar.label for bar in chart.bars])
        axes.bar_label(
            bars,
            labels=[chart.value_format.format(bar.value) for bar in chart.bars],
            padding=5,
            color=theme.text,
            fontsize=9,
        )
        axes.axvline(0, color=theme.muted, linewidth=0.8)
        axes.margins(x=0.12)
        axes.invert_yaxis()
        axes.set_title(chart.title, loc="left", color=theme.text, pad=12)
        axes.tick_params(length=0, colors=theme.muted)
        # Every bar carries its value, so the value axis and the frame would only add noise.
        axes.xaxis.set_visible(False)
        axes.spines[:].set_visible(False)
        if chart.footnote:
            # A figure-level label, so the constrained layout makes room for it under the bars.
            figure.supxlabel(chart.footnote, x=0.01, ha="left", fontsize=7, color=theme.muted)
        return figure
