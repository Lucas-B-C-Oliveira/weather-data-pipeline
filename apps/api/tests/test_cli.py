import dataclasses
import logging
import os
from datetime import UTC, datetime

import pytest
import requests
import responses
from open_meteo import FORECAST_URL, GEOCODING_URL

from tests.conftest import SPRINGFIELD_IL, SPRINGFIELD_MO, TOKYO, reading
from tests.open_meteo_answers import forecast
from weather.attribution import DATA_CREDIT
from weather.cli import _parse_arguments, main, process, save
from weather.collect.cities import DEFAULT_CITIES
from weather.models import City, CityFailure, CityResolution, Collection
from weather.script_messages import describe_resolution, summarize_failures


@responses.activate
def test_saves_the_csv_and_the_chart(tmp_path, capsys, caplog):
    caplog.set_level(logging.INFO, logger="weather")
    now = datetime.now(UTC)
    responses.get(
        FORECAST_URL,
        json=[
            forecast(city, observed_at=now, location_id=t, temperature_2m=t)
            for t, city in enumerate(DEFAULT_CITIES)
        ],
    )

    exit_code = main(["--output-dir", str(tmp_path), "--limit", "3"])

    assert exit_code == 0
    rows = (tmp_path / "weather_data.csv").read_text().splitlines()
    assert (
        rows[0]
        == "City,Temperature (C),Temperature (F),Humidity (%),Wind Speed (m/s),Wind Speed (mph),"
        "Valid At (UTC)"
    )
    assert rows[1].startswith("Rio de Janeiro,9.0,48.2")
    assert len(rows) == 4
    (chart,) = tmp_path.glob("weather-chart_*_temperature-ranked-desc_*.png")
    assert chart.read_bytes().startswith(b"\x89PNG")
    # The CSV keeps the exercise's columns: the data's credit is said on the way out.
    assert DATA_CREDIT in caplog.text
    assert "Rio de Janeiro" in capsys.readouterr().out


@responses.activate
def test_fails_when_no_city_is_collected(tmp_path):
    responses.get(GEOCODING_URL, json={})

    assert main(["--cities", "Xanadu Prime", "--output-dir", str(tmp_path)]) == 1
    assert not (tmp_path / "weather_data.csv").exists()


@responses.activate
def test_an_output_folder_it_cannot_create_is_one_line_before_any_call(tmp_path, caplog):
    blocker = tmp_path / "a-file"
    blocker.write_text("")

    assert main(["--output-dir", str(blocker / "x")]) == 1

    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert errors == [f"Cannot use --output-dir {blocker / 'x'}: Not a directory"]
    assert len(responses.calls) == 0


@responses.activate
def test_an_invalid_setting_is_one_line_naming_it_before_any_call(tmp_path, caplog, monkeypatch):
    monkeypatch.setenv("WEATHER_MAX_RETRIES", "-1")

    assert main(["--output-dir", str(tmp_path / "out")]) == 1

    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert errors == [
        "Invalid setting: WEATHER_MAX_RETRIES: Input should be greater than or equal to 0"
    ]
    assert len(responses.calls) == 0
    assert not (tmp_path / "out").exists()


