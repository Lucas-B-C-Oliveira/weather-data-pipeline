"""The matplotlib adapter. To use another library, write another class with the same `render`."""

from io import BytesIO

from matplotlib.figure import Figure

from charts.model import BarChart, ImageFormat, Theme

DPI = 150
WIDTH_INCHES = 8
HEIGHT_PER_BAR_INCHES = 0.42


class MatplotlibRenderer:
    def __init__(self, theme: Theme = Theme()) -> None:  # noqa: B008 - Theme is frozen
        self._theme = theme

    def render(self, chart: BarChart, image_format: ImageFormat) -> bytes:
        theme = self._theme
        # `Figure`, not `pyplot`: pyplot keeps global state, which is unsafe in a web server.
        figure = Figure(
            figsize=(WIDTH_INCHES, 1.4 + HEIGHT_PER_BAR_INCHES * len(chart.bars)),
            layout="constrained",
            facecolor=theme.background,
        )
        axes = figure.subplots()
        axes.set_facecolor(theme.background)
        bars = axes.barh(
            [bar.label for bar in chart.bars],
            [bar.value for bar in chart.bars],
            height=0.62,
            color=[bar.color for bar in chart.bars],
        )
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

        buffer = BytesIO()
        figure.savefig(buffer, format=image_format.value, dpi=DPI)
        return buffer.getvalue()
