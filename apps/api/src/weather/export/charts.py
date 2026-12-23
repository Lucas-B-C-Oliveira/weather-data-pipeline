"""The weather's bar charts. What a chart shows is decided here; how it is drawn is the `charts`
package's job, behind its `ChartRenderer` port (matplotlib today)."""

from collections.abc import Sequence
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
from weather.process.report import Metric, ReportRow, Units, metric_label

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
) -> BarChart:
    """One bar per city, in the rows' order, as long as its value in the unit asked for, with the
    data's credit under it (`weather.attribution`).

    The colour always comes from the metric unit (°C, m/s), so a colour means the same weather
    whatever unit the bars are drawn in.
    """
    scale = COLOR_SCALES[metric]
    return BarChart(
        title=f"{metric_label(metric, units)} by city",
        bars=tuple(
            Bar(row.display_name, row.value_in(metric, units), scale.color_for(row.value(metric)))
            for row in rows
        ),
        footnote=CHART_CREDIT,
    )


def render_weather_chart(
    rows: Sequence[ReportRow],
    metric: Metric,
    image_format: ImageFormat = ImageFormat.PNG,
    renderer: ChartRenderer = DEFAULT_RENDERER,
    units: Units = Units(),  # noqa: B008 - Units is frozen
) -> bytes:
    return renderer.render(weather_chart(rows, metric, units), image_format)
