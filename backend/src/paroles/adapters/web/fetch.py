# SPDX-License-Identifier: AGPL-3.0-or-later
"""Downloading a source page without being turned against our own network (roadmap S21,
ADR-0034 points 3, 13, 16 and 17).

The checks live in the transport itself: httpx sends through an httpcore pool whose network
backend resolves each name once, refuses unless every address it resolves to is public, and
connects to a checked address. TLS is then started for the site's name, never for the address.
The client ignores the environment (an ``HTTPS_PROXY`` would route around the backend), and
nothing here logs: a failure is a fixed code.
"""

import contextlib
import ipaddress
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Iterable
from datetime import datetime
from types import TracebackType
from typing import Self, cast

import httpcore
import httpx

from paroles.ports.fetch import FetchedPage, FetchFailure, FetchOutcome

type Resolver = Callable[[str], Awaitable[list[str]]]
type IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

_SCHEMES = frozenset({"http", "https"})
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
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
        answers: list[IPAddress | None] = (
            [literal] if literal is not None else [_ip(a) for a in await self._resolve(host)]
        )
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
    """``url`` without its fragment, if it names a page of a web site in the plain way."""
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        raise _refused("unsupported_address") from None
    if (
        parsed.scheme not in _SCHEMES
        or not parsed.host
        or parsed.userinfo
        or parsed.port is not None  # httpx drops the scheme's own port
    ):
        raise _refused("unsupported_address")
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
        self._contact_url = contact_url
        self._timeout_s = timeout_s
        self._max_bytes = max_bytes
        self._max_redirects = max_redirects
        self._host_interval_s = host_interval_s
        self._robots_cache_s = robots_cache_s
        self._clock = clock
        self._monotonic = monotonic
        self._sleep = sleep
        self._client = httpx.AsyncClient(
            transport=_GuardedTransport(CheckedBackend(network_backend, resolver)),
            trust_env=False,
            follow_redirects=False,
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
        try:
            return await self._fetch(_checked_url(url))
        except _StopFetchError as stop:
            return stop.failure

    async def _fetch(self, url: httpx.URL) -> FetchedPage:
        origins_read: set[tuple[str, str]] = set()
        for _hop in range(self._max_redirects + 1):
            await self._read_robots(url, origins_read)
            async with self._client.stream("GET", url) as response:
                location = response.headers.get("location")
                if response.status_code in _REDIRECTS and location is not None:
                    url = _next_hop(url, location)
                    continue
                body = await response.aread()
                return FetchedPage(
                    final_url=str(url),
                    status=response.status_code,
                    content_type=response.headers.get("content-type", ""),
                    text=body.decode("utf-8", errors="replace"),
                    body=body,
                    fetched_at=self._clock(),
                )
        raise _refused("too_many_redirects")

    async def _read_robots(self, url: httpx.URL, origins_read: set[tuple[str, str]]) -> None:
        origin = (url.scheme, url.host)
        if origin in origins_read:
            return
        origins_read.add(origin)
        async with self._client.stream("GET", url.copy_with(raw_path=b"/robots.txt")):
            pass
