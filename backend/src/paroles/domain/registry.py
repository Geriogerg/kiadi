# SPDX-License-Identifier: AGPL-3.0-or-later
"""Entries of the curated registry (``data/registry/*.yaml``) and the coverage balance rule.

The registry says who and which publishers the bulk imports cover. ``family`` is a coverage
bucket used to keep the list balanced; it is never shown as a description of a person.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

from paroles.domain.enums import DatePrecision, PersonKind, PublisherKind, TrustTier


class PoliticalFamily(StrEnum):
    RADICAL_LEFT = "radical_left"
    LEFT_GREEN = "left_green"
    CENTER = "center"
    RIGHT = "right"
    FAR_RIGHT = "far_right"
    NON_PARTISAN = "non_partisan"


# The minimum per family applies to the partisan families. Non-partisan profiles are a few
# extra entries (docs/01-hypotheses.md), with no minimum.
BALANCED_FAMILIES: tuple[PoliticalFamily, ...] = tuple(
    family for family in PoliticalFamily if family is not PoliticalFamily.NON_PARTISAN
)

Text = Annotated[str, StringConstraints(min_length=1)]
# A Wikidata item ID never has a leading zero, which also refuses the template's Q00000.
Qid = Annotated[str, StringConstraints(pattern=r"^Q[1-9]\d*$")]
CountryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
_LABEL = r"[a-z0-9]([a-z0-9-]*[a-z0-9])?"
DomainName = Annotated[str, StringConstraints(pattern=rf"^{_LABEL}(\.{_LABEL})+$")]


class _Entry(BaseModel):
    # Unknown keys are refused: a typo in a field name must not be silently ignored.
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


class AffiliationOverride(_Entry):
    """A dated affiliation written by hand when Wikidata lacks it."""

    org_label: Text
    org_wikidata_qid: Qid | None = None
    role: Text | None = None
    start_date: date | None = None
    end_date: date | None = None
    # A date is written in full in the file; say `year` or `month` when only that much is known
    # (the rest of the date is then ignored). Without it, the date is taken as an exact day.
    start_precision: DatePrecision | None = None
    end_precision: DatePrecision | None = None

    @model_validator(mode="after")
    def _dates_in_order(self) -> Self:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date is before start_date")
        return self

    @model_validator(mode="after")
    def _precision_needs_a_date(self) -> Self:
        if self.start_precision and not self.start_date:
            raise ValueError("start_precision is set without start_date")
        if self.end_precision and not self.end_date:
            raise ValueError("end_precision is set without end_date")
        return self


class PersonOverrides(_Entry):
    """Manual complements to what Wikidata provides."""

    # Other names of the person, checked by a maintainer: the only aliases that automatic
    # speaker attribution may use. Wikidata's own aliases are kept apart, for search.
    match_aliases: tuple[Text, ...] = ()
    affiliations: tuple[AffiliationOverride, ...] = ()


class RegistryPerson(_Entry):
    qid: Qid
    display_name: Text
    family: PoliticalFamily
    in_mvp_scope: StrictBool
    kind: PersonKind = PersonKind.POLITICIAN
    country_codes: tuple[CountryCode, ...] = Field(default=("FR",), min_length=1)
    overrides: PersonOverrides = PersonOverrides()


class RegistryPublisher(_Entry):
    domain: DomainName
    name: Text
    kind: PublisherKind
    trust_tier: TrustTier
    allowlisted_for_av: StrictBool = False
    license: Text | None = None


@dataclass(frozen=True, slots=True)
class FamilyShortfall:
    """A family with fewer persons in scope than the minimum."""

    family: PoliticalFamily
    count: int
    minimum: int


def family_counts(persons: Iterable[RegistryPerson]) -> dict[PoliticalFamily, int]:
    """Number of persons in MVP scope for every family, including the empty ones."""
    counts = dict.fromkeys(PoliticalFamily, 0)
    for person in persons:
        if person.in_mvp_scope:
            counts[person.family] += 1
    return counts


def balance_shortfalls(
    persons: Iterable[RegistryPerson], minimum: int
) -> tuple[FamilyShortfall, ...]:
    """Partisan families that have fewer than ``minimum`` persons in MVP scope."""
    counts = family_counts(persons)
    return tuple(
        FamilyShortfall(family=family, count=counts[family], minimum=minimum)
        for family in BALANCED_FAMILIES
        if counts[family] < minimum
    )
