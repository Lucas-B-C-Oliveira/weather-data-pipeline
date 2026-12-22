import pandas as pd
import pytest
from matplotlib.colors import to_hex

from weather.export.charts import bar_colors
from weather.process.report import Metric


@pytest.mark.parametrize(
    ("celsius", "expected"),
    [(-40, "#5aa9ff"), (-10, "#5aa9ff"), (35, "#ff7a59"), (50, "#ff7a59")],
)
def test_colours_temperatures_on_the_thermal_scale(celsius, expected):
    assert to_hex(bar_colors(pd.Series([celsius]), Metric.TEMPERATURE)[0]) == expected


def test_gives_higher_values_a_deeper_colour():
    light, deep = bar_colors(pd.Series([10, 90]), Metric.HUMIDITY)

    assert sum(deep[:3]) < sum(light[:3])
