# SPDX-License-Identifier: AGPL-3.0-or-later
"""GET /v1/statements/{id} end to end (roadmap S06).

The synthetic sitting of tests/fixtures/an goes through the adapter, the import (which cuts the
passages) and the API, as the application role. Fictional speakers and invented words only.
"""

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.models import SourceArchiveRow, StatementRow
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.api.app import create_app
from paroles.domain.enums import (
    ArchiveProvider,
    ArchiveStatus,
    PersonStatus,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import uuid7
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

from .conftest import AN_NOW, as_recording, load_an_sitting

pytestmark = pytest.mark.integration

NOW = AN_NOW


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


async def _change(uow: SqlUnitOfWork, statement_id: Any, **changes: Any) -> None:
    async with uow:
        bot = await uow.users.get_by_handle("bot:an")
        statement = await uow.statements.get(statement_id)
        assert bot is not None
        assert statement is not None
        await uow.statements.update(
            replace(statement, **changes), ChangeContext(author_id=bot.id, reason="test")
        )
        await uow.commit()


def _context(body: dict[str, Any], side: str) -> list[str]:
    return [item["statement_id"] for item in body["context"][side]]


# H5
async def test_statement_page_end_to_end(client: httpx.AsyncClient, sitting: Any) -> None:
    first = (await client.get(f"/v1/statements/{sitting['9000006']}")).json()
    second = (await client.get(f"/v1/statements/{sitting['9000012']}")).json()

    assert " ".join(passage["text"] for passage in first["passages"]).split() == (
        first["text"].split()
    )
    assert first["person"]["display_name"] == "Alice Exemple"
    assert first["spoken_date"] == "2026-11-26"
    assert first["contributor"] == "bot:an"
    assert first["source"]["publisher"] == "Assemblée nationale"
    assert first["archives"] == []
    # Two passages at most on each side, in the order of the sitting (start_ms).
    assert _context(first, "before") == []
    assert _context(first, "after") == [str(sitting["9000012"]), str(sitting["9000013"])]
    assert first["context"]["after"][0]["person"]["display_name"] == "Bruno Exemple"
    assert _context(second, "before") == [str(sitting["9000006"])]
    assert _context(second, "after") == [str(sitting["9000013"]), str(sitting["9000017"])]


# S22 (CLAUDE.md principle 1): words heard in a recording are shown with their moment, the
# reader's link opening there; a record of the Assemblée holds the moment of each speech in the
# video of its sitting, but its source is the text: none is shown with it.
async def test_a_statement_of_a_video_gives_its_moment_and_a_record_none(
    client: httpx.AsyncClient, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement_id = sitting["9000006"]
    record = (await client.get(f"/v1/statements/{statement_id}")).json()

    await as_recording(session_factory, statement_id, moment=(65_000, 90_000))
    video = (await client.get(f"/v1/statements/{statement_id}")).json()

    assert record["source"]["kind"] == "parliament_record"
    assert record["start_ms"] is not None
    assert record["moment"] is None
    assert video["source"]["kind"] == "video"
    assert video["moment"] == {"start_ms": 65_000, "end_ms": 90_000}


async def test_a_statement_names_the_kind_of_its_contributor(
    client: httpx.AsyncClient, sitting: Any
) -> None:
    body = (await client.get(f"/v1/statements/{sitting['9000006']}")).json()

    assert (body["contributor"], body["contributor_kind"]) == ("bot:an", "bot")


# H6
async def test_context_leaves_out_hidden_and_unverifiable_neighbours(
    client: httpx.AsyncClient, sitting: Any, uow: SqlUnitOfWork
) -> None:
    await _change(uow, sitting["9000012"], visibility=Visibility.HIDDEN_MODERATED)
    await _change(uow, sitting["9000013"], verification_level=VerificationLevel.UNVERIFIABLE)

    body = (await client.get(f"/v1/statements/{sitting['9000006']}")).json()

    assert _context(body, "after") == [str(sitting["9000017"])]


# H7
async def test_hidden_statement_or_inactive_person_is_404(
    client: httpx.AsyncClient, sitting: Any, uow: SqlUnitOfWork
) -> None:
    await _change(uow, sitting["9000006"], visibility=Visibility.HIDDEN_MODERATED)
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

    hidden = await client.get(f"/v1/statements/{sitting['9000006']}")
    rejected = await client.get(f"/v1/statements/{sitting['9000013']}")
    unknown = await client.get(f"/v1/statements/{uuid7()}")
    neighbour = (await client.get(f"/v1/statements/{sitting['9000012']}")).json()

    assert [hidden.status_code, rejected.status_code, unknown.status_code] == [404, 404, 404]
    assert _context(neighbour, "before") == []
    assert _context(neighbour, "after") == [str(sitting["9000017"])]


# H8
async def test_statement_without_start_ms_has_no_context(
    client: httpx.AsyncClient, sitting: Any, uow: SqlUnitOfWork
) -> None:
    await _change(uow, sitting["9000012"], start_ms=None, end_ms=None)

    unplaced = (await client.get(f"/v1/statements/{sitting['9000012']}")).json()
    first = (await client.get(f"/v1/statements/{sitting['9000006']}")).json()

    assert unplaced["context"] == {"before": [], "after": []}
    assert _context(first, "after") == [str(sitting["9000013"]), str(sitting["9000017"])]


async def test_statement_page_lists_the_source_archives(
    client: httpx.AsyncClient, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session, session.begin():
        statement = await session.get_one(StatementRow, sitting["9000006"])
        session.add_all(
            [
                SourceArchiveRow(
                    source_id=statement.source_id,
                    provider=ArchiveProvider.WAYBACK,
                    archive_url="https://web.archive.org/web/2026/https://exemple.example/1",
                    captured_at=NOW,
                    status=ArchiveStatus.OK,
                ),
                SourceArchiveRow(
                    source_id=statement.source_id,
                    provider=ArchiveProvider.INTERNAL_SNAPSHOT,
                    storage_key="private/1.html.zst",
                    captured_at=NOW,
                    status=ArchiveStatus.OK,
                ),
            ]
        )

    body = (await client.get(f"/v1/statements/{sitting['9000006']}")).json()

    assert sorted((item["provider"], item["url"]) for item in body["archives"]) == [
        ("internal_snapshot", None),
        ("wayback", "https://web.archive.org/web/2026/https://exemple.example/1"),
    ]
