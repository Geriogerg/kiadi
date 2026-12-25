# SPDX-License-Identifier: AGPL-3.0-or-later
"""The entries of an import that wait for a moderator (S35b, ADR-0041). Invented words."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from paroles.domain.entities import Source, Statement
from paroles.domain.enums import (
    Attestation,
    DataLayer,
    DatePrecision,
    OriginKind,
    SourceKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.held_entries import (
    Asked,
    HeldFor,
    HeldKind,
    held_for,
    needs,
    same_entry,
    same_source,
)
from paroles.domain.ids import ContributionId, PersonId, SourceId, StatementId, uuid7

SOURCE = Source(
    id=SourceId(uuid7()),
    kind=SourceKind.PARLIAMENT_RECORD,
    canonical_url="https://exemple.example/compte-rendu/42",
    layer=DataLayer.CURATED,
    origin=OriginKind.BULK_IMPORT,
    title="Compte rendu n° 42",
)
PUBLIC = Statement(
    id=StatementId(uuid7()),
    source_id=SOURCE.id,
    person_id=PersonId(uuid7()),
    text="Ces mots sont inventés.",
    language="fr",
    layer=DataLayer.CURATED,
    verification_level=VerificationLevel.OFFICIAL,
    visibility=Visibility.PUBLIC,
    contribution_id=ContributionId(uuid7()),
)
WAITING = replace(
    PUBLIC,
    visibility=Visibility.HIDDEN_PENDING,
    verification_level=VerificationLevel.PENDING,
)


def payload(**provenance: str) -> dict[str, Any]:
    return {
        "text": "Ces mots sont inventés.",
        "language": "fr",
        "source": {"url": "https://exemple.example/compte-rendu/42"},
        "provenance": {"adapter": "exemple", "source_record_id": "1", **provenance},
    }


@pytest.mark.parametrize("reading", ["retrieved_at", "adapter_version"])
def test_when_an_entry_was_read_is_not_what_it_says(reading: str) -> None:
    assert same_entry(payload(**{reading: "1"}), payload(**{reading: "2"}))


@pytest.mark.parametrize(
    "other", [payload(source_record_id="2"), payload() | {"text": "D’autres mots."}]
)
def test_other_words_or_another_record_are_another_entry(other: dict[str, Any]) -> None:
    assert not same_entry(payload(), other)


def test_two_entries_say_the_same_of_their_source_whatever_their_words() -> None:
    assert same_source(payload(), payload(source_record_id="2") | {"text": "D’autres mots."})
    assert not same_source(payload(), payload() | {"source": {"url": "https://autre.example/"}})
    assert not same_source(payload(), payload() | {"language": "en"})


@pytest.mark.parametrize(
    ("now", "asked", "kind", "changed"),
    [
        (WAITING, {}, HeldKind.NEW_STATEMENT, ()),
        # The words a statement never public had before are no one's business.
        (WAITING, {"text": "D’autres mots."}, HeldKind.NEW_STATEMENT, ()),
        (PUBLIC, {"text": "D’autres mots."}, HeldKind.CORRECTION, ("text",)),
        (
            PUBLIC,
            {
                "spoken_at": datetime(2026, 1, 1, tzinfo=UTC),
                "spoken_at_precision": DatePrecision.YEAR,
                "start_ms": 1000,
                "end_ms": 2000,
            },
            HeldKind.CORRECTION,
            ("spoken_at", "moment"),
        ),
        (PUBLIC, {"person_id": PersonId(uuid7())}, HeldKind.CORRECTION, ("person",)),
        (PUBLIC, {"source_record_id": "2"}, HeldKind.CORRECTION, ("record",)),
        (PUBLIC, {}, HeldKind.SOURCE_CHANGE, ()),
    ],
)
def test_an_item_is_a_new_statement_a_correction_or_a_change_of_its_source(
    now: Statement, asked: dict[str, Any], kind: HeldKind, changed: tuple[str, ...]
) -> None:
    item = Asked(now, replace(now, **asked), SOURCE, SOURCE)

    assert (item.kind, item.changed) == (kind, changed)


def test_what_changes_of_the_source_is_said_field_by_field() -> None:
    renamed = replace(SOURCE, title="Autre titre", license="CC-BY-4.0")

    assert Asked(WAITING, WAITING, SOURCE, renamed).changed == ("source_title", "source_licence")
    item = Asked(PUBLIC, PUBLIC, SOURCE, replace(SOURCE, canonical_url="https://autre.example/1"))
    assert (item.kind, item.changed) == (HeldKind.SOURCE_CHANGE, ("source_url",))


def test_words_are_attested_and_a_change_of_the_source_alone_is_not() -> None:
    both = frozenset(Attestation)

    assert needs(HeldKind.NEW_STATEMENT) == needs(HeldKind.CORRECTION) == both
    assert needs(HeldKind.SOURCE_CHANGE) == frozenset()


def test_the_reason_an_entry_waits_is_a_fixed_word() -> None:
    refused = replace(WAITING, verification_level=VerificationLevel.REJECTED)

    assert held_for(refused, publisher_known=True) is HeldFor.REFUSED_BEFORE
    assert held_for(WAITING, publisher_known=False) is HeldFor.PUBLISHER_UNKNOWN
    assert held_for(PUBLIC, publisher_known=True) is HeldFor.PUBLISHER_NOT_OFFICIAL
