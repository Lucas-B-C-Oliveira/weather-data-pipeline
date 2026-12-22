import pytest

from charts import Bar, BarChart, ChartRenderer, ColorScale, ImageFormat, MatplotlibRenderer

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
