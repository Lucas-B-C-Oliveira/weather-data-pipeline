"""Library-agnostic bar charts.

Describe a chart with `BarChart`, colour it with `ColorScale`, draw it with any `ChartRenderer`.
`MatplotlibRenderer` is the adapter included; another library means another adapter, nothing else.
"""

from charts.colors import ColorScale
from charts.matplotlib_renderer import MatplotlibRenderer
from charts.model import DARK, LIGHT, Bar, BarChart, ImageFormat, Theme
from charts.renderer import ChartRenderer

__all__ = [
    "DARK",
    "LIGHT",
    "Bar",
    "BarChart",
    "ChartRenderer",
    "ColorScale",
    "ImageFormat",
    "MatplotlibRenderer",
    "Theme",
]
