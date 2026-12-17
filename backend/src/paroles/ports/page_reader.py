# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading what a fetched page says (roadmap S21, ADR-0034 point 2)."""

from typing import Protocol

from paroles.domain.quote_match import PageText


class PageReader(Protocol):
    @property
    def version(self) -> str:
        """The reader and its version, e.g. ``trafilatura/2.4.0``: stored with each outcome."""
        ...

    def read_page(self, html: str) -> PageText | None:
        """The article of a web page and everything a reader sees of it; None when the page
        could not be read in time. Never touches the network."""
        ...

    def read_tweet(self, html: str) -> PageText:
        """The text of a tweet, from the HTML of its embed. Never touches the network."""
        ...
