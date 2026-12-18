# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading a tweet through oEmbed (roadmap S21, ADR-0030, ADR-0034 point 14).

X is never scraped and its paid API is never called: a tweet is read only through its oEmbed
endpoint, at the one address written here (``OEMBED_ENDPOINT``), with the parameters ``url``,
``omit_script=1``, ``dnt=true`` and ``lang=en``. publish.x.com/robots.txt disallows /oembed: the
maintainer chose on 2026-12-17 to call it all the same, and this adapter is the single,
documented exception. robots.txt stays obeyed for every page; this is never a switch of the page
fetcher, which goes on refusing every address of X.

The request goes through the transport of the page fetcher (``GuardedClient``: public addresses
only, no proxy, its caps of time and size), under its own User-Agent. The words of the tweet are
not read here: a ``PageReader`` reads them from ``Tweet.html`` (``read_tweet``), where the
worker runs it.

The answer is the one X documents (``author_url``; ``html``: a ``blockquote.twitter-tweet``
holding a ``<p lang>`` of the words, then ``&mdash; Name (@handle)`` and a link to the tweet
whose text is its day, ``Month D, YYYY`` in English). ⚠️ The answers for a retweet and for a
quote tweet are not checked online: a retweet is taken to show the tweet it repeats (another
id, or another signature), and a quote tweet to show the quoted tweet as a link after the words.
"""

import json
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from types import TracebackType
from typing import Any, Self

import httpcore
from lxml import html as lxml_html

from paroles.adapters.web.fetch import (
    Answer,
    GuardedClient,
    system_resolver,
    user_agent,
)
from paroles.domain.x_addresses import X_HANDLE_PATTERN, parse_tweet
from paroles.ports.fetch import FetchFailure, FetchOutcome
from paroles.ports.tweets import Tweet, TweetUnavailable
from paroles.settings import Settings

OEMBED_ENDPOINT = "https://publish.x.com/oembed"
# The name our requests to oEmbed give, the first word of their User-Agent.
OEMBED_AGENT = "paroles-oembed"
# An answer holds a few kilobytes; a long post a few dozen.
OEMBED_MAX_BYTES = 256 * 1024
_PARAMETERS = {"omit_script": "1", "dnt": "true", "lang": "en"}
_GONE = frozenset({404, 410})
_HIDDEN = frozenset({401, 403})
_TRY_LATER = frozenset({408, 429, *range(500, 600)})
_OK = 200
_AUTHOR_URL = re.compile(
    rf"https://(?:www\.|mobile\.)?(?:twitter|x)\.com/(?P<handle>{X_HANDLE_PATTERN})/?"
)
_SIGNED = re.compile(rf"\(@(?P<handle>{X_HANDLE_PATTERN})\)")
_RETWEET_BY_HAND = re.compile(rf"\s*RT @{X_HANDLE_PATTERN}:")
_TWEET_BLOCK = (
    ".//blockquote[contains(concat(' ', normalize-space(@class), ' '), ' twitter-tweet ')]"
)
_MONTHS = {
    name: number
    for number, name in enumerate(
        (
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ),
        start=1,
    )
}
_DAY = re.compile(r"(?P<month>[A-Za-z]+) (?P<day>[0-9]{1,2}), (?P<year>[0-9]{4})")


def _day(text: str) -> date | None:
    """The day ``Month D, YYYY`` names, in English (``lang=en``); None for any other form."""
    found = _DAY.fullmatch(text.strip())
    if found is None or found["month"] not in _MONTHS:
        return None
    try:
        return date(int(found["year"]), _MONTHS[found["month"]], int(found["day"]))
    except ValueError:
        return None


def _embed(html: str) -> Any:
    """The blockquote of a tweet in ``html``; None when there is none."""
    found = lxml_html.fragment_fromstring(html, create_parent="div").xpath(_TWEET_BLOCK)
    return found[0] if found else None


def _shows_another(block: Any, status_id: str, author: str) -> bool:
    """Whether the embed shows another tweet than ``status_id``, or signs it with another
    account than ``author``, or its words are a retweet written by hand: the words are not the
    author's own (a retweet, ADR-0034 point 14)."""
    paragraph = block.find("p")
    if paragraph is None or _RETWEET_BY_HAND.match(paragraph.text_content()):
        return True
    signed = _SIGNED.findall(paragraph.tail or "")
    links = block.findall("a")
    shown = parse_tweet(links[-1].get("href", "")) if links else None
    return (
        not signed
        or signed[-1].casefold() != author.casefold()
        or shown is None
        or shown.status_id != status_id
    )


