# SPDX-License-Identifier: AGPL-3.0-or-later
"""Segmentation of statements into passages (roadmap S06). Synthetic text only."""

import json
import statistics
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from paroles.domain.entities import Statement
from paroles.domain.enums import DataLayer, DatePrecision, VerificationLevel, Visibility
from paroles.domain.ids import ContributionId, PersonId, SourceId, StatementId, UserId, uuid7
from paroles.domain.segmentation import (
    HARD_MAX_WORDS,
    MAX_WORDS,
    MIN_WORDS,
    SEGMENTER_VERSION,
    carry_ids,
    passage_spans,
    segment_statement,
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


def statement(text: str) -> Statement:
    return Statement(
        id=StatementId(uuid7()),
        source_id=SourceId(uuid7()),
        person_id=PersonId(uuid7()),
        text=text,
        language="fr",
        layer=DataLayer.COMMUNITY,
        verification_level=VerificationLevel.AUTO_VERIFIED,
        visibility=Visibility.HIDDEN_PENDING,
        contribution_id=ContributionId(uuid7()),
        contributor_id=UserId(uuid7()),
        start_ms=1_234_000,
        end_ms=1_301_500,
        spoken_at=datetime(2026, 11, 26, tzinfo=UTC),
        spoken_at_precision=DatePrecision.DAY,
    )


# D1
def test_passages_copy_the_statement_fields() -> None:
    said = statement("  " + " ".join(sentence(40) for _ in range(10)))

    result = segment_statement(said)

    assert [passage.text for passage in result] == passages(said.text)
    for passage in result:
        assert said.text[passage.char_start : passage.char_end] == passage.text
        assert passage.statement_id == said.id
        assert passage.person_id == said.person_id
        assert passage.language == said.language
        assert passage.layer == said.layer
        assert passage.verification_level == said.verification_level
        assert passage.visibility == said.visibility
        assert passage.spoken_at == said.spoken_at
        # The whole statement's time span until word timestamps exist (S05).
        assert (passage.start_ms, passage.end_ms) == (said.start_ms, said.end_ms)
        assert passage.segmenter_version == SEGMENTER_VERSION


# D2
def test_passages_are_chained_by_ordinal() -> None:
    result = segment_statement(statement(" ".join(sentence(40) for _ in range(10))))

    assert [passage.ordinal for passage in result] == [0, 1, 2]
    assert [passage.prev_passage_id for passage in result] == [None, result[0].id, result[1].id]
    assert [passage.next_passage_id for passage in result] == [result[1].id, result[2].id, None]
    assert len({passage.id for passage in result}) == 3


# R13: the gold labels of the evaluation set and the vectors refer to the IDs of passages.
def test_a_new_cut_takes_the_ids_of_the_passages_whose_text_it_keeps() -> None:
    said = statement(" ".join(f"Phrase {n} " + sentence(38) for n in range(1, 13)))
    old = segment_statement(said)
    corrected = replace(said, text=said.text.replace("Phrase 6 Mot", "Phrase 6 Mots"))
    new = segment_statement(corrected)

    carried = carry_ids(old, new)

    assert [p.id for p in carried] == [old[0].id, new[1].id, old[2].id]
    assert [p.prev_passage_id for p in carried] == [None, old[0].id, new[1].id]
    assert [p.next_passage_id for p in carried] == [new[1].id, old[2].id, None]
    assert [(p.text, p.char_start, p.char_end) for p in carried] == [
        (p.text, p.char_start, p.char_end) for p in new
    ]
    assert carried[2].char_start != old[2].char_start


def test_a_text_repeated_in_the_old_cut_gives_its_id_once() -> None:
    old = segment_statement(statement(" ".join(sentence(40) for _ in range(8))))
    new = segment_statement(statement(" ".join(sentence(40) for _ in range(4))))

    assert [p.text for p in old] == [new[0].text] * 2
    assert [p.id for p in carry_ids(old, new)] == [old[0].id]


SEED = Path(__file__).resolve().parents[4] / "data" / "seed" / "an-17.jsonl"


# I. Both acceptance criteria on every statement of the real seed set (local, not in git).
@pytest.mark.slow
@pytest.mark.skipif(not SEED.exists(), reason="seed set data/seed/an-17.jsonl not built")
def test_the_real_seed_set_is_covered_and_no_passage_exceeds_250_words() -> None:
    counts: list[int] = []
    with SEED.open(encoding="utf-8") as lines:
        texts = [json.loads(line)["text"] for line in lines]
    for said in texts:
        spans = passage_spans(said)
        pieces = [said[span.start : span.end] for span in spans]
        assert " ".join(pieces).split() == said.split()
        counts.extend(word_count(piece) for piece in pieces)

    assert max(counts) <= HARD_MAX_WORDS
    print(  # noqa: T201 (evidence for the step summary, shown with -s)
        f"{len(counts)} passages, mean {statistics.mean(counts):.0f} words, "
        f"median {statistics.median(counts):.0f}, max {max(counts)}, "
        f"under {MIN_WORDS}: {sum(count < MIN_WORDS for count in counts)}"
    )
