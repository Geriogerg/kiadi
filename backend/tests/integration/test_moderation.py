# SPDX-License-Identifier: AGPL-3.0-or-later
"""Moderation of statements (roadmap S15): hide, restore, remove for a legal reason.

The fictional sitting of ``tests/fixtures/search`` with its hashing embedder, as the application
role. The moderator is fictional and the reasons are synthetic.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.api.app import create_app
from paroles.api.deps import ClaimModels
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.search_passages import SearchPassages
from paroles.domain.entities import AppUser
from paroles.domain.enums import ModerationActionKind, StanceLabel, UserKind
from paroles.domain.ids import UserId, uuid7
from paroles.domain.search import SearchFilters
from paroles.settings import Settings

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
MODERATOR = "moderatrice-exemple"
# ASCII on purpose: a leak of the reasons is looked for in JSON documents.
FACTS = "Faits temoins : le compte rendu attribue cette phrase a une autre personne."
GROUND = "Fondement temoin : principe 1 du projet, uniquement les mots de la personne."
HOUSING = "Il faut relancer la construction de logements sociaux et encadrer les loyers"
LABELS = [StanceLabel.SUPPORTS, StanceLabel.SUPPORTS, StanceLabel.CONTRADICTS, StanceLabel.NUANCED]

Client = Callable[..., Any]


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


@pytest.fixture
async def classifier(
    sitting: Any, scripted_stance: Any, session_factory: async_sessionmaker[AsyncSession]
) -> Any:
    """Every passage of the sitting labelled by a script, its whole text as the evidence."""
    async with session_factory() as session:
        texts = list(await session.scalars(text("SELECT text FROM passage ORDER BY id")))
    return scripted_stance(
        {passage: (LABELS[n % len(LABELS)], passage, 0.9) for n, passage in enumerate(texts)}
    )


@pytest.fixture
def api(
    migrated_url: str, app_url: str, sitting: Any, classifier: Any, scripted_summary: Any
) -> Client:
    """``api()`` opens a client of an app that searches the sitting."""

    @asynccontextmanager
    async def open_api() -> AsyncIterator[httpx.AsyncClient]:
        settings = Settings(
            _env_file=None,
            env="test",
            database_url=migrated_url,
            app_database_url=app_url,
            fingerprint_salt="not-a-real-salt",
        )
        models = ClaimModels(
            embedder=sitting.embedder,
            classifier=classifier,
            writer=scripted_summary(),
        )
        app = create_app(settings, claims=models)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
        await app.state.engine.dispose()

    return open_api


async def timeline(client: httpx.AsyncClient, person_id: Any) -> list[str]:
    """The IDs of every statement of the person's timeline, page after page."""
    found: list[str] = []
    cursor: str | None = None
    while True:
        params = {"limit": 50} | ({} if cursor is None else {"cursor": cursor})
        response = await client.get(f"/v1/persons/{person_id}/timeline", params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        found.extend(item["statement_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return found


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


# S15-B5: every public read already filters on the visibility (search results stored for a
# share link included): the decision is enough, and a stored result is counted again without
# the passage.
async def test_a_hidden_statement_leaves_its_page_the_timeline_and_stored_results(
    api: Client, sitting: Any, uow_factory: Any, moderator: AppUser
) -> None:
    person = sitting.persons["A"]
    async with api() as client:
        search = await client.post(
            "/v1/claims/search", json={"person_id": str(person.id), "hypothesis": HOUSING}
        )
        assert search.status_code == 202, search.text
        query_id = search.json()["query_id"]
        assert (await client.get(f"/v1/claims/{query_id}/stream")).status_code == 200
        before = (await client.get(f"/v1/claims/{query_id}")).json()
        # A passage that counts in the conclusion, alone in its statement.
        shown = next(
            passage
            for passage in before["passages"]
            if passage["label"] == "supports"
            and [p["statement_id"] for p in before["passages"]].count(passage["statement_id"]) == 1
        )
        statement_id = shown["statement_id"]
        assert (await client.get(f"/v1/statements/{statement_id}")).status_code == 200
        assert (await client.get(f"/v1/statements/{statement_id}/revisions")).status_code == 200
        listed = await timeline(client, person.id)
        assert statement_id in listed

        await hide(uow_factory, statement_id)

        page = await client.get(f"/v1/statements/{statement_id}")
        revisions = await client.get(f"/v1/statements/{statement_id}/revisions")
        after_timeline = await timeline(client, person.id)
        stored = await client.get(f"/v1/claims/{query_id}")

    for response in (page, revisions):
        assert response.status_code == 404, response.text
        assert response.headers["content-type"] == "application/problem+json"
    assert after_timeline == [item for item in listed if item != statement_id]
    assert stored.status_code == 200, stored.text
    after = stored.json()
    assert [passage["passage_id"] for passage in after["passages"]] == [
        passage["passage_id"]
        for passage in before["passages"]
        if passage["passage_id"] != shown["passage_id"]
    ]
    # The conclusion is computed again from the labels still shown: one "supports" fewer.
    assert before["conclusion"] is not None
    assert after["conclusion"]["counts"] == before["conclusion"]["counts"] | {
        "supports": before["conclusion"]["counts"]["supports"] - 1
    }
    assert after["stats"]["missing"] == before["stats"]["missing"] + 1
    # No sentence of a summary rests on a passage that is no longer shown.
    cited = {
        passage_id
        for sentence in (after["summary"] or {"sentences": []})["sentences"]
        for passage_id in sentence["passage_ids"]
    }
    assert shown["passage_id"] not in cited
