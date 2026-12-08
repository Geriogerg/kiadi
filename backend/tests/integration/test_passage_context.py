# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the stance classifier reads around a passage of a claim search (roadmap S11).

Synthetic passages of a fictional sitting (``tests/fixtures/search``).
"""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.application.passage_context import PassageContexts
from paroles.domain.ids import PassageId, StatementId
from paroles.domain.stance import StanceInput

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
