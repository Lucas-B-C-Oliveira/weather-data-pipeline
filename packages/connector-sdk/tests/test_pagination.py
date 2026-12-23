import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest
import requests
import responses
from requests.auth import AuthBase

from connector_sdk import (
    CursorPaginator,
    HttpClient,
    InvalidResponseError,
    LinkHeaderPaginator,
    OffsetPaginator,
    Page,
    PageNumberPaginator,
    RetryPolicy,
)
from connector_sdk.http import same_origin

URL = "https://api.example.com/items"


def client() -> HttpClient:
    return HttpClient(timeout_seconds=1, retry=RetryPolicy(0, backoff_seconds=0))


def sent_params() -> list[dict[str, str]]:
    return [call.request.params for call in responses.calls]


@responses.activate
def test_cursor_follows_the_cursor_until_there_is_none():
    responses.get(URL, json={"data": [1, 2], "next": "c2"})
    responses.get(URL, json={"data": [3], "next": None})

    paginator = CursorPaginator(
        client(), URL, items="data", next_cursor="next", params={"type": "open"}
    )

    assert list(paginator) == [1, 2, 3]
    assert sent_params() == [{"type": "open"}, {"type": "open", "cursor": "c2"}]


@responses.activate
def test_pages_are_fetched_only_when_iteration_reaches_them():
    responses.get(URL, json={"data": [1, 2], "next": "c2"})
    responses.get(URL, json={"data": [3], "next": None})

    items = iter(CursorPaginator(client(), URL, items="data", next_cursor="next"))

    assert next(items) == 1
    assert next(items) == 2
    assert len(responses.calls) == 1
    assert next(items) == 3
    assert len(responses.calls) == 2


@responses.activate
def test_cursor_locators_can_be_functions_and_pages_say_how_to_resume():
    responses.get(URL, json={"result": {"rows": ["a"], "paging": {"after": "x"}}})
    responses.get(URL, json={"result": {"rows": ["b"], "paging": {}}})

    paginator = CursorPaginator(
        client(),
        URL,
        items=lambda body: body["result"]["rows"],
        next_cursor=lambda body: body["result"]["paging"].get("after"),
        cursor_param="after",
        start="w",
    )

    # The last page has no cursor after it: a later run resumes from the one that fetched it.
    assert list(paginator.pages()) == [Page(["a"], "x", "x"), Page(["b"], None, "x")]
    assert sent_params() == [{"after": "w"}, {"after": "x"}]


@responses.activate
def test_a_first_page_that_is_also_the_last_has_nothing_to_resume_from():
    responses.get(URL, json={"data": [1], "next": None})

    assert list(CursorPaginator(client(), URL, items="data", next_cursor="next").pages()) == [
        Page([1], None, None)
    ]


@responses.activate
def test_contract_errors_name_the_host_and_path_never_the_query():
    responses.get(URL, json={"data": "oops"})
    paginator = LinkHeaderPaginator(
        client(), URL, items="data", start=f"{URL}?page=2&access_token=s3cr3t"
    )

    with pytest.raises(InvalidResponseError) as raised:
        list(paginator)

    assert str(raised.value) == "api.example.com/items has no list of items at 'data'"


@responses.activate
def test_cursor_that_repeats_stops_instead_of_looping_forever():
    responses.get(URL, json={"data": [1], "next": "same"})

    paginator = CursorPaginator(client(), URL, items="data", next_cursor="next", start="same")

    with pytest.raises(InvalidResponseError, match="cursor it had already returned"):
        list(paginator)


@responses.activate
def test_cursors_that_cycle_stop_instead_of_looping_forever():
    responses.get(URL, json={"data": [1], "next": "b"})
    responses.get(URL, json={"data": [2], "next": "a"})
    responses.get(URL, json={"data": [3], "next": "b"})

    paginator = CursorPaginator(client(), URL, items="data", next_cursor="next", start="a")

    with pytest.raises(InvalidResponseError, match="cursor it had already returned"):
        list(paginator)
    assert len(responses.calls) == 2


@responses.activate
def test_a_link_to_the_same_page_stops_instead_of_looping_forever():
    responses.get(URL, json=[1], headers={"Link": f'<{URL}?page=1>; rel="next"'})

    paginator = LinkHeaderPaginator(client(), URL, items=lambda b: b, params={"page": 1})

    with pytest.raises(InvalidResponseError, match="already returned"):
        list(paginator)
    assert len(responses.calls) == 1


@responses.activate
def test_links_that_cycle_stop_instead_of_looping_forever():
    responses.get(URL, json=[1], headers={"Link": f'<{URL}?page=2>; rel="next"'})
    responses.get(f"{URL}?page=2", json=[2], headers={"Link": f'<{URL}>; rel="next"'})

    with pytest.raises(InvalidResponseError, match="already returned"):
        list(LinkHeaderPaginator(client(), URL, items=lambda b: b))
    assert len(responses.calls) == 2


