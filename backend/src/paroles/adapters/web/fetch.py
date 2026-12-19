# SPDX-License-Identifier: AGPL-3.0-or-later
"""Downloading a source page without being turned against our own network (roadmap S21,
ADR-0034 points 3, 13, 16 and 17).

The checks live in the transport itself: httpx sends through an httpcore pool whose network
backend resolves each name once, refuses unless every address it resolves to is public, and
connects to a checked address. TLS is then started for the site's name, never for the address.
The client takes nothing from the environment (``trust_env=False``): a proxy from it would route
around the backend. httpx 0.29 already ignores such proxies when it is given a transport; this
keeps it so if httpx changes. Nothing here logs: a failure is a fixed code.

``GuardedFetcher`` reads pages, never one of X. ``GuardedClient`` is the same transport for an
address written in the code (oEmbed's, ADR-0034 point 14): one GET, no redirection followed, no
robots.txt; it never reads a page.
"""

import codecs
import contextlib
import email.message
import importlib.metadata
import ipaddress
import re
import socket
import time
import zlib
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from types import TracebackType
from typing import Self, cast
from urllib.robotparser import RobotFileParser

import anyio
import httpcore
import httpx

from paroles.domain.x_addresses import is_x_copy, is_x_host
from paroles.ports.fetch import X_ADDRESS, FetchedPage, FetchFailure, FetchOutcome
from paroles.settings import Settings

type Resolver = Callable[[str], Awaitable[list[str]]]
type IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

# The name robots.txt knows us by (its "product token", RFC 9309), and the first word of our
# User-Agent.
ROBOTS_AGENT = "paroles-verifier"

