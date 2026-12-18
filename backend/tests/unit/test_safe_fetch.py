# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guarded fetcher of source pages (roadmap S21, ADR-0034 points 3, 13 and 16).

Every test runs on fakes: a resolver that answers from a table, a clock that only moves when the
fetcher sleeps, and a network backend whose streams answer canned HTTP/1.1 bytes (httpcore
speaks HTTP/1.1 over them, TLS included: the fake stream records the name TLS was started for).
Nothing reaches a socket, and nothing global is patched.
"""

import codecs
import gzip
import importlib.metadata
import socket
import ssl
import tracemalloc
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import anyio
import httpcore
import pytest

from paroles.adapters.web.fetch import (
    CheckedBackend,
    GuardedFetcher,
    guarded_fetcher,
    system_resolver,
)
from paroles.ports.fetch import FetchedPage, FetchFailure, FetchOutcome
from paroles.settings import Settings

SITE = "journal.example.com"
PUBLIC_V4 = "93.184.215.14"
OTHER_PUBLIC_V4 = "151.101.65.91"
CONTACT = "https://contact.example.org/projet"
CAP = 100_000  # the byte cap of these tests (5 MB by default)
START = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
PAGE = b"<html><body><p>Je soutiens ce projet.</p></body></html>"


class FakeClock:
    """Wall and monotonic time, moved only by the fetcher's own sleeps."""

    def __init__(self) -> None:
        self.elapsed = 0.0
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return START + timedelta(seconds=self.elapsed)

    def monotonic(self) -> float:
        return 1000.0 + self.elapsed

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.elapsed += seconds


@dataclass(frozen=True)
class Reply:
    """A canned HTTP/1.1 response."""

    status: int = 200
    headers: tuple[tuple[str, str], ...] = (("Content-Type", "text/html; charset=utf-8"),)
    body: bytes = PAGE
    length: bool = True  # else no Content-Length: the body ends when the connection closes
    piece: int = 0  # the body is sent in pieces of this many bytes (0: in one piece)
    delay: float = 0.0  # real seconds before each piece of the body (a trickled body)

    def wire(self) -> list[tuple[float, bytes]]:
        try:
            reason = HTTPStatus(self.status).phrase
        except ValueError:
            reason = "Status"
        lines = [f"HTTP/1.1 {self.status} {reason}", *(f"{n}: {v}" for n, v in self.headers)]
        lines.append(f"Content-Length: {len(self.body)}" if self.length else "Connection: close")
        head = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
        size = self.piece or len(self.body) or 1
        pieces = [self.body[start : start + size] for start in range(0, len(self.body), size)]
        return [(0.0, head), *((self.delay, piece) for piece in pieces)]


NOT_FOUND = Reply(status=404, headers=(), body=b"")


def page(body: bytes = PAGE, content_type: str = "text/html; charset=utf-8", **kw: Any) -> Reply:
    return Reply(headers=(("Content-Type", content_type),), body=body, **kw)


def redirect(location: str, status: int = 301) -> Reply:
    return Reply(status=status, headers=(("Location", location),), body=b"")


@dataclass(frozen=True)
class Sent:
    """A request the fake network received."""

    url: str
    address: str  # the address its connection was opened to
    headers: dict[str, str]
    at: float  # the fake monotonic time


class FakeStream(httpcore.AsyncNetworkStream):
    """One connection: it answers each request written to it from the network's routes."""

    def __init__(self, network: "FakeNetwork", address: str) -> None:
        self.network = network
        self.address = address
        self.scheme = "http"
        self.tls_name: str | None = None
        self.incoming = b""
        self.outgoing: list[tuple[float, bytes]] = []

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:  # noqa: ASYNC109 (httpcore's interface)
        self.network.timeouts.add(timeout)
        self.incoming += buffer
        while b"\r\n\r\n" in self.incoming:
            head, self.incoming = self.incoming.split(b"\r\n\r\n", 1)
            self.outgoing.extend(self.network.answer(self, head))

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:  # noqa: ASYNC109 (httpcore's interface)
        self.network.timeouts.add(timeout)
        if self.address in self.network.broken_tls:
            # What anyio raises for a record that does not decrypt, after the handshake.
            raise ssl.SSLError(1, "[SSL: DECRYPTION_FAILED_OR_BAD_RECORD_MAC] bad record mac")
        if not self.outgoing:
            return b""
        delay, data = self.outgoing.pop(0)
        if delay:
            await anyio.sleep(delay)
        if len(data) > max_bytes:
            self.outgoing.insert(0, (0.0, data[max_bytes:]))
            data = data[:max_bytes]
        return data

    async def aclose(self) -> None:
        pass

    async def start_tls(
        self,
        ssl_context: Any,
        server_hostname: str | None = None,
        timeout: float | None = None,  # noqa: ASYNC109 (httpcore's interface)
    ) -> "FakeStream":
        self.scheme = "https"
        self.tls_name = server_hostname
        return self

    def get_extra_info(self, info: str) -> Any:
        return None


