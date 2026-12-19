# SPDX-License-Identifier: AGPL-3.0-or-later
"""GET /v1/statements/{id}/revisions end to end (roadmap S13).

The synthetic sitting of tests/fixtures/an is imported, then corrected through the statement
repository, as the application role. Fictional speakers and invented words only.
"""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.api.app import create_app
from paroles.application.add_moderator import ModeratorChange, add_moderator
from paroles.application.moderate_statement import ModerateStatement
from paroles.domain.enums import DatePrecision, ModerationActionKind, PersonStatus, Visibility
from paroles.domain.ids import uuid7
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

from .conftest import load_an_sitting

pytestmark = pytest.mark.integration


@pytest.fixture
def uow(session_factory: async_sessionmaker[AsyncSession]) -> SqlUnitOfWork:
    return SqlUnitOfWork(session_factory)


@pytest.fixture
async def sitting(session_factory: async_sessionmaker[AsyncSession]) -> Any:
    """Import the fixture sitting; return the IDs of its statements by record ID."""
    return await load_an_sitting(session_factory)


@pytest.fixture
async def client(migrated_url: str, app_url: str) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(
        _env_file=None, env="test", database_url=migrated_url, app_database_url=app_url
    )
    app: FastAPI = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await app.state.engine.dispose()


async def _change(uow: SqlUnitOfWork, statement_id: Any, reason: str, **changes: Any) -> None:
    async with uow:
        bot = await uow.users.get_by_handle("bot:an")
        statement = await uow.statements.get(statement_id)
        assert bot is not None
        assert statement is not None
        await uow.statements.update(
            replace(statement, **changes), ChangeContext(author_id=bot.id, reason=reason)
        )
        await uow.commit()


async def _history(client: httpx.AsyncClient, statement_id: Any) -> list[dict[str, Any]]:
    response = await client.get(f"/v1/statements/{statement_id}/revisions")
    assert response.status_code == 200, response.text
    revisions: list[dict[str, Any]] = response.json()["revisions"]
    return revisions


async def test_an_imported_statement_has_one_revision_with_its_author_and_reason(
    client: httpx.AsyncClient, sitting: Any
) -> None:
    (only,) = await _history(client, sitting["9000006"])

    assert datetime.fromisoformat(only.pop("created_at")).tzinfo is not None
    assert only.pop("reason").startswith("import by bot:an (an-syceron ")
    assert only == {
        "revision": 1,
        "created": True,
        "author": {"handle": "bot:an", "kind": "bot"},
        "text_diff": None,
        "changes": [],
        "technical": False,
        "withheld": False,
    }


async def test_a_corrected_statement_shows_the_text_diff(
    client: httpx.AsyncClient, sitting: Any, uow: SqlUnitOfWork
) -> None:
    statement_id = sitting["9000006"]
    text = (await client.get(f"/v1/statements/{statement_id}")).json()["text"]
    await _change(uow, statement_id, "mot oublié par le compte rendu", text=f"{text} Vraiment.")
    await _change(
        uow,
        statement_id,
        "le jour n'est pas dans la source",
        spoken_at=datetime(2026, 11, 1, tzinfo=UTC),
        spoken_at_precision=DatePrecision.MONTH,
    )
    await _change(uow, statement_id, "rien ne change", text=f"{text} Vraiment.")  # writes nothing

    third, second, first = await _history(client, statement_id)

    assert [item["revision"] for item in (third, second, first)] == [3, 2, 1]
    assert [item["created"] for item in (third, second, first)] == [False, False, True]
    assert second["reason"] == "mot oublié par le compte rendu"
    assert second["text_diff"] == [
        {"op": "equal", "text": text},
        {"op": "insert", "text": " Vraiment."},
    ]
    assert (second["changes"], second["technical"]) == ([], False)
    assert third["reason"] == "le jour n'est pas dans la source"
    assert third["text_diff"] is None
    assert third["changes"] == [{"field": "spoken_date", "old": "2026-11-26", "new": "2026-11"}]


