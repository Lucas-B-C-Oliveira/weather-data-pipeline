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

from weather.process.report import Metric, ReportRow

# Each bar takes the colour of its own value on a fixed scale per metric, so a colour means the
# same value in every chart. Temperature uses the web app's thermal scale, ice blue to ember.
COLOR_SCALES = {
    Metric.TEMPERATURE: ColorScale(
        -10, 35, ["#5aa9ff", "#79d3e6", "#a8e6b5", "#ffc766", "#ff7a59"]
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


def weather_chart(rows: Sequence[ReportRow], metric: Metric) -> BarChart:
    """One bar per city, in the rows' order, coloured by its value."""
    scale = COLOR_SCALES[metric]
    return BarChart(
        title=f"{metric.label} by city",
        bars=tuple(
            Bar(row.city, row.value(metric), scale.color_for(row.value(metric))) for row in rows
        ),
    )


def render_weather_chart(
    rows: Sequence[ReportRow],
    metric: Metric,
    image_format: ImageFormat = ImageFormat.PNG,
    renderer: ChartRenderer = DEFAULT_RENDERER,
) -> bytes:
    return renderer.render(weather_chart(rows, metric), image_format)
