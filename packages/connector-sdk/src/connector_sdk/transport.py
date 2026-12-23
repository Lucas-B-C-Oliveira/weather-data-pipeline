"""What keeps a call inside its deadline below `requests`: a watchdog and a pool of Sessions.

Timeouts alone cannot bound a call. requests' read timeout is "the number of seconds that the
client will wait *between* bytes sent from the server", and "Neither the connect nor read timeouts
are wall clock" (https://requests.readthedocs.io/en/latest/user/advanced/#timeouts): a server that
drips its status line, its headers or a compressed body that never decodes to anything keeps one
request going for as long as it likes. So every request made inside `watching(ends)` registers its
connection, and a timer shuts that connection's socket down when the deadline passes: the blocked
read returns at once, and the call fails as late.

What the deadline does not cover: DNS resolution. `getaddrinfo` runs before any socket exists,
so neither the connect timeout nor the watchdog can stop it, and Python cannot interrupt it. A
resolver that does not answer makes a call outlast its deadline by the resolver's own timeout
(glibc: 5 s per try, 2 tries by default; resolv.conf(5) `timeout` and `attempts`). Resolving under
the deadline would mean connecting to an address resolved elsewhere while keeping the host name
for TLS and `Host`, which urllib3 offers no documented hook for; so it is left out, and said here.

Nor does it cut a connection attempt short across several addresses: when a name resolves to
several IP addresses, urllib3 tries them one after another, each with the full connect timeout,
and the watchdog only knows a connection once it is made. A host whose addresses all hang can make
the connect phase last the connect timeout times the number of addresses.

How it hooks in, and what of that is urllib3's internals. A connection registers itself when it
connects (its raw socket exists before a proxy's CONNECT tunnel is read, line by line like
headers) and when it sends a request. A TLS handshake needs no watchdog: Python bounds the whole
handshake by the socket timeout (ssl docs, `do_handshake`, since 3.5), cut to the time left.

The connection's class is a subclass of the pool's `ConnectionCls`, which urllib3 documents
("alias of HTTPConnection", https://urllib3.readthedocs.io/en/stable/reference/
urllib3.connectionpool.html). The pool class reaches requests through `pool_classes_by_scheme`,
an attribute of `PoolManager` and `ProxyManager` that urllib3 does NOT document: it is read from
urllib3 2.8.1's source (`poolmanager.py`), the version pinned in `pyproject.toml`. requests'
`HTTPAdapter.init_poolmanager` and `proxy_manager_for` are documented for subclassing ("only
exposed for use when subclassing the HTTPAdapter"). Tests guard each path, direct and through a
proxy, so an urllib3 upgrade that moves these breaks them, not production silently.
"""

import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from functools import cache
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3 import PoolManager
from urllib3.connection import HTTPConnection
from urllib3.connectionpool import HTTPConnectionPool

# The connections the current call has used, and when its deadline ends (`time.monotonic()`).
_watched: ContextVar[list[HTTPConnection] | None] = ContextVar("_watched", default=None)
_ends: ContextVar[float | None] = ContextVar("_ends", default=None)


def time_left() -> float | None:
    """Seconds left before the current call's deadline; None outside a call that has one."""
    ends = _ends.get()
    return None if ends is None else ends - time.monotonic()


class Watch:
    """What `watching` saw: `fired` once it shut the block's sockets down."""

    def __init__(self) -> None:
        self.connections: list[HTTPConnection] = []
        self.fired = False


@contextmanager
def watching(ends: float) -> Iterator[Watch]:
    """Every connection used inside the block has its socket shut down at `ends`, if the block
    has not finished by then."""
    watch = Watch()
    watched, deadline = _watched.set(watch.connections), _ends.set(ends)
    timer = threading.Timer(max(0.0, ends - time.monotonic()), _shut_down, (watch,))
    timer.daemon = True
    timer.start()
    try:
        yield watch
    finally:
        timer.cancel()
        _watched.reset(watched)
        _ends.reset(deadline)


