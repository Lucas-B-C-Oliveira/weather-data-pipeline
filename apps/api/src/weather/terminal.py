"""How the script shows its results: coloured in a terminal, plain text everywhere else.

In a terminal, the ranking is a table (rich) with each temperature in its colour on the charts'
thermal scale, and the log lines are coloured by level. Redirected to a file, piped or run by a
test, the output is the plain text it always was: the pandas table and `LEVEL message` lines.
Colours also go when `NO_COLOR` is set (rich follows no-color.org).
"""

import logging
from collections.abc import Sequence
from datetime import UTC

from rich import box
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table
from rich.text import Text

from weather.export.charts import COLOR_SCALES
from weather.export.csv import to_text_table
from weather.process.report import Metric, ReportRow

# How each ranking reads in words: "hottest first", not "temperature, descending".
_ORDER_WORDS = {
    (Metric.TEMPERATURE, "desc"): "hottest first",
    (Metric.TEMPERATURE, "asc"): "coldest first",
    (Metric.HUMIDITY, "desc"): "most humid first",
    (Metric.HUMIDITY, "asc"): "least humid first",
    (Metric.WIND_SPEED, "desc"): "windiest first",
    (Metric.WIND_SPEED, "asc"): "calmest first",
}

# Short headers for a terminal: the CSV's own (`Temperature (C)`) would crowd the city out.
_SHORT_HEADERS = {
    "temperature_celsius": "°C",
    "temperature_fahrenheit": "°F",
    "humidity_percent": "Humidity %",
    "wind_speed_mps": "Wind m/s",
    "wind_speed_mph": "Wind mph",
}

# The table's columns for each metric, so the ranked one can be marked.
_METRIC_COLUMNS = {
    Metric.TEMPERATURE: ("temperature_celsius", "temperature_fahrenheit"),
    Metric.HUMIDITY: ("humidity_percent",),
    Metric.WIND_SPEED: ("wind_speed_mps", "wind_speed_mph"),
}


def configure_logging(console: Console | None = None) -> None:
    """Coloured log lines in a terminal; elsewhere `LEVEL message`, as before."""
    console = console or Console(stderr=True)
    if console.is_terminal:
        handler = RichHandler(
            console=console, show_time=False, show_path=False, markup=False, rich_tracebacks=True
        )
        logging.basicConfig(level=logging.INFO, format="%(message)s", handlers=[handler])
    else:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


def show_ranking(
    rows: Sequence[ReportRow], metric: Metric, order: str, console: Console | None = None
) -> None:
    """The ranking: a coloured table in a terminal, the plain pandas table elsewhere."""
    console = console or Console()
    if console.is_terminal:
        console.print(ranking_table(rows, metric, order))
        console.print()
    else:
        print(to_text_table(rows))


def ranking_table(rows: Sequence[ReportRow], metric: Metric, order: str) -> Table:
    """The rows as a table: the exercise's columns (short headers), the ranked one marked, each
    temperature in its colour on the thermal scale the charts and the web app use."""
    cities = "city" if len(rows) == 1 else "cities"
    table = Table(
        title=f"Current weather · {len(rows)} {cities} · {_ORDER_WORDS[(metric, order)]}",
        title_style="bold",
        title_justify="left",
        box=box.SIMPLE_HEAD,
        show_edge=False,
        pad_edge=False,
        collapse_padding=True,
        header_style="bold",
        border_style="grey50",
    )
    ranked = _METRIC_COLUMNS[metric]
    mark = " ↓" if order == "desc" else " ↑"
    longest_name = max((len(row.city) for row in rows), default=4)
    # Numbers never shrink: a narrow terminal wraps the city's place instead of cutting a value.
    # With no vertical borders, ten cities fit the 80 columns of a default terminal.
    table.add_column("#", justify="right", style="grey62", no_wrap=True, min_width=2)
    table.add_column("City", min_width=min(longest_name, 30))
    for field, header in _SHORT_HEADERS.items():
        is_ranked = field in ranked
        title = header + (mark if is_ranked else "")
        table.add_column(
            title,
            justify="right",
            header_style="bold cyan" if is_ranked else "bold",
            no_wrap=True,
            min_width=max(len(title), 6),
        )
    table.add_column("Valid (UTC)", style="grey62", no_wrap=True, min_width=11)

    scale = COLOR_SCALES[Metric.TEMPERATURE]
    for rank, row in enumerate(rows, start=1):
        warm = f"bold {scale.color_for(row.temperature_celsius)}"
        table.add_row(
            str(row.rank or rank),
            _city(row),
            Text(f"{row.temperature_celsius:.1f}", style=warm),
            Text(f"{row.temperature_fahrenheit:.1f}", style=warm),
            f"{round(row.humidity_percent)}",
            f"{row.wind_speed_mps:.1f}",
            f"{row.wind_speed_mph:.1f}",
            f"{row.observed_at.astimezone(UTC):%m-%d %H:%M}",
        )
    return table


def _city(row: ReportRow) -> Text:
    """The city's name in bold, and the place that tells namesakes apart dimmed on a second
    line, as the web app shows it."""
    name = row.city
    if row.display_name.startswith(f"{name} (") and row.display_name.endswith(")"):
        place = row.display_name[len(name) + 2 : -1]
        return Text.assemble((name, "bold"), "\n", (place, "grey62"))
    return Text(row.display_name, style="bold")