@responses.activate
def test_offset_with_a_total_reads_past_a_short_page():
    responses.get(URL, json={"items": [1, 2], "total": 5})
    responses.get(URL, json={"items": [3], "total": 5})  # short, but 2 more to come
    responses.get(URL, json={"items": [4, 5], "total": 5})

    assert list(OffsetPaginator(client(), URL, items="items", limit=2, total="total")) == [
        1,
        2,
        3,
        4,
        5,
    ]
    assert [p["offset"] for p in sent_params()] == ["0", "2", "3"]


@responses.activate
def test_offset_with_a_total_stops_on_an_empty_page_even_if_the_total_promised_more():
    responses.get(URL, json={"items": [1], "total": 9})
    responses.get(URL, json={"items": [], "total": 9})

    assert list(OffsetPaginator(client(), URL, items="items", limit=2, total="total")) == [1]
    assert len(responses.calls) == 2


@responses.activate
def test_page_number_with_a_page_count_reads_past_a_short_page():
    responses.get(URL, json={"results": ["a"], "pages": 2})
    responses.get(URL, json={"results": ["b", "c"], "pages": 2})

    paginator = PageNumberPaginator(
        client(), URL, items="results", page_size=2, total_pages="pages"
    )

    assert list(paginator) == ["a", "b", "c"]


@responses.activate
def test_offset_stops_on_a_short_page():
    responses.get(URL, json={"items": [1, 2]})
    responses.get(URL, json={"items": [3]})

    paginator = OffsetPaginator(client(), URL, items="items", limit=2)

    # The last checkpoint is the position after the last item: new items appended come next.
    assert list(paginator.pages()) == [Page([1, 2], 2, 2), Page([3], None, 3)]
    assert sent_params() == [{"limit": "2", "offset": "0"}, {"limit": "2", "offset": "2"}]


@responses.activate
def test_offset_stops_on_the_total_without_asking_for_an_empty_page():
    responses.get(URL, json={"items": [1, 2], "total": 4})
    responses.get(URL, json={"items": [3, 4], "total": 4})

    assert list(OffsetPaginator(client(), URL, items="items", limit=2, total="total")) == [
        1,
        2,
        3,
        4,
    ]
    assert len(responses.calls) == 2


@responses.activate
def test_offset_stops_on_an_empty_page():
    responses.get(URL, json={"items": [1, 2]})
    responses.get(URL, json={"items": []})

    assert list(OffsetPaginator(client(), URL, items="items", limit=2, start=0)) == [1, 2]
    assert len(responses.calls) == 2


@responses.activate
def test_page_number_counts_pages_and_stops_on_total_pages():
    responses.get(URL, json={"results": ["a", "b"], "pages": 2})
    responses.get(URL, json={"results": ["c", "d"], "pages": 2})

    paginator = PageNumberPaginator(
        client(), URL, items="results", page_size=2, total_pages="pages"
    )

    assert list(paginator.pages()) == [Page(["a", "b"], 2, 2), Page(["c", "d"], None, 2)]
    assert sent_params() == [{"per_page": "2", "page": "1"}, {"per_page": "2", "page": "2"}]


@responses.activate
def test_page_number_stops_on_a_short_page():
    responses.get(URL, json={"results": ["a", "b"]})
    responses.get(URL, json={"results": ["c"]})

    assert list(PageNumberPaginator(client(), URL, items="results", page_size=2)) == [
        "a",
        "b",
        "c",
    ]


@responses.activate
def test_link_header_follows_rel_next_including_relative_urls():
    responses.get(
        URL,
        json=[1, 2],
        headers={"Link": f'<{URL}?page=2>; rel="next", <{URL}?page=3>; rel="last"'},
    )
    responses.get(f"{URL}?page=2", json=[3], headers={"Link": '</items?page=3>; rel="next"'})
    responses.get(f"{URL}?page=3", json=[4], headers={"Link": f'<{URL}?page=1>; rel="first"'})

    paginator = LinkHeaderPaginator(client(), URL, items=lambda body: body, params={"q": "x"})

    assert list(paginator.pages()) == [
        Page([1, 2], f"{URL}?page=2", f"{URL}?page=2"),
        Page([3], f"{URL}?page=3", f"{URL}?page=3"),
        Page([4], None, f"{URL}?page=3"),
    ]
    assert sent_params() == [{"q": "x"}, {"page": "2"}, {"page": "3"}]


