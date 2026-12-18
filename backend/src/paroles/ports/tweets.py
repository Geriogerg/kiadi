# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading a tweet (roadmap S21, ADR-0030, ADR-0034 point 14): only through oEmbed, never as a
page of X."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from paroles.ports.fetch import FetchFailure


@dataclass(frozen=True, slots=True)
class Tweet:
    """A tweet as oEmbed answered for it.

    ``author`` is the handle of its author as X writes it (without its @: compare it casefolded),
    never the one written in the address sent; ``html`` is the embed of the tweet, whose words a
    ``PageReader`` reads (``read_tweet``); ``day`` is the day written under it, in a time zone the
    answer does not say (None when it is written in another way); ``language`` the language X
    gives its words; ``is_retweet`` says that the words are another account's (the answer shows
    another tweet, or another signature, or a retweet written by hand); ``answer`` holds the bytes
    received, the copy of the check; ``read_at`` is when (aware, UTC).
    """

    status_id: str
    author: str
    html: str
    day: date | None
    language: str | None
    is_retweet: bool
    answer: bytes
    read_at: datetime


@dataclass(frozen=True, slots=True)
class TweetUnavailable:
    """X shows no tweet at this address: ``code`` is ``not_found`` (404, 410: unknown or
    deleted), ``forbidden`` (401, 403: protected, or its account suspended) or ``no_embed`` (an
    answer without the embed of a tweet and its author). For ``no_embed``, ``answer`` holds the
    bytes received, the evidence a moderator reads, and ``read_at`` when (aware, UTC); None
    otherwise."""

    code: str
    answer: bytes | None = None
    read_at: datetime | None = None


class TweetReader(Protocol):
    async def read(self, tweet_url: str) -> Tweet | TweetUnavailable | FetchFailure:
        """The tweet at ``tweet_url`` (an address of a tweet), or why X shows none, or why it
        could not be asked: a ``FetchFailure``, transient (a busy or broken answer, a timeout)
        or refused (an address the transport refuses). Never raises for what X answers.

        Raises:
            ValueError: If ``tweet_url`` is not the address of a tweet.
        """
        ...
