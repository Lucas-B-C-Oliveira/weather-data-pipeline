"""The weather's bar charts. What a chart shows is decided here; how it is drawn is the `charts`
package's job, behind its `ChartRenderer` port (matplotlib today)."""

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum

from charts import (
    DARK,
    LIGHT,
    Bar,
    BarChart,
    ChartRenderer,
    ColorScale,
    ImageFormat,
    MatplotlibRenderer,
)

from weather.attribution import CHART_CREDIT
from weather.process.freshness import AGEING_FOR, Freshness, age_minutes, freshness
from weather.process.report import Metric, ReportRow, Units, metric_label

# Said under a chart that marks old readings: a bar's age is in its label, the rule here.
OLD_READINGS_NOTE = (
    f"A label ending in \u201cold\u201d is a reading more than {AGEING_FOR.seconds // 3600} hours "
    "old: the weather then, not now."
)

# Each bar takes the colour of its own value on a fixed scale per metric, so a colour means the
# same value in every chart. Temperature uses the web app's thermal scale, ice blue to ember, its
# stops at the same temperatures (apps/web/src/lib/thermal.ts): one colour per city everywhere.
COLOR_SCALES = {
    Metric.TEMPERATURE: ColorScale(
        -10,
        35,
        ["#5aa9ff", "#79d3e6", "#a8e6b5", "#ffc766", "#ff7a59"],
        at=[-10, 5, 15, 25, 35],
    ),
    Metric.HUMIDITY: ColorScale(0, 100, ["#d6ecff", "#7cb8ff", "#3d6dff"]),
    Metric.WIND_SPEED: ColorScale(0, 15, ["#e3dbff", "#a98bff", "#7b4dff"]),
}


class ChartTheme(StrEnum):
    """The page the chart sits on: dark (the default) or light."""

    DARK = "dark"
    LIGHT = "light"


RENDERERS: dict[ChartTheme, ChartRenderer] = {
    ChartTheme.DARK: MatplotlibRenderer(DARK),
    ChartTheme.LIGHT: MatplotlibRenderer(LIGHT),
}
DEFAULT_RENDERER = RENDERERS[ChartTheme.DARK]


def weather_chart(
    rows: Sequence[ReportRow],
    metric: Metric,
    units: Units = Units(),  # noqa: B008 - Units is frozen
    now: datetime | None = None,
) -> BarChart:
    """One bar per city, in the rows' order, as long as its value in the unit asked for, with the
    data's credit under it (`weather.attribution`).

    The colour always comes from the metric unit (°C, m/s), so a colour means the same weather
    whatever unit the bars are drawn in.

    With `now`, a stale reading (older than 3 hours, `process/freshness.py`) has its age in its
    label, "Paris · 17 h old", and a note under the chart says what that means: cities collected
    hours apart never pass, unmarked, as the same moment.
    """
    scale = COLOR_SCALES[metric]
    labels = [_label(row, now) for row in rows]
    marked = any(label != row.display_name for label, row in zip(labels, rows, strict=True))
    return BarChart(
        title=f"{metric_label(metric, units)} by city",
        bars=tuple(
            Bar(label, row.value_in(metric, units), scale.color_for(row.value(metric)))
            for label, row in zip(labels, rows, strict=True)
        ),
        footnote=f"{OLD_READINGS_NOTE}\n{CHART_CREDIT}" if marked else CHART_CREDIT,
    )


def render_weather_chart(  # noqa: PLR0913 - what to draw, how, and when it is drawn
    rows: Sequence[ReportRow],
    metric: Metric,
    image_format: ImageFormat = ImageFormat.PNG,
    *,
    renderer: ChartRenderer = DEFAULT_RENDERER,
    units: Units = Units(),  # noqa: B008 - Units is frozen
    now: datetime | None = None,
) -> bytes:
    return renderer.render(weather_chart(rows, metric, units, now), image_format)


def _label(row: ReportRow, now: datetime | None) -> str:
    """The city's name, and its reading's age when that reading is stale at `now`."""
    if now is None or freshness(row.observed_at, now) is not Freshness.STALE:
        return row.display_name
    if row.observed_at > now:
        return f"{row.display_name} · time ahead of the clock"
    hours = age_minutes(row.observed_at, now) // 60
    age = f"{hours} h" if hours < 48 else f"{hours // 24} d"  # noqa: PLR2004 - two days
    return f"{row.display_name} · {age} old"
