# SPDX-License-Identifier: AGPL-3.0-or-later
"""Feedback on a stance label, end to end (roadmap S12): "Ce classement me semble faux".

The fictional sitting of ``tests/fixtures/search``, its hashing embedder and the scripted stance
and summary fakes; as the application role. The comments are synthetic.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.api.app import create_app
from paroles.api.deps import ClaimModels
from paroles.domain.enums import StanceLabel
from paroles.logging import configure_logging
from paroles.settings import Settings

pytestmark = pytest.mark.integration

HYPOTHESIS = "Il faut repousser l'âge de départ à la retraite"
# ASCII on purpose: the JSON logs escape accented letters, which would hide a leak.
COMMENT = "Commentaire temoin : ce passage parle d'autre chose."

Client = Callable[..., Any]


@pytest.fixture
async def models(
    sitting: Any,
    scripted_stance: Any,
    scripted_summary: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> ClaimModels:
    """A classifier that finds every passage of the sitting in favour of the hypothesis."""
    async with session_factory() as session:
        texts = list(await session.scalars(text("SELECT text FROM passage")))
    classifier = scripted_stance(
        {passage: (StanceLabel.SUPPORTS, passage, 0.9) for passage in texts}
    )
    return ClaimModels(embedder=sitting.embedder, classifier=classifier, writer=scripted_summary())


@pytest.fixture
def api(migrated_url: str, app_url: str, models: ClaimModels) -> Client:
    """``api(**settings)`` opens a client of an app with the sitting's search services."""

    @asynccontextmanager
    async def open_api(**overrides: Any) -> AsyncIterator[httpx.AsyncClient]:
        settings = Settings(
            _env_file=None,
            env="test",
            database_url=migrated_url,
            app_database_url=app_url,
            fingerprint_salt="not-a-real-salt",
            **overrides,
        )
        app = create_app(settings, claims=models)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
        await app.state.engine.dispose()

    return open_api


async def searched(client: httpx.AsyncClient, sitting: Any, *, classified: bool = True) -> Any:
    """A search of the sitting, as its share link shows it (classified by its stream or not)."""
    body = {"person_id": str(sitting.persons["A"].id), "hypothesis": HYPOTHESIS}
    response = await client.post("/v1/claims/search", json=body)
    assert response.status_code == 202, response.text
    query_id = response.json()["query_id"]
    if classified:
        stream = await client.get(f"/v1/claims/{query_id}/stream")
        assert stream.status_code == 200, stream.text
    return (await client.get(f"/v1/claims/{query_id}")).json()


def feedback_body(search: Any, **changes: Any) -> dict[str, Any]:
    return {
        "query_id": search["query_id"],
        "passage_id": search["passages"][0]["passage_id"],
        "suggested_label": "contradicts",
        **changes,
    }