class FakeNetwork(httpcore.AsyncNetworkBackend):
    """The inner network backend: connections never leave the test."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.routes: dict[str, Reply] = {}
        self.unreachable: set[str] = set()
        self.broken_tls: set[str] = set()  # addresses whose reads fail once a request is sent
        self.connections: list[tuple[str, int]] = []
        self.streams: list[FakeStream] = []
        self.sent: list[Sent] = []
        self.timeouts: set[float | None] = set()  # of each connection, write and read

    def serve(self, url: str, reply: Reply) -> None:
        self.routes[url] = reply

    @property
    def urls(self) -> list[str]:
        return [sent.url for sent in self.sent]

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 (httpcore's interface)
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> FakeStream:
        self.connections.append((host, port))
        self.timeouts.add(timeout)
        if host in self.unreachable:
            raise httpcore.ConnectError("connection refused")
        stream = FakeStream(self, host)
        self.streams.append(stream)
        return stream

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 (httpcore's interface)
        socket_options: Any = None,
    ) -> FakeStream:
        raise AssertionError("a unix socket was opened")

    async def sleep(self, seconds: float) -> None:
        raise AssertionError("httpcore retried a connection")

    def answer(self, stream: FakeStream, head: bytes) -> list[tuple[float, bytes]]:
        request_line, *lines = head.decode("latin-1").split("\r\n")
        _method, target, _version = request_line.split(" ")
        headers = {
            name.strip().lower(): value.strip()
            for name, value in (line.split(":", 1) for line in lines)
        }
        url = f"{stream.scheme}://{headers['host']}{target}"
        self.sent.append(Sent(url, stream.address, headers, self.clock.monotonic()))
        return self.routes.get(url, NOT_FOUND).wire()


class FakeResolver:
    """Names and their addresses; an unknown name fails as the system resolver does."""

    def __init__(self, table: dict[str, list[str]]) -> None:
        self.table = table
        self.lookups: list[str] = []

    async def __call__(self, host: str) -> list[str]:
        self.lookups.append(host)
        if host not in self.table:
            raise socket.gaierror(socket.EAI_NONAME, "name unknown")
        return self.table[host]


def make_fetcher(
    network: FakeNetwork,
    names: dict[str, list[str]] | FakeResolver,
    *,
    timeout_s: float = 10.0,
    max_bytes: int = CAP,
    max_redirects: int = 5,
    host_interval_s: float = 2.0,
    robots_cache_s: int = 3600,
) -> GuardedFetcher:
    clock = network.clock
    return GuardedFetcher(
        contact_url=CONTACT,
        timeout_s=timeout_s,
        max_bytes=max_bytes,
        max_redirects=max_redirects,
        host_interval_s=host_interval_s,
        robots_cache_s=robots_cache_s,
        resolver=names if isinstance(names, FakeResolver) else FakeResolver(names),
        network_backend=network,
        clock=clock.now,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )


async def fetch(
    network: FakeNetwork,
    names: dict[str, list[str]] | FakeResolver,
    url: str,
    **limits: Any,
) -> FetchedPage | FetchFailure:
    async with make_fetcher(network, names, **limits) as fetcher:
        return await fetcher.fetch(url)


# --- C1: only public addresses are ever connected to --------------------------------------------

PRIVATE_ADDRESS = FetchFailure(FetchOutcome.REFUSED, "private_address")


@pytest.mark.parametrize("route", ["direct", "proxy-in-environment"])
@pytest.mark.parametrize(
    ("url", "answer"),
    [
        (f"https://{SITE}/a", ["127.0.0.1"]),
        (f"https://{SITE}/a", ["10.1.2.3"]),
        (f"https://{SITE}/a", ["100.64.0.1"]),  # shared address space (carrier NAT)
        (f"https://{SITE}/a", ["169.254.169.254"]),  # the metadata service of a cloud machine
        (f"https://{SITE}/a", ["0.0.0.0"]),  # noqa: S104 (an address the fetcher must refuse)
        (f"https://{SITE}/a", ["224.0.0.1"]),  # multicast
        (f"https://{SITE}/a", ["::1"]),
        (f"https://{SITE}/a", ["fc00::1"]),
        (f"https://{SITE}/a", ["fec0::1"]),  # site-local: Python calls it global
        (f"https://{SITE}/a", ["64:ff9b::a00:1"]),  # NAT64 of 10.0.0.1
        (f"https://{SITE}/a", ["64:ff9b:1::a00:1"]),  # local-use NAT64
        (f"https://{SITE}/a", ["::ffff:10.0.0.1"]),  # IPv4-mapped
        (f"https://{SITE}/a", ["2002:a00:1::1"]),  # 6to4
        (f"https://{SITE}/a", ["2001:0:4136:e378:8000:63bf:3fff:fdd2"]),  # Teredo
        (f"https://{SITE}/a", [PUBLIC_V4, "10.0.0.1"]),  # one private answer is enough
        ("http://10.0.0.1/a", []),
        ("http://[::ffff:7f00:1]/a", []),
        ("http://169.254.169.254/latest/meta-data/", []),
    ],
)
async def test_a_name_that_resolves_to_a_private_address_is_never_reached(
    url: str, answer: list[str], route: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    if route == "proxy-in-environment":
        # A proxy taken from these would go around the checks. httpx 0.29 takes none once it
        # is given a transport, so these cases guard a later httpx (with the test below).
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            monkeypatch.setenv(name, "http://127.0.0.1:9")
    network = FakeNetwork()

    result = await fetch(network, {SITE: answer}, url)

    assert result == PRIVATE_ADDRESS
    assert network.connections == []


async def test_the_client_takes_nothing_from_the_environment() -> None:
    # The proxy cases above cannot fail with httpx 0.29, which ignores the environment's proxies
    # when it is given a transport: trust_env=False keeps it so if httpx changes.
    async with make_fetcher(FakeNetwork(), {}) as fetcher:
        assert fetcher._client.trust_env is False


async def test_the_backend_never_opens_a_unix_socket() -> None:
    network = FakeNetwork()
    backend = CheckedBackend(network, FakeResolver({}))

    with pytest.raises(Exception, match="unsupported_address"):
        await backend.connect_unix_socket("/var/run/docker.sock")
    assert network.connections == []


@pytest.mark.parametrize(
    "url",
    [
        f"ftp://{SITE}/a",
        "file:///etc/passwd",
        f"https://{SITE}:8443/a",
        f"http://{SITE}:443/a",  # the port of https, in http
        f"https://lecteur:secret@{SITE}/a",
        f"https://lecteur@{SITE}/a",
        "https:///a",
        "page.html",
        "http://[::1/a",
        # Not a name IDNA can read back (httpx decodes an xn-- label when asked for the host).
        "https://xn--zz/a",
        "https://xn--a.com/a",
        f"https://xn--zz.{SITE}/a",
    ],
)
async def test_only_plain_web_addresses_are_fetched(url: str) -> None:
    network = FakeNetwork()

    result = await fetch(network, {SITE: [PUBLIC_V4]}, url)

    assert result == FetchFailure(FetchOutcome.REFUSED, "unsupported_address")
    assert network.connections == []


# --- C2: the connection goes where the check looked, TLS names the site ---------------------------


async def test_the_connection_goes_to_the_checked_address_and_tls_names_the_site() -> None:
    network = FakeNetwork()
    network.serve(f"https://{SITE}/article", page())
    resolver = FakeResolver({SITE: [PUBLIC_V4]})

    result = await fetch(network, resolver, f"https://{SITE}/article")

    assert isinstance(result, FetchedPage)
    assert result.final_url == f"https://{SITE}/article"
    # Never the name: a second lookup could answer another address than the one checked.
    assert set(network.connections) == {(PUBLIC_V4, 443)}
    assert {stream.tls_name for stream in network.streams} == {SITE}
    assert {sent.headers["host"] for sent in network.sent} == {SITE}
    assert set(resolver.lookups) == {SITE}


async def test_a_public_address_that_does_not_answer_gives_way_to_the_next() -> None:
    network = FakeNetwork()
    network.serve(f"https://{SITE}/article", page())
    network.unreachable.add(PUBLIC_V4)

    result = await fetch(network, {SITE: [PUBLIC_V4, OTHER_PUBLIC_V4]}, f"https://{SITE}/article")

    assert isinstance(result, FetchedPage)
    assert network.connections[:2] == [(PUBLIC_V4, 443), (OTHER_PUBLIC_V4, 443)]
    assert {sent.address for sent in network.sent} == {OTHER_PUBLIC_V4}


# --- C3: redirects are followed by hand, within the site, each hop checked again ------------------

WWW = f"www.{SITE}"


def robots_of(origin: str) -> str:
    return f"{origin}/robots.txt"


def chain(length: int) -> dict[str, Reply]:
    """``/r0`` redirects to ``/r1``… up to ``/r{length}``, a page; relative locations."""
    routes = {f"https://{SITE}/r{n}": redirect(f"/r{n + 1}", 302) for n in range(length)}
    routes[f"https://{SITE}/r{length}"] = page()
    return routes


@pytest.mark.parametrize(
    ("routes", "url", "expected", "urls"),
    [
        pytest.param(
            {
                f"http://{SITE}/a": redirect(f"https://{WWW}/a"),
                f"https://{WWW}/a": page(),
            },
            f"http://{SITE}/a",
            f"https://{WWW}/a",
            [
                robots_of(f"http://{SITE}"),
                f"http://{SITE}/a",
                robots_of(f"https://{WWW}"),
                f"https://{WWW}/a",
            ],
            id="to-www-and-https",
        ),
        pytest.param(
            {f"https://{WWW}/a": redirect(f"https://{SITE}/a", 308), f"https://{SITE}/a": page()},
            f"https://{WWW}/a",
            f"https://{SITE}/a",
            [
                robots_of(f"https://{WWW}"),
                f"https://{WWW}/a",
                robots_of(f"https://{SITE}"),
                f"https://{SITE}/a",
            ],
            id="from-www",
        ),
        pytest.param(
            {f"https://{SITE}/a": redirect("https://autre.example.net/a", 302)},
            f"https://{SITE}/a",
            FetchFailure(FetchOutcome.REFUSED, "redirected_elsewhere"),
            [robots_of(f"https://{SITE}"), f"https://{SITE}/a"],
            id="another-site",
        ),
        pytest.param(
            {f"https://{SITE}/a": redirect(f"https://edition.{SITE}/a", 302)},
            f"https://{SITE}/a",
            FetchFailure(FetchOutcome.REFUSED, "redirected_elsewhere"),
            [robots_of(f"https://{SITE}"), f"https://{SITE}/a"],
            id="another-subdomain",
        ),
        pytest.param(
            {f"https://{SITE}/a": redirect(f"http://{SITE}/a", 302)},
            f"https://{SITE}/a",
            FetchFailure(FetchOutcome.REFUSED, "redirected_elsewhere"),
            [robots_of(f"https://{SITE}"), f"https://{SITE}/a"],
            id="back-to-http",
        ),
        pytest.param(
            {f"https://{SITE}/a": redirect(f"https://{SITE}:8443/a", 302)},
            f"https://{SITE}/a",
            FetchFailure(FetchOutcome.REFUSED, "unsupported_address"),
            [robots_of(f"https://{SITE}"), f"https://{SITE}/a"],
            id="another-port",
        ),
        pytest.param(
            {f"https://{SITE}/a": redirect(f"https://{WWW}/b", 302)},
            f"https://{SITE}/a",
            PRIVATE_ADDRESS,  # www resolves to a private address below
            [robots_of(f"https://{SITE}"), f"https://{SITE}/a"],
            id="to-a-private-address",
        ),
        pytest.param(
            chain(5),
            f"https://{SITE}/r0",
            f"https://{SITE}/r5",
            [robots_of(f"https://{SITE}")] + [f"https://{SITE}/r{n}" for n in range(6)],
            id="five-redirects",
        ),
        pytest.param(
            chain(6),
            f"https://{SITE}/r0",
            FetchFailure(FetchOutcome.REFUSED, "too_many_redirects"),
            [robots_of(f"https://{SITE}")] + [f"https://{SITE}/r{n}" for n in range(6)],
            id="six-redirects",
        ),
    ],
)
async def test_redirects_stay_on_the_site(
    routes: dict[str, Reply], url: str, expected: str | FetchFailure, urls: list[str]
) -> None:
    network = FakeNetwork()
    network.routes.update(routes)
    private_www = "private" in str(expected)
    names = {SITE: [PUBLIC_V4], WWW: ["10.0.0.7" if private_www else OTHER_PUBLIC_V4]}

    result = await fetch(network, names, url)

    if isinstance(expected, FetchFailure):
        assert result == expected
    else:
        assert isinstance(result, FetchedPage)
        assert result.final_url == expected
    assert network.urls == urls
    assert "10.0.0.7" not in {address for address, _port in network.connections}


@pytest.mark.parametrize("redirected", ["page", "robots.txt"])
@pytest.mark.parametrize(
    "location",
    [
        "http://[::1",
        "https://xn--a.com/",
        "//xn--a.com/",
        "mailto:lecteur@example.com",
        "javascript:alert(1)",
        "data:text/html,bonjour",
    ],
)
async def test_a_location_that_is_not_a_web_address_is_refused(
    redirected: str, location: str
) -> None:
    # httpx reads a Location even when it is not asked to follow it: what it cannot read must
    # come out as a failure, never as its exception (whose text holds part of the address).
    network = FakeNetwork()
    page_url = f"https://{SITE}/a"
    redirecting = page_url if redirected == "page" else robots_of(f"https://{SITE}")
    network.serve(page_url, page())
    network.serve(redirecting, redirect(location, 302))

    result = await fetch(network, {SITE: [PUBLIC_V4]}, page_url)

    assert result == FetchFailure(FetchOutcome.REFUSED, "unsupported_address")
    assert network.urls[-1] == redirecting  # nothing was asked after it
    assert set(network.connections) == {(PUBLIC_V4, 443)}


# --- C4: size, time, status and type --------------------------------------------------------------

URL = f"https://{SITE}/article"


def gzip_bomb(size: int) -> bytes:
    """``size`` zero bytes, gzipped (a thousand times smaller)."""
    packer = zlib.compressobj(9, zlib.DEFLATED, zlib.MAX_WBITS | 16)
    zeros = bytes(1_000_000)
    return b"".join(packer.compress(zeros) for _ in range(size // len(zeros))) + packer.flush()


def raw_deflate(body: bytes) -> bytes:
    packer = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    return packer.compress(body) + packer.flush()


def gzipped(body: bytes, **kw: Any) -> Reply:
    headers = (("Content-Type", "text/html"), ("Content-Encoding", "gzip"))
    return Reply(headers=headers, body=body, **kw)


def unread(network: FakeNetwork) -> int:
    """Bytes the fake network had to send that were never read."""
    return sum(len(data) for stream in network.streams for _delay, data in stream.outgoing)


REPLACED = "\N{REPLACEMENT CHARACTER}"
TOO_LARGE = FetchFailure(FetchOutcome.REFUSED, "too_large")
NOT_TEXT = FetchFailure(FetchOutcome.REFUSED, "not_text")
FORBIDDEN = FetchFailure(FetchOutcome.REFUSED, "forbidden")
GONE = FetchFailure(FetchOutcome.NOT_FOUND, "not_found")


@pytest.mark.parametrize(
    ("reply", "expected", "left_unread"),
    [
        # Declared too large: refused before a byte of the body is read.
        (page(b"a" * (CAP + 1), piece=10_000), TOO_LARGE, CAP + 1),
        # Undeclared: reading stops at the cap.
        (page(b"a" * 3 * CAP, length=False, piece=10_000), TOO_LARGE, "some"),
        # A gzip bomb: 10 MB of zeros in 10 KB, stopped as soon as it passes the cap.
        (gzipped(gzip_bomb(10_000_000), piece=1_000), TOO_LARGE, "some"),
        (page(b"%PDF-1.7", "application/pdf"), NOT_TEXT, None),
        (page(b"\x89PNG", "image/png"), NOT_TEXT, None),
        (page(b"Bonjour", "text/plain; charset=utf-8"), NOT_TEXT, None),
        (Reply(headers=(), body=PAGE), NOT_TEXT, None),
        (Reply(status=404), GONE, None),
        (Reply(status=410), GONE, None),
        (Reply(status=401), FORBIDDEN, None),
        (Reply(status=403), FORBIDDEN, None),
        (Reply(status=451), FORBIDDEN, None),
        (Reply(status=408), FetchFailure(FetchOutcome.TRANSIENT, "http_408"), None),
        (Reply(status=429), FetchFailure(FetchOutcome.TRANSIENT, "http_429"), None),
        (Reply(status=500), FetchFailure(FetchOutcome.TRANSIENT, "http_500"), None),
        (Reply(status=503), FetchFailure(FetchOutcome.TRANSIENT, "http_503"), None),
        (Reply(status=204, body=b""), FetchFailure(FetchOutcome.REFUSED, "http_status"), None),
        (Reply(status=418), FetchFailure(FetchOutcome.REFUSED, "http_status"), None),
        (Reply(status=302), FetchFailure(FetchOutcome.REFUSED, "http_status"), None),  # where to?
        # An encoding we did not ask for, or a broken one.
        (
            Reply(headers=(("Content-Type", "text/html"), ("Content-Encoding", "br"))),
            FetchFailure(FetchOutcome.REFUSED, "bad_encoding"),
            None,
        ),
        (gzipped(b"not gzip at all"), FetchFailure(FetchOutcome.REFUSED, "bad_encoding"), None),
        # A gzip stream that stops before its end: the transfer was cut, the text is not whole.
        (
            gzipped(gzip.compress(PAGE)[: len(gzip.compress(PAGE)) // 2]),
            FetchFailure(FetchOutcome.TRANSIENT, "truncated"),
            None,
        ),
    ],
)
async def test_size_time_status_and_type_limits(
    reply: Reply, expected: FetchFailure, left_unread: int | str | None
) -> None:
    network = FakeNetwork()
    network.serve(URL, reply)

    result = await fetch(network, {SITE: [PUBLIC_V4]}, URL)

    assert result == expected
    if left_unread == "some":
        assert unread(network) > 0
    elif left_unread is not None:
        assert unread(network) == left_unread


async def test_a_gzip_bomb_is_never_inflated_past_the_cap_at_once() -> None:
    # In one piece: without max_length, zlib would inflate all of it before any check ran, and
    # the bomb would still end as too_large. Only the memory it took tells them apart.
    network = FakeNetwork()
    network.serve(URL, gzipped(gzip_bomb(10_000_000)))

    async with make_fetcher(network, {SITE: [PUBLIC_V4]}) as fetcher:
        tracemalloc.start()
        try:
            result = await fetcher.fetch(URL)
            _now, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

    assert result == TOO_LARGE
    assert peak < 20 * CAP  # about 4 * CAP; 24 MB without max_length


async def test_a_trickled_body_ends_at_the_deadline() -> None:
    network = FakeNetwork()
    network.serve(URL, page(b"a" * 1_000, piece=1, delay=0.01))  # 10 s in all
    started = anyio.current_time()

    result = await fetch(network, {SITE: [PUBLIC_V4]}, URL, timeout_s=0.3)

    assert result == FetchFailure(FetchOutcome.TRANSIENT, "timeout")
    assert anyio.current_time() - started < 2


async def test_no_step_has_a_shorter_limit_than_the_deadline() -> None:
    # httpx would give each connection, read and write 5 s: a slow site would fail before the
    # deadline the settings give the whole fetch.
    network = FakeNetwork()
    network.serve(URL, page())

    await fetch(network, {SITE: [PUBLIC_V4]}, URL, timeout_s=17.0)

    assert network.timeouts == {17.0}


@pytest.mark.parametrize(
    ("names", "unreachable", "code"),
    [
        ({}, set(), "dns_failure"),
        ({SITE: []}, set(), "dns_failure"),
        ({SITE: [PUBLIC_V4]}, {PUBLIC_V4}, "unreachable"),
    ],
)
async def test_a_site_that_cannot_be_reached_is_tried_later(
    names: dict[str, list[str]], unreachable: set[str], code: str
) -> None:
    network = FakeNetwork()
    network.unreachable.update(unreachable)

    result = await fetch(network, names, URL)

    assert result == FetchFailure(FetchOutcome.TRANSIENT, code)


async def test_a_tls_error_after_the_handshake_is_tried_later() -> None:
    # httpcore translates the errors of a TLS handshake, not those of a record read after it.
    network = FakeNetwork()
    network.serve(URL, page())
    network.broken_tls.add(PUBLIC_V4)

    result = await fetch(network, {SITE: [PUBLIC_V4]}, URL)

    assert result == FetchFailure(FetchOutcome.TRANSIENT, "unreachable")
    assert network.urls == [ROBOTS]


@pytest.mark.parametrize(
    ("reply", "text", "content_type"),
    [
        (
            page("<p>Élysée</p>".encode("latin-1"), "text/html; charset=ISO-8859-1"),
            "<p>Élysée</p>",
            "text/html",
        ),
        (
            page(b'<meta charset="windows-1252"><p>l\x92\xc9tat</p>', "text/html"),
            '<meta charset="windows-1252"><p>l\N{RIGHT SINGLE QUOTATION MARK}\xc9tat</p>',
            "text/html",
        ),
        (
            page(
                b'<meta http-equiv="Content-Type" content="text/html; charset=iso-8859-15">\xa4',
                "text/html",
            ),
            '<meta http-equiv="Content-Type" content="text/html; charset=iso-8859-15">'
            "\N{EURO SIGN}",
            "text/html",
        ),
        # The header comes before the page's own <meta>.
        (
            page('<meta charset="windows-1252">é'.encode(), "text/html; charset=utf-8"),
            '<meta charset="windows-1252">é',
            "text/html",
        ),
        # Without a charset, or with one that is not a text encoding: UTF-8, bytes replaced.
        (page(b"<p>caf\xe9</p>", "text/html"), f"<p>caf{REPLACED}</p>", "text/html"),
        (page(b"<p>caf\xe9</p>", "text/html; charset=rot13"), f"<p>caf{REPLACED}</p>", "text/html"),
        # Codecs that refuse to replace a byte: never an error out of fetch().
        (page(b"<p>caf\xe9</p>", "text/html; charset=idna"), f"<p>caf{REPLACED}</p>", "text/html"),
        (
            page(b"<p>caf\xe9</p>", "text/html; charset=undefined"),
            f"<p>caf{REPLACED}</p>",
            "text/html",
        ),
        # Python knows these, a page cannot be in them: punycode would take minutes over a few
        # megabytes (quadratic, and nothing can interrupt it), utf-7 is refused by browsers.
        (page(b"<p>x-aaa</p>", "text/html; charset=punycode"), "<p>x-aaa</p>", "text/html"),
        (
            page(b'<meta charset="punycode"><p>x-aaa</p>', "text/html"),
            '<meta charset="punycode"><p>x-aaa</p>',
            "text/html",
        ),
        (page(b"<p>+AOk-</p>", "text/html; charset=utf-7"), "<p>+AOk-</p>", "text/html"),
        (
            page(PAGE, "Application/XHTML+XML; Charset=UTF-8"),
            PAGE.decode(),
            "application/xhtml+xml",
        ),
        (gzipped(gzip.compress(PAGE)), PAGE.decode(), "text/html"),
        (
            Reply(
                headers=(("Content-Type", "text/html"), ("Content-Encoding", "deflate")),
                body=zlib.compress(PAGE),
            ),
            PAGE.decode(),
            "text/html",
        ),
        # "deflate" sent without its zlib header, as some servers do (browsers and httpx read it).
        (
            Reply(
                headers=(("Content-Type", "text/html"), ("Content-Encoding", "deflate")),
                body=raw_deflate(PAGE),
            ),
            PAGE.decode(),
            "text/html",
        ),
    ],
)
async def test_a_page_is_decoded_by_its_charset_and_its_encoding(
    reply: Reply, text: str, content_type: str
) -> None:
    network = FakeNetwork()
    network.serve(URL, reply)

    result = await fetch(network, {SITE: [PUBLIC_V4]}, URL)

    assert isinstance(result, FetchedPage)
    assert (result.status, result.content_type, result.text) == (200, content_type, text)
    encoded = any(name == "Content-Encoding" for name, _value in reply.headers)
    assert result.body == (PAGE if encoded else reply.body)  # the bytes once gzip is undone
    assert result.fetched_at == network.clock.now()
    assert result.fetched_at.tzinfo is UTC


@pytest.mark.parametrize(
    ("content_type", "body", "text"),
    [
        # Browsers read Latin-1 and ASCII as windows-1252: a French page labelled iso-8859-1
        # often holds its curly quotes, its oe and its euro sign (else C1 controls, then deleted).
        (
            "text/html; charset=iso-8859-1",
            b"l\x92\xc9tat, c\x9curs, 5 \x80, \x93oui\x94\x85",
            "l\N{RIGHT SINGLE QUOTATION MARK}\xc9tat, c\N{LATIN SMALL LIGATURE OE}urs, "
            "5 \N{EURO SIGN}, \N{LEFT DOUBLE QUOTATION MARK}oui\N{RIGHT DOUBLE QUOTATION MARK}"
            "\N{HORIZONTAL ELLIPSIS}",
        ),
        ("text/html; charset=us-ascii", b"l\x92\xc9tat", "l\N{RIGHT SINGLE QUOTATION MARK}\xc9tat"),
        ("text/html; charset=iso-8859-9", b"5 \x80", "5 \N{EURO SIGN}"),
        ("text/html; charset=tis-620", b"\x85", "\N{HORIZONTAL ELLIPSIS}"),
        ("text/html; charset=gb2312", b"\x81\x40", "丂"),
        ("text/html; charset=gbk", b"\x81\x30\x81\x30", "\x80"),
        ("text/html; charset=big5", b"\x88\x40", "\N{CJK STROKE T}"),
        ("text/html; charset=shift_jis", b"\x87\x40", "\N{CIRCLED DIGIT ONE}"),
        ("text/html; charset=euc-kr", b"\x81\x41", "\N{HANGUL SYLLABLE GAGG}"),
        # A byte order mark comes before any label, and is not part of the text.
        ("text/html; charset=iso-8859-1", codecs.BOM_UTF8 + "Élysée".encode(), "Élysée"),
        ("text/html", codecs.BOM_UTF16_LE + "Élysée".encode("utf-16-le"), "Élysée"),
        ("text/html", codecs.BOM_UTF16_BE + "Élysée".encode("utf-16-be"), "Élysée"),
        # A page whose <meta> could be read is not in UTF-16: it is read as UTF-8.
        (
            "text/html",
            b'<meta charset="utf-16"><p>caf\xc3\xa9</p>',
            '<meta charset="utf-16"><p>caf\xe9</p>',
        ),
    ],
)
async def test_a_charset_is_read_as_a_browser_reads_it(
    content_type: str, body: bytes, text: str
) -> None:
    # The contributor copied the quote from a browser: the matcher must see the same text.
    network = FakeNetwork()
    network.serve(URL, page(body, content_type))

    result = await fetch(network, {SITE: [PUBLIC_V4]}, URL)

    assert isinstance(result, FetchedPage)
    assert (result.text, result.body) == (text, body)
    # The header as received, which names the charset: a kept copy is decoded as it was here.
    assert result.content_type_header == content_type


# --- C5: robots.txt (RFC 9309) ----------------------------------------------------------------

ROBOTS = robots_of(f"https://{SITE}")


def robots(text: str) -> Reply:
    return page(text.encode(), "text/plain")


@pytest.mark.parametrize(
    ("routes", "expected", "urls"),
    [
        pytest.param(
            {ROBOTS: robots("User-agent: paroles-verifier\nDisallow: /article\n")},
            FetchFailure(FetchOutcome.REFUSED, "robots_disallow"),
            [ROBOTS],
            id="disallowed-for-us",
        ),
        pytest.param(
            {ROBOTS: robots("User-agent: *\nDisallow: /\n")},
            FetchFailure(FetchOutcome.REFUSED, "robots_disallow"),
            [ROBOTS],
            id="disallowed-for-all",
        ),
        pytest.param(
            {
                ROBOTS: robots(
                    "User-agent: *\nDisallow: /\n\nUser-agent: paroles-verifier\nAllow: /\n"
                )
            },
            URL,
            [ROBOTS, URL],
            id="allowed-for-us",
        ),
        pytest.param(
            {ROBOTS: robots("User-agent: *\nDisallow: /archives/\n")},
            URL,
            [ROBOTS, URL],
            id="another-path-disallowed",
        ),
        pytest.param({}, URL, [ROBOTS, URL], id="no-robots-404"),
        pytest.param({ROBOTS: Reply(status=403)}, URL, [ROBOTS, URL], id="robots-403"),
        pytest.param(
            {ROBOTS: Reply(status=500)},
            FetchFailure(FetchOutcome.TRANSIENT, "robots_unavailable"),
            [ROBOTS],
            id="robots-500",
        ),
        pytest.param(
            {ROBOTS: Reply(status=503)},
            FetchFailure(FetchOutcome.TRANSIENT, "robots_unavailable"),
            [ROBOTS],
            id="robots-503",
        ),
        pytest.param(
            {
                ROBOTS: redirect(f"https://{WWW}/robots.txt"),
                f"https://{WWW}/robots.txt": robots("User-agent: *\nDisallow: /\n"),
            },
            FetchFailure(FetchOutcome.REFUSED, "robots_disallow"),
            [ROBOTS, f"https://{WWW}/robots.txt"],
            id="robots-redirected-on-the-site",
        ),
        pytest.param(
            {ROBOTS: redirect(f"https://{WWW}/robots.txt")},
            PRIVATE_ADDRESS,  # www resolves to a private address below
            [ROBOTS],
            id="robots-redirected-to-a-private-address",
        ),
        pytest.param(
            {ROBOTS: redirect("https://cdn.example.net/robots.txt")},
            FetchFailure(FetchOutcome.REFUSED, "redirected_elsewhere"),
            [ROBOTS],
            id="robots-redirected-elsewhere",
        ),
    ],
)
async def test_robots_txt_is_respected(
    routes: dict[str, Reply], expected: str | FetchFailure, urls: list[str]
) -> None:
    network = FakeNetwork()
    network.serve(URL, page())
    network.routes.update(routes)
    names = {SITE: [PUBLIC_V4], WWW: ["10.0.0.7" if expected == PRIVATE_ADDRESS else PUBLIC_V4]}

    result = await fetch(network, names, URL)

    if isinstance(expected, FetchFailure):
        assert result == expected
    else:
        assert isinstance(result, FetchedPage)
        assert result.final_url == expected
    assert network.urls == urls
    assert "10.0.0.7" not in {address for address, _port in network.connections}


async def test_robots_txt_is_read_again_after_robots_cache_s() -> None:
    network = FakeNetwork()
    network.serve(URL, page())
    network.serve(ROBOTS, robots("User-agent: *\nDisallow: /archives/\n"))

    async with make_fetcher(network, {SITE: [PUBLIC_V4]}, robots_cache_s=3600) as fetcher:
        first = await fetcher.fetch(URL)
        network.clock.elapsed += 1000
        within = await fetcher.fetch(URL)
        network.clock.elapsed += 2700  # 3700 s after the first read
        after = await fetcher.fetch(URL)

    assert all(isinstance(result, FetchedPage) for result in (first, within, after))
    assert network.urls == [ROBOTS, URL, URL, ROBOTS, URL]


@pytest.mark.parametrize(
    ("names", "unreachable", "code"),
    [
        ({SITE: [PUBLIC_V4], WWW: [OTHER_PUBLIC_V4]}, {OTHER_PUBLIC_V4}, "unreachable"),
        ({SITE: [PUBLIC_V4]}, set(), "dns_failure"),
    ],
)
async def test_a_robots_txt_that_cannot_be_reached_names_the_failure(
    names: dict[str, list[str]], unreachable: set[str], code: str
) -> None:
    # robots.txt is the first request to every origin: a site that cannot be reached is named
    # as such; robots_unavailable is a robots.txt that answered without rules (a 5xx). Either
    # way the page is tried later, and not asked for now.
    network = FakeNetwork()
    network.serve(ROBOTS, redirect(f"https://{WWW}/robots.txt"))
    network.serve(URL, page())
    network.unreachable.update(unreachable)

    result = await fetch(network, names, URL)

    assert result == FetchFailure(FetchOutcome.TRANSIENT, code)
    assert network.urls == [ROBOTS]


@pytest.mark.parametrize("max_bytes", [CAP, 5_000_000])
async def test_robots_txt_is_read_up_to_500_kib(max_bytes: int) -> None:
    # RFC 9309 (2.5) lets a crawler ignore what follows; the rules are parsed in code the
    # deadline cannot interrupt, so a huge file is never parsed whole, nor refused for its size.
    padding = "# " + "x" * 97 + "\n"  # 100 bytes
    text = "User-agent: *\nDisallow: /archives/\n" + padding * 6_000 + "Disallow: /\n"
    network = FakeNetwork()
    network.serve(URL, page())
    network.serve(ROBOTS, robots(text))

    async with make_fetcher(network, {SITE: [PUBLIC_V4]}, max_bytes=max_bytes) as fetcher:
        allowed = await fetcher.fetch(URL)
        disallowed = await fetcher.fetch(f"https://{SITE}/archives/a")

    assert isinstance(allowed, FetchedPage)  # "Disallow: /" came after the limit
    assert disallowed == FetchFailure(FetchOutcome.REFUSED, "robots_disallow")
    assert network.urls == [ROBOTS, URL]


# --- C6: X is never read as a page; one site at a time; who we are -------------------------------

X_ADDRESS = FetchFailure(FetchOutcome.REFUSED, "x_address")
X_NAMES = ["x.com", "www.x.com", "twitter.com", "mobile.twitter.com", "t.co"]
X_COPIES = ["nitter.net", "web.archive.org", "xcancel.com"]


@pytest.mark.parametrize(
    ("url", "routes", "urls"),
    [
        ("https://x.com/personne/status/1", {}, []),
        ("https://twitter.com/personne/status/1", {}, []),
        ("https://mobile.twitter.com/personne/status/1", {}, []),
        ("https://t.co/AbCdEf", {}, []),
        ("HTTPS://X.COM./personne", {}, []),
        ("http://www.x.com/", {}, []),
        # The known copies of X are X too (ADR-0034 point 13).
        ("https://nitter.net/personne/status/1", {}, []),
        ("https://web.archive.org/web/2026/https://x.com/personne/status/1", {}, []),
        pytest.param(
            f"https://{SITE}/lien",
            {f"https://{SITE}/lien": redirect("https://t.co/AbCdEf", 302)},
            [ROBOTS, f"https://{SITE}/lien"],
            id="a-redirect-hop",
        ),
        pytest.param(
            f"https://{SITE}/lien",
            {f"https://{SITE}/lien": redirect("https://xcancel.com/personne/status/1", 302)},
            [ROBOTS, f"https://{SITE}/lien"],
            id="a-redirect-hop-to-a-copy",
        ),
        pytest.param(
            f"https://{SITE}/lien",
            {ROBOTS: redirect("https://x.com/robots.txt", 302)},
            [ROBOTS],
            id="a-robots-redirect-hop",
        ),
    ],
)
async def test_x_addresses_are_never_fetched(
    url: str, routes: dict[str, Reply], urls: list[str]
) -> None:
    network = FakeNetwork()
    network.routes.update(routes)
    resolver = FakeResolver(
        {SITE: [PUBLIC_V4]} | {name: [OTHER_PUBLIC_V4] for name in (*X_NAMES, *X_COPIES)}
    )

    result = await fetch(network, resolver, url)

    assert result == X_ADDRESS
    assert network.urls == urls
    assert set(resolver.lookups) <= {SITE}
    assert OTHER_PUBLIC_V4 not in {address for address, _port in network.connections}


async def test_requests_to_one_site_are_spaced() -> None:
    network = FakeNetwork()
    other = "autre.example.net"
    network.serve(URL, page())
    network.serve(f"https://{SITE}/suite", page())
    network.serve(f"https://{other}/a", page())
    names = {SITE: [PUBLIC_V4], other: [OTHER_PUBLIC_V4]}

    async with make_fetcher(network, names, host_interval_s=2.0) as fetcher:
        await fetcher.fetch(URL)
        await fetcher.fetch(f"https://{other}/a")
        await fetcher.fetch(f"https://{SITE}/suite")

    start = network.sent[0].at
    assert [(sent.url, sent.at - start) for sent in network.sent] == [
        (ROBOTS, 0.0),
        (URL, 2.0),  # robots.txt counts: the page waits for it
        (robots_of(f"https://{other}"), 2.0),  # another site does not wait
        (f"https://{other}/a", 4.0),
        (f"https://{SITE}/suite", 4.0),  # its 2 s went by during the other site's turn
    ]
    assert network.clock.sleeps == [2.0, 2.0]


async def test_the_user_agent_names_the_contact() -> None:
    network = FakeNetwork()
    network.serve(URL, page())

    await fetch(network, {SITE: [PUBLIC_V4]}, URL)

    version = importlib.metadata.version("paroles")
    assert [sent.headers["user-agent"] for sent in network.sent] == [
        f"paroles-verifier/{version} (+{CONTACT})"
    ] * 2  # robots.txt and the page
    # Only the encodings the fetcher undoes itself, within its cap.
    assert {sent.headers["accept-encoding"] for sent in network.sent} == {"gzip, deflate"}


# --- C7: the fetcher of the settings ------------------------------------------------------------


async def test_the_fetcher_of_the_settings_follows_them() -> None:
    settings = Settings(
        _env_file=None,
        contact_url="https://contact.example.org/autre",
        fetch_max_bytes=100_000,
        fetch_max_redirects=0,
        fetch_host_interval_s=0,  # the real clock: no wait in a test
    )
    network = FakeNetwork()
    network.serve(URL, redirect(f"https://{SITE}/ailleurs"))
    network.serve(f"https://{SITE}/gros", page(b"a" * 100_001))
    resolver = FakeResolver({SITE: [PUBLIC_V4]})

    async with guarded_fetcher(settings, resolver=resolver, network_backend=network) as fetcher:
        redirected = await fetcher.fetch(URL)
        large = await fetcher.fetch(f"https://{SITE}/gros")

    assert redirected == FetchFailure(FetchOutcome.REFUSED, "too_many_redirects")
    assert large == TOO_LARGE
    assert network.sent[0].headers["user-agent"].endswith(" (+https://contact.example.org/autre)")


async def test_the_system_resolver_answers_addresses() -> None:
    # A literal address: getaddrinfo answers it without asking any server.
    assert await system_resolver("127.0.0.1") == ["127.0.0.1"]
