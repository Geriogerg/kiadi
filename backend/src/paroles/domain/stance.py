# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance of one passage towards a user's hypothesis (roadmap S10, docs/02-tech-study.md §2.5).

A label is about the relation between THIS passage and the hypothesis, never about the person.
The evidence is a span of the passage itself: what is shown is always the speaker's own words.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Span:
    """Character offsets ``[start, end)`` in the passage."""

    start: int
    end: int


# Typographic variants an LLM may not copy as they are: apostrophes, quotes, the ellipsis.
_FOLDS = {
    **dict.fromkeys("\u2019\u2018\u201b\u02bc`", "'"),
    **dict.fromkeys("\u00ab\u00bb\u201c\u201d\u201e\u201f", '"'),
    "\u2026": "...",
}


def _fold(text: str) -> tuple[str, list[int]]:
    """``text`` folded for matching, and the index in ``text`` of each folded character.

    Case is ignored, a run of spaces of any kind (no-break and narrow no-break spaces, line
    breaks) counts as one space, and the variants of :data:`_FOLDS` count as their plain form.
    """
    folded: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(text):
        if char.isspace():
            if folded and folded[-1] == " ":
                continue
            replacement = " "
        else:
            lower = char.lower()
            replacement = _FOLDS.get(char, lower if len(lower) == 1 else char)
        folded.extend(replacement)
        origin.extend([index] * len(replacement))
    return "".join(folded), origin


def _clean_quote(quote: str) -> str:
    """The folded quote without what an LLM adds around an excerpt: quotes and ellipses."""
    cleaned = _fold(quote)[0].strip(' "')
    while cleaned.startswith("..."):
        cleaned = cleaned[3:].strip(' "')
    while cleaned.endswith("..."):
        cleaned = cleaned[:-3].strip(' "')
    return cleaned


def locate_evidence(passage: str, quote: str) -> Span | None:
    """Where ``quote`` lies in ``passage`` (its first occurrence), or None if it does not.

    The match tolerates the typographic variants of :func:`_fold`, but the span is given in the
    passage's own characters: what is shown is always the original text, never the quote.
    """
    wanted = _clean_quote(quote)
    if not wanted:
        return None
    folded, origin = _fold(passage)
    at = folded.find(wanted)
    if at < 0:
        return None
    return Span(start=origin[at], end=origin[at + len(wanted) - 1] + 1)