async def rows(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        found = await session.execute(
            text(
                "SELECT f.suggested_label, f.comment, f.user_id, j.passage_id, j.hypothesis_hash,"
                " j.engine_version FROM stance_feedback f"
                " JOIN stance_judgment j ON j.id = f.stance_judgment_id ORDER BY f.created_at"
            )
        )
        return list(found)


# S12-B4
async def test_feedback_on_a_classified_passage_is_stored_with_its_judgment(
    api: Client,
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("DEBUG")
    async with api() as client:
        search = await searched(client, sitting)
        capsys.readouterr()
        response = await client.post(
            "/v1/stance-feedback", json=feedback_body(search, comment=f"  {COMMENT}\n")
        )

    assert response.status_code == 204, response.text
    assert response.headers["x-robots-tag"] == "noindex"
    [row] = await rows(session_factory)
    assert (row.suggested_label, row.comment, row.user_id) == ("contradicts", COMMENT, None)
    assert str(row.passage_id) == search["passages"][0]["passage_id"]
    assert row.engine_version == "scripted@1"  # the label of the search's own method
    # What the reader wrote is stored, never logged.
    logged = capsys.readouterr().out
    assert "/v1/stance-feedback" in logged
    assert COMMENT.casefold() not in logged.casefold()


async def test_feedback_needs_no_comment(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        search = await searched(client, sitting)
        bare = await client.post("/v1/stance-feedback", json=feedback_body(search))
        blank = await client.post("/v1/stance-feedback", json=feedback_body(search, comment="  "))

    assert (bare.status_code, blank.status_code) == (204, 204)
    assert [row.comment for row in await rows(session_factory)] == [None, None]


# S12-B5
async def test_feedback_on_a_passage_outside_the_search_is_refused(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        search = await searched(client, sitting)
        async with session_factory() as session:
            others = await session.scalars(
                text("SELECT id FROM passage WHERE person_id = :person"),
                {"person": sitting.persons["B"].id},
            )
            elsewhere = str(next(iter(others)))
        responses = [
            await client.post("/v1/stance-feedback", json=feedback_body(search, **changes))
            for changes in (
                {"query_id": str(uuid4())},
                {"passage_id": str(uuid4())},
                {"passage_id": elsewhere},  # a real passage, of another person's search
            )
        ]

    assert [response.status_code for response in responses] == [404, 404, 404]
    assert responses[0].headers["content-type"] == "application/problem+json"
    assert await rows(session_factory) == []


# S12-B6
async def test_feedback_on_an_unclassified_passage_is_refused(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        search = await searched(client, sitting, classified=False)
        assert search["passages"][0]["unclassified"] == "pending"
        response = await client.post("/v1/stance-feedback", json=feedback_body(search))

    assert response.status_code == 409
    assert await rows(session_factory) == []


# S12-B7
@pytest.mark.parametrize(
    "comment",
    ["x" * 501, "Texte avec un caractère\u200b invisible.", "Texte\x00nul."],
    ids=["too long", "zero-width space", "nul byte"],
)
async def test_a_refused_comment_is_never_echoed(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession], comment: str
) -> None:
    async with api() as client:
        search = await searched(client, sitting)
        response = await client.post(
            "/v1/stance-feedback", json=feedback_body(search, comment=comment)
        )

    assert response.status_code == 422
    assert comment[:20] not in response.text
    assert await rows(session_factory) == []


async def test_a_comment_may_hold_500_characters_and_line_breaks(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    comment = "Première ligne.\nSeconde ligne. " + "é" * 469
    assert len(comment) == 500
    async with api() as client:
        search = await searched(client, sitting)
        response = await client.post(
            "/v1/stance-feedback", json=feedback_body(search, comment=comment)
        )

    assert response.status_code == 204, response.text
    assert [row.comment for row in await rows(session_factory)] == [comment]


async def test_feedback_cannot_suggest_an_unknown_label(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        search = await searched(client, sitting)
        unknown = await client.post(
            "/v1/stance-feedback", json=feedback_body(search, suggested_label="error")
        )
        body = feedback_body(search)
        del body["suggested_label"]
        missing = await client.post("/v1/stance-feedback", json=body)

    assert (unknown.status_code, missing.status_code) == (422, 422)
    assert await rows(session_factory) == []


# S12-B8: a label holds a bounded number of feedbacks; no client data is kept to count by client.
async def test_feedback_is_capped_per_judgment(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api(feedback_per_label_limit=2) as client:
        search = await searched(client, sitting)
        statuses = [
            (await client.post("/v1/stance-feedback", json=feedback_body(search))).status_code
            for _ in range(3)
        ]
        other = feedback_body(search, passage_id=search["passages"][1]["passage_id"])
        elsewhere = await client.post("/v1/stance-feedback", json=other)

    assert statuses == [204, 204, 429]
    assert elsewhere.status_code == 204  # the cap is the label's, not the client's
    assert len(await rows(session_factory)) == 3


async def test_feedback_is_recorded_without_the_search_models(
    api: Client, sitting: Any, migrated_url: str, app_url: str
) -> None:
    """A server without its models (503 on a search) still takes feedback on a stored label."""
    async with api() as client:
        search = await searched(client, sitting)
    settings = Settings(
        _env_file=None, env="test", database_url=migrated_url, app_database_url=app_url
    )
    app = create_app(settings, claims=None)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/v1/stance-feedback", json=feedback_body(search))
    await app.state.engine.dispose()

    assert response.status_code == 204, response.text
