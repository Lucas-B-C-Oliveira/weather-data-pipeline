"""Bar charts of the report, rendered with matplotlib as PNG (an image) or SVG (a scalable plot)."""

from enum import StrEnum
from io import BytesIO

import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.figure import Figure

from weather.process.report import Metric

BACKGROUND = "#0c1020"
TEXT_COLOR = "#e9edf7"
MUTED_COLOR = "#8e97b0"


class ChartFormat(StrEnum):
    PNG = "png"
    SVG = "svg"

    @property
    def media_type(self) -> str:
        return "image/png" if self is ChartFormat.PNG else "image/svg+xml"


# Each bar takes the colour of its own value, on a fixed scale per metric, so a colour means the
# same thing in every chart. Temperature uses the web app's thermal scale, ice blue to ember.
_SCALES: dict[Metric, tuple[float, float, list[tuple[float, str]]]] = {
    Metric.TEMPERATURE: (
        -10,
        35,
        [
            (0.0, "#5aa9ff"),
            (0.33, "#79d3e6"),
            (0.56, "#a8e6b5"),
            (0.78, "#ffc766"),
            (1.0, "#ff7a59"),
        ],
    ),
    Metric.HUMIDITY: (0, 100, [(0.0, "#d6ecff"), (0.5, "#7cb8ff"), (1.0, "#3d6dff")]),
    Metric.WIND_SPEED: (0, 15, [(0.0, "#e3dbff"), (0.5, "#a98bff"), (1.0, "#7b4dff")]),
}


def bar_colors(values: pd.Series, metric: Metric) -> list[tuple[float, float, float, float]]:
    """The colour of each value on its metric's scale; values beyond the scale take its ends."""
    low, high, stops = _SCALES[metric]
    colormap = LinearSegmentedColormap.from_list(metric.value, stops)
    normalize = Normalize(vmin=low, vmax=high, clip=True)
    return [colormap(normalize(value)) for value in values]


def render_bar_chart(
    ranked_report: pd.DataFrame, metric: Metric, chart_format: ChartFormat = ChartFormat.PNG
) -> bytes:
    """One horizontal bar per city, in the order of the ranked report, top row first."""
    values = ranked_report[metric.column]

    # `Figure` instead of `pyplot`: pyplot keeps global state, which is unsafe in a web server.
    figure = Figure(
        figsize=(8, 1.4 + 0.42 * len(ranked_report)), layout="constrained", facecolor=BACKGROUND
    )
    axes = figure.subplots()
    axes.set_facecolor(BACKGROUND)
    bars = axes.barh(ranked_report["city"], values, height=0.62, color=bar_colors(values, metric))
    axes.bar_label(bars, fmt="%.1f", padding=5, color=TEXT_COLOR, fontsize=9)
    axes.axvline(0, color=MUTED_COLOR, linewidth=0.8)
    axes.margins(x=0.12)
    axes.invert_yaxis()
    axes.set_title(f"{metric.label} by city", loc="left", color=TEXT_COLOR, pad=12)
    axes.tick_params(length=0, colors=MUTED_COLOR)
    # Every bar carries its value, so the value axis and the frame would only add noise.
    axes.xaxis.set_visible(False)
    axes.spines[:].set_visible(False)

    buffer = BytesIO()
    figure.savefig(buffer, format=chart_format.value, dpi=150)
    return buffer.getvalue()
