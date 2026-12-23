"""Pagination: walk a listing page by page, requesting a page only when iteration reaches it.

`for item in paginator` yields items. `paginator.pages()` yields whole pages, each with `next`, the
cursor, offset, page number or URL of the page after it (None on the last page), and `checkpoint`,
where a later run should start once this page's items are handed off. A connector saves
`checkpoint` (see `state.py`) and passes it back as `start`. On the last page `checkpoint` is not
None (unless that page was also the first, fetched with no `start`): it is the position after the
last item (offsets), or the last page itself (cursors, page numbers, `Link` URLs), so the next run
asks only for what came after, re-reading at most that page.
Iterating again starts over from `start`.

`max_pages` stops a run after that many pages, the last one's `next` and `checkpoint` saying where
to go on: a bounded run, nothing lost. An offset or page-number listing that answers the same full
page twice (an API ignoring the parameter) raises instead of asking forever.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping
from dataclasses import KW_ONLY, dataclass, field
from itertools import islice
from typing import Any
from urllib.parse import urljoin

from requests.utils import parse_header_links

from connector_sdk.errors import InvalidResponseError, printable
from connector_sdk.http import HttpClient, JsonResponse, location, same_origin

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

    # Set by each paginator: at most this many pages per run (None: no limit).
    max_pages: int | None

    def pages(self) -> Iterator[Page]:
        """Yield each page, requesting it only once the previous one has been consumed, and no
        more than `max_pages` of them."""
        # `islice` stops after the last page it may give, without asking for the one after.
        pages = self._pages()
        return pages if self.max_pages is None else islice(pages, self.max_pages)

    @abstractmethod
    def _pages(self) -> Iterator[Page]:
        """Every page, one request each, as iteration reaches it."""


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
    max_pages: int | None = None

    def __post_init__(self) -> None:
        _check_max_pages(self.max_pages)

    def _pages(self) -> Iterator[Page]:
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
    max_pages: int | None = None

    def __post_init__(self) -> None:
        if self.limit <= 0:
            raise ValueError("limit must be positive")
        _check_max_pages(self.max_pages)

    def _pages(self) -> Iterator[Page]:
        offset = self.start
        previous: list[Any] | None = None
        while True:
            params = {**self.params, self.limit_param: self.limit, self.offset_param: offset}
            body = self.client.get_json(self.url, params)
            page_items = _items(body, self.items, self.url)
            previous = _not_repeated(page_items, previous, self.url, self.offset_param)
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
    max_pages: int | None = None

    def __post_init__(self) -> None:
        if self.page_size <= 0:
            raise ValueError("page_size must be positive")
        _check_max_pages(self.max_pages)

    def _pages(self) -> Iterator[Page]:
        page = self.start
        previous: list[Any] | None = None
        while True:
            params = {**self.params, self.size_param: self.page_size, self.page_param: page}
            body = self.client.get_json(self.url, params)
            page_items = _items(body, self.items, self.url)
            previous = _not_repeated(page_items, previous, self.url, self.page_param)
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
    """RFC 8288 `Link: <url>; rel="next"` headers. The next URL already carries the query.

    A `next` link is the API's to choose, and can name any host. One on another origin (scheme,
    host or port; an upgrade from http to https on the same host aside, as requests allows on a
    redirect) is refused, since the client would send its credentials there. With
    `allow_other_hosts=True` it is followed, but without the client's credentials.
    """

    client: HttpClient
    url: str
    _: KW_ONLY
    items: Locator
    params: Params = field(default_factory=dict)
    start: str | None = None
    max_pages: int | None = None
    allow_other_hosts: bool = False

    def __post_init__(self) -> None:
        _check_max_pages(self.max_pages)

    def _pages(self) -> Iterator[Page]:
        url, params = (self.start, None) if self.start else (self.url, self.params)
        # Judged against `url`, the caller's own, never against `start`: a saved checkpoint may
        # be a link another host gave.
        authenticated = self._credentials_for(url, url)
        seen: set[str] = set()
        while True:
            response = self.client.get_json_response(url, params, authenticated=authenticated)
            seen.add(response.url)
            next_url = _next_link(response)
            # A `next` link back to a page already read (itself, or one before) would loop forever.
            if next_url is not None and next_url in seen:
                raise InvalidResponseError(
                    f"{location(url)} links as next to a page it had already returned"
                )
            next_authenticated = (
                self._credentials_for(next_url, url) if next_url is not None else True
            )
            # `response.url` is this page's own URL, query included.
            yield Page(_items(response.body, self.items, url), next_url, next_url or response.url)
            if next_url is None:
                return
            url, params, authenticated = next_url, None, next_authenticated

    def _credentials_for(self, target: str, linked_from: str) -> bool:
        """Whether `target` gets the client's credentials; raises if it may not be followed."""
        if same_origin(self.url, target):
            return True
        if not self.allow_other_hosts:
            raise InvalidResponseError(
                f"{location(linked_from)} links as next to another host "
                f"({printable(location(target), 60)}): not followed with credentials"
            )
        return False


def _check_max_pages(max_pages: int | None) -> None:
    if max_pages is not None and max_pages < 1:
        raise ValueError("max_pages must be at least 1")


def _not_repeated(
    page_items: list[Any], previous: list[Any] | None, url: str, param: str
) -> list[Any]:
    """The page, unless it is the same non-empty page as the one before: an API that ignores
    `param` answers the first page forever, and asking again would never end."""
    if page_items and page_items == previous:
        raise InvalidResponseError(
            f"{location(url)} answered the same page twice: it seems to ignore `{param}`"
        )
    return page_items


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
