"""Connector to Open-Meteo (https://open-meteo.com): current conditions and geocoding.

It knows Open-Meteo, and nothing about the project using it: answers come back as Open-Meteo's
own models, validated and in metric units. Built on the connector SDK.
"""

from open_meteo.client import (
    CUSTOMER_FORECAST_URL,
    CUSTOMER_GEOCODING_URL,
    FORECAST_URL,
    FREE_TIER_QUOTAS,
    GEOCODING_URL,
    OpenMeteoClient,
    create_http_client,
    error_reason,
    forecast_weight,
)
from open_meteo.models import Coordinates, CurrentConditions, Place

__all__ = [
    "CUSTOMER_FORECAST_URL",
    "CUSTOMER_GEOCODING_URL",
    "FORECAST_URL",
    "FREE_TIER_QUOTAS",
    "GEOCODING_URL",
    "Coordinates",
    "CurrentConditions",
    "OpenMeteoClient",
    "Place",
    "create_http_client",
    "error_reason",
    "forecast_weight",
]