@responses.activate
def test_link_header_resumes_from_a_saved_url():
    responses.get(f"{URL}?page=5", json=[9])

    assert list(LinkHeaderPaginator(client(), URL, items=lambda b: b, start=f"{URL}?page=5")) == [9]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"data": "oops", "next": None}, "no list of items at 'data'"),
        ({"data": [], "next": {"x": 1}}, "no usable cursor at 'next'"),
    ],
)
@responses.activate
def test_a_body_that_breaks_the_contract_is_invalid(body, message):
    responses.get(URL, json=body)

    with pytest.raises(InvalidResponseError, match=message):
        list(CursorPaginator(client(), URL, items="data", next_cursor="next"))


@responses.activate
def test_a_total_that_is_not_a_number_is_invalid():
    responses.get(URL, json={"items": [1], "total": "many"})

    with pytest.raises(InvalidResponseError, match="no whole number at 'total'"):
        list(OffsetPaginator(client(), URL, items="items", limit=1, total="total"))


def test_rejects_a_page_size_that_is_not_positive():
    with pytest.raises(ValueError, match="limit must be positive"):
        OffsetPaginator(client(), URL, items="items", limit=0)
    with pytest.raises(ValueError, match="page_size must be positive"):
        PageNumberPaginator(client(), URL, items="items", page_size=0)


@pytest.mark.parametrize(
    "paginator",
    [
        pytest.param(lambda: OffsetPaginator(client(), URL, items="items", limit=2), id="offset"),
        pytest.param(
            lambda: PageNumberPaginator(client(), URL, items="items", page_size=2), id="page"
        ),
    ],
)
@responses.activate
def test_an_api_that_ignores_the_position_raises_instead_of_asking_forever(paginator):
    responses.get(URL, json={"items": [1, 2]})  # the same full page, whatever is asked

    with pytest.raises(InvalidResponseError, match="answered the same page twice"):
        list(paginator())

    assert len(responses.calls) == 2


@responses.activate
def test_max_pages_ends_a_run_early_and_says_where_to_go_on():
    responses.get(URL, json={"data": [1], "next": "c2"})
    responses.get(URL, json={"data": [2], "next": "c3"})

    pages = list(
        CursorPaginator(client(), URL, items="data", next_cursor="next", max_pages=2).pages()
    )

    assert pages == [Page([1], "c2", "c2"), Page([2], "c3", "c3")]
    assert len(responses.calls) == 2  # the third page is never asked for


def test_max_pages_must_be_at_least_one():
    with pytest.raises(ValueError, match="max_pages must be at least 1"):
        LinkHeaderPaginator(client(), URL, items="data", max_pages=0)


class _Recorder(BaseHTTPRequestHandler):
    """Answers a page and remembers the Authorization header each request carried."""

    received: ClassVar[list[str | None]]
    link: ClassVar[str | None]

    def do_GET(self) -> None:
        self.received.append(self.headers.get("Authorization"))
        body = b'{"items": [1]}'
        self.send_response(200)
        if self.link:
            self.send_header("Link", f'<{self.link}>; rel="next"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        pass


def start_server(link: str | None) -> tuple[str, list[str | None]]:
    received: list[str | None] = []
    handler = type("Handler", (_Recorder,), {"received": received, "link": link})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}/list", received


class Bearer(AuthBase):
    def __call__(self, request: requests.PreparedRequest) -> requests.PreparedRequest:
        request.headers["Authorization"] = "Bearer SECRET"
        return request


def authed_client() -> HttpClient:
    return HttpClient(timeout_seconds=1, retry=RetryPolicy(0), auth=Bearer())


def test_a_next_link_to_another_host_is_refused_and_never_contacted():
    other, other_received = start_server(link=None)
    api, _ = start_server(link=other)

    with pytest.raises(InvalidResponseError, match="links as next to another host"):
        list(LinkHeaderPaginator(authed_client(), api, items="items"))

    assert other_received == []


def test_another_host_allowed_gets_no_credentials():
    other, other_received = start_server(link=None)
    api, api_received = start_server(link=other)

    pages = LinkHeaderPaginator(authed_client(), api, items="items", allow_other_hosts=True)

    assert list(pages) == [1, 1]
    assert api_received == ["Bearer SECRET"]
    assert other_received == [None]


def test_a_saved_link_to_another_host_is_judged_against_the_callers_url():
    other, other_received = start_server(link=None)

    with pytest.raises(InvalidResponseError, match="another host"):
        list(LinkHeaderPaginator(authed_client(), URL, items="items", start=other))

    assert other_received == []


@pytest.mark.parametrize(
    ("first", "other", "same"),
    [
        ("https://api.example.com/a", "https://api.example.com:443/b?page=2", True),
        ("http://api.example.com/a", "https://api.example.com/b", True),  # upgraded, as requests
        ("https://api.example.com/a", "http://api.example.com/b", False),  # downgraded
        ("https://api.example.com/a", "https://api.example.com:8443/b", False),
        ("https://api.example.com/a", "https://evil.example.com/b", False),
    ],
)
def test_same_origin_follows_requests_rule_for_credentials(first, other, same):
    assert same_origin(first, other) is same
