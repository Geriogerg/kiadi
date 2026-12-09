# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is read around a passage to judge it (roadmap S08, S11, R11).

The annotator of the evaluation set and the stance classifier of a claim search read the same
context: one passage before and one after, only what touches the passage in its source
(``CONTEXT_RULE``, ADR-0021). The classifier is thus measured on what it reads.
"""

from collections.abc import Callable, Sequence

from paroles.domain.entities import Passage, Statement
from paroles.domain.ids import PassageId
from paroles.domain.stance import StanceInput
from paroles.ports.repositories import UnitOfWork


class PassageContexts:
    """Reads the stance input of each passage: its text and the passages around it."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def inputs(self, passages: Sequence[Passage]) -> dict[PassageId, StanceInput]:
        """One input per passage. A passage whose statement was hidden since it was found is
        read alone: nothing of a hidden statement is read around it."""
        inputs: dict[PassageId, StanceInput] = {}
        async with self._uow_factory() as uow:
            for passage in passages:
                statement = await uow.statements.get_public(passage.statement_id)
                if statement is None:
                    inputs[passage.id] = StanceInput(text=passage.text)
                    continue
                before, after = await passage_context(uow, passage, statement)
                inputs[passage.id] = StanceInput(passage.text, before, after)
        return inputs


async def passage_context(
    uow: UnitOfWork, passage: Passage, statement: Statement
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """One passage before and one after, as the annotator reads them.

    Inside the statement, its neighbouring passages. At an edge of the statement, the passage
    of the statement that touches it in the source, named after its speaker; nothing when
    something else lies between them (the chair, a speaker out of the registry).
    """
    previous, following = passage.prev_passage_id, passage.next_passage_id
    inside = await uow.passages.get_many([link for link in (previous, following) if link])
    around: tuple[Passage | None, Passage | None] = (None, None)
    if previous is None or following is None:
        around = await uow.passages.adjacent_to(statement)

    async def side(link: PassageId | None, outside: Passage | None) -> tuple[str, ...]:
        if link is None:
            return () if outside is None else (await _spoken_by(uow, outside),)
        return (inside[link].text,) if link in inside else ()  # () if no longer public

    return await side(previous, around[0]), await side(following, around[1])


async def _spoken_by(uow: UnitOfWork, passage: Passage) -> str:
    person = await uow.persons.get(passage.person_id)
    name = "?" if person is None else person.display_name
    return f"{name} : {passage.text}"
