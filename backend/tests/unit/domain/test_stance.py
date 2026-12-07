# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance contract (roadmap S10, docs/02-tech-study.md §2.5): label, flags, confidence and
an evidence span that lies inside the passage. Synthetic text, fictional speakers only.
"""

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from paroles.domain.stance import Span, locate_evidence

PASSAGE = (
    "Je propose de repousser l'âge de départ à soixante-quatre ans. "
    "Je ne dis pas que ce sera facile, mais je propose de le faire."
)


# S10-T3
def test_evidence_is_located_with_its_offsets_in_the_passage() -> None:
    quote = "repousser l'âge de départ à soixante-quatre ans"

    span = locate_evidence(PASSAGE, quote)

    assert span == Span(start=PASSAGE.index(quote), end=PASSAGE.index(quote) + len(quote))
    assert PASSAGE[span.start : span.end] == quote


def test_a_quote_found_twice_gives_its_first_occurrence() -> None:
    span = locate_evidence(PASSAGE, "propose de")

    assert span == Span(start=3, end=13)


# S10-T4
VARIANTS = (
    "Attendez\u2026 Je le dis\u202f: l\u2019âge  de départ restera  à soixante-deux ans. Voilà."
)


@pytest.mark.parametrize(
    ("quote", "original"),
    [
        (
            "l'âge de départ restera à soixante-deux ans",
            "l\u2019âge  de départ restera  à soixante-deux ans",
        ),
        ("Je le dis : l'âge", "Je le dis\u202f: l\u2019âge"),
        ("je le dis", "Je le dis"),
        ("\u00ab l'âge de départ restera... \u00bb", "l\u2019âge  de départ restera"),
        ("Attendez... Je le dis", "Attendez\u2026 Je le dis"),
    ],
)
def test_evidence_is_located_across_spacing_apostrophe_and_ellipsis_variants(
    quote: str, original: str
) -> None:
    span = locate_evidence(VARIANTS, quote)

    assert span is not None
    assert VARIANTS[span.start : span.end] == original


_SPACE = re.compile(r"\s+")


def _fold(text: str) -> str:
    """An independent, simpler fold than the one under test: case, apostrophes, spaces."""
    return _SPACE.sub(" ", text.lower().replace("\u2019", "'")).strip()


_PIECES = st.sampled_from(
    ["l'", "l\u2019", "âge", "Départ", "ans", " ", "  ", "\u00a0", "\u202f", "\n"]
)


@given(
    st.lists(_PIECES, min_size=1, max_size=40).map("".join),
    st.integers(min_value=0),
    st.integers(min_value=0),
)
def test_a_located_span_reads_as_the_quote_in_the_original_text(
    passage: str, first: int, second: int
) -> None:
    start, end = sorted((first % (len(passage) + 1), second % (len(passage) + 1)))
    quote = passage[start:end].replace("\u2019", "'").replace("\u00a0", " ").upper()

    span = locate_evidence(passage, quote)

    if not _fold(quote):
        assert span is None
        return
    assert span is not None
    assert 0 <= span.start < span.end <= len(passage)
    assert _fold(passage[span.start : span.end]) == _fold(quote)


# S10-T5
@pytest.mark.parametrize(
    "quote",
    [
        "je propose de reculer l'âge de la retraite",  # a paraphrase, not the speaker's words
        "",
        "   ",
        "le gouvernement refuse tout recul",  # words of the context, not of the passage
    ],
)
def test_evidence_absent_empty_or_only_in_the_context_is_not_located(quote: str) -> None:
    assert locate_evidence(PASSAGE, quote) is None
