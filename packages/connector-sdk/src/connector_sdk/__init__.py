"""Connector SDK: the reusable base of every connector. It knows HTTP, not any particular API."""

from connector_sdk.errors import (
    ConnectorError,
    InvalidResponseError,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from connector_sdk.http import HttpClient, JsonResponse, RetryPolicy
from connector_sdk.oauth import ClientCredentialsAuth, OAuth2Client, RefreshTokenAuth
from connector_sdk.pagination import (
    CursorPaginator,
    LinkHeaderPaginator,
    OffsetPaginator,
    Page,
    PageNumberPaginator,
    Paginator,
)
from connector_sdk.rate_limit import RateLimiter
from connector_sdk.state import JsonFileStateStore, JsonValue, MemoryStateStore, StateStore

__all__ = [
    "ClientCredentialsAuth",
    "ConnectorError",
    "CursorPaginator",
    "HttpClient",
    "InvalidResponseError",
    "JsonFileStateStore",
    "JsonResponse",
    "JsonValue",
    "LinkHeaderPaginator",
    "MemoryStateStore",
    "OAuth2Client",
    "OffsetPaginator",
    "Page",
    "PageNumberPaginator",
    "Paginator",
    "RateLimiter",
    "RefreshTokenAuth",
    "RetryPolicy",
    "StateStore",
    "UpstreamRejectedError",
    "UpstreamUnavailableError",
]
