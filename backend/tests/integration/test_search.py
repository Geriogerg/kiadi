# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hybrid search of the passages of a person (roadmap S07).

Synthetic text, fictional persons (``tests/fixtures/search/README.md``), as the application role.
"""

import json
import math
import random
import struct
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.search import SqlVectorIndex, lexical_query, vector_query
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.embed_passages import EmbedPassages
from paroles.application.search_passages import SearchPassages
from paroles.domain.entities import AppUser, Contribution, Person, Source, Statement
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    DatePrecision,
    OriginKind,
    PersonKind,
    PersonStatus,
    SourceKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import ConfigurationError
from paroles.domain.ids import PassageId, PersonId, StatementId, TopicId, uuid7
from paroles.domain.search import SearchFilters, SearchHit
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

    async def say_many(self, person: Person, texts: list[str]) -> list[Statement]:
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
        statements = []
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
                statements.append(statement)
            await self.uow.commit()
        return statements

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

    # Two words: either one finds a passage, those sharing more words first; "retraités" and
    # "retraite" share their stem.
    assert await lexical(corpus, person, "L'âge de la retraite") == [RETIREMENT_AGE, PENSIONS]
    assert await lexical(corpus, person, "elysee") == [ELYSEE]


# T29b (found by T50: matching any word buried the passages only the vectors find)
async def test_lexical_search_needs_half_of_the_words_of_the_query(corpus: Corpus) -> None:
    person = await corpus.person()
    for speech in (RETIREMENT_AGE, PENSIONS, MUSEUM, ELYSEE):
        await corpus.say(person, speech)

    # Three words: a passage needs two; "seniors" is in none, the pensions share one.
    assert await lexical(corpus, person, "L'âge de la retraite des seniors") == [RETIREMENT_AGE]
    # Four words, rounded up: two still; the museum shares one ("dimanche").
    found = await lexical(corpus, person, "L'âge de départ à la retraite le dimanche")
    assert found == [RETIREMENT_AGE]
    assert set(await lexical(corpus, person, "retraite dimanche")) == {
        RETIREMENT_AGE,
        PENSIONS,
        MUSEUM,
    }


# T30
@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("l'âge & (retraite) | !: * <-> 'départ'", [RETIREMENT_AGE]),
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


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "search"


def fixture_lines(name: str) -> list[dict[str, Any]]:
    lines = (FIXTURES / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


class Hybrid:
    """Embeds the stored passages with the fake embedder, then runs the hybrid search."""

    def __init__(
        self, corpus: Corpus, embedder: Any, session_factory: async_sessionmaker[AsyncSession]
    ) -> None:
        self.corpus = corpus
        self.embedder = embedder
        self.uow_factory = lambda: SqlUnitOfWork(session_factory)

    async def embed(self) -> None:
        await EmbedPassages(self.uow_factory, self.embedder).run()

    async def search(
        self,
        person: Person,
        query: str,
        *,
        limit: int = 5,
        embedder: Any = None,
        reranker: Any = None,
        rerank_depth: int = 50,
        **filters: Any,
    ) -> list[SearchHit]:
        search = SearchPassages(
            self.uow_factory,
            embedder or self.embedder,
            reranker=reranker,
            rerank_depth=rerank_depth,
        )
        return list(await search.run(person.id, query, SearchFilters(**filters), limit=limit))

    async def texts(self, person: Person, query: str, **options: Any) -> list[str]:
        return [hit.passage.text for hit in await self.search(person, query, **options)]


@pytest.fixture
def hybrid(
    corpus: Corpus, hashing_embedder: Any, session_factory: async_sessionmaker[AsyncSession]
) -> Hybrid:
    return Hybrid(corpus, hashing_embedder(), session_factory)


class IndexedCorpus:
    """The corpus of ``tests/fixtures/search``: two fictional persons, embedded by the fake."""

    def __init__(self, hybrid: Hybrid) -> None:
        self.hybrid = hybrid
        self.persons: dict[str, Person] = {}
        self.keys: dict[StatementId, str] = {}

    async def load(self) -> "IndexedCorpus":
        rows = fixture_lines("corpus.jsonl")
        for name in sorted({row["person"] for row in rows}):
            person = await self.hybrid.corpus.person(f"Personne {name}")
            mine = [row for row in rows if row["person"] == name]
            statements = await self.hybrid.corpus.say_many(person, [row["text"] for row in mine])
            self.persons[name] = person
            self.keys |= {s.id: row["key"] for s, row in zip(statements, mine, strict=True)}
        await self.hybrid.embed()
        return self

    async def search(self, person: str, query: str, **options: Any) -> list[SearchHit]:
        return await self.hybrid.search(self.persons[person], query, **options)

    def key(self, hit: SearchHit) -> str:
        return self.keys[hit.passage.statement_id]


@pytest.fixture
async def indexed(hybrid: Hybrid) -> IndexedCorpus:
    return await IndexedCorpus(hybrid).load()


# T33
async def test_hybrid_search_puts_the_expected_passages_in_the_top_5(
    indexed: IndexedCorpus,
) -> None:
    queries = [q for q in fixture_lines("queries.jsonl") if q["kind"] == "lexical"]
    assert len(queries) >= 12

    for q in queries:
        found = [indexed.key(hit) for hit in await indexed.search(q["person"], q["query"])]
        assert len(found) == 5
        assert set(q["expected"]) <= set(found), (q["query"], found)


# T34
async def test_hybrid_hits_carry_their_score_and_both_ranks(indexed: IndexedCorpus) -> None:
    hits = await indexed.search("A", "Il faut repousser l'âge de départ à la retraite", limit=100)

    assert indexed.key(hits[0]) == "t-a-retraite"
    assert (hits[0].lexical_rank, hits[0].semantic_rank) == (1, 1)
    for hit in hits:
        ranks = [rank for rank in (hit.lexical_rank, hit.semantic_rank) if rank is not None]
        assert hit.score == pytest.approx(sum(1 / (60 + rank) for rank in ranks))
    # The vector search ranks every passage of the person; the full-text search only those
    # sharing a word with the query.
    assert len(hits) == 100
    assert any(hit.lexical_rank is None for hit in hits)
    assert all(hit.semantic_rank is not None for hit in hits)
    assert [hit.score for hit in hits] == sorted((hit.score for hit in hits), reverse=True)


class LengthReranker:
    """Scores a passage by its length: an order unrelated to the fused one."""

    model_id = "test/length@1"
    prompt_version = None

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str]]] = []

    def score(self, query: str, texts: Any) -> list[float]:
        self.calls.append((query, list(texts)))
        return [float(len(text)) for text in texts]


# S09 T23
async def test_reranker_reorders_the_top_rerank_depth_and_keeps_the_rest_in_fused_order(
    indexed: IndexedCorpus,
) -> None:
    query = "Il faut repousser l'âge de départ à la retraite"
    fused = await indexed.search("A", query, limit=15)
    reranker = LengthReranker()

    hits = await indexed.search("A", query, limit=15, reranker=reranker, rerank_depth=10)
    top5 = await indexed.search("A", query, limit=5, reranker=reranker, rerank_depth=10)

    head = sorted(fused[:10], key=lambda hit: -len(hit.passage.text))
    assert reranker.calls[0] == (query, [hit.passage.text for hit in fused[:10]])
    assert [hit.passage.id for hit in hits] == [h.passage.id for h in head + fused[10:]]
    assert [hit.rerank_score for hit in hits[:10]] == [float(len(h.passage.text)) for h in head]
    assert all(hit.rerank_score is None for hit in hits[10:])
    assert all(hit.rerank_score is None for hit in fused)
    assert [hit.passage.id for hit in top5] == [h.passage.id for h in head[:5]]
    assert len(reranker.calls[1][1]) == 10  # the depth is reranked even for a shorter limit
    # Fused scores and ranks are kept, for traceability.
    by_id = {hit.passage.id: hit for hit in fused}
    for hit in hits:
        assert (hit.score, hit.lexical_rank) == (
            by_id[hit.passage.id].score,
            by_id[hit.passage.id].lexical_rank,
        )


# T35
async def test_search_only_returns_passages_of_the_person(indexed: IndexedCorpus) -> None:
    for person in ("A", "B"):
        hits = await indexed.search(
            person, "Il faut repousser l'âge de départ à la retraite", limit=200
        )

        assert len(hits) == 100
        assert {hit.passage.person_id for hit in hits} == {indexed.persons[person].id}


# T36
async def test_an_unverifiable_passage_is_found_only_with_the_option(
    corpus: Corpus, hybrid: Hybrid
) -> None:
    person = await corpus.person()
    await corpus.say(person, RETIREMENT_AGE)
    await corpus.say(person, PENSIONS, verification_level=VerificationLevel.UNVERIFIABLE)
    await hybrid.embed()
    query = "La retraite des retraités"

    assert await hybrid.texts(person, query) == [RETIREMENT_AGE]
    hits = await hybrid.search(person, query, include_unverifiable=True)
    assert {hit.passage.text for hit in hits} == {RETIREMENT_AGE, PENSIONS}
    # Found by both searches, not by one of them only.
    assert all(None not in (hit.lexical_rank, hit.semantic_rank) for hit in hits)


# T37
async def test_hidden_passages_and_inactive_persons_are_never_found(
    corpus: Corpus, hybrid: Hybrid
) -> None:
    person = await corpus.person()
    await corpus.say(person, RETIREMENT_AGE)
    hidden = await corpus.say(person, PENSIONS)
    await hybrid.embed()  # both are public then: both get a vector, which stays once hidden
    async with corpus.uow as uow:
        stored = await uow.statements.get(hidden.id)
        assert stored is not None
        await uow.statements.update(
            replace(stored, visibility=Visibility.HIDDEN_MODERATED), corpus.context
        )
        await uow.commit()
    query = "La retraite des retraités"

    for option in (False, True):
        assert await hybrid.texts(person, query, include_unverifiable=option) == [RETIREMENT_AGE]

    async with corpus.uow as uow:
        stored_person = await uow.persons.get(person.id)
        assert stored_person is not None
        await uow.persons.update(
            replace(stored_person, status=PersonStatus.REJECTED), corpus.context
        )
        await uow.commit()

    for option in (False, True):
        assert await hybrid.texts(person, query, include_unverifiable=option) == []


# T38
async def test_search_filters_by_date_range(corpus: Corpus, hybrid: Hybrid) -> None:
    person = await corpus.person()
    spoken = {
        "La retraite, premier mars.": datetime(2024, 3, 1, 0, 0, tzinfo=UTC),
        "La retraite, fin mars.": datetime(2024, 3, 31, 23, 30, tzinfo=UTC),
        "La retraite, premier avril.": datetime(2024, 4, 1, 0, 0, tzinfo=UTC),
        "La retraite, fin février.": datetime(2024, 2, 29, 23, 59, tzinfo=UTC),
    }
    for speech, at in spoken.items():
        await corpus.say(person, speech, spoken_at=at, spoken_at_precision=DatePrecision.DAY)
    await corpus.say(person, "La retraite, jour inconnu.")
    await hybrid.embed()

    async def found(**dates: date) -> set[str]:
        return set(await hybrid.texts(person, "retraite", limit=10, **dates))

    march = {"La retraite, premier mars.", "La retraite, fin mars."}
    assert await found(spoken_from=date(2024, 3, 1), spoken_to=date(2024, 3, 31)) == march
    assert await found(spoken_from=date(2024, 3, 31)) == {
        "La retraite, fin mars.",
        "La retraite, premier avril.",
    }
    assert await found(spoken_to=date(2024, 3, 1)) == {
        "La retraite, premier mars.",
        "La retraite, fin février.",
    }
    assert len(await found()) == 5  # without a date filter, the undated passage too


# T39
async def test_search_filters_by_source_kind(corpus: Corpus, hybrid: Hybrid) -> None:
    person = await corpus.person()
    await corpus.say(person, RETIREMENT_AGE, source_kind=SourceKind.PARLIAMENT_RECORD)
    await corpus.say(person, PENSIONS, source_kind=SourceKind.SPEECH_TEXT)
    await hybrid.embed()

    async def found(*kinds: SourceKind) -> set[str]:
        texts = await hybrid.texts(person, "retraite retraités", source_kinds=frozenset(kinds))
        return set(texts)

    assert await found(SourceKind.SPEECH_TEXT) == {PENSIONS}
    assert await found(SourceKind.PARLIAMENT_RECORD) == {RETIREMENT_AGE}
    assert await found(SourceKind.AUDIO) == set()
    both = {RETIREMENT_AGE, PENSIONS}
    assert await found(SourceKind.SPEECH_TEXT, SourceKind.PARLIAMENT_RECORD) == both
    assert await found() == both  # no kind given: every kind


# R12: hypotheses as users write them name the person and say what the person thinks.
async def test_a_v1_shaped_hypothesis_finds_its_passage_by_full_text(corpus: Corpus) -> None:
    person = await corpus.person("Élise Exemple", match_aliases=("Élise d'Exemple",))
    await corpus.say(person, "Il faut interdire la corrida dans notre pays.")
    await corpus.say(person, "Le musée municipal ouvrira chaque dimanche.")

    found = await lexical(corpus, person, "Élise Exemple veut interdire la corrida.")

    assert found == ["Il faut interdire la corrida dans notre pays."]


async def test_a_query_left_without_words_finds_nothing_by_full_text(corpus: Corpus) -> None:
    person = await corpus.person("Élise Exemple", search_aliases=("Lili",))
    # She names herself and says she wants: the query's every word is in the passage.
    await corpus.say(person, "Élise Exemple veut, Lili est contre : voilà ce que disent les gens.")

    for query in ("Élise Exemple veut.", "Lili est contre !", "Exemple soutient"):
        assert await lexical(corpus, person, query) == []


# R11: the claim search leaves out statements under a word minimum. Read on the passage row,
# with no join (a join counted the words of every statement of the database at each search).
def test_the_word_minimum_is_read_on_the_passage_alone() -> None:
    filters = SearchFilters(min_statement_words=10)
    person = PersonId(uuid7())

    for query in (
        lexical_query(person, "retraite", filters, limit=10),
        vector_query(person, "model", [0.0] * 4, filters, limit=10),
    ):
        assert "statement" not in query.sql
        assert query.params["min_words"] == 10


async def test_the_word_minimum_leaves_out_short_statements_not_short_passages(
    corpus: Corpus, hybrid: Hybrid
) -> None:
    person = await corpus.person()
    await corpus.say(person, "La retraite : défavorable.")
    # Ten words as the segmenter counts them, a no-break space before the question mark.
    await corpus.say(person, "La retraite\u00a0? Avis défavorable, pour les raisons dites hier.")
    await corpus.say(person, "La retraite\u00a0? Avis défavorable, pour les raisons dites.")
    seventy = " ".join(["Mot", *["mot"] * 69]) + "."
    long_one = await corpus.say(person, f"{seventy} Sur la retraite, merci.")
    # Cut by hand as a cut may leave it: its last sentence alone, of four words.
    tail = "Sur la retraite, merci."
    async with corpus.uow:
        whole = (await corpus.uow.passages.list_for_statement(long_one.id))[0]
        first_id, last_id = PassageId(uuid7()), PassageId(uuid7())
        cut = len(long_one.text) - len(tail)
        await corpus.uow.passages.replace_for_statement(
            long_one.id,
            [
                replace(
                    whole,
                    id=first_id,
                    text=long_one.text[: cut - 1],
                    char_end=cut - 1,
                    next_passage_id=last_id,
                ),
                replace(
                    whole,
                    id=last_id,
                    ordinal=1,
                    text=tail,
                    char_start=cut,
                    char_end=len(long_one.text),
                    prev_passage_id=first_id,
                ),
            ],
        )
        await corpus.uow.commit()
    await hybrid.embed()

    found = set(await hybrid.texts(person, "retraite", limit=10, min_statement_words=10))

    assert "La retraite : défavorable." not in found
    assert "La retraite\u00a0? Avis défavorable, pour les raisons dites." not in found  # nine
    assert "La retraite\u00a0? Avis défavorable, pour les raisons dites hier." in found  # ten
    assert tail in found  # four words, of a statement of more than sixty
    assert len(await hybrid.texts(person, "retraite", limit=10)) == 5  # no minimum: every one


async def tag(
    session_factory: async_sessionmaker[AsyncSession], slug: str, passages: list[PassageId]
) -> TopicId:
    """A topic and the passages it is assigned to, by a method recorded as every label's is."""
    topic = TopicId(uuid7())
    async with session_factory() as session:
        await session.execute(
            text(
                "INSERT INTO topic_method (version, taxonomy_version, embedding_model,"
                " threshold, margin) VALUES ('test', 'test', 'test/hashing@1', 0.5, 0)"
                " ON CONFLICT DO NOTHING"
            )
        )
        await session.execute(
            text(
                "INSERT INTO topic (id, slug, label_fr, taxonomy_version)"
                " VALUES (:id, :slug, :slug, 'test')"
            ),
            {"id": topic, "slug": slug},
        )
        for passage_id in passages:
            await session.execute(
                text(
                    "INSERT INTO passage_topic (passage_id, topic_id, score, method_version)"
                    " VALUES (:passage, :topic, 1.0, 'test')"
                ),
                {"passage": passage_id, "topic": topic},
            )
        await session.commit()
    return topic