def geocoding_match(city: City) -> dict:
    return {
        "id": int(city.id.removeprefix("geonames:")),
        "name": city.name,
        "latitude": city.latitude,
        "longitude": city.longitude,
        "country_code": city.country_code,
        "country": city.country,
        "admin1": city.region,
        "feature_code": "PPLA2",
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


def test_an_outage_is_one_short_line_saying_how_many_cities_it_hit():
    failures = [
        CityFailure(f"{city.name}, Somewhere", "Could not reach x: timed out")
        for city in DEFAULT_CITIES
    ]

    assert summarize_failures([*failures, CityFailure("Xanadu", "City not found")]) == [
        "Skipped 10 cities (New York, Tokyo, London and 7 more): Could not reach x: timed out",
        "Skipped Xanadu: City not found",
    ]


@responses.activate
def test_an_outage_prints_one_warning_for_the_whole_batch(tmp_path, caplog, monkeypatch):
    monkeypatch.setenv("WEATHER_MAX_RETRIES", "1")  # one retry: a 0.5 s wait, not the default 3.5 s
    responses.get(FORECAST_URL, body=requests.ConnectionError("HTTPSConnectionPool: url: /v1/x?y"))

    with caplog.at_level(logging.INFO):
        assert main(["--output-dir", str(tmp_path)]) == 1

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [
        "Skipped 10 cities (New York, Tokyo, London and 7 more): "
        "Could not reach api.open-meteo.com: connection failed (after 1 retry)"
    ]


@responses.activate
def test_a_city_named_with_a_qualifier_is_never_bare_in_the_csv(tmp_path):
    """Only "Paris, US" collected: the CSV must say it is Paris, Texas."""
    paris = next(city for city in DEFAULT_CITIES if city.name == "Paris")
    paris_texas = City(
        "geonames:4717560", "Paris", 33.66094, -95.55551, "US", "United States", "Texas"
    )
    responses.get(
        GEOCODING_URL, json={"results": [geocoding_match(c) for c in (paris, paris_texas)]}
    )
    responses.get(FORECAST_URL, json=forecast(paris_texas, observed_at=datetime.now(UTC)))

    assert main(["--cities", "Paris, US", "--output-dir", str(tmp_path)]) == 0

    rows = (tmp_path / "weather_data.csv").read_text().splitlines()
    assert rows[1].startswith('"Paris (Texas, United States)",')


@responses.activate
def test_the_csv_ends_lines_in_a_newline_on_every_system(tmp_path, monkeypatch):
    # What Windows would give pandas: its default line ending is `os.linesep`.
    monkeypatch.setattr(os, "linesep", "\r\n")
    responses.get(
        FORECAST_URL,
        json=[
            forecast(city, observed_at=datetime.now(UTC), location_id=i)
            for i, city in enumerate(DEFAULT_CITIES)
        ],
    )

    assert main(["--output-dir", str(tmp_path)]) == 0

    content = (tmp_path / "weather_data.csv").read_bytes()
    assert b"\r" not in content
    assert content.count(b"\n") == 11  # the header and the 10 cities


def test_refuses_a_one_letter_city_name_before_any_call(capsys):
    with pytest.raises(SystemExit):
        main(["--cities", "X, US"])

    assert "at least 2 characters" in capsys.readouterr().err


@responses.activate
def test_refuses_a_name_with_a_byte_that_is_not_utf8_before_any_call(capsys):
    """Python hands an undecodable byte of a command line over as a lone surrogate (PEP 383)."""
    with pytest.raises(SystemExit):
        main(["--cities", "Lis\udcffbon"])

    assert "lone surrogates are not allowed" in capsys.readouterr().err
    assert len(responses.calls) == 0


def test_offers_no_hint_that_would_find_the_same_place_again():
    township = City(
        "geonames:7259028", "Springfield Township", 40.7, -74.33, "US", None, "New Jersey"
    )
    village = City("geonames:5104951", "Springfield", 40.70, -74.32, "US", None, "New Jersey")
    resolution = CityResolution("Springfield, New Jersey", township, (village,))

    assert describe_resolution(resolution) == (
        "Springfield, New Jersey → Springfield Township, New Jersey, US "
        '(named "Springfield Township", not "Springfield"). '
        "Also: Springfield, New Jersey, US."
    )


def test_a_name_utf8_cannot_hold_never_loses_the_csv(tmp_path):
    """Every name is checked long before; if one slipped through, the file is still written."""
    garbled = dataclasses.replace(TOKYO, name="Tok\ud800yo")
    arguments = _parse_arguments(["--output-dir", str(tmp_path)])
    rows = process(Collection(readings=[reading(garbled, 15, 60, 3)]), arguments)

    save(rows, arguments)

    assert "Tok?yo" in (tmp_path / "weather_data.csv").read_text(encoding="utf-8")


def test_says_plainly_when_the_place_bears_another_name_than_the_one_asked():
    london = City("geonames:2643743", "London", 51.5, -0.13, "GB", "United Kingdom", "England")

    assert describe_resolution(CityResolution("Lond", london)) == (
        'Lond → London, England, United Kingdom (named "London", not "Lond")'
    )
    assert describe_resolution(CityResolution("london", london)) == (
        "london → London, England, United Kingdom"
    )
