# SPDX-License-Identifier: AGPL-3.0-or-later
"""Find a person by name, read their card (roadmap R04) and their profile (S14): the themes
they talked about and the timeline of their statements.

A card holds the display name only: a search alias helps find a person and is never shown as a
name. Dates show only their known parts (``2016``, ``2016-04`` or ``2016-04-01``). A profile
shows what the default search shows, and nothing else. A person's card also lists their
accounts on X (S21, ADR-0034 point 15), those Wikidata alone gives marked as such.
"""

from datetime import date
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from paroles.api.deps import get_find_persons, get_person_profile, no_index
from paroles.api.errors import problem_responses
from paroles.api.recordings import MediaSpanOut, moment_out
from paroles.application.find_persons import FindPersons
from paroles.application.person_profile import (
    COVERED_MAX,
    TIMELINE_PAGE,
    TIMELINE_PAGE_MAX,
    GetPersonProfile,
)
from paroles.domain.entities import Person, PersonAffiliation
from paroles.domain.enums import DataLayer, SourceKind, VerificationLevel
from paroles.domain.errors import InvalidCursorError, UnknownTopicError
from paroles.domain.hypothesis import has_hidden_characters
from paroles.domain.ids import PersonId
from paroles.domain.profile import (
    Coverage,
    TimelineCursor,
    TimelineEntry,
    TimelineFilters,
    x_accounts_of,
)
from paroles.domain.registry import TOPIC_SLUG_PATTERN
from paroles.ports.person_directory import ROLE_PARTY_MEMBER

router = APIRouter(prefix="/v1/persons", tags=["persons"], dependencies=[Depends(no_index)])

QUERY_MIN_CHARS = 2
QUERY_MAX_CHARS = 100
NO_PERSON = "No such person."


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


class CoveredPersonOut(PersonCardOut):
    statements: int  # how many of their statements a default search finds


class CoveredPersonsOut(BaseModel):
    persons: list[CoveredPersonOut]  # the most statements first
    total: int  # how many persons are covered, listed here or not


class CoverageOut(BaseModel):
    """How much of the person the corpus holds: what a profile and a search rest on."""

    statements: int
    passages: int
    first_date: str | None  # only the known parts, as every date
    last_date: str | None


class XAccountOut(BaseModel):
    """An account of the person on X."""

    handle: str  # without its @
    # True: checked by the maintainer, a tweet of it is the person's. False: given by Wikidata
    # only, never trusted (a tweet of it waits for a moderator).
    checked: bool


class PersonDetailOut(PersonCardOut):
    affiliations: list[AffiliationOut]  # parties and positions, past ones included
    coverage: CoverageOut
    x_accounts: list[XAccountOut]  # the checked ones first


class TopicRefOut(BaseModel):
    slug: str
    label: str


class PersonTopicOut(TopicRefOut):
    definition: str | None
    passages: int  # how many passages of the person carry the theme


class PersonTopicsOut(BaseModel):
    topics: list[PersonTopicOut]  # the most present first


class ExcerptOut(BaseModel):
    text: str  # an exact slice of the statement's words
    cut_before: bool  # words of the statement lie before it
    cut_after: bool


class TimelineSourceOut(BaseModel):
    kind: SourceKind
    url: str
    title: str | None
    publisher: str | None


class TimelineItemOut(BaseModel):
    statement_id: UUID
    spoken_date: str | None  # only the known parts: 2026, 2026-11 or 2026-11-26
    excerpt: ExcerptOut
    verification_level: VerificationLevel
    layer: DataLayer
    contributor: str | None
    contributor_profile: bool  # whether the site shows the contributor's page (S24, S25)
    source: TimelineSourceOut
    # The moment of the words in an audio or a video (S22); never a text's, even with a span.
    moment: MediaSpanOut | None
    topics: list[TopicRefOut]


class TimelineOut(BaseModel):
    items: list[TimelineItemOut]  # newest first, the undated ones last
    next_cursor: str | None  # None: no other page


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


# Before the routes of one person: "covered" is not an ID.
@router.get("/covered", responses=problem_responses(HTTPStatus.UNPROCESSABLE_ENTITY))
async def covered_persons(
    profiles: Annotated[GetPersonProfile, Depends(get_person_profile)],
    limit: Annotated[int, Query(ge=1, le=COVERED_MAX)] = COVERED_MAX,
) -> CoveredPersonsOut:
    """The directory of the site: the active persons with a statement a default search finds."""
    directory = await profiles.covered(limit)
    return CoveredPersonsOut(
        persons=[
            CoveredPersonOut(**_card(item.person).model_dump(), statements=item.statements)
            for item in directory.persons
        ],
        total=directory.total,
    )


