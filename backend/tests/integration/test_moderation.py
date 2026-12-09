# SPDX-License-Identifier: AGPL-3.0-or-later
"""Moderation of statements (roadmap S15): hide, restore, remove for a legal reason.

The fictional sitting of ``tests/fixtures/search`` with its hashing embedder, as the application
role. The moderator is fictional and the reasons are synthetic.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.search_passages import SearchPassages
from paroles.domain.entities import AppUser
from paroles.domain.enums import ModerationActionKind, UserKind
from paroles.domain.ids import UserId, uuid7
from paroles.domain.search import SearchFilters

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
MODERATOR = "moderatrice-exemple"
# ASCII on purpose: a leak of the reasons is looked for in JSON documents.
FACTS = "Faits temoins : le compte rendu attribue cette phrase a une autre personne."
GROUND = "Fondement temoin : principe 1 du projet, uniquement les mots de la personne."
HOUSING = "Il faut relancer la construction de logements sociaux et encadrer les loyers"


@pytest.fixture
async def moderator(uow_factory: Any) -> AppUser:
    """An administrator account with the role of moderator."""
    user = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.ADMIN,
        handle=MODERATOR,
        created_at=NOW,
        roles=("moderator",),
    )
    async with uow_factory() as uow:
        await uow.users.add(user)
        await uow.commit()
    return user


def moderate(uow_factory: Any) -> ModerateStatement:
    return ModerateStatement(uow_factory)


async def hide(uow_factory: Any, statement_id: Any, **changes: Any) -> Any:
    """Hide a statement as the moderator, with the reasons of the tests."""
    options: dict[str, Any] = {"facts": FACTS, "ground": GROUND, "moderator_handle": MODERATOR}
    return await moderate(uow_factory).run(
        statement_id, ModerationActionKind.HIDE, **(options | changes)
    )


# S15-B4: nothing runs between the decision and the search: no index is rebuilt, no cache is
# emptied. The passage keeps its vector; it is its visibility that both indexes read.
async def test_a_hidden_statement_leaves_the_search_at_once(
    sitting: Any,
    uow_factory: Any,
    moderator: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    person = sitting.persons["A"]
    search = SearchPassages(uow_factory, sitting.embedder)
    vector = sitting.embedder.embed_query(HOUSING)

    async def each_index() -> tuple[list[Any], list[Any]]:
        async with SqlUnitOfWork(session_factory) as uow:
            lexical = await uow.lexical_index.search(person.id, HOUSING, SearchFilters(), limit=50)
            semantic = await uow.vector_index.search(
                person.id, sitting.embedder.model_id, vector, SearchFilters(), limit=50
            )
        return list(lexical), list(semantic)

    best = (await search.run(person.id, HOUSING, SearchFilters(), limit=5))[0]
    passage_id, statement_id = best.passage.id, best.passage.statement_id
    assert "logements sociaux" in best.passage.text
    # Found by the full text and by the vectors.
    assert best.lexical_rank is not None
    assert best.semantic_rank is not None
    lexical, semantic = await each_index()
    assert passage_id in lexical
    assert passage_id in semantic

    await hide(uow_factory, statement_id)

    after = await search.run(person.id, HOUSING, SearchFilters(), limit=50)
    assert after  # the other statements of the person are still found
    assert statement_id not in {hit.passage.statement_id for hit in after}
    lexical, semantic = await each_index()
    assert passage_id not in lexical
    assert passage_id not in semantic
    opted_in = await search.run(
        person.id, HOUSING, SearchFilters(include_unverifiable=True), limit=50
    )
    assert statement_id not in {hit.passage.statement_id for hit in opted_in}
    async with session_factory() as session:
        stored = (
            await session.execute(
                text(
                    "SELECT visibility, is_searchable, embedding IS NOT NULL AS embedded"
                    " FROM passage WHERE id = :id"
                ),
                {"id": passage_id},
            )
        ).one()
    assert tuple(stored) == ("hidden_moderated", False, True)
