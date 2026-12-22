"""Bar charts of the report, rendered as PNG with matplotlib."""

from io import BytesIO

import pandas as pd
from matplotlib.figure import Figure

from weather.report import Metric

BACKGROUND = "#0c1020"
BAR_COLOR = "#7aa2ff"
TEXT_COLOR = "#e6e8ee"
MUTED_COLOR = "#8a90a0"


def render_bar_chart(ranked_report: pd.DataFrame, metric: Metric) -> bytes:
    """One horizontal bar per city, in the order of the ranked report, top row first."""
    # `Figure` instead of `pyplot`: pyplot keeps global state, which is unsafe in a web server.
    figure = Figure(
        figsize=(8, 1.4 + 0.42 * len(ranked_report)), layout="constrained", facecolor=BACKGROUND
    )
    axes = figure.subplots()
    axes.set_facecolor(BACKGROUND)
    bars = axes.barh(
        ranked_report["city"], ranked_report[metric.column], height=0.62, color=BAR_COLOR
    )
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
    figure.savefig(buffer, format="png", dpi=150)
    return buffer.getvalue()
