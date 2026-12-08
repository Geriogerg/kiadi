# SPDX-License-Identifier: AGPL-3.0-or-later
"""Find a person to test a hypothesis against, and read their card (roadmap R04).

A search alias comes from an external directory as it is: it helps find a person and is never
shown as their name. Only active persons are found.
"""

from collections.abc import Callable, Sequence

from paroles.domain.entities import Person
from paroles.domain.enums import PersonStatus
from paroles.domain.ids import PersonId
from paroles.ports.repositories import UnitOfWork

# The most persons one search lists: enough to pick one from as the name is typed.
PERSONS_LISTED = 20


class FindPersons:
    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def search(self, query: str) -> Sequence[Person]:
        """The persons whose name or a search alias holds ``query``, best first."""
        async with self._uow_factory() as uow:
            return await uow.persons.search(query, limit=PERSONS_LISTED)

    async def get(self, person_id: PersonId) -> Person | None:
        """The person, if active: a proposed or rejected person is not shown."""
        async with self._uow_factory() as uow:
            person = await uow.persons.get(person_id)
        return person if person is not None and person.status is PersonStatus.ACTIVE else None
