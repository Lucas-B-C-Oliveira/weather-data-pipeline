"""Bar charts of the report, rendered as PNG."""

from io import BytesIO

import pandas as pd
from matplotlib.figure import Figure

from weather_pipeline.processing import CITY, Metric, rank_cities

BAR_COLOR = "#257de0"
TEXT_COLOR = "#666666"
BASELINE_COLOR = "#c4c4c4"


def render_bar_chart(report: pd.DataFrame, metric: Metric) -> bytes:
    """Draw one horizontal bar per city, with the highest value on top."""
    ranked = rank_cities(report, metric)

    # `Figure` instead of `pyplot`: pyplot keeps global state, which is unsafe in a web server.
    figure = Figure(figsize=(8, 1.2 + 0.4 * len(ranked)), layout="constrained")
    axes = figure.subplots()
    bars = axes.barh(ranked[CITY], ranked[metric.column], height=0.6, color=BAR_COLOR)
    axes.bar_label(bars, fmt="%.1f", padding=4, color=TEXT_COLOR)
    axes.axvline(0, color=BASELINE_COLOR, linewidth=1)
    axes.margins(x=0.1)
    axes.invert_yaxis()
    axes.set_title(f"{metric.column} by city", loc="left")
    axes.tick_params(length=0, colors=TEXT_COLOR)
    # Every bar carries its value, so the value axis and the frame would only add noise.
    axes.xaxis.set_visible(False)
    axes.spines[:].set_visible(False)

    buffer = BytesIO()
    figure.savefig(buffer, format="png", dpi=150)
    return buffer.getvalue()