def _shut_down(watch: Watch) -> None:
    watch.fired = True
    for connection in list(watch.connections):
        sock = getattr(connection, "sock", None)
        if sock is not None:
            with suppress(OSError):  # already closed: nothing left to unblock
                sock.shutdown(socket.SHUT_RDWR)


def _register(connection: HTTPConnection) -> None:
    connections = _watched.get()
    if connections is not None and connection not in connections:
        connections.append(connection)


class _Watched:
    """Mixed into a connection class: it registers with the current call's watchdog."""

    def connect(self) -> None:
        _register(self)  # type: ignore[arg-type]  # mixed into HTTPConnection subclasses only
        super().connect()  # type: ignore[misc]

    def request(self, *args: Any, **kwargs: Any) -> None:
        _register(self)  # type: ignore[arg-type]
        super().request(*args, **kwargs)  # type: ignore[misc]


@cache
def _watched_pool(pool_cls: type[HTTPConnectionPool]) -> type[HTTPConnectionPool]:
    """`pool_cls`, its connections watched. Any pool: direct, through an HTTP proxy, or SOCKS
    (whose connection class differs), so each keeps its own way of connecting."""
    if issubclass(pool_cls.ConnectionCls, _Watched):
        return pool_cls
    connection_cls = type(
        f"Watched{pool_cls.ConnectionCls.__name__}", (_Watched, pool_cls.ConnectionCls), {}
    )
    return type(f"Watched{pool_cls.__name__}", (pool_cls,), {"ConnectionCls": connection_cls})


def _watch_pools(manager: PoolManager) -> PoolManager:
    manager.pool_classes_by_scheme = {
        scheme: _watched_pool(pool_cls)
        for scheme, pool_cls in manager.pool_classes_by_scheme.items()
    }
    return manager


class WatchedAdapter(HTTPAdapter):
    """requests' adapter, its connections known to `watching`."""

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        super().init_poolmanager(*args, **kwargs)
        _watch_pools(self.poolmanager)

    def proxy_manager_for(self, proxy: str, **proxy_kwargs: Any) -> Any:
        # With HTTP(S)_PROXY set, requests sends through a ProxyManager built here, with urllib3's
        # plain pools: without this, a call through a proxy would lose its watchdog.
        return _watch_pools(super().proxy_manager_for(proxy, **proxy_kwargs))


def watched_session(user_agent: str | None = None) -> requests.Session:
    """A Session whose connections `watching` can shut down. One request at a time uses it, so
    one kept connection per host is enough."""
    session = requests.Session()
    adapter = WatchedAdapter(pool_maxsize=1)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    if user_agent:
        session.headers["User-Agent"] = user_agent
    return session


class SessionPool:
    """Sessions lent one request at a time, so no two threads share one (requests promises no
    thread safety for that, psf/requests#2766) and none outlives its use: up to `keep` idle ones
    are kept, with their open connection, for the next request; any more are closed on return.
    A thread that ends leaves nothing behind."""

    def __init__(self, make: Callable[[], requests.Session], keep: int) -> None:
        self._make = make
        self._keep = keep
        self._idle: list[requests.Session] = []
        self._lent: set[requests.Session] = set()
        self._lock = threading.Lock()

    @contextmanager
    def lend(self) -> Iterator[requests.Session]:
        with self._lock:
            session = self._idle.pop() if self._idle else self._make()
            self._lent.add(session)
        try:
            yield session
        finally:
            with self._lock:
                kept = session in self._lent and len(self._idle) < self._keep
                self._lent.discard(session)
                if kept:
                    self._idle.append(session)
            if not kept:
                session.close()

    def sessions(self) -> int:
        """How many Sessions exist now, idle or lent."""
        with self._lock:
            return len(self._idle) + len(self._lent)

    def close(self) -> None:
        """Close every Session, idle or lent: a lent one is closed when it comes back too."""
        with self._lock:
            sessions = [*self._idle, *self._lent]
            self._idle, self._lent = [], set()
        for session in sessions:
            session.close()


__all__ = ["SessionPool", "WatchedAdapter", "time_left", "watched_session", "watching"]