async def test_the_history_never_holds_internal_fields(
    client: httpx.AsyncClient, sitting: Any, uow: SqlUnitOfWork
) -> None:
    statement_id = sitting["9000006"]
    page = (await client.get(f"/v1/statements/{statement_id}")).json()
    await _change(uow, statement_id, "repère corrigé", start_ms=page["start_ms"] + 1)

    response = await client.get(f"/v1/statements/{statement_id}/revisions")
    latest = response.json()["revisions"][0]

    assert (latest["text_diff"], latest["changes"], latest["technical"]) == (None, [], True)
    assert set(latest) == {
        "revision",
        "created",
        "created_at",
        "reason",
        "author",
        "text_diff",
        "changes",
        "technical",
        "withheld",
    }
    for internal in (page["person"]["id"], page["source"]["id"], "contribution", "visibility"):
        assert internal not in response.text


async def test_versions_that_were_not_public_keep_their_words_private(
    client: httpx.AsyncClient, sitting: Any, uow: SqlUnitOfWork
) -> None:
    statement_id = sitting["9000006"]
    text = (await client.get(f"/v1/statements/{statement_id}")).json()["text"]
    await _change(
        uow,
        statement_id,
        "masquée pour vérification",
        visibility=Visibility.HIDDEN_PENDING,
        text="Des mots jamais publiés.",
    )
    await _change(uow, statement_id, "republiée", visibility=Visibility.PUBLIC, text=text)

    response = await client.get(f"/v1/statements/{statement_id}/revisions")
    republished, hidden, created = response.json()["revisions"]

    assert "jamais publiés" not in response.text
    for version, reason in ((republished, "republiée"), (hidden, "masquée pour vérification")):
        assert (version["reason"], version["withheld"]) == (reason, True)
        assert (version["text_diff"], version["changes"], version["technical"]) == (None, [], False)
    assert (created["created"], created["withheld"]) == (True, False)


async def test_a_moderation_decision_is_signed_by_the_moderation_not_by_its_moderator(
    client: httpx.AsyncClient,
    sitting: Any,
    uow: SqlUnitOfWork,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    statement_id = sitting["9000006"]
    assert (
        await add_moderator(
            uow, "modo-exemple", now=lambda: datetime.now(UTC), secret="not-a-real-secret"
        )
    ) is ModeratorChange.CREATED
    moderate = ModerateStatement(lambda: SqlUnitOfWork(session_factory))
    for action in (ModerationActionKind.HIDE, ModerationActionKind.RESTORE):
        await moderate.run(
            statement_id,
            action,
            facts="Des faits constatés.",
            ground="La règle appliquée.",
            moderator_handle="modo-exemple",
        )

    response = await client.get(f"/v1/statements/{statement_id}/revisions")
    restored, hidden, created = response.json()["revisions"]

    assert "modo-exemple" not in response.text
    for version in (restored, hidden):
        assert version["author"] == {"handle": None, "kind": "moderation"}
    assert created["author"] == {"handle": "bot:an", "kind": "bot"}


async def test_the_history_of_a_hidden_or_unknown_statement_is_not_found(
    client: httpx.AsyncClient, sitting: Any, uow: SqlUnitOfWork
) -> None:
    await _change(uow, sitting["9000006"], "test", visibility=Visibility.HIDDEN_MODERATED)
    async with uow:
        denis = await uow.persons.get_by_wikidata_qid("Q100000003")
        bot = await uow.users.get_by_handle("bot:registry")
        assert denis is not None
        assert bot is not None
        await uow.persons.update(
            replace(denis, status=PersonStatus.REJECTED),
            ChangeContext(author_id=bot.id, reason="test"),
        )
        await uow.commit()

    answers = [
        await client.get(f"/v1/statements/{statement_id}/revisions")
        for statement_id in (sitting["9000006"], sitting["9000013"], uuid7(), "not-an-id")
    ]

    assert [answer.status_code for answer in answers] == [404, 404, 404, 422]
    assert all(answer.headers["content-type"] == "application/problem+json" for answer in answers)
