# SPDX-License-Identifier: AGPL-3.0-or-later
"""Segmentation of statements into passages (roadmap S06). Synthetic text only."""

from hypothesis import given, settings
from hypothesis import strategies as st

from paroles.domain.segmentation import (
    HARD_MAX_WORDS,
    MAX_WORDS,
    MIN_WORDS,
    passage_spans,
    word_count,
)


def sentence(words: int, *, last: str = ".") -> str:
    """A synthetic sentence of ``words`` words."""
    return " ".join(["Mot", *["mot"] * (words - 1)]) + last


def passages(text: str) -> list[str]:
    return [text[span.start : span.end] for span in passage_spans(text)]


# C1
def test_a_short_statement_is_one_passage() -> None:
    text = sentence(20)

    assert passages(text) == [text]


# C2
def test_sentences_are_grouped_into_passages_of_60_to_180_words() -> None:
    text = " ".join(sentence(40) for _ in range(10))

    assert [word_count(passage) for passage in passages(text)] == [160, 160, 80]


# C3
def test_passages_end_at_sentence_ends() -> None:
    text = " ".join(sentence(words) for words in (25, 70, 33, 90, 41, 12, 60, 55))

    for passage in passages(text):
        assert passage.startswith("Mot ")
        assert passage.endswith("mot.")


# C4
def test_a_sentence_over_180_words_is_cut_at_a_clause_mark() -> None:
    # 150 words: in French, ";" follows a space and counts as a word.
    first = " ".join(["Mot", *["mot"] * 58]) + " mot, " + " ".join(["mot"] * 88) + " mot ;"
    second = " ".join(["mot"] * 99) + " mot, " + " ".join(["mot"] * 49) + " mot."
    text = f"{first} {second}"

    assert passages(text) == [first, second]
    assert [word_count(passage) for passage in passages(text)] == [150, 150]


# C5
def test_a_text_without_punctuation_is_cut_between_words() -> None:
    text = " ".join(f"mot{index}" for index in range(1000))

    result = passages(text)

    assert len(result) == 6
    assert all(word_count(passage) <= MAX_WORDS for passage in result)
    assert " ".join(result) == text


# C6
def test_a_short_last_passage_joins_the_previous_one() -> None:
    text = f"{sentence(170)} {sentence(30)}"

    assert passages(text) == [text]


_TOKENS = st.sampled_from(
    [
        *["mot"] * 12,
        "Phrase",
        "M.",
        "art.",
        "etc.",
        "fin.",
        "Fin.",
        "Vrai\xa0?",
        "Non\xa0!",
        "suite…",
        "«\xa0Citation.\xa0»",
        "(note)",
        "–",
        "virgule,",
        "point-virgule\xa0;",
        "\n",
        "\n\n",
        " ",
        "\xa0",
    ]
)
_TEXTS = st.lists(_TOKENS, min_size=1, max_size=1500).map(" ".join)


# C7: acceptance criterion "100 % of the text of each statement".
@settings(max_examples=150, deadline=None)
@given(_TEXTS)
def test_passages_cover_the_text_exactly(text: str) -> None:
    spans = passage_spans(text)

    position = 0
    for span in spans:
        assert position <= span.start < span.end <= len(text)
        assert not text[position : span.start].strip()
        piece = text[span.start : span.end]
        assert piece == piece.strip()
        position = span.end
    assert not text[position:].strip()
    assert " ".join(text[span.start : span.end] for span in spans).split() == text.split()


# C8: acceptance criterion "no passage over 250 words".
@settings(max_examples=150, deadline=None)
@given(_TEXTS)
def test_no_passage_exceeds_250_words(text: str) -> None:
    counts = [word_count(passage) for passage in passages(text)]

    assert all(count <= HARD_MAX_WORDS for count in counts)
    # Only the last passage may stay short, when joining it would exceed the hard maximum.
    assert all(count >= MIN_WORDS for count in counts[:-1])
    if len(counts) > 1 and counts[-1] < MIN_WORDS:
        assert counts[-2] + counts[-1] > HARD_MAX_WORDS


# C9
@settings(max_examples=50, deadline=None)
@given(_TEXTS)
def test_segmentation_is_deterministic(text: str) -> None:
    assert passage_spans(text) == passage_spans(text)
