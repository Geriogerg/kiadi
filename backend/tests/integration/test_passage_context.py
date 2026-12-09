# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the stance classifier reads around a passage of a claim search (roadmap S11, R11).

Synthetic passages of a fictional sitting (``tests/fixtures/search``), and the synthetic AN
sitting of ``tests/fixtures/an`` through the adapter and the import: its times are those the
adapter gives (a statement ends where the paragraph that ends it begins).
"""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.application.passage_context import PassageContexts
from paroles.domain.ids import PassageId, StatementId
from paroles.domain.stance import StanceInput

from .conftest import load_an_sitting

pytestmark = pytest.mark.integration


# S11 (context reader)
async def test_stance_inputs_hold_each_passage_with_the_passages_around_it(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        long_one = await session.scalar(
            text("SELECT statement_id FROM passage GROUP BY statement_id HAVING count(*) > 1")
        )
        every = list(await session.scalars(text("SELECT id FROM passage")))
    async with uow_factory() as uow:
        several = await uow.passages.list_for_statement(StatementId(long_one))
        passages = await uow.passages.get_many([PassageId(i) for i in every])

    inputs = await PassageContexts(uow_factory).inputs(list(passages.values()))

    assert set(inputs) == set(passages)
    assert all(inputs[i].text == passage.text for i, passage in passages.items())
    # Inside a statement, its neighbouring passages; at its edges, the neighbouring statements
    # of the sitting, named after their speaker.
    assert inputs[several[0].id].context_after == (several[1].text,)
    assert inputs[several[1].id].context_before == (several[0].text,)
    assert any(
        context.startswith(("Personne A : ", "Personne B : "))
        for item in inputs.values()
        for context in (*item.context_before, *item.context_after)
    )


async def test_a_passage_hidden_since_its_search_is_read_alone(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        passage_id = await session.scalar(text("SELECT id FROM passage LIMIT 1"))
    async with uow_factory() as uow:
        passage = (await uow.passages.get_many([PassageId(passage_id)]))[PassageId(passage_id)]
    async with session_factory() as session:
        await session.execute(
            text("UPDATE statement SET visibility = 'hidden_moderated' WHERE id = :id"),
            {"id": passage.statement_id},
        )
        await session.commit()

    inputs = await PassageContexts(uow_factory).inputs([passage])

    assert inputs == {passage.id: StanceInput(text=passage.text)}


async def edges(uow_factory: Any, statement_id: Any) -> tuple[StanceInput, StanceInput]:
    """What the classifier reads around the first and the last passage of a statement."""
    async with uow_factory() as uow:
        passages = await uow.passages.list_for_statement(StatementId(statement_id))
    inputs = await PassageContexts(uow_factory).inputs([passages[0], passages[-1]])
    return inputs[passages[0].id], inputs[passages[-1].id]


# R11: the context of a passage is what surrounds it in the source, or nothing.
async def test_an_adjacent_neighbour_is_the_context(
    uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    ids = await load_an_sitting(session_factory)

    _, bruno_last = await edges(uow_factory, ids["9000012"])
    denis_first, _ = await edges(uow_factory, ids["9000013"])

    # Denis Horsregistre speaks right after Bruno Exemple: nothing lies between them.
    assert bruno_last.context_after == (
        "Denis Horsregistre : Un orateur absent du registre parle à son tour.",
    )
    assert denis_first.context_before == (
        "Bruno Exemple : Bruno Exemple répond, avec des mots inventés eux aussi.",
    )


async def test_a_distant_neighbour_is_not_a_context(
    uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    ids = await load_an_sitting(session_factory)

    _, alice_last = await edges(uow_factory, ids["9000006"])
    bruno_first, _ = await edges(uow_factory, ids["9000012"])
    _, denis_last = await edges(uow_factory, ids["9000013"])
    bruno_again, _ = await edges(uow_factory, ids["9000017"])

    # The chair gives the floor between Alice Exemple and Bruno Exemple, and puts an amendment
    # to the vote between Denis Horsregistre and Bruno Exemple's second speech: the chair is
    # never recorded, so the recorded neighbour is turns away. No context there.
    assert alice_last.context_after == ()
    assert bruno_first.context_before == ()
    assert denis_last.context_after == ()
    assert bruno_again.context_before == ()


async def test_a_hidden_neighbour_leaves_no_context(
    uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    ids = await load_an_sitting(session_factory)
    async with session_factory() as session:
        await session.execute(
            text("UPDATE statement SET visibility = 'hidden_moderated' WHERE id = :id"),
            {"id": ids["9000013"]},
        )
        await session.commit()

    _, bruno_last = await edges(uow_factory, ids["9000012"])

    # What comes next is hidden: nothing is read in its place, not even the statement after it.
    assert bruno_last.context_after == ()
