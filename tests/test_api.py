import pytest
from fastapi.testclient import TestClient

from weather_pipeline.api import app, get_history
from weather_pipeline.processing import REPORT_COLUMNS
from weather_pipeline.storage import WeatherHistory

PNG_SIGNATURE = b"\x89PNG"


@pytest.fixture
def history(tmp_path) -> WeatherHistory:
    return WeatherHistory(tmp_path / "history.db")


@pytest.fixture
def client(history):
    app.dependency_overrides[get_history] = lambda: history
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_serves_the_latest_readings_with_their_time(client, history, readings):
    history.save(readings)

    body = client.get("/weather").json()

    assert len(body) == 3
    assert body[0]["city"] == "London"
    assert body[0]["observed_at"] == "2026-01-15T12:00:00Z"


def test_serves_the_csv_as_a_download(client, history, readings):
    history.save(readings)

    response = client.get("/weather.csv")

    assert "attachment" in response.headers["content-disposition"]
    assert response.text.splitlines()[0] == ",".join(REPORT_COLUMNS)


@pytest.mark.parametrize("metric", ["temperature", "humidity", "wind"])
def test_serves_charts_as_images(client, history, readings, metric):
    history.save(readings)

    response = client.get(f"/charts/{metric}.png")

    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(PNG_SIGNATURE)


def test_explains_what_to_do_when_there_is_no_data(client):
    response = client.get("/weather")

    assert response.status_code == 404
    assert "Run `weather-pipeline` first" in response.json()["detail"]


def test_rejects_an_unknown_metric(client, history, readings):
    history.save(readings)

    assert client.get("/charts/pressure.png").status_code == 422
