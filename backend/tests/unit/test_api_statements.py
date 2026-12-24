# SPDX-License-Identifier: AGPL-3.0-or-later
"""GET /v1/statements/{id} with a fake read model (roadmap S06). Fictional persons only."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from paroles.api.app import create_app
from paroles.api.deps import get_statement_page
from paroles.api.errors import PROBLEM_JSON
from paroles.application.statement_page import ContextPassage, StatementPage
from paroles.domain.entities import (
    AppUser,
    Passage,
    Person,
    Publisher,
    Source,
    SourceArchive,
    Statement,
)
from paroles.domain.enums import (
    ArchiveProvider,
    ArchiveStatus,
    DataLayer,
    DatePrecision,
    OriginKind,
    PersonKind,
    PublisherKind,
    ReplyCapacity,
    SourceKind,
    TrustTier,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import (
    ContributionId,
    PassageId,
    PersonId,
    PublisherId,
    SourceId,
    StatementId,
    UserId,
)
from paroles.domain.moderation import PublishedReply
from paroles.domain.segmentation import segment_statement
from paroles.settings import Settings


def uid(number: int) -> UUID:
    return UUID(int=number)


ALICE = Person(
    id=PersonId(uid(1)),
    display_name="Alice Exemple",
    kind=PersonKind.POLITICIAN,
    layer=DataLayer.CURATED,
    wikidata_qid="Q100000001",
)
BRUNO = Person(
    id=PersonId(uid(2)),
    display_name="Bruno Exemple",
    kind=PersonKind.POLITICIAN,
    layer=DataLayer.CURATED,
    wikidata_qid="Q100000002",
)
BOT = AppUser(id=UserId(uid(3)), kind=UserKind.BOT, handle="bot:an", created_at=datetime.now(UTC))
PUBLISHER = Publisher(
    id=PublisherId(uid(4)),
    name="Assemblée exemple",
    domain="exemple.example",
    kind=PublisherKind.PARLIAMENT,
    trust_tier=TrustTier.OFFICIAL,
)
SOURCE = Source(
    id=SourceId(uid(5)),
    kind=SourceKind.PARLIAMENT_RECORD,
    canonical_url="https://exemple.example/seance/42",
    layer=DataLayer.CURATED,
    origin=OriginKind.BULK_IMPORT,
    publisher_id=PUBLISHER.id,
    external_id="CR-42",
    title="Compte rendu de la séance n° 42",
    published_at=datetime(2026, 11, 1, tzinfo=UTC),
    published_at_precision=DatePrecision.MONTH,
    license="etalab-2.0",
)
STATEMENT = Statement(
    id=StatementId(uid(6)),
    source_id=SOURCE.id,
    person_id=ALICE.id,
    text="Nous tiendrons. Ces mots sont inventés pour le test.",
    language="fr",
    layer=DataLayer.CURATED,
    verification_level=VerificationLevel.OFFICIAL,
    visibility=Visibility.PUBLIC,
    contribution_id=ContributionId(uid(7)),
    contributor_id=BOT.id,
    start_ms=930_500,
    end_ms=975_250,
    spoken_at=datetime(2026, 11, 26, tzinfo=UTC),
    spoken_at_precision=DatePrecision.DAY,
    source_record_id="9000006",
)
[PASSAGE] = segment_statement(STATEMENT, lambda: PassageId(uid(8)))
NEIGHBOUR = Passage(
    id=PassageId(uid(9)),
    statement_id=StatementId(uid(10)),
    person_id=BRUNO.id,
    ordinal=0,
    text="Bruno Exemple répond avec des mots inventés.",
    language="fr",
    layer=DataLayer.CURATED,
    verification_level=VerificationLevel.OFFICIAL,
    visibility=Visibility.PUBLIC,
    segmenter_version="1",
    char_start=0,
    char_end=44,
    start_ms=980_000,
    end_ms=1_000_000,
)
ARCHIVES = (
    SourceArchive(
        id=uid(11),
        source_id=SOURCE.id,
        provider=ArchiveProvider.WAYBACK,
        status=ArchiveStatus.OK,
        archive_url="https://web.archive.org/web/2026/https://exemple.example/seance/42",
        captured_at=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
    ),
    SourceArchive(
        id=uid(12),
        source_id=SOURCE.id,
        provider=ArchiveProvider.INTERNAL_SNAPSHOT,
        status=ArchiveStatus.OK,
        storage_key="private/snapshots/42.html.zst",
        sha256="0" * 64,
        captured_at=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
    ),
)
PAGE = StatementPage(
    statement=STATEMENT,
    person=ALICE,
    source=SOURCE,
    passages=(PASSAGE,),
    publisher=PUBLISHER,
    contributor=BOT,
    archives=ARCHIVES,
    before=(),
    after=(ContextPassage(passage=NEIGHBOUR, person=BRUNO),),
    replies=(
        PublishedReply(
            text="Réponse inventée d'Alice Exemple à cette prise de parole.",
            capacity=ReplyCapacity.PERSON,
            published_at=datetime(2026, 12, 9, 9, 1, tzinfo=UTC),
        ),
    ),
)


class FakeStatementPage:
    def __init__(self, page: StatementPage | None) -> None:
        self.page = page
        self.asked: list[StatementId] = []

    async def run(self, statement_id: StatementId) -> StatementPage | None:
        self.asked.append(statement_id)
        return (
            self.page if self.page is not None and self.page.statement.id == statement_id else None
        )


@pytest.fixture
def fake() -> FakeStatementPage:
    return FakeStatementPage(PAGE)


@pytest.fixture
def app(fake: FakeStatementPage) -> FastAPI:
    settings = Settings(
        _env_file=None,
        env="test",
        database_url="postgresql+psycopg://user:unused@localhost:1/unused",
        app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
    )
    app = create_app(settings)
    app.dependency_overrides[get_statement_page] = lambda: fake
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


# H1
async def test_statement_page_shape(client: httpx.AsyncClient) -> None:
    response = await client.get(f"/v1/statements/{STATEMENT.id}")

    assert response.status_code == 200
    assert response.json() == {
        "id": str(STATEMENT.id),
        "text": STATEMENT.text,
        "language": "fr",
        "spoken_date": "2026-11-26",
        "start_ms": 930_500,
        "end_ms": 975_250,
        "moment": None,  # a record's span is the video's of its sitting (S22)
        "source_record_id": "9000006",
        "verification_level": "official",
        "layer": "curated",
        "contributor": "bot:an",
        "contributor_kind": "bot",
        "contributor_profile": False,
        "person": {"id": str(ALICE.id), "display_name": "Alice Exemple"},
        "source": {
            "id": str(SOURCE.id),
            "kind": "parliament_record",
            "url": "https://exemple.example/seance/42",
            "title": "Compte rendu de la séance n° 42",
            "published_date": "2026-11",
            "publisher": "Assemblée exemple",
            "license": "etalab-2.0",
        },
        "archives": [
            {
                "provider": "wayback",
                "url": "https://web.archive.org/web/2026/https://exemple.example/seance/42",
                "captured_at": "2026-12-02T10:00:00Z",
                "status": "ok",
            },
            {
                "provider": "internal_snapshot",
                "url": None,
                "captured_at": "2026-12-02T10:00:00Z",
                "status": "ok",
            },
        ],
        "passages": [
            {
                "id": str(PASSAGE.id),
                "ordinal": 0,
                "text": STATEMENT.text,
                "char_start": 0,
                "char_end": len(STATEMENT.text),
            }
        ],
        "context": {
            "before": [],
            "after": [
                {
                    "statement_id": str(NEIGHBOUR.statement_id),
                    "passage_id": str(NEIGHBOUR.id),
                    "person": {"id": str(BRUNO.id), "display_name": "Bruno Exemple"},
                    "text": NEIGHBOUR.text,
                    "start_ms": 980_000,
                }
            ],
        },
        # S15: the published replies of the person, apart from the words of the source.
        "replies": [
            {
                "text": "Réponse inventée d'Alice Exemple à cette prise de parole.",
                "published_at": "2026-12-09T09:01:00Z",
                "capacity": "person",
            }
        ],
    }


# H2
async def test_unknown_or_hidden_statement_is_404_problem_json(
    client: httpx.AsyncClient, fake: FakeStatementPage
) -> None:
    response = await client.get(f"/v1/statements/{uid(99)}")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json()["status"] == 404
    assert fake.asked == [uid(99)]


# H3
async def test_malformed_id_is_422_problem_json(
    client: httpx.AsyncClient, fake: FakeStatementPage
) -> None:
    response = await client.get("/v1/statements/not-a-uuid")

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_JSON
    assert fake.asked == []


# H4
async def test_internal_archive_exposes_no_url_nor_storage_key(client: httpx.AsyncClient) -> None:
    body = (await client.get(f"/v1/statements/{STATEMENT.id}")).text

    assert "private/snapshots" not in body
    assert "storage_key" not in body
    assert "sha256" not in body
