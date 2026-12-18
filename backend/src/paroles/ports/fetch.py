# SPDX-License-Identifier: AGPL-3.0-or-later
"""Downloading the page of a source (roadmap S21, ADR-0034 points 3 and 16)."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

# The refusal of an address of X, at any hop (ADR-0030, ADR-0034 point 13): never read as a page.
X_ADDRESS = "x_address"


class FetchOutcome(StrEnum):
    """Why a page was not fetched, which says what comes next (ADR-0034 point 3)."""

    NOT_FOUND = "not_found"  # 404 or 410: the page is gone
    REFUSED = "refused"  # never retried: an error of the check
    TRANSIENT = "transient"  # retried later


@dataclass(frozen=True, slots=True)
class FetchedPage:
    """A page as it was received.

    ``content_type`` is the media type, in lower case, without its parameters; ``text`` is the
    body decoded as a browser decodes it (a byte order mark, else the header's charset, else
    the page's own ``<meta>``, else UTF-8; a label read as the WHATWG Encoding Standard reads
    it, an undecodable byte replaced); ``body`` holds the bytes once their content encoding
    (gzip) is undone, never more than the fetcher's cap. ``content_type_header`` is the
    Content-Type header as it was received, its parameters (the charset) included: a copy kept
    of ``body`` is decoded again as it was here (S25).
    """

    final_url: str
    status: int
    content_type: str
    text: str
    body: bytes
    fetched_at: datetime  # aware, UTC
    content_type_header: str | None = None


@dataclass(frozen=True, slots=True)
class FetchFailure:
    """A page that could not be fetched: ``code`` is a fixed word (``private_address``,
    ``robots_disallow``, ``http_503``…), never the text of an exception nor the address."""

    outcome: FetchOutcome
    code: str


class PageFetcher(Protocol):
    async def fetch(self, url: str) -> FetchedPage | FetchFailure:
        """Download ``url`` within the fetcher's checks and limits; never raises for what a
        site does (an address, a status, a size, a delay), only returns a failure."""
        ...