def _tweet(status_id: str, answer: Answer) -> Tweet | TweetUnavailable | FetchFailure:
    # An error page that says 200 is no answer: tried again later.
    not_oembed = FetchFailure(FetchOutcome.TRANSIENT, "not_oembed")
    media_type = (answer.content_type_header or "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        return not_oembed
    try:
        data = json.loads(answer.body)
    except ValueError:  # UnicodeDecodeError too
        return not_oembed
    except RecursionError:  # nested deeper than the parser goes: no answer of oEmbed's shape
        return TweetUnavailable("no_embed")
    if not isinstance(data, dict):
        return TweetUnavailable("no_embed")
    html, author_url = data.get("html"), data.get("author_url")
    author = _AUTHOR_URL.fullmatch(author_url) if isinstance(author_url, str) else None
    block = _embed(html) if isinstance(html, str) else None
    if author is None or block is None or not isinstance(html, str):
        return TweetUnavailable("no_embed")
    paragraph = block.find("p")
    links = block.findall("a")
    return Tweet(
        status_id=status_id,
        author=author["handle"],
        html=html,
        day=_day(links[-1].text_content()) if links else None,
        language=paragraph.get("lang") if paragraph is not None else None,
        is_retweet=_shows_another(block, status_id, author["handle"]),
        answer=answer.body,
        read_at=answer.received_at,
    )


class XOembedReader:
    """Implements ``TweetReader`` through oEmbed."""

    def __init__(
        self,
        *,
        contact_url: str,
        timeout_s: float,
        max_bytes: int,
        resolver: Callable[[str], Awaitable[list[str]]],
        network_backend: httpcore.AsyncNetworkBackend,
        clock: Callable[[], datetime],
    ) -> None:
        self._client = GuardedClient(
            agent=user_agent(OEMBED_AGENT, contact_url),
            timeout_s=timeout_s,
            max_bytes=max_bytes,
            resolver=resolver,
            network_backend=network_backend,
            clock=clock,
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

    async def read(self, tweet_url: str) -> Tweet | TweetUnavailable | FetchFailure:
        address = parse_tweet(tweet_url)
        if address is None:
            raise ValueError("not the address of a tweet")
        # The address as X's documentation writes it, without what the address sent added (a
        # query, a fragment, a photo): nothing more reaches X.
        asked = f"https://twitter.com/{address.handle or 'i/web'}/status/{address.status_id}"
        answer = await self._client.get(OEMBED_ENDPOINT, {"url": asked, **_PARAMETERS})
        if isinstance(answer, FetchFailure):
            return answer
        if answer.status in _GONE:
            return TweetUnavailable("not_found")
        if answer.status in _HIDDEN:
            return TweetUnavailable("forbidden")
        if answer.status in _TRY_LATER:
            return FetchFailure(FetchOutcome.TRANSIENT, f"http_{answer.status}")
        if answer.status != _OK:
            return FetchFailure(FetchOutcome.REFUSED, "http_status")
        return _tweet(address.status_id, answer)


def x_oembed_reader(
    settings: Settings,
    *,
    resolver: Callable[[str], Awaitable[list[str]]] | None = None,
    network_backend: httpcore.AsyncNetworkBackend | None = None,
) -> XOembedReader:
    """The reader the settings describe, on the system's resolver and network (a test gives
    its own). The only place that reads its settings. Its deadline is a fetch's, and never more
    than the worker's time for its outside work (ADR-0034 point 1)."""
    return XOembedReader(
        contact_url=settings.contact_url,
        timeout_s=min(settings.fetch_timeout_s, settings.worker_work_timeout_s),
        max_bytes=OEMBED_MAX_BYTES,
        resolver=resolver or system_resolver,
        network_backend=network_backend or httpcore.AnyIOBackend(),
        clock=lambda: datetime.now(UTC),
    )
