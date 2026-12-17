# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which registered publisher a page belongs to (ADR-0034 point 6). Pure, no I/O.

A page belongs to a publisher when its host, once lowered, without the root's final dot and
without one leading ``www.``, is the publisher's domain or one of the hosts it lists. No parent
domain is tried: a subdomain the publisher does not list may be its readers' (blogs, forums),
and a look-alike (``evil-<domain>``, ``<domain>.evil.example``) is another site. A page read
over plain http keeps its publisher but gets no trust: anyone on the way may have rewritten it.
The verifier asks with the FINAL address of the page, after the redirections it followed.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from urllib.parse import urlsplit

from paroles.domain.enums import TrustTier
from paroles.domain.errors import InvariantViolationError
from paroles.domain.registry import WWW, RegistryPublisher

_TRUSTED_SCHEME = "https"
_WEB_SCHEMES = frozenset({"http", _TRUSTED_SCHEME})


@dataclass(frozen=True, slots=True)
class PublisherMatch:
    """The publisher of a page, and the trust its page gets (none over plain http)."""

    publisher: RegistryPublisher
    trust_tier: TrustTier
    over_https: bool


def page_host(url: str) -> str | None:
    """The host of a web page as publishers are matched: lowered, without the root's final dot
    and one leading ``www.``; None if ``url`` is not an http(s) address with a host."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme.lower() not in _WEB_SCHEMES or not host:
        return None
    return host.lower().removesuffix(".").removeprefix(WWW)


class RegisteredPublishers:
    """The publishers of the registry, found by the host of a page."""

    def __init__(self, publishers: Iterable[RegistryPublisher]) -> None:
        by_host: dict[str, RegistryPublisher] = {}
        for publisher in publishers:
            for name in publisher.names:
                if name in by_host:
                    raise InvariantViolationError(f"two publishers claim the host {name}")
                by_host[name] = publisher
        self._by_host: Mapping[str, RegistryPublisher] = MappingProxyType(by_host)

    def for_url(self, url: str) -> PublisherMatch | None:
        """The publisher the page at ``url`` belongs to; None if it is no registered one's."""
        host = page_host(url)
        publisher = None if host is None else self._by_host.get(host)
        if publisher is None:
            return None
        trusted = urlsplit(url).scheme.lower() == _TRUSTED_SCHEME
        return PublisherMatch(
            publisher, publisher.trust_tier if trusted else TrustTier.UNVERIFIED, trusted
        )