# T40
async def test_search_filters_by_topic(
    corpus: Corpus, hybrid: Hybrid, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    person = await corpus.person()
    for speech in (RETIREMENT_AGE, PENSIONS, MUSEUM):
        await corpus.say(person, speech)
    await hybrid.embed()
    ids = corpus.passage_ids
    retirement = await tag(session_factory, "retraites", [ids[RETIREMENT_AGE], ids[PENSIONS]])
    culture = await tag(session_factory, "culture", [ids[MUSEUM]])
    unused = await tag(session_factory, "peche", [])

    async def found(*topics: TopicId) -> set[str]:
        return set(await hybrid.texts(person, "retraite musée", topic_ids=frozenset(topics)))

    assert await found(retirement) == {RETIREMENT_AGE, PENSIONS}
    assert await found(culture) == {MUSEUM}
    assert await found(unused) == set()
    assert await found(retirement, culture) == await found() == {RETIREMENT_AGE, PENSIONS, MUSEUM}


# T41
async def test_search_refuses_an_embedder_other_than_the_model_of_the_index(
    corpus: Corpus, hybrid: Hybrid, hashing_embedder: Any
) -> None:
    person = await corpus.person()
    await corpus.say(person, RETIREMENT_AGE)

    with pytest.raises(ConfigurationError, match="empty: run `paroles index embed`"):
        await hybrid.search(person, "retraite")

    await hybrid.embed()
    other = hashing_embedder("test/other@1")
    with pytest.raises(ConfigurationError, match=r"vectors of test/hashing@1.*with test/other@1"):
        await hybrid.search(person, "retraite", embedder=other)
    assert await hybrid.texts(person, "retraite") == [RETIREMENT_AGE]


# Schema review of S07: reading passages by ID never returns hidden ones.
async def test_passages_read_by_id_are_public_ones_only(corpus: Corpus) -> None:
    person = await corpus.person()
    await corpus.say(person, RETIREMENT_AGE)
    await corpus.say(person, PENSIONS, verification_level=VerificationLevel.UNVERIFIABLE)
    await corpus.say(person, MUSEUM, visibility=Visibility.HIDDEN_MODERATED)
    ids = [corpus.passage_ids[speech] for speech in (RETIREMENT_AGE, PENSIONS, MUSEUM)]

    async with corpus.uow as uow:
        found = await uow.passages.get_many(ids)

    assert {passage.text for passage in found.values()} == {RETIREMENT_AGE, PENSIONS}
