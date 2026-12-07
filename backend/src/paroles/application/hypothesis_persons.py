# SPDX-License-Identifier: AGPL-3.0-or-later
"""The persons named by the hypotheses of an evaluation set (roadmap S08, S09)."""

from collections.abc import Callable, Iterable

from paroles.domain.entities import Person
from paroles.domain.errors import NotFoundError
from paroles.ports.repositories import UnitOfWork


async def persons_by_qid(
    uow_factory: Callable[[], UnitOfWork], qids: Iterable[str]
) -> dict[str, Person]:
    """Each Wikidata ID and its person.

    Raises:
        NotFoundError: Naming every ID that no person has.
    """
    wanted = set(qids)
    found: dict[str, Person] = {}
    async with uow_factory() as uow:
        for qid in sorted(wanted):
            person = await uow.persons.get_by_wikidata_qid(qid)
            if person is not None:
                found[qid] = person
    missing = sorted(wanted - found.keys())
    if missing:
        raise NotFoundError(f"no person with Wikidata ID {', '.join(missing)}")
    return found
