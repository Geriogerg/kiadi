# SPDX-License-Identifier: AGPL-3.0-or-later
"""Find a person by name, and read their card (roadmap R04).

A card holds the display name only: a search alias helps find a person and is never shown as a
name. Dates show only their known parts (``2016``, ``2016-04`` or ``2016-04-01``).
"""

from datetime import date
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from paroles.api.deps import get_find_persons, no_index
from paroles.api.errors import problem_responses
from paroles.application.find_persons import FindPersons
from paroles.domain.entities import Person, PersonAffiliation
from paroles.domain.hypothesis import has_hidden_characters
from paroles.domain.ids import PersonId
from paroles.ports.person_directory import ROLE_PARTY_MEMBER

router = APIRouter(prefix="/v1/persons", tags=["persons"], dependencies=[Depends(no_index)])

QUERY_MIN_CHARS = 2
QUERY_MAX_CHARS = 100


class AffiliationOut(BaseModel):
    label: str
    wikidata_qid: str | None
    role: str | None  # "member" of a party, or a "position" held
    start: str | None  # only the known parts: 2016, 2016-04 or 2016-04-01
    end: str | None


class PersonCardOut(BaseModel):
    id: UUID
    display_name: str
    wikidata_qid: str | None
    party: AffiliationOut | None  # the current party, if one is stored


class PersonDetailOut(PersonCardOut):
    affiliations: list[AffiliationOut]  # parties and positions, past ones included


class PersonListOut(BaseModel):
    persons: list[PersonCardOut]


def _affiliation(item: PersonAffiliation) -> AffiliationOut:
    return AffiliationOut(
        label=item.org_label,
        wikidata_qid=item.org_wikidata_qid,
        role=item.role,
        start=item.start_display(),
        end=item.end_display(),
    )


def _party(person: Person) -> PersonAffiliation | None:
    """The party the person belongs to now: a membership without end, the latest one."""
    current = [
        item
        for item in person.affiliations
        if item.role == ROLE_PARTY_MEMBER and item.end_date is None
    ]
    return max(current, key=lambda item: item.start_date or date.min, default=None)


def _card(person: Person) -> PersonCardOut:
    party = _party(person)
    return PersonCardOut(
        id=person.id,
        display_name=person.display_name,
        wikidata_qid=person.wikidata_qid,
        party=None if party is None else _affiliation(party),
    )


@router.get("", responses=problem_responses(HTTPStatus.UNPROCESSABLE_ENTITY))
async def search_persons(
    q: Annotated[str, Query(max_length=1000)],
    persons: Annotated[FindPersons, Depends(get_find_persons)],
) -> PersonListOut:
    """Active persons whose name or a search alias holds ``q`` (accents and case ignored)."""
    if has_hidden_characters(q):  # a NUL byte would also fail in PostgreSQL
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="The query holds invisible or unassigned characters.",
        )
    query = " ".join(q.split())
    if not QUERY_MIN_CHARS <= len(query) <= QUERY_MAX_CHARS:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            detail=f"The query must hold {QUERY_MIN_CHARS} to {QUERY_MAX_CHARS} characters.",
        )
    return PersonListOut(persons=[_card(person) for person in await persons.search(query)])


@router.get(
    "/{person_id}",
    responses=problem_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def get_person(
    person_id: UUID, persons: Annotated[FindPersons, Depends(get_find_persons)]
) -> PersonDetailOut:
    """The card of an active person, with every dated affiliation."""
    person = await persons.get(PersonId(person_id))
    if person is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail="No such person.")
    return PersonDetailOut(
        **_card(person).model_dump(),
        affiliations=[_affiliation(item) for item in person.affiliations],
    )
