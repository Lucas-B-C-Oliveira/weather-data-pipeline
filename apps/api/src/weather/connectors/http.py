"""The HTTP client every connector reuses: timeout, retries with backoff and error translation."""

from collections.abc import Mapping
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

from weather.errors import ConnectorError

TRANSIENT_STATUS_CODES = (429, 500, 502, 503, 504)
BACKOFF_FACTOR_SECONDS = 0.5
USER_AGENT = "weather-api/1.0"


class JsonHttpClient:
    def __init__(self, timeout_seconds: float, max_retries: int) -> None:
        self._timeout_seconds = timeout_seconds
        self._session = requests.Session()
        self._session.headers["User-Agent"] = USER_AGENT
        # Retries only transient failures, backing off exponentially and honouring Retry-After.
        # `raise_on_status=False` hands back the last response, so its error body can be reported.
        retry = Retry(
            total=max_retries,
            backoff_factor=BACKOFF_FACTOR_SECONDS,
            status_forcelist=TRANSIENT_STATUS_CODES,
            allowed_methods=("GET",),
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)

    def get_json(self, url: str, params: Mapping[str, str | int]) -> Any:
        try:
            response = self._session.get(url, params=params, timeout=self._timeout_seconds)
        except requests.RequestException as error:
            raise ConnectorError(f"Could not reach {url}: {error}") from error

        if not response.ok:
            raise ConnectorError(f"{url} answered {response.status_code}: {response.text[:200]}")

        try:
            return response.json()
        except requests.JSONDecodeError as error:
            raise ConnectorError(f"{url} did not answer with JSON") from error
