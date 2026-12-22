"""The port every chart library adapter implements."""

from typing import Protocol

from charts.model import BarChart, ImageFormat


class ChartRenderer(Protocol):
    def render(self, chart: BarChart, image_format: ImageFormat) -> bytes:
        """Draw the chart and return the encoded image."""
        ...
