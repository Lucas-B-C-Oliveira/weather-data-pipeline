"""Connector SDK: the reusable base of every connector. It knows HTTP, not any particular API."""

from connector_sdk.errors import (
    ConnectorError,
    InvalidResponseError,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from connector_sdk.http import HttpClient, RetryPolicy
from connector_sdk.rate_limit import RateLimiter

__all__ = [
    "ConnectorError",
    "HttpClient",
    "InvalidResponseError",
    "RateLimiter",
    "RetryPolicy",
    "UpstreamRejectedError",
    "UpstreamUnavailableError",
]
