# SPDX-License-Identifier: AGPL-3.0-or-later
"""The profile of a person (roadmap S14): excerpts, the cursor of the timeline, the order of
themes. Invented sentences, said by nobody."""

from datetime import UTC, datetime

import pytest

from paroles.domain.enums import DatePrecision
from paroles.domain.errors import InvalidCursorError
from paroles.domain.ids import StatementId, uuid7
from paroles.domain.profile import (
    SpokenDate,
    TimelineCursor,
    TopicCount,
    excerpt_of,
    most_present_first,
)

TEXT = "La première phrase parle du budget. La seconde parle des écoles de la commune."


def test_a_short_statement_is_its_own_excerpt() -> None:
    excerpt = excerpt_of(TEXT)

    assert (excerpt.text, excerpt.cut_before, excerpt.cut_after) == (TEXT, False, False)


def test_an_excerpt_is_cut_between_two_words_and_says_so() -> None:
    excerpt = excerpt_of(TEXT, limit=30)

    assert excerpt.text == "La première phrase parle du"
    assert TEXT.startswith(excerpt.text)
    assert (excerpt.cut_before, excerpt.cut_after) == (False, True)


def test_the_excerpt_of_a_passage_says_what_lies_around_it() -> None:
    start = TEXT.index("La seconde")

    last = excerpt_of(TEXT, start=start, end=len(TEXT))
    first = excerpt_of(TEXT, start=0, end=start - 1)

    assert (last.text, last.cut_before, last.cut_after) == (TEXT[start:], True, False)
    assert (first.text, first.cut_before, first.cut_after) == (TEXT[: start - 1], False, True)


def test_a_cursor_round_trips_and_refuses_anything_else() -> None:
    dated = TimelineCursor(datetime(2026, 3, 10, 12, tzinfo=UTC), StatementId(uuid7()))
    undated = TimelineCursor(None, StatementId(uuid7()))

    assert TimelineCursor.decode(dated.encode()) == dated
    assert TimelineCursor.decode(undated.encode()) == undated
    assert dated.encode().isascii()
    assert "=" not in dated.encode()
    for garbage in ("", "abc", "é", "e30", dated.encode()[:-4], "A" * 500):
        with pytest.raises(InvalidCursorError):
            TimelineCursor.decode(garbage)


def test_a_date_shows_only_its_known_parts() -> None:
    day = datetime(2024, 1, 1, tzinfo=UTC)

    assert SpokenDate(day, DatePrecision.YEAR).display() == "2024"
    assert SpokenDate(day, DatePrecision.DAY).display() == "2024-01-01"


def test_themes_are_listed_by_count_then_by_label_whatever_the_accents() -> None:
    counts = [
        TopicCount("energie", "Énergie", None, 1),
        TopicCount("sante", "Santé", None, 2),
        TopicCount("banques", "Banques", None, 1),
        TopicCount("ecole", "École", None, 1),
        TopicCount("retraites", "Retraites", None, 2),
    ]

    ordered = most_present_first(counts)

    assert [item.slug for item in ordered] == ["retraites", "sante", "banques", "ecole", "energie"]
