# SPDX-License-Identifier: AGPL-3.0-or-later
"""The entries of an import that wait for a moderator (roadmap S35b, ADR-0041). Pure, no I/O."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from paroles.domain.entities import Source, Statement
from paroles.domain.enums import Attestation, VerificationLevel, Visibility
from paroles.domain.ids import ContributionId, SourceId, StatementId

# When an entry was read and by which version of its adapter: not what it says.
_READING = frozenset({"retrieved_at", "adapter_version"})


@dataclass(frozen=True, slots=True)
class HeldEntry:
    """An item of an import that waits for a moderator: its contribution, and the statement it
    would publish or correct, with its source."""

    contribution_id: ContributionId
    statement_id: StatementId
    source_id: SourceId


def _said(payload: Mapping[str, Any]) -> dict[str, Any]:
    provenance = {k: v for k, v in payload["provenance"].items() if k not in _READING}
    return {**payload, "provenance": provenance}


def same_entry(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two stored entries say the same, whenever each was read."""
    return _said(one) == _said(other)


def same_source(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two stored entries say the same of their source."""
    return bool(one["source"] == other["source"] and one["language"] == other["language"])


class HeldKind(StrEnum):
    """What an approval of the item does."""

    NEW_STATEMENT = "new_statement"  # its statement was never public
    CORRECTION = "correction"
    SOURCE_CHANGE = "source_change"  # the statement stays as it is


class HeldFor(StrEnum):
    """Why the item waits, in a fixed word."""

    REFUSED_BEFORE = "refused_before"  # other words of a statement a moderator refused
    PUBLISHER_UNKNOWN = "publisher_unknown"
    PUBLISHER_NOT_OFFICIAL = "publisher_not_official"


class HeldRefusal(StrEnum):
    """Why the item cannot be approved, in a fixed word."""

    REMOVED_LEGAL = "removed_legal"
    PERSON_NOT_ACTIVE = "person_not_active"


class Compared(StrEnum):
    """What a moderator compares, before and after."""

    PERSON = "person"
    TEXT = "text"
    LANGUAGE = "language"
    SPOKEN_AT = "spoken_at"
    MOMENT = "moment"
    RECORD = "record"
    SOURCE_TITLE = "source_title"
    SOURCE_URL = "source_url"
    SOURCE_PUBLISHED_AT = "source_published_at"
    SOURCE_PUBLISHER = "source_publisher"
    SOURCE_LICENCE = "source_licence"
    SOURCE_RECORD = "source_record"


# The fields that say each.
_STATEMENT_FIELDS: Mapping[Compared, tuple[str, ...]] = {
    Compared.PERSON: ("person_id",),
    Compared.TEXT: ("text",),
    Compared.LANGUAGE: ("language",),
    Compared.SPOKEN_AT: ("spoken_at", "spoken_at_precision"),
    Compared.MOMENT: ("start_ms", "end_ms"),
    Compared.RECORD: ("source_record_id", "char_start", "char_end"),
}
_SOURCE_FIELDS: Mapping[Compared, tuple[str, ...]] = {
    Compared.SOURCE_TITLE: ("title",),
    Compared.SOURCE_URL: ("canonical_url",),
    Compared.SOURCE_PUBLISHED_AT: ("published_at", "published_at_precision"),
    Compared.SOURCE_PUBLISHER: ("publisher_id",),
    Compared.SOURCE_LICENCE: ("license",),
    Compared.SOURCE_RECORD: ("kind", "external_id", "language"),
}


def _differ(
    before: object, after: object, fields: Mapping[Compared, tuple[str, ...]]
) -> list[Compared]:
    return [
        name
        for name, attributes in fields.items()
        if any(getattr(before, each) != getattr(after, each) for each in attributes)
    ]


@dataclass(frozen=True, slots=True)
class Asked:
    """What an item asks: its statement and its source as they are, and as its entry says."""

    statement: Statement
    wanted: Statement
    source: Source
    wanted_source: Source

    @property
    def kind(self) -> HeldKind:
        if self.statement.visibility is Visibility.HIDDEN_PENDING:
            return HeldKind.NEW_STATEMENT
        if self.wanted == self.statement:
            return HeldKind.SOURCE_CHANGE
        return HeldKind.CORRECTION

    @property
    def changed(self) -> tuple[Compared, ...]:
        """What an approval changes of what the site holds. Of a statement never public, only
        what changes of its source, which others may share."""
        source = _differ(self.source, self.wanted_source, _SOURCE_FIELDS)
        if self.kind is HeldKind.NEW_STATEMENT:
            return tuple(source)
        return (*_differ(self.statement, self.wanted, _STATEMENT_FIELDS), *source)


def needs(kind: HeldKind) -> frozenset[Attestation]:
    """What a moderator attests to approve: that they read the words at their source, and that
    they are the person's; nothing for a source, whose words were already decided."""
    return frozenset() if kind is HeldKind.SOURCE_CHANGE else frozenset(Attestation)


def held_for(statement: Statement, *, publisher_known: bool) -> HeldFor:
    if statement.verification_level is VerificationLevel.REJECTED:
        return HeldFor.REFUSED_BEFORE
    return HeldFor.PUBLISHER_NOT_OFFICIAL if publisher_known else HeldFor.PUBLISHER_UNKNOWN