@router.get(
    "/{person_id}",
    responses=problem_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def get_person(
    person_id: UUID, profiles: Annotated[GetPersonProfile, Depends(get_person_profile)]
) -> PersonDetailOut:
    """The card of an active person, with every dated affiliation and their coverage."""
    profile = await profiles.card(PersonId(person_id))
    if profile is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail=NO_PERSON)
    return PersonDetailOut(
        **_card(profile.person).model_dump(),
        affiliations=[_affiliation(item) for item in profile.person.affiliations],
        coverage=_coverage(profile.coverage),
        x_accounts=[
            XAccountOut(handle=account.handle, checked=account.checked)
            for account in x_accounts_of(profile.person)
        ],
    )


def _coverage(coverage: Coverage) -> CoverageOut:
    return CoverageOut(
        statements=coverage.statements,
        passages=coverage.passages,
        first_date=None if coverage.first is None else coverage.first.display(),
        last_date=None if coverage.last is None else coverage.last.display(),
    )


@router.get(
    "/{person_id}/topics",
    responses=problem_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def get_person_topics(
    person_id: UUID, profiles: Annotated[GetPersonProfile, Depends(get_person_profile)]
) -> PersonTopicsOut:
    """The themes an active person talked about, with how many of their passages carry each."""
    counts = await profiles.topics(PersonId(person_id))
    if counts is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail=NO_PERSON)
    return PersonTopicsOut(
        topics=[
            PersonTopicOut(
                slug=item.slug, label=item.label, definition=item.definition, passages=item.passages
            )
            for item in counts
        ]
    )


def _item(entry: TimelineEntry) -> TimelineItemOut:
    statement, source, excerpt = entry.statement, entry.source, entry.excerpt
    return TimelineItemOut(
        statement_id=statement.id,
        spoken_date=statement.spoken_display(),
        excerpt=ExcerptOut(
            text=excerpt.text, cut_before=excerpt.cut_before, cut_after=excerpt.cut_after
        ),
        verification_level=statement.verification_level,
        layer=statement.layer,
        contributor=entry.contributor,
        contributor_profile=entry.contributor_profile,
        source=TimelineSourceOut(
            kind=source.kind,
            url=source.canonical_url,
            title=source.title,
            publisher=entry.publisher,
        ),
        moment=moment_out(source.kind, statement.start_ms, statement.end_ms),
        topics=[TopicRefOut(slug=topic.slug, label=topic.label) for topic in entry.topics],
    )


@router.get(
    "/{person_id}/timeline",
    responses=problem_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def get_person_timeline(
    person_id: UUID,
    *,
    profiles: Annotated[GetPersonProfile, Depends(get_person_profile)],
    topic: Annotated[str | None, Query(max_length=40, pattern=TOPIC_SLUG_PATTERN)] = None,
    since: Annotated[date | None, Query(alias="from")] = None,
    until: Annotated[date | None, Query(alias="to")] = None,
    source_kind: SourceKind | None = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=TIMELINE_PAGE_MAX)] = TIMELINE_PAGE,
) -> TimelineOut:
    """The statements of an active person, newest first, those without a date last.

    ``topic`` keeps the statements with a passage carrying the theme (the excerpt is then that
    passage); ``from`` and ``to`` are days, both included, and leave out the statements
    without a date; ``cursor`` is the ``next_cursor`` of the page before, with the same filters.
    """
    if since is not None and until is not None and since > until:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The period ends before it starts."
        )
    try:
        after = None if cursor is None else TimelineCursor.decode(cursor)
        page = await profiles.timeline(
            PersonId(person_id),
            TimelineFilters(topic=topic, since=since, until=until, source_kind=source_kind),
            after=after,
            limit=limit,
        )
    except InvalidCursorError:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The cursor is not one of this server."
        ) from None
    except UnknownTopicError:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, detail="No such theme.") from None
    if page is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail=NO_PERSON)
    return TimelineOut(
        items=[_item(entry) for entry in page.entries],
        next_cursor=None if page.next_cursor is None else page.next_cursor.encode(),
    )
