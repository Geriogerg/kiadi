# SPDX-License-Identifier: AGPL-3.0-or-later
"""GET /v1/statements/{id} end to end (roadmap S06).

The synthetic sitting of tests/fixtures/an goes through the adapter, the import (which cuts the
passages) and the API, as the application role. Fictional speakers and invented words only.
"""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.models import SourceArchiveRow, StatementRow
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.sources.an_syceron import SyceronAdapter
from paroles.api.app import create_app
from paroles.application.import_statements import ImportStatements
from paroles.application.seed import seed_bot_users
from paroles.domain.entities import Person
from paroles.domain.enums import (
    ArchiveProvider,
    ArchiveStatus,
    DataLayer,
    PersonKind,
    PersonStatus,
    PublisherKind,
    TrustTier,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import uuid7
from paroles.domain.registry import RegistryPublisher
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
SITTING = Path(__file__).resolve().parents[1] / "fixtures" / "an" / "CRSANR5L17S9999O1N001.xml"
ACTORS = {"PA000001": "Q100000001", "PA000002": "Q100000002", "PA000003": "Q100000003"}
NAMES = {
    "Q100000001": "Alice Exemple",
    "Q100000002": "Bruno Exemple",
    "Q100000003": "Denis Horsregistre",  # as the sitting names him: registered here
}
PUBLISHERS = {
    "assemblee-nationale.fr": RegistryPublisher(
        domain="assemblee-nationale.fr",
        name="Assemblée nationale",
        kind=PublisherKind.PARLIAMENT,
        trust_tier=TrustTier.OFFICIAL,
        license="etalab-2.0",
    )
}


@pytest.fixture
def uow(session_factory: async_sessionmaker[AsyncSession]) -> SqlUnitOfWork:
    return SqlUnitOfWork(session_factory)


@pytest.fixture
async def sitting(uow: SqlUnitOfWork, session_factory: async_sessionmaker[AsyncSession]) -> Any:
    """Import the fixture sitting; return the IDs of its statements by record ID."""
    await seed_bot_users(uow, lambda: NOW)
    async with uow:
        registry = await uow.users.get_by_handle("bot:registry")
        assert registry is not None
        for actor, qid in ACTORS.items():
            await uow.persons.add(
                Person(
                    id=uuid7(),
                    display_name=NAMES[qid],
                    kind=PersonKind.POLITICIAN,
                    layer=DataLayer.CURATED,
                    wikidata_qid=qid,
                    an_actor_ref=actor,
                ),
                ChangeContext(author_id=registry.id, reason="registry sync"),
            )
        await uow.commit()
    async with uow:
        speakers = await uow.persons.by_actor_ref()
    entries = SyceronAdapter(speakers, retrieved_at=NOW).sitting(SITTING.read_bytes())
    importer = ImportStatements(
        lambda: SqlUnitOfWork(session_factory),
        publishers=PUBLISHERS,
        now=lambda: NOW,
        engine_version="test",
    )
    await importer.run(list(enumerate(entries, start=1)), contributor_handle="bot:an")
    return await _ids(session_factory)


async def _ids(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
    async with session_factory() as session:
        rows = await session.execute(select(StatementRow.source_record_id, StatementRow.id))
        return {row.source_record_id: row.id for row in rows}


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
