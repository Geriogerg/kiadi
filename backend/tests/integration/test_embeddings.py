# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vectors of passages (roadmap S07): one model per index, resumable batches.

Synthetic text, fictional persons, a fake embedder; as the application role.
"""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.embed_passages import EmbedPassages, use_model
from paroles.domain.entities import AppUser, Contribution, Person, Source, Statement
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    OriginKind,
    PersonKind,
    PersonStatus,
    SourceKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import ConfigurationError, ConflictError
from paroles.domain.ids import StatementId, uuid7
from paroles.domain.segmentation import segment_statement
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
WORDS = ("budget", "commune", "rivière", "tribunal", "musée", "forêt", "école", "route")


def speech(seed: int, sentences: int = 2) -> str:
    """A short synthetic speech: one passage, with words that depend on ``seed``."""
    word = WORDS[seed % len(WORDS)]
    sentence = f"Le {word} numéro {seed} mérite toute notre attention cette année"
    return " ".join(f"{sentence}, phrase {n}." for n in range(sentences))


@pytest.fixture
def uow(session_factory: async_sessionmaker[AsyncSession]) -> SqlUnitOfWork:
    return SqlUnitOfWork(session_factory)


@pytest.fixture
async def author(uow: SqlUnitOfWork) -> AppUser:
    user = AppUser(id=uuid7(), kind=UserKind.BOT, handle="bot:exemple", created_at=NOW)
    async with uow:
        await uow.users.add(user)
        await uow.commit()
    return user


async def stored_statement(uow: SqlUnitOfWork, author: AppUser, **overrides: Any) -> Statement:
    """Store a fictional person, a source, a contribution and one segmented statement."""
    person = Person(
        id=uuid7(),
        display_name="Personne Exemple",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid=f"Q{uuid7().int % 10**9 + 1}",
    )
    source = Source(
        id=uuid7(),
        kind=SourceKind.PARLIAMENT_RECORD,
        canonical_url="https://exemple.example/seance/1",
        layer=DataLayer.CURATED,
        origin=OriginKind.BULK_IMPORT,
        external_id=str(uuid7()),
    )
    contribution = Contribution(
        id=uuid7(),
        contributor_id=author.id,
        kind=ContributionKind.ADD_STATEMENT,
        payload={},
        created_at=NOW,
        status=ContributionStatus.PUBLISHED,
    )
    values: dict[str, Any] = {
        "id": StatementId(uuid7()),
        "source_id": source.id,
        "person_id": person.id,
        "text": speech(0),
        "language": "fr",
        "layer": DataLayer.CURATED,
        "verification_level": VerificationLevel.OFFICIAL,
        "visibility": Visibility.PUBLIC,
        "contribution_id": contribution.id,
    }
    statement = Statement(**(values | overrides))
    context = ChangeContext(author_id=author.id, reason="test")
    async with uow:
        await uow.persons.add(person, context)
        await uow.sources.add(source, context)
        await uow.contributions.add(contribution)
        stored = await uow.statements.add(statement, context)
        await uow.passages.replace_for_statement(stored.id, segment_statement(stored))
        await uow.commit()
    return stored


async def vectors(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, tuple[str | None, list[float] | None]]:
    """Text of each passage -> (its model, its vector as floats)."""
    async with session_factory() as session:
        rows = await session.execute(
            text("SELECT text, embedding_model, embedding::text FROM passage")
        )
        return {
            passage_text: (model, None if vector is None else _floats(vector))
            for passage_text, model, vector in rows
        }


def _floats(literal: str) -> list[float]:
    return [float(value) for value in literal.strip("[]").split(",")]


# T22
async def test_embedding_gives_every_public_passage_a_vector_of_the_model(
    uow: SqlUnitOfWork,
    author: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
) -> None:
    for seed in range(3):
        await stored_statement(uow, author, text=speech(seed))
    hidden = await stored_statement(
        uow, author, text=speech(7), visibility=Visibility.HIDDEN_MODERATED
    )
    removed = await stored_statement(
        uow, author, text=speech(6), visibility=Visibility.REMOVED_LEGAL
    )
    embedder = hashing_embedder()

    report = await EmbedPassages(lambda: SqlUnitOfWork(session_factory), embedder).run()

    stored = await vectors(session_factory)
    assert report.passages == 3
    for seed in range(3):
        model, vector = stored[speech(seed)]
        assert model == embedder.model_id
        assert vector == pytest.approx(embedder.embed_query(speech(seed)), abs=1e-3)
    assert stored[hidden.text] == (None, None)
    assert stored[removed.text] == (None, None)


def stop_at_batch(number: int) -> Any:
    def before_batch(batch: int) -> None:
        if batch == number:
            raise RuntimeError("the embedding stopped")

    return before_batch


# T23
async def test_embedding_again_embeds_only_what_is_missing(
    uow: SqlUnitOfWork,
    author: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
) -> None:
    for seed in range(5):
        await stored_statement(uow, author, text=speech(seed))

    def embed(**options: Any) -> EmbedPassages:
        embedder = hashing_embedder(**options)
        return EmbedPassages(lambda: SqlUnitOfWork(session_factory), embedder, batch_size=2)

    with pytest.raises(RuntimeError, match="stopped"):
        await embed(before_batch=stop_at_batch(1)).run()
    kept = [vector for _, vector in (await vectors(session_factory)).values() if vector]
    resumed = await embed().run()
    again = await embed().run()

    assert len(kept) == 2
    assert (resumed.passages, again.passages) == (3, 0)


# T24
async def test_embedding_with_another_model_is_refused_without_replace(
    uow: SqlUnitOfWork,
    author: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
) -> None:
    await stored_statement(uow, author, text=speech(1))
    first = hashing_embedder(model_id="test/model-a@1")
    await EmbedPassages(lambda: SqlUnitOfWork(session_factory), first).run()
    await stored_statement(uow, author, text=speech(2))
    other = hashing_embedder(model_id="test/model-b@1")

    with pytest.raises(ConflictError, match=r"test/model-a@1.*--replace"):
        await EmbedPassages(lambda: SqlUnitOfWork(session_factory), other).run()

    stored = await vectors(session_factory)
    assert stored[speech(1)][0] == "test/model-a@1"
    assert stored[speech(2)] == (None, None)
    assert other.batches == 0


# T25
async def test_replacing_the_model_clears_every_vector_first_and_is_audited(
    uow: SqlUnitOfWork,
    author: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
) -> None:
    for seed in range(3):
        await stored_statement(uow, author, text=speech(seed))
    model_a = hashing_embedder(model_id="test/model-a@1")
    model_b = hashing_embedder(model_id="test/model-b@1")
    await EmbedPassages(lambda: SqlUnitOfWork(session_factory), model_a).run()

    same = await EmbedPassages(lambda: SqlUnitOfWork(session_factory), model_a).run(replace=True)
    report = await EmbedPassages(lambda: SqlUnitOfWork(session_factory), model_b).run(replace=True)

    assert (same.replaced_model, same.passages) == (None, 0)
    assert (report.replaced_model, report.passages) == ("test/model-a@1", 3)
    assert {model for model, _ in (await vectors(session_factory)).values()} == {"test/model-b@1"}
    async with session_factory() as session:
        index_model = await session.scalar(text("SELECT model_id FROM embedding_index"))
        events = (
            await session.execute(
                text(
                    "SELECT action, details FROM audit_event "
                    "WHERE target_type = 'embedding_index' ORDER BY id"
                )
            )
        ).all()
    assert index_model == "test/model-b@1"
    assert [(action, details) for action, details in events] == [
        ("vector_index.model_set", {"from": None, "to": "test/model-a@1"}),
        ("vector_index.model_replaced", {"from": "test/model-a@1", "to": "test/model-b@1"}),
    ]


# T26
async def test_vectors_of_a_model_replaced_meanwhile_are_refused(
    uow: SqlUnitOfWork,
    author: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
    engine: Engine,
    hashing_embedder: Any,
) -> None:
    for seed in range(2):
        await stored_statement(uow, author, text=speech(seed))

    def another_process_replaces_the_model(batch: int) -> None:
        if batch == 1:
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE passage SET embedding = NULL, embedding_model = NULL")
                )
                connection.execute(text("UPDATE embedding_index SET model_id = 'test/model-b@1'"))

    model_a = hashing_embedder(
        model_id="test/model-a@1", before_batch=another_process_replaces_the_model
    )

    with pytest.raises(ConflictError, match="model of the vector index"):
        await EmbedPassages(lambda: SqlUnitOfWork(session_factory), model_a, batch_size=1).run()

    assert {model for model, _ in (await vectors(session_factory)).values()} == {None}


# T27
async def test_an_embedder_of_another_dimension_is_refused_before_any_write(
    uow: SqlUnitOfWork,
    author: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
) -> None:
    await stored_statement(uow, author, text=speech(1))
    small = hashing_embedder(dimensions=8)

    with pytest.raises(ConfigurationError, match=r"8 dimensions.*1024"):
        await EmbedPassages(lambda: SqlUnitOfWork(session_factory), small).run()

    async with session_factory() as session:
        assert await session.scalar(text("SELECT count(*) FROM embedding_index")) == 0
    assert small.batches == 0


# T28
async def test_passages_cut_again_after_a_revision_are_embedded_by_the_next_run(
    uow: SqlUnitOfWork,
    author: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
) -> None:
    statement = await stored_statement(uow, author, text=speech(1))
    embedder = hashing_embedder()
    await EmbedPassages(lambda: SqlUnitOfWork(session_factory), embedder).run()

    async with uow:
        revised = await uow.statements.update(
            replace(statement, text=speech(2)), ChangeContext(author.id, "corrected text")
        )
        await uow.passages.replace_for_statement(revised.id, segment_statement(revised))
        await uow.commit()
    report = await EmbedPassages(lambda: SqlUnitOfWork(session_factory), embedder).run()

    stored = await vectors(session_factory)
    assert report.passages == 1
    assert list(stored) == [speech(2)]
    assert stored[speech(2)][1] == pytest.approx(embedder.embed_query(speech(2)), abs=1e-3)


# Schema review of S07: the text of a person who is not active never leaves to be embedded.
async def test_passages_of_a_person_who_is_not_active_get_no_vector(
    uow: SqlUnitOfWork,
    author: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
) -> None:
    await stored_statement(uow, author, text=speech(1))
    inactive = await stored_statement(uow, author, text=speech(2))
    async with uow:
        person = await uow.persons.get(inactive.person_id)
        assert person is not None
        await uow.persons.update(
            replace(person, status=PersonStatus.REJECTED),
            ChangeContext(author_id=author.id, reason="test"),
        )
        await uow.commit()

    report = await EmbedPassages(lambda: SqlUnitOfWork(session_factory), hashing_embedder()).run()

    assert report.passages == 1
    assert (await vectors(session_factory))[inactive.text] == (None, None)


# Schema review of S07: two first runs at once, with two models.
async def test_two_first_models_at_once_leave_one_model_and_refuse_the_other(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    def factory() -> SqlUnitOfWork:
        return SqlUnitOfWork(session_factory)

    results = await asyncio.gather(
        use_model(factory, "test/a@1", 1024, replace=False, action="embedding with test/a@1"),
        use_model(factory, "test/b@1", 1024, replace=False, action="embedding with test/b@1"),
        return_exceptions=True,
    )

    assert sorted(type(result).__name__ for result in results) == ["ConflictError", "NoneType"]
    async with session_factory() as session:
        models = (await session.scalars(text("SELECT model_id FROM embedding_index"))).all()
        events = await session.scalar(
            text("SELECT count(*) FROM audit_event WHERE action = 'vector_index.model_set'")
        )
    assert len(models) == 1
    assert events == 1
