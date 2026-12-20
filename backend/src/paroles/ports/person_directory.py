# SPDX-License-Identifier: AGPL-3.0-or-later
"""Port to an external directory of public figures (Wikidata)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from paroles.domain.enums import DatePrecision

# Values of ``role`` for the two kinds of affiliation a directory returns.
ROLE_PARTY_MEMBER = "member"
ROLE_POSITION = "position"


@dataclass(frozen=True, slots=True)
class DirectoryAffiliation:
    """A party membership or a position held, as the directory states it."""

    org_wikidata_qid: str
    org_label: str
    role: str
    start_date: date | None = None
    end_date: date | None = None
    # A date always comes with its precision; a date of unknown precision is left out.
    start_precision: DatePrecision | None = None
    end_precision: DatePrecision | None = None


@dataclass(frozen=True, slots=True)
class DirectoryPerson:
    """What the directory knows about one person."""

    qid: str
    labels: Mapping[str, str] = field(default_factory=dict)  # language code -> name
    aliases: tuple[str, ...] = ()
    country_codes: tuple[str, ...] = ()  # ISO 3166-1 alpha-2
    affiliations: tuple[DirectoryAffiliation, ...] = ()
    # References of the person at the French National Assembly ("PA1234"); more than one
    # is ambiguous and must not be used.
    an_actor_refs: tuple[str, ...] = ()
    # The person's accounts on X by the directory (Wikidata P2002, without its @), never
    # checked: they attribute nothing until the maintainer checks them (ADR-0034 point 15).
    x_accounts: tuple[str, ...] = ()
    # An instance of "human" (Wikidata P31 Q5): only a human being is accepted as a proposed
    # person (S25, ADR-0036).
    is_human: bool = False


class PersonDirectory(Protocol):
    async def fetch(self, qids: Sequence[str]) -> Mapping[str, DirectoryPerson]:
        """Return the persons found, keyed by QID. A QID the directory lacks is left out.

        Raises:
            DirectoryError: If the directory cannot be read.
        """
        ...
