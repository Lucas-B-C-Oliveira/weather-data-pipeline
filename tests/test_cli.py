import pytest
import responses

from weather_pipeline.cli import main
from weather_pipeline.connectors.open_meteo import FORECAST_URL, GEOCODING_URL
from weather_pipeline.processing import REPORT_COLUMNS


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WEATHER_MAX_RETRIES", "0")


@responses.activate
def test_collects_a_typed_city_and_writes_the_files(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("sys.argv", ["weather-pipeline", "--cities", "Lisbon"])
    responses.get(
        GEOCODING_URL,
        json={"results": [{"name": "Lisbon", "latitude": 38.72509, "longitude": -9.1498}]},
    )
    responses.get(
        FORECAST_URL,
        json={
            "current_units": {
                "temperature_2m": "°C",
                "relative_humidity_2m": "%",
                "wind_speed_10m": "m/s",
            },
            "current": {
                "time": "2026-01-15T12:00",
                "temperature_2m": 12.0,
                "relative_humidity_2m": 70,
                "wind_speed_10m": 4.0,
            },
        },
    )

    assert main() == 0
    assert (tmp_path / "output" / "weather_data.csv").read_text().splitlines() == [
        ",".join(REPORT_COLUMNS),
        "Lisbon,12.0,53.6,70.0,4.0,8.9",
    ]
    assert (tmp_path / "output" / "temperature.png").exists()
    assert "Lisbon" in capsys.readouterr().out


@responses.activate
def test_exits_with_an_error_code_when_the_api_is_down(monkeypatch, tmp_path):
    monkeypatch.setattr("sys.argv", ["weather-pipeline"])
    responses.get(FORECAST_URL, status=503)

    assert main() == 1
    assert not (tmp_path / "output").exists()
