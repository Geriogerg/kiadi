# SPDX-License-Identifier: AGPL-3.0-or-later
"""The profile of a person (roadmap S14): their card with how much of them the corpus holds,
the themes they talked about and the timeline of their statements.

Only an active person has a profile, and it shows only what the default search shows.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from paroles.domain.entities import Person
from paroles.domain.enums import PersonStatus
from paroles.domain.errors import UnknownTopicError
from paroles.domain.ids import PersonId
from paroles.domain.profile import (
    Coverage,
    CoveredPerson,
    TimelineCursor,
    TimelineEntry,
    TimelineFilters,
    TopicCount,
    most_present_first,
)
from paroles.ports.repositories import UnitOfWork

# The statements of one page of the timeline, and the most a client may ask for.
TIMELINE_PAGE = 20
TIMELINE_PAGE_MAX = 50
# The most persons the directory lists at once (S36).
COVERED_MAX = 200


@dataclass(frozen=True, slots=True)
class PersonProfile:
    person: Person
    coverage: Coverage


@dataclass(frozen=True, slots=True)
class TimelinePage:
    entries: Sequence[TimelineEntry]
    next_cursor: TimelineCursor | None  # None: this page is the last one


@dataclass(frozen=True, slots=True)
class Directory:
    persons: Sequence[CoveredPerson]
    total: int  # how many persons are covered, listed or not


class GetPersonProfile:
    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def card(self, person_id: PersonId) -> PersonProfile | None:
        """The person and their coverage; None unless the person is active."""
        async with self._uow_factory() as uow:
            person = await _active(uow, person_id)
            if person is None:
                return None
            return PersonProfile(person, await uow.profiles.coverage(person_id))

    async def covered(self, limit: int = COVERED_MAX) -> Directory:
        """The persons of whom a default search finds something, the most covered first."""
        async with self._uow_factory() as uow:
            persons, total = await uow.profiles.covered(limit=max(1, min(limit, COVERED_MAX)))
        return Directory(persons, total)

    async def topics(self, person_id: PersonId) -> Sequence[TopicCount] | None:
        """The themes of the person, the most present first; None unless the person is active."""
        async with self._uow_factory() as uow:
            if await _active(uow, person_id) is None:
                return None
            return most_present_first(await uow.profiles.topic_counts(person_id))

    async def timeline(
        self,
        person_id: PersonId,
        filters: TimelineFilters,
        *,
        after: TimelineCursor | None = None,
        limit: int = TIMELINE_PAGE,
    ) -> TimelinePage | None:
        """One page of the timeline; None unless the person is active.

        Raises:
            UnknownTopicError: The filter names a theme the taxonomy does not hold.
        """
        size = max(1, min(limit, TIMELINE_PAGE_MAX))
        async with self._uow_factory() as uow:
            if await _active(uow, person_id) is None:
                return None
            if filters.topic is not None and not await uow.profiles.has_topic(filters.topic):
                raise UnknownTopicError("no such theme")
            # One more than the page: whether another page follows.
            entries = await uow.profiles.timeline(person_id, filters, after=after, limit=size + 1)
        page = entries[:size]
        more = len(entries) > size
        return TimelinePage(page, page[-1].cursor() if more else None)


async def _active(uow: UnitOfWork, person_id: PersonId) -> Person | None:
    person = await uow.persons.get(person_id)
    return person if person is not None and person.status is PersonStatus.ACTIVE else None
