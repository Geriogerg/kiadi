# SPDX-License-Identifier: AGPL-3.0-or-later
"""What changed between two versions of a statement (roadmap S13). Synthetic text."""

from itertools import pairwise
from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from paroles.domain.revisions import DiffOp, DiffRun, FieldChange, statement_changes, word_diff

_WORDS = st.lists(st.sampled_from(["je", "soutiens", "refuse", "ce", "projet", "\n", "  "]))
_TEXTS = _WORDS.map(" ".join)


def snapshot(**changed: Any) -> dict[str, Any]:
    """A statement as its revision stores it (``adapters/db/revisions.py``)."""
    return {
        "id": "01a25a38-a655-7211-97c1-62b17e733d8d",
        "source_id": "01a25a38-a655-7211-97c1-000000000001",
        "person_id": "01a25a38-a655-7211-97c1-000000000002",
        "contribution_id": "01a25a38-a655-7211-97c1-000000000003",
        "contributor_id": None,
        "text": "Je soutiens ce projet.",
        "language": "fr",
        "layer": "curated",
        "verification_level": "official",
        "visibility": "public",
        "char_start": None,
        "char_end": None,
        "start_ms": 1000,
        "end_ms": None,
        "spoken_at": "2026-01-01T00:00:00+00:00",
        "spoken_at_precision": "year",
        "is_direct_quote": True,
        "attribution_confidence": None,
        "current_revision": 1,
        "source_record_id": "p12",
    } | changed


def test_a_word_diff_marks_inserted_and_deleted_words() -> None:
    assert word_diff("Je soutiens ce projet.", "Je refuse ce projet.") == (
        DiffRun(DiffOp.EQUAL, "Je "),
        DiffRun(DiffOp.DELETE, "soutiens"),
        DiffRun(DiffOp.INSERT, "refuse"),
        DiffRun(DiffOp.EQUAL, " ce projet."),
    )


@given(old=_TEXTS, new=_TEXTS)
def test_the_diff_rebuilds_both_texts(old: str, new: str) -> None:
    runs = word_diff(old, new)

    assert "".join(run.text for run in runs if run.op is not DiffOp.INSERT) == old
    assert "".join(run.text for run in runs if run.op is not DiffOp.DELETE) == new
    assert all(run.text for run in runs)
    assert all(a.op is not b.op for a, b in pairwise(runs))


def test_identical_texts_have_no_change() -> None:
    assert word_diff("Je soutiens ce projet.", "Je soutiens ce projet.") == (
        DiffRun(DiffOp.EQUAL, "Je soutiens ce projet."),
    )

    changes = statement_changes(snapshot(), snapshot(current_revision=2))

    assert (changes.text, changes.fields, changes.technical) == (None, (), False)


def test_changes_between_snapshots_name_only_public_fields() -> None:
    changes = statement_changes(
        snapshot(),
        snapshot(
            text="Je refuse ce projet.",
            verification_level="human_verified",
            language="en",
            start_ms=2000,
            person_id="01a25a38-a655-7211-97c1-000000000009",
        ),
    )

    assert changes.text == word_diff("Je soutiens ce projet.", "Je refuse ce projet.")
    assert changes.fields == (
        FieldChange("verification_level", "official", "human_verified"),
        FieldChange("language", "fr", "en"),
    )
    assert changes.technical

    only_internal = statement_changes(snapshot(), snapshot(start_ms=2000, current_revision=2))

    assert (only_internal.text, only_internal.fields, only_internal.technical) == (None, (), True)


def test_a_date_change_keeps_its_precision() -> None:
    to_month = statement_changes(
        snapshot(), snapshot(spoken_at="2026-11-01T00:00:00+00:00", spoken_at_precision="month")
    )
    to_unknown = statement_changes(snapshot(), snapshot(spoken_at=None, spoken_at_precision=None))
    same_day_stated = statement_changes(snapshot(), snapshot(spoken_at_precision="day"))

    assert to_month.fields == (FieldChange("spoken_date", "2026", "2026-11"),)
    assert to_unknown.fields == (FieldChange("spoken_date", "2026", None),)
    assert same_day_stated.fields == (FieldChange("spoken_date", "2026", "2026-01-01"),)
    assert not to_month.technical


# Content that was not public stays so (CLAUDE.md, principle 4): its words must not come back
# through the difference with a later, public version.
def test_a_change_from_or_to_a_version_that_was_not_public_is_withheld() -> None:
    hidden = snapshot(visibility="hidden_pending", text="Des mots jamais publiés.")
    pairs = [
        (hidden, snapshot()),
        (snapshot(), hidden),
        (hidden, hidden | {"text": "D'autres mots.", "verification_level": "rejected"}),
    ]

    for old, new in pairs:
        changes = statement_changes(old, new)

        assert changes.withheld
        assert (changes.text, changes.fields, changes.technical) == (None, (), False)
    assert not statement_changes(snapshot(), snapshot(text="Je refuse ce projet.")).withheld


# Migration 0008 added the precision of the date (a day, for what existed) and the record
# identifier to the statements, not to the snapshots already stored.
def test_a_snapshot_older_than_a_field_shows_no_false_change() -> None:
    dated = snapshot(spoken_at="2026-11-26T00:00:00+00:00", spoken_at_precision="day")
    legacy = {
        key: value
        for key, value in dated.items()
        if key not in {"spoken_at_precision", "source_record_id"}
    }

    changes = statement_changes(legacy, dated | {"current_revision": 2})

    assert (changes.text, changes.fields, changes.technical) == (None, (), False)
