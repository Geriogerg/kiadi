# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a tweet is in the HTML oEmbed answers (roadmap S21, ADR-0034 point 14): the first
``blockquote.twitter-tweet``, and its words in the first paragraph directly under it. The
oEmbed reader checks whose words they are, and the page reader reads them, from this one place:
the two never look at different paragraphs."""

from typing import Any

from lxml import html as lxml_html

_TWEET_BLOCK = (
    ".//blockquote[contains(concat(' ', normalize-space(@class), ' '), ' twitter-tweet ')]"
)


def tweet_block(html: str) -> Any:
    """The blockquote of the tweet in ``html``; None when there is none."""
    found = lxml_html.fragment_fromstring(html, create_parent="div").xpath(_TWEET_BLOCK)
    return found[0] if found else None


def tweet_paragraph(block: Any) -> Any:
    """The paragraph of the tweet's words in ``block``: its first ``<p>`` child; None if none."""
    return block.find("p")
