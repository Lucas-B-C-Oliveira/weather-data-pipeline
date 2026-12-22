from datetime import UTC, datetime

import responses

from tests.test_open_meteo import forecast
from weather.cli import main
from weather.collect.cities import DEFAULT_CITIES
from weather.collect.connectors.open_meteo import FORECAST_URL, GEOCODING_URL


@responses.activate
def test_saves_the_csv_and_the_chart(tmp_path, capsys):
    now = datetime.now(UTC)
    responses.get(
        FORECAST_URL,
        json=[
            forecast(city, observed_at=now, temperature_2m=t)
            for t, city in enumerate(DEFAULT_CITIES)
        ],
    )

    exit_code = main(["--output-dir", str(tmp_path), "--limit", "3"])

    assert exit_code == 0
    rows = (tmp_path / "weather_data.csv").read_text().splitlines()
    assert (
        rows[0]
        == "City,Temperature (C),Temperature (F),Humidity (%),Wind Speed (m/s),Wind Speed (mph)"
    )
    assert rows[1].startswith("Rio de Janeiro,9.0,48.2")
    assert len(rows) == 4
    (chart,) = tmp_path.glob("weather-chart_*_temperature-ranked-desc_*.png")
    assert chart.read_bytes().startswith(b"\x89PNG")
    assert "Rio de Janeiro" in capsys.readouterr().out


@responses.activate
def test_fails_when_no_city_is_collected(tmp_path):
    responses.get(GEOCODING_URL, json={})

    assert main(["--cities", "Xanadu Prime", "--output-dir", str(tmp_path)]) == 1
    assert not (tmp_path / "weather_data.csv").exists()
