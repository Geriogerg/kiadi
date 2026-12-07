# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hybrid search with real models on the synthetic corpus (roadmap S07, rerankers S09).

Loads the model (``ml``) and needs Postgres (``integration``): run locally with
``uv run pytest -m ml``. The paraphrases share no content word with their passage: only the
vector search can find them.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.ml.embedders import load_embedder
from paroles.adapters.ml.rerankers import load_reranker
from paroles.application.embed_passages import EmbedPassages
from paroles.application.search_passages import SearchPassages
from paroles.domain.entities import AppUser, Contribution, Person, Source, Statement
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    OriginKind,
    PersonKind,
    SourceKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import PersonId, StatementId, uuid7
from paroles.domain.search import SearchFilters
from paroles.domain.segmentation import segment_statement
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

pytestmark = [pytest.mark.integration, pytest.mark.ml]

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "search"
NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
DB_URL = "postgresql+psycopg://user:not-a-real-password@127.0.0.1:5432/paroles_test"


def fixture_lines(name: str) -> list[dict[str, Any]]:
    lines = (FIXTURES / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


async def load_corpus(
    uow: SqlUnitOfWork,
) -> tuple[dict[str, PersonId], dict[StatementId, str]]:
    """The fictional persons of the corpus and their statements: person IDs, statement keys."""
    author = AppUser(id=uuid7(), kind=UserKind.BOT, handle="bot:exemple", created_at=NOW)
    context = ChangeContext(author_id=author.id, reason="test")
    persons: dict[str, PersonId] = {}
    keys: dict[StatementId, str] = {}
    rows = fixture_lines("corpus.jsonl")
    async with uow:
        await uow.users.add(author)
        for name in sorted({row["person"] for row in rows}):
            person = Person(
                id=PersonId(uuid7()),
                display_name=f"Personne {name}",
                kind=PersonKind.POLITICIAN,
                layer=DataLayer.CURATED,
                wikidata_qid=f"Q{uuid7().int % 10**9 + 1}",
            )
            await uow.persons.add(person, context)
            persons[name] = person.id
        source = Source(
            id=uuid7(),
            kind=SourceKind.PARLIAMENT_RECORD,
            canonical_url="https://exemple.example/seance/1",
            layer=DataLayer.CURATED,
            origin=OriginKind.BULK_IMPORT,
            external_id="seance-1",
        )
        contribution = Contribution(
            id=uuid7(),
            contributor_id=author.id,
            kind=ContributionKind.ADD_STATEMENT,
            payload={},
            created_at=NOW,
            status=ContributionStatus.PUBLISHED,
        )
        await uow.sources.add(source, context)
        await uow.contributions.add(contribution)
        for row in rows:
            statement = await uow.statements.add(
                Statement(
                    id=StatementId(uuid7()),
                    source_id=source.id,
                    person_id=persons[row["person"]],
                    text=row["text"],
                    language="fr",
                    layer=DataLayer.CURATED,
                    verification_level=VerificationLevel.OFFICIAL,
                    visibility=Visibility.PUBLIC,
                    contribution_id=contribution.id,
                ),
                context,
            )
            await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
            keys[statement.id] = row["key"]
        await uow.commit()
    return persons, keys


# T50
@pytest.mark.parametrize("name", ["qwen3-embedding-0.6b", "bge-m3"])
async def test_paraphrases_find_their_passage_with_the_real_embedder(
    session_factory: async_sessionmaker[AsyncSession], name: str
) -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[call-arg]
    embedder = load_embedder(settings, name=name, device="auto")
    persons, keys = await load_corpus(SqlUnitOfWork(session_factory))
    await EmbedPassages(lambda: SqlUnitOfWork(session_factory), embedder, batch_size=32).run()
    search = SearchPassages(lambda: SqlUnitOfWork(session_factory), embedder)

    missed = {}
    for query in fixture_lines("queries.jsonl"):
        hits = await search.run(persons[query["person"]], query["query"], SearchFilters(), limit=5)
        found = [keys[hit.passage.statement_id] for hit in hits]
        if not set(query["expected"]) <= set(found):
            missed[query["query"]] = (query["kind"], found)

    assert missed == {}


# S09 T42
@pytest.mark.parametrize("reranker_name", ["bge-reranker-v2-m3", "qwen3-reranker-0.6b"])
async def test_every_query_keeps_its_passage_in_the_top_5_after_reranking(
    session_factory: async_sessionmaker[AsyncSession], reranker_name: str
) -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[call-arg]  # _env_file: a pydantic-settings init option
    embedder = load_embedder(settings, name="qwen3-embedding-0.6b", device="auto")
    reranker = load_reranker(settings, name=reranker_name, device="auto")
    persons, keys = await load_corpus(SqlUnitOfWork(session_factory))
    await EmbedPassages(lambda: SqlUnitOfWork(session_factory), embedder, batch_size=32).run()
    search = SearchPassages(lambda: SqlUnitOfWork(session_factory), embedder, reranker=reranker)

    missed = {}
    for query in fixture_lines("queries.jsonl"):
        hits = await search.run(persons[query["person"]], query["query"], SearchFilters(), limit=5)
        found = [keys[hit.passage.statement_id] for hit in hits]
        if not set(query["expected"]) <= set(found):
            missed[query["query"]] = (query["kind"], found)

    assert missed == {}