_SCHEMES = frozenset({"http", "https"})
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
# What a status says of the page (ADR-0034 point 3); any other status is refused.
_GONE = frozenset({404, 410})
_FORBIDDEN = frozenset({401, 403, 451})
_TRY_LATER = frozenset({408, 429, *range(500, 600)})
# robots.txt (RFC 9309 2.3.1): read on a success; a client error allows everything; anything
# else leaves the rules unknown, so nothing is fetched until it is read.
_SUCCESS = range(200, 300)
_CLIENT_ERRORS = range(400, 500)
# Read no further (RFC 9309 2.5: a parsing limit of at least 500 KiB): the rules are parsed in
# code the deadline cannot interrupt.
_ROBOTS_MAX_BYTES = 500 * 1024
_PAGE_TYPES = frozenset({"text/html", "application/xhtml+xml"})
# A page names its charset in a <meta> near its top when the header does not.
_SNIFFED_BYTES = 2048
_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([a-z0-9._:-]+)""", re.IGNORECASE)
# The encodings a web page can be in (the WHATWG Encoding Standard), by Python's name for the
# label (codecs.lookup), and the codec that reads them as a browser does: the contributor copied
# the quote from a browser. Latin-1 and ASCII are read as windows-1252 (a French page labelled
# iso-8859-1 often holds its curly quotes, its oe and its euro sign), and a few others as the
# larger encoding browsers use for them. Python knows encodings no page is written in, and one
# of them, punycode, takes minutes over a few megabytes, in code the deadline cannot
# interrupt: those are ignored.
_WEB_ENCODINGS: dict[str, str] = {
    **{
        name: name
        for name in (
            "utf-8",
            "utf-16",
            "utf-16-le",
            "utf-16-be",
            *(f"iso8859-{part}" for part in (2, 3, 4, 5, 6, 7, 8, 10, 13, 14, 15, 16)),
            *(f"cp125{last}" for last in range(9)),
            "cp874",
            "cp866",
            "koi8-r",
            "koi8-u",
            "mac-roman",
            "mac-cyrillic",
            "gb18030",
            "big5hkscs",
            "euc_jp",
            "iso2022_jp",
            "cp932",
            "cp949",
        )
    },
    "ascii": "cp1252",
    "iso8859-1": "cp1252",
    "iso8859-9": "cp1254",
    "iso8859-11": "cp874",
    "tis-620": "cp874",
    "gb2312": "gb18030",
    "gbk": "gb18030",
    "big5": "big5hkscs",
    "shift_jis": "cp932",
    "euc_kr": "cp949",
}
_UTF16 = frozenset({"utf-16", "utf-16-le", "utf-16-be"})
# A byte order mark names the encoding before any label does.
_BOMS = (
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
)
_GZIP_WBITS = zlib.MAX_WBITS | 16
_RAW_DEFLATE_WBITS = -zlib.MAX_WBITS
# NAT64 (RFC 6052): the last 32 bits are the IPv4 address it reaches.
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
_IPV4_BITS = 0xFFFFFFFF
# Tunnels whose far end is an address we cannot check: 6to4 and Teredo.
_TUNNELS = (ipaddress.IPv6Network("2002::/16"), ipaddress.IPv6Network("2001::/32"))


class _StopFetchError(Exception):
    """Ends a fetch with a failure, from wherever the reason was found (the backend too)."""

    def __init__(self, outcome: FetchOutcome, code: str) -> None:
        super().__init__(code)
        self.failure = FetchFailure(outcome, code)


def _refused(code: str) -> _StopFetchError:
    return _StopFetchError(FetchOutcome.REFUSED, code)


class _FullError(Exception):
    """More bytes came than the limit of what is read."""


def is_public_address(address: IPAddress) -> bool:
    """Whether a connection to ``address`` reaches the public internet, and only it."""
    if isinstance(address, ipaddress.IPv6Address):
        if any(address in tunnel for tunnel in _TUNNELS):
            return False
        embedded = address.ipv4_mapped
        if embedded is None and address in _NAT64:
            embedded = ipaddress.IPv4Address(int(address) & _IPV4_BITS)
        if embedded is not None:
            return is_public_address(embedded)
        if address.is_site_local:
            return False
    return address.is_global and not (
        address.is_reserved
        or address.is_multicast
        or address.is_unspecified
        or address.is_loopback
        or address.is_link_local
    )


def _ip(text: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


class CheckedBackend(httpcore.AsyncNetworkBackend):
    """A network backend that connects only to public addresses."""

    def __init__(self, inner: httpcore.AsyncNetworkBackend, resolver: Resolver) -> None:
        self._inner = inner
        self._resolve = resolver

    async def _public_addresses(self, host: str) -> list[IPAddress]:
        literal = _ip(host)
        if literal is not None:
            answers: list[IPAddress | None] = [literal]
        else:
            try:
                answers = [_ip(answer) for answer in await self._resolve(host)]
            except OSError:
                raise _StopFetchError(FetchOutcome.TRANSIENT, "dns_failure") from None
            if not answers:
                raise _StopFetchError(FetchOutcome.TRANSIENT, "dns_failure")
        public = [a for a in answers if a is not None and is_public_address(a)]
        if len(public) != len(answers):
            raise _refused("private_address")
        return public

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 (httpcore's interface)
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        # The checked address, never the name again: a second lookup could answer another.
        # httpcore then starts TLS for the name of the site it was asked for.
        addresses = await self._public_addresses(host)
        for address in addresses[:-1]:
            with contextlib.suppress(httpcore.ConnectError, httpcore.ConnectTimeout):
                return await self._connect(address, port, timeout, local_address, socket_options)
        return await self._connect(addresses[-1], port, timeout, local_address, socket_options)

    async def _connect(
        self,
        address: IPAddress,
        port: int,
        timeout: float | None,  # noqa: ASYNC109 (httpcore's interface)
        local_address: str | None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None,
    ) -> httpcore.AsyncNetworkStream:
        return await self._inner.connect_tcp(
            str(address),
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 (httpcore's interface)
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise _refused("unsupported_address")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _ResponseStream(httpx.AsyncByteStream):
    def __init__(self, stream: AsyncIterable[bytes]) -> None:
        self._stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for part in self._stream:
            yield part

    async def aclose(self) -> None:
        close = getattr(self._stream, "aclose", None)
        if close is not None:
            await close()


class _GuardedTransport(httpx.AsyncBaseTransport):
    """httpx's transport, minus what could go around the backend: no proxy, no unix socket."""

    def __init__(self, backend: httpcore.AsyncNetworkBackend) -> None:
        self._pool = httpcore.AsyncConnectionPool(network_backend=backend, retries=0)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._pool.handle_async_request(
            httpcore.Request(
                method=request.method,
                url=httpcore.URL(
                    scheme=request.url.raw_scheme,
                    host=request.url.raw_host,
                    port=request.url.port,
                    target=request.url.raw_path,
                ),
                headers=request.headers.raw,
                content=cast(AsyncIterable[bytes], request.stream),
                extensions={"timeout": request.extensions.get("timeout", {})},
            )
        )
        return httpx.Response(
            status_code=response.status,
            headers=response.headers,
            stream=_ResponseStream(cast(AsyncIterable[bytes], response.stream)),
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        await self._pool.aclose()


def _checked_url(url: str) -> httpx.URL:
    """``url`` without its fragment, if it names a page of a web site in the plain way and is
    not X's. Every hop goes through it, before any request."""
    try:
        parsed = httpx.URL(url)
        host = parsed.host  # an xn-- label is decoded here, and IDNA may refuse it
    except (httpx.InvalidURL, UnicodeError):
        raise _refused("unsupported_address") from None
    if (
        parsed.scheme not in _SCHEMES
        or not host
        or parsed.userinfo
        or parsed.port is not None  # httpx drops the scheme's own port
    ):
        raise _refused("unsupported_address")
    if is_x_host(host) or is_x_copy(url):
        # Never scraped, nor its copies (ADR-0030, ADR-0034 point 13): a tweet is read through
        # oEmbed.
        raise _refused(X_ADDRESS)
    return parsed.copy_with(fragment=None)


def _site(host: str) -> str:
    return host.rstrip(".").removeprefix("www.")


def _next_hop(current: httpx.URL, location: str) -> httpx.URL:
    """Where a redirection leads, if it stays on the site: the same host with or without
    ``www.``, and the same scheme or http to https."""
    try:
        target = _checked_url(str(current.join(location)))
    except httpx.InvalidURL:
        raise _refused("unsupported_address") from None
    same_scheme = target.scheme == current.scheme or (current.scheme, target.scheme) == (
        "http",
        "https",
    )
    if not same_scheme or _site(target.host) != _site(current.host):
        raise _refused("redirected_elsewhere")
    return target


class _Inflater:
    """Undoes a content encoding without ever holding more than ``limit`` bytes, nor taking
    more than ``received_limit``: a gzip bomb stops as soon as it passes the limit, whatever it
    would grow to."""

    def __init__(self, encoding: str, limit: int, received_limit: int) -> None:
        self._limit = limit
        self._received_limit = received_limit
        self._received = 0
        self._out = bytearray()
        self._deflate = False
        coding = encoding.strip().lower()
        if coding in {"", "identity"}:
            self._zlib = None
        elif coding in {"gzip", "x-gzip"}:
            self._zlib = zlib.decompressobj(_GZIP_WBITS)
        elif coding == "deflate":
            self._zlib = zlib.decompressobj()
            self._deflate = True
        else:  # not one we asked for (Accept-Encoding)
            raise _refused("bad_encoding")

    def feed(self, data: bytes) -> None:
        self._received += len(data)
        if self._received > self._received_limit:
            raise _FullError
        if self._zlib is None:
            self._add(data)
            return
        try:
            self._inflate(data)
        except zlib.error:
            if not (self._deflate and self._received == len(data) and not self._out):
                raise _refused("bad_encoding") from None
            # Its first bytes are no zlib header: "deflate" sent raw, as httpx reads it too.
            self._zlib = zlib.decompressobj(_RAW_DEFLATE_WBITS)
            try:
                self._inflate(data)
            except zlib.error:
                raise _refused("bad_encoding") from None

    def _inflate(self, data: bytes) -> None:
        inflater = self._zlib
        while data and inflater is not None:
            # max_length >= 1 (0 would mean no limit): over the limit, _add stops first.
            self._add(inflater.decompress(data, self._limit + 1 - len(self._out)))
            data = inflater.unconsumed_tail

    def finish(self) -> bytes:
        if self._zlib is not None:
            try:
                self._add(self._zlib.flush())
            except zlib.error:
                raise _refused("bad_encoding") from None
            if not self._zlib.eof:  # the stream stopped before its end: the transfer was cut
                raise _StopFetchError(FetchOutcome.TRANSIENT, "truncated")
        return bytes(self._out)

    def head(self) -> bytes:
        """The first ``limit`` bytes, once the limit is passed."""
        return bytes(self._out[: self._limit])

    def _add(self, data: bytes) -> None:
        self._out += data
        if len(self._out) > self._limit:
            raise _FullError


def _web_encoding(label: str | None) -> str | None:
    """The codec a browser reads the encoding ``label`` names with, if a web page can be
    written in it."""
    if not label:
        return None
    try:
        name = codecs.lookup(label).name
    except (LookupError, ValueError):  # ValueError: a name with a NUL in it
        return None
    return _WEB_ENCODINGS.get(name)


def _decode(body: bytes, header_charset: str | None) -> str:
    """The text of a page, read as a browser reads it: a byte order mark, else the charset of
    its header, else of its own ``<meta>`` (never UTF-16 there: the tag could be read), else
    UTF-8; a byte that does not decode is replaced. A charset no page is written in is
    skipped."""
    for bom, marked in _BOMS:
        if body.startswith(bom):
            return body[len(bom) :].decode(marked, errors="replace")
    encoding = _web_encoding(header_charset)
    if encoding is None:
        meta = _META_CHARSET.search(body[:_SNIFFED_BYTES])
        encoding = _web_encoding(meta.group(1).decode("ascii")) if meta else None
        if encoding in _UTF16:
            encoding = "utf-8"
    return body.decode(encoding or "utf-8", errors="replace")


def decode_body(body: bytes, content_type_header: str | None) -> str:
    """The text of a page received with this Content-Type header, read as ``GuardedFetcher``
    reads it (``_decode``, the charset as httpx reads it from the header): a kept copy is
    decoded again so (S25)."""
    charset = None
    if content_type_header:
        message = email.message.Message()
        message["content-type"] = content_type_header
        charset = message.get_content_charset(failobj=None)
    return _decode(body, charset)


def _failure_of_status(status: int) -> _StopFetchError:
    if status in _GONE:
        return _StopFetchError(FetchOutcome.NOT_FOUND, "not_found")
    if status in _FORBIDDEN:
        return _refused("forbidden")
    if status in _TRY_LATER:
        return _StopFetchError(FetchOutcome.TRANSIENT, f"http_{status}")
    return _refused("http_status")


def user_agent(product: str, contact_url: str) -> str:
    """What a request of ``product`` says it is: ``<product>/<version> (+<contact_url>)``."""
    return f"{product}/{importlib.metadata.version('paroles')} (+{contact_url})"


def _client(
    backend: httpcore.AsyncNetworkBackend, resolver: Resolver, *, timeout_s: float, agent: str
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=_GuardedTransport(CheckedBackend(backend, resolver)),
        trust_env=False,
        follow_redirects=False,
        # No step gets less than the whole deadline (httpx would give each one 5 s): the
        # deadline of the request is the limit.
        timeout=httpx.Timeout(timeout_s),
        headers={
            "User-Agent": agent,
            # Only what _Inflater undoes, within the cap.
            "Accept-Encoding": "gzip, deflate",
        },
    )


async def _within[T](timeout_s: float, work: Callable[[], Awaitable[T]]) -> T | FetchFailure:
    """``work`` within one deadline for everything, also against a body sent a byte at a time;
    a failure is a fixed code, never what an exception says."""
    try:
        with anyio.fail_after(timeout_s):
            return await work()
    except _StopFetchError as stop:
        return stop.failure
    except (TimeoutError, httpcore.TimeoutException):  # TimeoutError is an OSError: first
        return FetchFailure(FetchOutcome.TRANSIENT, "timeout")
    except (httpcore.NetworkError, httpcore.ProtocolError, OSError):
        # OSError: what httpcore does not translate, such as an ssl.SSLError for a TLS record
        # that does not decrypt, once the handshake is done.
        return FetchFailure(FetchOutcome.TRANSIENT, "unreachable")


async def _read_capped(
    response: httpx.Response, max_bytes: int, *, head: int | None = None
) -> bytes:
    """The body once decoded; the cap holds for the bytes received and for the bytes they
    decode to. A declared length over it is refused before the body is read. With ``head``,
    only the first bytes are wanted: reading stops there, and the rest is ignored rather than
    refused."""
    declared = response.headers.get("content-length", "")
    if head is None and declared.isdigit() and int(declared) > max_bytes:
        raise _refused("too_large")
    inflater = _Inflater(
        response.headers.get("content-encoding", ""), min(head or max_bytes, max_bytes), max_bytes
    )
    try:
        async for chunk in response.aiter_raw():
            inflater.feed(chunk)
        return inflater.finish()
    except _FullError:
        if head is None:
            raise _refused("too_large") from None
        return inflater.head()


@dataclass(frozen=True, slots=True)
class _Robots:
    rules: RobotFileParser | None  # None: everything is allowed
    expires: float  # monotonic


class GuardedFetcher:
    """Implements ``PageFetcher``: downloads a page within the checks of ADR-0034 point 16."""

    def __init__(
        self,
        *,
        contact_url: str,
        timeout_s: float,
        max_bytes: int,
        max_redirects: int,
        host_interval_s: float,
        robots_cache_s: float,
        resolver: Resolver,
        network_backend: httpcore.AsyncNetworkBackend,
        clock: Callable[[], datetime],
        monotonic: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
    ) -> None:
        self._timeout_s = timeout_s
        self._max_bytes = max_bytes
        self._max_redirects = max_redirects
        self._host_interval_s = host_interval_s
        self._robots_cache_s = robots_cache_s
        self._clock = clock
        self._monotonic = monotonic
        self._sleep = sleep
        self._robots: dict[tuple[str, str], _Robots] = {}
        self._next_turn: dict[str, float] = {}  # monotonic, by host
        self._client = _client(
            network_backend,
            resolver,
            timeout_s=timeout_s,
            agent=user_agent(ROBOTS_AGENT, contact_url),
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def fetch(self, url: str) -> FetchedPage | FetchFailure:
        """One deadline for everything (robots.txt, redirects, the body), also against a body
        sent a byte at a time; a failure is a fixed code, never what an exception says."""
        return await _within(self._timeout_s, lambda: self._fetch(_checked_url(url)))

    async def _fetch(self, url: httpx.URL) -> FetchedPage:
        for _hop in range(self._max_redirects + 1):
            await self._obey_robots(url)
            async with self._request(url) as response:
                location = response.headers.get("location")
                if response.status_code in _REDIRECTS and location is not None:
                    url = _next_hop(url, location)
                    continue
                return await self._page(url, response)
        raise _refused("too_many_redirects")

    @contextlib.asynccontextmanager
    async def _request(self, url: httpx.URL) -> AsyncIterator[httpx.Response]:
        """GET ``url`` once its host's turn has come: requests to one host (robots.txt
        included) are host_interval_s apart. A turn is taken before the wait, so fetches that
        run together queue up."""
        host = url.host.rstrip(".")
        now = self._monotonic()
        self._next_turn = {name: turn for name, turn in self._next_turn.items() if turn > now}
        turn = max(now, self._next_turn.get(host, now))
        self._next_turn[host] = turn + self._host_interval_s
        if turn > now:
            await self._sleep(turn - now)
        async with contextlib.AsyncExitStack() as stack:
            try:
                response = await stack.enter_async_context(self._client.stream("GET", url))
            except (httpx.InvalidURL, httpx.RemoteProtocolError, UnicodeError):
                # httpx reads the Location of a redirection even when it does not follow it;
                # one it cannot read leads nowhere we can check (_next_hop reads the others).
                raise _refused("unsupported_address") from None
            yield response

    async def _page(self, url: httpx.URL, response: httpx.Response) -> FetchedPage:
        if response.status_code != httpx.codes.OK:
            raise _failure_of_status(response.status_code)
        media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type not in _PAGE_TYPES:
            raise _refused("not_text")
        body = await self._read_body(response)
        return FetchedPage(
            final_url=str(url),
            status=response.status_code,
            content_type=media_type,
            text=decode_body(body, response.headers.get("content-type")),
            body=body,
            fetched_at=self._clock(),
            content_type_header=response.headers.get("content-type"),
        )

    async def _read_body(self, response: httpx.Response, *, head: int | None = None) -> bytes:
        return await _read_capped(response, self._max_bytes, head=head)

    async def _obey_robots(self, url: httpx.URL) -> None:
        """Refuses a page robots.txt disallows to us, before it is requested; the rules of an
        origin are kept robots_cache_s."""
        origin = (url.scheme, url.host)
        now = self._monotonic()
        kept = self._robots.get(origin)
        if kept is None or kept.expires <= now:
            self._robots = {
                key: robots for key, robots in self._robots.items() if robots.expires > now
            }
            kept = _Robots(await self._read_robots(url), now + self._robots_cache_s)
            self._robots[origin] = kept
        if kept.rules is not None and not kept.rules.can_fetch(ROBOTS_AGENT, str(url)):
            raise _refused("robots_disallow")

    async def _read_robots(self, url: httpx.URL) -> RobotFileParser | None:
        """The rules of robots.txt, read through the same checks as a page (its redirects too);
        parsed, never downloaded by urllib (``RobotFileParser.read`` would go around them).

        A robots.txt that answers without rules (a 5xx) is TRANSIENT ``robots_unavailable``.
        One that cannot be reached keeps the code of the failure (``dns_failure``,
        ``unreachable``, ``timeout``): it is the first request to every origin, so that code
        names the site. TRANSIENT as well: the page is tried later."""
        target = url.copy_with(raw_path=b"/robots.txt")
        for _hop in range(self._max_redirects + 1):
            async with self._request(target) as response:
                location = response.headers.get("location")
                if response.status_code in _REDIRECTS and location is not None:
                    target = _next_hop(target, location)
                    continue
                if response.status_code in _CLIENT_ERRORS:
                    return None
                if response.status_code not in _SUCCESS:
                    raise _StopFetchError(FetchOutcome.TRANSIENT, "robots_unavailable")
                text = await self._read_body(response, head=_ROBOTS_MAX_BYTES)
                rules = RobotFileParser()
                rules.parse(text.decode("utf-8", "replace").splitlines())
                return rules
        raise _refused("too_many_redirects")


@dataclass(frozen=True, slots=True)
class Answer:
    """A response as ``GuardedClient`` received it: its status, its Content-Type header as
    received (None without one), the body of a success once its content encoding is undone
    (empty for any other status), and when (aware, UTC)."""

    status: int
    content_type_header: str | None
    body: bytes
    received_at: datetime


class GuardedClient:
    """One GET of an address written in the code (oEmbed's, ADR-0034 point 14), through the
    transport of ``GuardedFetcher``: public addresses only, no proxy, the same caps of time and
    size. It follows no redirection and reads no robots.txt, so it never reads a page: pages
    are ``GuardedFetcher``'s, which refuses every address of X."""

    def __init__(
        self,
        *,
        agent: str,
        timeout_s: float,
        max_bytes: int,
        resolver: Resolver,
        network_backend: httpcore.AsyncNetworkBackend,
        clock: Callable[[], datetime],
    ) -> None:
        self._timeout_s = timeout_s
        self._max_bytes = max_bytes
        self._clock = clock
        self._http = _client(network_backend, resolver, timeout_s=timeout_s, agent=agent)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def get(self, url: str, params: dict[str, str]) -> Answer | FetchFailure:
        """GET ``url`` with ``params`` within the deadline; never raises for what the network
        or the server does."""
        return await _within(self._timeout_s, lambda: self._get(url, params))

    async def _get(self, url: str, params: dict[str, str]) -> Answer:
        async with self._http.stream("GET", url, params=params) as response:
            success = response.status_code in _SUCCESS
            body = await _read_capped(response, self._max_bytes) if success else b""
            return Answer(
                status=response.status_code,
                content_type_header=response.headers.get("content-type"),
                body=body,
                received_at=self._clock(),
            )


async def system_resolver(host: str) -> list[str]:
    """The addresses the system resolves ``host`` to, each once, in its order."""
    answers = await anyio.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(sockaddr[0]) for *_rest, sockaddr in answers))


def guarded_fetcher(
    settings: Settings,
    *,
    resolver: Resolver | None = None,
    network_backend: httpcore.AsyncNetworkBackend | None = None,
) -> GuardedFetcher:
    """The fetcher the settings describe, on the system's resolver and network (a test gives
    its own). The only place that reads the settings of the fetcher."""
    return GuardedFetcher(
        contact_url=settings.contact_url,
        timeout_s=settings.fetch_timeout_s,
        max_bytes=settings.fetch_max_bytes,
        max_redirects=settings.fetch_max_redirects,
        host_interval_s=settings.fetch_host_interval_s,
        robots_cache_s=settings.robots_cache_s,
        resolver=resolver or system_resolver,
        network_backend=network_backend or httpcore.AnyIOBackend(),
        clock=lambda: datetime.now(UTC),
        monotonic=time.monotonic,
        sleep=anyio.sleep,
    )
