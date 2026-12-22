import logging
from datetime import UTC, datetime

import responses
from open_meteo import FORECAST_URL, GEOCODING_URL

from tests.conftest import SPRINGFIELD_IL, SPRINGFIELD_MO
from tests.open_meteo_answers import forecast
from weather.cli import main
from weather.collect.cities import DEFAULT_CITIES
from weather.models import City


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
        == "City,Temperature (C),Temperature (F),Humidity (%),Wind Speed (m/s),Wind Speed (mph),"
        "Observed At (UTC)"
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


def geocoding_match(city: City) -> dict:
    return {
        "id": int(city.id.removeprefix("geonames:")),
        "name": city.name,
        "latitude": city.latitude,
        "longitude": city.longitude,
        "country_code": city.country_code,
        "country": city.country,
        "admin1": city.region,
    }


@responses.activate
def test_says_which_namesake_it_collected_and_how_to_name_the_others(tmp_path, caplog):
    responses.get(
        GEOCODING_URL,
        json={"results": [geocoding_match(c) for c in (SPRINGFIELD_MO, SPRINGFIELD_IL)]},
    )
    responses.get(FORECAST_URL, json=forecast(SPRINGFIELD_MO, observed_at=datetime.now(UTC)))

    with caplog.at_level(logging.INFO, logger="weather"):
        assert main(["--cities", "Springfield", "--output-dir", str(tmp_path)]) == 0

    assert (
        "Springfield → Springfield, Missouri, United States. Also: Illinois, US. "
        'Name one as "Springfield, Illinois".'
    ) in caplog.text
