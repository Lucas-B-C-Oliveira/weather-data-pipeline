"""Pagination: walk a listing page by page, requesting a page only when iteration reaches it.

`for item in paginator` yields items. `paginator.pages()` yields whole pages, each with `next`, the
cursor, offset, page number or URL of the page after it (None on the last page), and `checkpoint`,
where a later run should start once this page's items are handed off. A connector saves
`checkpoint` (see `state.py`) and passes it back as `start`. On the last page `checkpoint` is not
None: it is the position after the last item (offsets), or the last page itself (cursors, page
numbers, `Link` URLs), so the next run asks only for what came after, re-reading at most that page.
Iterating again starts over from `start`.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping
from dataclasses import KW_ONLY, dataclass, field
from typing import Any
from urllib.parse import urljoin

from requests.utils import parse_header_links

from connector_sdk.errors import InvalidResponseError
from connector_sdk.http import HttpClient, JsonResponse, location

# Where a value lives in a JSON body: a top-level key, or a function of the whole body.
type Locator = str | Callable[[Any], Any]

type Params = Mapping[str, str | int | float]


@dataclass(frozen=True, slots=True)
class Page:
    items: list[Any]
    # What fetches the page after this one; None on the last page.
    next: str | int | None
    # Where to resume once these items are handed off: `next`, or, on the last page, a position
    # that asks only for what comes after (see the module's docstring). None only when the first
    # page, fetched from no `start`, is also the last.
    checkpoint: str | int | None


class Paginator(ABC):
    __slots__ = ()

    def __iter__(self) -> Iterator[Any]:
        for page in self.pages():
            yield from page.items

    @abstractmethod
    def pages(self) -> Iterator[Page]:
        """Yield each page, requesting it only once the previous one has been consumed."""


@dataclass(frozen=True, slots=True)
class CursorPaginator(Paginator):
    """The body names the next page's cursor, sent back as a query parameter; none means done."""

    client: HttpClient
    url: str
    _: KW_ONLY
    items: Locator
    next_cursor: Locator
    cursor_param: str = "cursor"
    params: Params = field(default_factory=dict)
    start: str | int | None = None

    def pages(self) -> Iterator[Page]:
        cursor = self.start
        seen: set[str | int] = set() if cursor is None else {cursor}
        while True:
            params = self.params if cursor is None else {**self.params, self.cursor_param: cursor}
            body = self.client.get_json(self.url, params)
            next_cursor = _cursor(body, self.next_cursor, self.url)
            # A cursor that points back at a page already read would loop forever.
            if next_cursor is not None and next_cursor in seen:
                raise InvalidResponseError(
                    f"{location(self.url)} returned a cursor it had already returned"
                )
            if next_cursor is not None:
                seen.add(next_cursor)
            # The last page has no cursor after it: the one that fetched it is where new items
            # would appear next.
            checkpoint = cursor if next_cursor is None else next_cursor
            yield Page(_items(body, self.items, self.url), next_cursor, checkpoint)
            if next_cursor is None:
                return
            cursor = next_cursor


@dataclass(frozen=True, slots=True)
class OffsetPaginator(Paginator):
    """`offset` and `limit` query parameters. With `total`, ends after that many items (or on an
    empty page); without it, on a short page."""

    client: HttpClient
    url: str
    _: KW_ONLY
    items: Locator
    limit: int
    limit_param: str = "limit"
    offset_param: str = "offset"
    total: Locator | None = None
    params: Params = field(default_factory=dict)
    start: int = 0

    def __post_init__(self) -> None:
        if self.limit <= 0:
            raise ValueError("limit must be positive")

    def pages(self) -> Iterator[Page]:
        offset = self.start
        while True:
            params = {**self.params, self.limit_param: self.limit, self.offset_param: offset}
            body = self.client.get_json(self.url, params)
            page_items = _items(body, self.items, self.url)
            offset += len(page_items)
            # With a total, only the total (or an empty page) ends the listing: an API may return a
            # short page midway. Without one, a short page is the only sign of the end.
            if self.total is None:
                last = len(page_items) < self.limit
            else:
                last = not page_items or offset >= _count(body, self.total, self.url)
            yield Page(page_items, None if last else offset, offset)
            if last:
                return


@dataclass(frozen=True, slots=True)
class PageNumberPaginator(Paginator):
    """`page` and `per_page` query parameters. With `total_pages`, ends after that page (or on an
    empty one); without it, on a short page."""

    client: HttpClient
    url: str
    _: KW_ONLY
    items: Locator
    page_size: int
    page_param: str = "page"
    size_param: str = "per_page"
    total_pages: Locator | None = None
    params: Params = field(default_factory=dict)
    start: int = 1

    def __post_init__(self) -> None:
        if self.page_size <= 0:
            raise ValueError("page_size must be positive")

    def pages(self) -> Iterator[Page]:
        page = self.start
        while True:
            params = {**self.params, self.size_param: self.page_size, self.page_param: page}
            body = self.client.get_json(self.url, params)
            page_items = _items(body, self.items, self.url)
            # As with offsets: with a page count, a short page midway is not the end.
            if self.total_pages is None:
                last = len(page_items) < self.page_size
            else:
                last = not page_items or page >= _count(body, self.total_pages, self.url)
            # The last page may still fill up: it is where the next run starts.
            yield Page(page_items, None if last else page + 1, page if last else page + 1)
            if last:
                return
            page += 1


@dataclass(frozen=True, slots=True)
class LinkHeaderPaginator(Paginator):
    """RFC 8288 `Link: <url>; rel="next"` headers. The next URL already carries the query."""

    client: HttpClient
    url: str
    _: KW_ONLY
    items: Locator
    params: Params = field(default_factory=dict)
    start: str | None = None

    def pages(self) -> Iterator[Page]:
        url, params = (self.start, None) if self.start else (self.url, self.params)
        seen: set[str] = set()
        while True:
            response = self.client.get_json_response(url, params)
            seen.add(response.url)
            next_url = _next_link(response)
            # A `next` link back to a page already read (itself, or one before) would loop forever.
            if next_url is not None and next_url in seen:
                raise InvalidResponseError(
                    f"{location(url)} links as next to a page it had already returned"
                )
            # `response.url` is this page's own URL, query included.
            yield Page(_items(response.body, self.items, url), next_url, next_url or response.url)
            if next_url is None:
                return
            url, params = next_url, None


def _locate(body: Any, locator: Locator) -> Any:
    if callable(locator):
        return locator(body)
    return body.get(locator) if isinstance(body, dict) else None


def _describe(locator: Locator) -> str:
    return repr(locator) if isinstance(locator, str) else "the given locator"


def _items(body: Any, locator: Locator, url: str) -> list[Any]:
    found = _locate(body, locator)
    if not isinstance(found, list):
        raise InvalidResponseError(f"{location(url)} has no list of items at {_describe(locator)}")
    return found


def _count(body: Any, locator: Locator, url: str) -> int:
    found = _locate(body, locator)
    if not isinstance(found, int) or isinstance(found, bool):
        raise InvalidResponseError(f"{location(url)} has no whole number at {_describe(locator)}")
    return found


def _cursor(body: Any, locator: Locator, url: str) -> str | int | None:
    found = _locate(body, locator)
    if found is None or found == "":
        return None
    if not isinstance(found, str | int) or isinstance(found, bool):
        raise InvalidResponseError(f"{location(url)} has no usable cursor at {_describe(locator)}")
    return found


def _next_link(response: JsonResponse) -> str | None:
    for link in parse_header_links(response.headers.get("Link", "")):
        if "next" in link.get("rel", "").split():
            return urljoin(response.url, link["url"])
    return None
