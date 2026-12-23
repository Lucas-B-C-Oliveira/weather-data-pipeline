from datetime import timedelta

from charts import Bar, BarChart, ImageFormat

from tests.conftest import LONDON, OBSERVED_AT, TOKYO, reading
from weather.attribution import CHART_CREDIT
from weather.collect.cities import city_names
from weather.export.charts import (
    COLOR_SCALES,
    OLD_READINGS_NOTE,
    render_weather_chart,
    weather_chart,
)
from weather.process.report import Metric, rank_cities


class RecordingRenderer:
    """A stand-in for any chart library: the weather code only knows the `ChartRenderer` port."""

    def __init__(self) -> None:
        self.drawn: list[tuple[BarChart, ImageFormat]] = []

    def render(self, chart: BarChart, image_format: ImageFormat) -> bytes:
        self.drawn.append((chart, image_format))
        return b"image"


def test_describes_one_bar_per_city_in_ranking_order():
    rows = rank_cities(
        [reading(LONDON, 35, 70, 4), reading(TOKYO, -10, 60, 3)],
        Metric.TEMPERATURE,
        name_of=city_names(),
    )

    chart = weather_chart(rows, Metric.TEMPERATURE)

    assert chart.title == "Temperature (C) by city"
    assert chart.bars == (Bar("London", 35.0, "#ff7a59"), Bar("Tokyo", -10.0, "#5aa9ff"))


def test_draws_through_whatever_renderer_it_is_given():
    renderer = RecordingRenderer()
    rows = rank_cities([reading(TOKYO, 15, 60, 3)], Metric.HUMIDITY, name_of=city_names())

    image = render_weather_chart(rows, Metric.HUMIDITY, ImageFormat.SVG, renderer=renderer)

    assert image == b"image"
    ((chart, image_format),) = renderer.drawn
    assert (chart.bars[0].value, image_format) == (60.0, ImageFormat.SVG)


def test_every_chart_credits_the_data():
    rows = rank_cities([reading(TOKYO, 15, 60, 3)], Metric.TEMPERATURE, name_of=city_names())

    assert weather_chart(rows, Metric.TEMPERATURE).footnote == CHART_CREDIT


def test_a_reading_older_than_3_hours_is_marked_with_its_age_and_the_mark_explained():
    now = OBSERVED_AT + timedelta(hours=17, minutes=20)
    rows = rank_cities(
        [reading(LONDON, 12, 70, 4), reading(TOKYO, 15, 60, 3, observed_at=now)],
        Metric.TEMPERATURE,
        name_of=city_names(),
    )

    chart = weather_chart(rows, Metric.TEMPERATURE, now=now)

    assert [bar.label for bar in chart.bars] == ["Tokyo", "London · 17 h old"]
    assert chart.footnote == f"{OLD_READINGS_NOTE}\n{CHART_CREDIT}"


def test_current_readings_carry_no_mark():
    rows = rank_cities([reading(TOKYO, 15, 60, 3)], Metric.TEMPERATURE, name_of=city_names())

    chart = weather_chart(rows, Metric.TEMPERATURE, now=OBSERVED_AT + timedelta(hours=3))

    assert (chart.bars[0].label, chart.footnote) == ("Tokyo", CHART_CREDIT)


def test_a_temperature_has_the_web_app_s_colour():
    # The web app's thermal stops (apps/web/src/lib/thermal.ts): 5 °C rgb(121 211 230), 15 °C
    # rgb(168 230 181), 25 °C rgb(255 199 102).
    scale = COLOR_SCALES[Metric.TEMPERATURE]
    assert [scale.color_for(c) for c in (5, 15, 25)] == ["#79d3e6", "#a8e6b5", "#ffc766"]
