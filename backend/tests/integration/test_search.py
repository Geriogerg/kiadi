# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hybrid search of the passages of a person (roadmap S07).

Synthetic text, fictional persons (``tests/fixtures/search/README.md``), as the application role.
"""

import math
import random
import struct
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.search import SqlVectorIndex, vector_query
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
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
from paroles.domain.ids import PassageId, PersonId, StatementId, uuid7
from paroles.domain.search import SearchFilters
from paroles.domain.segmentation import segment_statement
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


@pytest.fixture
def uow(session_factory: async_sessionmaker[AsyncSession]) -> SqlUnitOfWork:
    return SqlUnitOfWork(session_factory)


class Corpus:
    """Stores fictional persons and their statements, one passage each, and finds them again."""

    def __init__(self, uow: SqlUnitOfWork, author: AppUser) -> None:
        self.uow = uow
        self.context = ChangeContext(author_id=author.id, reason="test")
        self.author = author
        self.passage_ids: dict[str, PassageId] = {}

    async def person(self, name: str = "Personne Exemple", **overrides: Any) -> Person:
        values: dict[str, Any] = {
            "id": PersonId(uuid7()),
            "display_name": name,
            "kind": PersonKind.POLITICIAN,
            "layer": DataLayer.CURATED,
            "wikidata_qid": f"Q{uuid7().int % 10**9 + 1}",
        }
        person = Person(**(values | overrides))
        async with self.uow:
            await self.uow.persons.add(person, self.context)
            await self.uow.commit()
        return person

    async def say(
        self,
        person: Person,
        text: str,
        *,
        source_kind: SourceKind = SourceKind.PARLIAMENT_RECORD,
        **overrides: Any,
    ) -> Statement:
        """Store one statement of ``person`` and its passages; remember them by text."""
        source = Source(
            id=uuid7(),
            kind=source_kind,
            canonical_url="https://exemple.example/seance/1",
            layer=DataLayer.CURATED,
            origin=OriginKind.BULK_IMPORT,
            external_id=str(uuid7()),
        )
        contribution = Contribution(
            id=uuid7(),
            contributor_id=self.author.id,
            kind=ContributionKind.ADD_STATEMENT,
            payload={},
            created_at=NOW,
            status=ContributionStatus.PUBLISHED,
        )
        values: dict[str, Any] = {
            "id": StatementId(uuid7()),
            "source_id": source.id,
            "person_id": person.id,
            "text": text,
            "language": "fr",
            "layer": DataLayer.CURATED,
            "verification_level": VerificationLevel.OFFICIAL,
            "visibility": Visibility.PUBLIC,
            "contribution_id": contribution.id,
        }
        async with self.uow:
            await self.uow.sources.add(source, self.context)
            await self.uow.contributions.add(contribution)
            statement = await self.uow.statements.add(
                Statement(**(values | overrides)), self.context
            )
            passages = segment_statement(statement)
            await self.uow.passages.replace_for_statement(statement.id, passages)
            await self.uow.commit()
        for passage in passages:
            self.passage_ids[passage.text] = passage.id
        return statement

    async def say_many(self, person: Person, texts: list[str]) -> None:
        """Store many short statements of ``person`` from one source, in one transaction."""
        source = Source(
            id=uuid7(),
            kind=SourceKind.PARLIAMENT_RECORD,
            canonical_url="https://exemple.example/seance/2",
            layer=DataLayer.CURATED,
            origin=OriginKind.BULK_IMPORT,
            external_id=str(uuid7()),
        )
        contribution = Contribution(
            id=uuid7(),
            contributor_id=self.author.id,
            kind=ContributionKind.ADD_STATEMENT,
            payload={},
            created_at=NOW,
            status=ContributionStatus.PUBLISHED,
        )
        async with self.uow:
            await self.uow.sources.add(source, self.context)
            await self.uow.contributions.add(contribution)
            for text in texts:
                statement = await self.uow.statements.add(
                    Statement(
                        id=StatementId(uuid7()),
                        source_id=source.id,
                        person_id=person.id,
                        text=text,
                        language="fr",
                        layer=DataLayer.CURATED,
                        verification_level=VerificationLevel.OFFICIAL,
                        visibility=Visibility.PUBLIC,
                        contribution_id=contribution.id,
                    ),
                    self.context,
                )
                passages = segment_statement(statement)
                await self.uow.passages.replace_for_statement(statement.id, passages)
                self.passage_ids |= {passage.text: passage.id for passage in passages}
            await self.uow.commit()

    def texts(self, ids: Any) -> list[str]:
        by_id = {passage_id: text for text, passage_id in self.passage_ids.items()}
        return [by_id[passage_id] for passage_id in ids]


@pytest.fixture
async def corpus(uow: SqlUnitOfWork) -> Corpus:
    author = AppUser(id=uuid7(), kind=UserKind.BOT, handle="bot:exemple", created_at=NOW)
    async with uow:
        await uow.users.add(author)
        await uow.commit()
    return Corpus(uow, author)


RETIREMENT_AGE = "Le gouvernement veut repousser l'âge de départ à la retraite de deux ans."
PENSIONS = "Les retraités modestes attendent depuis longtemps une revalorisation des pensions."
MUSEUM = "Le musée municipal ouvrira désormais ses portes chaque dimanche matin."
ELYSEE = "Nous serons reçus demain matin à l'Élysée avec les élus de la commission."


async def lexical(corpus: Corpus, person: Person, query: str, **filters: Any) -> list[str]:
    async with corpus.uow as uow:
        ids = await uow.lexical_index.search(person.id, query, SearchFilters(**filters), limit=100)
    return corpus.texts(ids)


# T29
async def test_lexical_search_finds_passages_sharing_some_of_the_words(corpus: Corpus) -> None:
    person = await corpus.person()
    for speech in (RETIREMENT_AGE, PENSIONS, MUSEUM, ELYSEE):
        await corpus.say(person, speech)

    # "seniors" is in no passage: every passage sharing any word of the query is found,
    # those sharing more words first; "retraités" and "retraite" share their stem.
    assert await lexical(corpus, person, "L'âge de la retraite des seniors") == [
        RETIREMENT_AGE,
        PENSIONS,
    ]
    assert await lexical(corpus, person, "elysee") == [ELYSEE]


# T30
@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("l'âge & (retraite) | !: * <-> 'départ'", [RETIREMENT_AGE, PENSIONS]),
        ("« L’âge » — de… la ? retraite !", [RETIREMENT_AGE, PENSIONS]),
        # Stop words, accented or not, and those the French list of PostgreSQL leaves out.
        ("Le la les de du à où être a été même", []),
        ("Qu'il en soit ainsi : à vous l'été.", []),
        ("", []),
    ],
)
async def test_lexical_search_accepts_any_punctuation_and_stop_words_only(
    corpus: Corpus, query: str, found: list[str]
) -> None:
    person = await corpus.person()
    for speech in (RETIREMENT_AGE, PENSIONS, MUSEUM):
        await corpus.say(person, speech)

    assert await lexical(corpus, person, query) == found


MODEL = "test/model@1"


def unit(angle: float) -> list[float]:
    """A unit vector at ``angle`` radians from the first axis, in the plane of the first two."""
    return [math.cos(angle), math.sin(angle)] + [0.0] * 1022


async def store_vectors(corpus: Corpus, by_text: dict[str, list[float]]) -> None:
    async with corpus.uow as uow:
        if await uow.vector_index.model() is None:
            await uow.vector_index.replace_model(MODEL)
        await uow.vector_index.store(
            MODEL, {corpus.passage_ids[text]: vector for text, vector in by_text.items()}
        )
        await uow.commit()


async def nearest(
    corpus: Corpus, person: Person, vector: list[float], *, limit: int = 100, **filters: Any
) -> list[str]:
    async with corpus.uow as uow:
        ids = await uow.vector_index.search(
            person.id, MODEL, vector, SearchFilters(**filters), limit=limit
        )
    return corpus.texts(ids)


# T31
async def test_vector_search_ranks_by_cosine_distance(corpus: Corpus) -> None:
    person = await corpus.person()
    angles = {RETIREMENT_AGE: 0.9, PENSIONS: 0.2, MUSEUM: 2.5, ELYSEE: 0.5}
    for speech in angles:
        await corpus.say(person, speech)
    await store_vectors(corpus, {speech: unit(angle) for speech, angle in angles.items()})

    assert await nearest(corpus, person, unit(0.0)) == [PENSIONS, ELYSEE, RETIREMENT_AGE, MUSEUM]
    assert await nearest(corpus, person, unit(0.0), limit=2) == [PENSIONS, ELYSEE]


def random_unit(generator: random.Random) -> list[float]:
    vector = [generator.gauss(0, 1) for _ in range(1024)]
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector]


def half(vector: list[float]) -> list[float]:
    """The values PostgreSQL keeps in a halfvec."""
    return list(struct.unpack(f"<{len(vector)}e", struct.pack(f"<{len(vector)}e", *vector)))


def cosine_distance(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return 1 - dot / math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))


# T32
async def test_vector_search_keeps_scanning_the_index_until_it_has_enough_passages_of_the_person(
    corpus: Corpus, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    generator = random.Random(7)  # noqa: S311 (test vectors, not secrets)
    crowd, rare = await corpus.person("Personne Bavarde"), await corpus.person("Personne Rare")
    vectors: dict[str, list[float]] = {}
    for person, count in ((crowd, 400), (rare, 20)):
        texts = [f"{person.display_name} prend la parole, intervention {n}." for n in range(count)]
        await corpus.say_many(person, texts)
        vectors |= {passage_text: random_unit(generator) for passage_text in texts}
    await store_vectors(corpus, vectors)
    query = random_unit(generator)
    rare_texts = [t for t in vectors if t.startswith(rare.display_name)]
    expected = sorted(rare_texts, key=lambda t: cosine_distance(half(vectors[t]), half(query)))

    async with session_factory() as session:
        # Leave the planner no other way than the HNSW index: it then filters by person after
        # the scan, and without iterative scans it would stop at hnsw.ef_search (40) rows.
        for setting in ("enable_seqscan", "enable_bitmapscan", "enable_sort"):
            await session.execute(text(f"SET {setting} = off"))
        search = vector_query(rare.id, MODEL, query, SearchFilters(), limit=20)
        plan = "\n".join(await session.scalars(text("EXPLAIN " + search.sql), search.params))
        found = await SqlVectorIndex(session).search(
            rare.id, MODEL, query, SearchFilters(), limit=20
        )

    assert "ix_passage_embedding" in plan
    assert corpus.texts(found) == expected
