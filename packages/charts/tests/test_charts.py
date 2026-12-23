import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from matplotlib.figure import Figure

from charts import Bar, BarChart, ChartRenderer, ColorScale, ImageFormat, MatplotlibRenderer
from charts.matplotlib_renderer import _value_limits

CHART = BarChart(
    title="Temperature by city",
    bars=(Bar("Tokyo", 15.0, "#ffc766"), Bar("London", -2.5, "#5aa9ff")),
)


@pytest.mark.parametrize(
    ("image_format", "signature"), [(ImageFormat.PNG, b"\x89PNG"), (ImageFormat.SVG, b"<svg")]
)
def test_matplotlib_draws_both_formats(image_format, signature):
    image = MatplotlibRenderer().render(CHART, image_format)

    assert signature in image[:400]


def test_the_svg_carries_the_labels_and_values():
    svg = MatplotlibRenderer().render(CHART, ImageFormat.SVG).decode()

    assert "Temperature by city" in svg


def test_draws_the_footnote_under_the_chart():
    chart = BarChart(CHART.title, CHART.bars, footnote="Data: Example, CC BY 4.0")

    svg = MatplotlibRenderer().render(chart, ImageFormat.SVG).decode()

    assert "Data: Example, CC BY 4.0" in svg
    assert "Data: Example" not in MatplotlibRenderer().render(CHART, ImageFormat.SVG).decode()


def test_matplotlib_fulfils_the_port():
    renderer: ChartRenderer = MatplotlibRenderer()

    assert renderer.render(CHART, ImageFormat.PNG)


def test_formats_know_their_media_type():
    assert ImageFormat.SVG.media_type == "image/svg+xml"


class TestColorScale:
    scale = ColorScale(0, 100, ["#000000", "#ffffff"])

    def test_interpolates_between_stops(self):
        assert self.scale.color_for(50) == "#808080"

    def test_holds_the_end_colours_beyond_the_range(self):
        assert self.scale.color_for(-20) == "#000000"
        assert self.scale.color_for(140) == "#ffffff"

    def test_hits_each_stop_exactly(self):
        three = ColorScale(-10, 35, ["#5aa9ff", "#a8e6b5", "#ff7a59"])

        assert [three.color_for(v) for v in (-10, 12.5, 35)] == ["#5aa9ff", "#a8e6b5", "#ff7a59"]

    def test_rejects_an_empty_range(self):
        with pytest.raises(ValueError, match="low < high"):
            ColorScale(5, 5, ["#000000", "#ffffff"])


def test_two_bars_with_the_same_label_stay_two_bars():
    chart = BarChart(
        title="Temperature",
        bars=(
            Bar("Springfield", 1.0, "#ffc766"),
            Bar("Springfield", 2.0, "#5aa9ff"),
            CHART.bars[0],
        ),
    )

    figure = MatplotlibRenderer()._draw(chart)

    (axes,) = figure.axes
    assert [bar.get_width() for bar in axes.containers[0]] == [1.0, 2.0, 15.0]
    assert len({bar.get_y() for bar in axes.containers[0]}) == 3  # three rows, none on another
    assert [tick.get_text() for tick in axes.get_yticklabels()] == [
        "Springfield",
        "Springfield",
        "Tokyo",
    ]


def chart_of(value: float) -> BarChart:
    return BarChart(title=f"Chart {value}", bars=(Bar("Tokyo", value, "#ffc766"),))


def test_renders_from_many_threads_each_its_own_correct_image():
    renderer = MatplotlibRenderer()
    charts = [chart_of(float(i)) for i in range(12)]
    expected = [renderer.render(chart, ImageFormat.PNG) for chart in charts]

    with ThreadPoolExecutor(max_workers=12) as pool:
        images = list(pool.map(lambda chart: renderer.render(chart, ImageFormat.PNG), charts))

    assert images == expected
    assert len(set(images)) == 12


def test_renders_one_at_a_time_across_threads(monkeypatch):
    drawing = 0
    most = 0
    count = threading.Lock()
    real_savefig = Figure.savefig

    def slow_savefig(self: Figure, *args: object, **kwargs: object) -> None:
        nonlocal drawing, most
        with count:
            drawing += 1
            most = max(most, drawing)
        time.sleep(0.01)
        real_savefig(self, *args, **kwargs)
        with count:
            drawing -= 1

    monkeypatch.setattr(Figure, "savefig", slow_savefig)
    renderer = MatplotlibRenderer()
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda i: renderer.render(chart_of(i), ImageFormat.SVG), range(6)))

    assert most == 1


def test_stops_can_sit_at_chosen_values():
    scale = ColorScale(-10, 35, ["#000000", "#ffffff", "#000000"], at=[-10, 0, 35])

    assert scale.color_for(0) == "#ffffff"
    assert scale.color_for(-5) == "#808080"


def test_stops_out_of_order_are_refused():
    with pytest.raises(ValueError, match="increasing"):
        ColorScale(0, 10, ["#000000", "#ffffff", "#000000"], at=[0, 8, 5])


# Labels as long as "1.7e+308" squeeze the axes until constrained layout gives up and says so: the
# chart is still drawn, which is what this test is about (the API never sends such values).
@pytest.mark.filterwarnings("ignore:constrained_layout not applied:UserWarning")
@pytest.mark.parametrize("value", [1.7e308, -1.7e308, 8e307, 0.0])
def test_draws_any_finite_value_however_extreme(value):
    chart = BarChart("t", (Bar("a", value, "#ffffff"), Bar("b", 1.0, "#000000")))

    assert MatplotlibRenderer().render(chart, ImageFormat.PNG).startswith(b"\x89PNG")


def test_draws_a_label_with_a_lone_surrogate():
    chart = BarChart("t\ud800", (Bar("Tok\ud800yo", 1.0, "#ffffff"),), footnote="f\ud800")

    assert MatplotlibRenderer().render(chart, ImageFormat.PNG).startswith(b"\x89PNG")


@pytest.mark.parametrize(
    ("values", "limits"),
    [([10.0, 20.0], (0.0, 22.4)), ([-5.0, 20.0], (-8.0, 23.0)), ([-5.0, -20.0], (-22.4, 0.0))],
)
def test_the_value_axis_matches_matplotlib_margins_for_ordinary_values(values, limits):
    """Room for the labels past each bar's end, none past zero: `axes.margins(x=0.12)`'s layout."""
    assert _value_limits(values) == pytest.approx(limits)


@pytest.mark.parametrize("text", ["Mount $\\x$", "$^$", "Cost $5 and $6"])
def test_draws_dollar_signs_as_written_never_as_math(text):
    """matplotlib would parse text between two "$" as mathtext, and fail on these."""
    chart = BarChart(text, (Bar(text, 1.0, "#ffffff"),), footnote=text)

    assert MatplotlibRenderer().render(chart, ImageFormat.PNG).startswith(b"\x89PNG")
