from io import StringIO

from rich.console import Console

from tests.conftest import SPRINGFIELD_IL, SPRINGFIELD_MO, TOKYO, reading
from weather.collect.cities import DEFAULT_CITIES, city_names
from weather.export.charts import COLOR_SCALES
from weather.export.csv import to_text_table
from weather.process.report import Metric, rank_cities
from weather.terminal import ranking_table, show_ranking

NAMES = city_names([SPRINGFIELD_IL, SPRINGFIELD_MO])


def rows(metric: Metric = Metric.TEMPERATURE):
    readings = [reading(TOKYO, 15, 60, 3), reading(SPRINGFIELD_IL, 31.46, 61.4, 2.56)]
    return rank_cities(readings, metric, name_of=NAMES)


def terminal() -> Console:
    return Console(file=StringIO(), force_terminal=True, width=160, color_system="truecolor")


def test_a_terminal_gets_a_table_titled_with_the_ranking_in_words():
    console = terminal()

    show_ranking(rows(), Metric.TEMPERATURE, "desc", console)

    text = console.file.getvalue()
    assert "Current weather · 2 cities · hottest first" in text
    assert "°C ↓" in text
    assert "Springfield" in text
    assert "Illinois, United States" in text


def test_values_have_the_csv_s_precision():
    console = Console(file=StringIO(), force_terminal=True, width=80, record=True)
    console.print(ranking_table(rows(), Metric.TEMPERATURE, "desc"))

    line = next(line for line in console.export_text().splitlines() if "Springfield" in line)
    rank, _, *values = line.split()
    assert rank == "1"  # the rank keeps its column, however narrow the terminal
    assert values[:5] == ["31.5", "88.6", "61", "2.6", "5.7"]


def test_each_temperature_has_its_colour_on_the_charts_thermal_scale():
    console = terminal()
    console.print(ranking_table(rows(), Metric.TEMPERATURE, "desc"))

    hot = COLOR_SCALES[Metric.TEMPERATURE].color_for(31.46).lstrip("#")
    red, green, blue = (int(hot[i : i + 2], 16) for i in (0, 2, 4))
    assert f"38;2;{red};{green};{blue}" in console.file.getvalue()


def test_the_ranked_metric_is_marked_in_its_order():
    table = ranking_table(rows(Metric.HUMIDITY), Metric.HUMIDITY, "asc")

    headers = [str(column.header) for column in table.columns]
    assert "Humidity % ↑" in headers
    assert table.title == "Current weather · 2 cities · least humid first"


def test_anywhere_but_a_terminal_the_table_is_the_plain_text_it_always_was(capsys):
    plain = Console(file=StringIO(), force_terminal=False)

    show_ranking(rows(), Metric.TEMPERATURE, "desc", plain)

    assert capsys.readouterr().out == to_text_table(rows()) + "\n"


def test_ten_cities_fit_a_default_80_column_terminal():
    ten = rank_cities(
        [reading(city, 21.5, 61, 2.6) for city in DEFAULT_CITIES], Metric.TEMPERATURE, name_of=NAMES
    )
    console = Console(file=StringIO(), force_terminal=True, width=80, record=True)
    console.print(ranking_table(ten, Metric.TEMPERATURE, "desc"))

    text = console.export_text()
    assert max(len(line.rstrip()) for line in text.splitlines()) <= 80
    assert "Rio de Janeiro" in text
    assert "12-22 12:00" in text
