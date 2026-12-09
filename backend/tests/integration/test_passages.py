# SPDX-License-Identifier: AGPL-3.0-or-later
"""Storage of passages (roadmap S06). Synthetic text, fictional persons, as the application role."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.embed_passages import EmbedPassages
from paroles.application.segment_statements import SegmentStatements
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
from paroles.domain.errors import ConflictError, InvariantViolationError
from paroles.domain.ids import StatementId, uuid7
from paroles.domain.segmentation import SEGMENTER_VERSION, segment_statement
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def sentences(count: int, words: int = 40) -> str:
    return " ".join(" ".join(["Mot", *["mot"] * (words - 1)]) + "." for _ in range(count))


def numbered(count: int, words: int = 40) -> str:
    """Sentences that differ from each other: ``Phrase 1 mot mot…``."""
    return " ".join(
        " ".join(["Phrase", str(n), *["mot"] * (words - 2)]) + "." for n in range(1, count + 1)
    )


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
    """Store a fictional person, a source, a contribution and one statement."""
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
        "text": sentences(10),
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
        await uow.commit()
    return stored


async def _count(session_factory: async_sessionmaker[AsyncSession]) -> int:
    async with session_factory() as session:
        return int(await session.scalar(text("SELECT count(*) FROM passage")) or 0)


# E1
async def test_passages_are_stored_and_read_back_in_order(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    statement = await stored_statement(uow, author)
    passages = segment_statement(statement)

    async with uow:
        changed = await uow.passages.replace_for_statement(statement.id, passages)
        await uow.commit()
    async with uow:
        stored = await uow.passages.list_for_statement(statement.id)

    assert changed is True
    assert list(stored) == passages


# E2
async def test_replacing_with_identical_passages_keeps_their_ids(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    statement = await stored_statement(uow, author)
    first = segment_statement(statement)
    async with uow:
        await uow.passages.replace_for_statement(statement.id, first)
        await uow.commit()

    async with uow:
        changed = await uow.passages.replace_for_statement(
            statement.id, segment_statement(statement)
        )
        await uow.commit()
    async with uow:
        stored = await uow.passages.list_for_statement(statement.id)

    assert changed is False
    assert list(stored) == first


# E3
async def test_replacing_after_a_text_change_writes_the_new_chain(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement = await stored_statement(uow, author)
    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        await uow.commit()
    async with uow:
        revised = await uow.statements.update(
            replace(statement, text=sentences(3)), ChangeContext(author.id, "corrected text")
        )
        await uow.commit()

    new = segment_statement(revised)
    async with uow:
        changed = await uow.passages.replace_for_statement(statement.id, new)
        await uow.commit()
    async with uow:
        stored = await uow.passages.list_for_statement(statement.id)

    assert changed is True
    assert list(stored) == new
    assert await _count(session_factory) == len(new) == 1


# R13: a corrected word changes one passage; the others keep their IDs, which the gold labels of
# the evaluation set refer to.
async def test_unchanged_passages_keep_their_ids_when_a_statement_is_cut_again(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement = await stored_statement(uow, author, text=numbered(20))
    first = segment_statement(statement)
    async with uow:
        await uow.passages.replace_for_statement(statement.id, first)
        await uow.commit()
    corrected = statement.text.replace("Phrase 7 mot", "Phrase 7 mots")
    async with uow:
        revised = await uow.statements.update(
            replace(statement, text=corrected), ChangeContext(author.id, "corrected word")
        )
        await uow.commit()

    new = segment_statement(revised)
    async with uow:
        changed = await uow.passages.replace_for_statement(statement.id, new)
        await uow.commit()
    async with uow:
        stored = list(await uow.passages.list_for_statement(statement.id))

    before = {passage.text: passage for passage in first}
    kept = [passage for passage in stored if passage.text in before]
    assert changed is True
    assert len(first) == len(stored) == 5
    assert [(p.ordinal, p.text, p.char_start, p.char_end) for p in stored] == [
        (p.ordinal, p.text, p.char_start, p.char_end) for p in new
    ]
    assert len(kept) == 4  # only the passage with the corrected word is new
    assert [p.id for p in kept] == [before[p.text].id for p in kept]
    assert any(p.char_start != before[p.text].char_start for p in kept)  # moved by the correction
    ids = [p.id for p in stored]
    assert [p.prev_passage_id for p in stored] == [None, *ids[:-1]]
    assert [p.next_passage_id for p in stored] == [*ids[1:], None]
    assert await _count(session_factory) == len(stored)


# E4
async def test_statements_needing_segmentation_are_those_without_current_passages(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    without = await stored_statement(uow, author)
    current = await stored_statement(uow, author)
    outdated = await stored_statement(uow, author)
    hidden = await stored_statement(
        uow,
        author,
        verification_level=VerificationLevel.PENDING,
        visibility=Visibility.HIDDEN_PENDING,
    )
    async with uow:
        await uow.passages.replace_for_statement(current.id, segment_statement(current))
        await uow.passages.replace_for_statement(
            outdated.id,
            [replace(p, segmenter_version="0") for p in segment_statement(outdated)],
        )
        await uow.commit()

    async with uow:
        everything = await uow.passages.statements_to_segment(
            SEGMENTER_VERSION, after=None, limit=10
        )
        page = await uow.passages.statements_to_segment(
            SEGMENTER_VERSION, after=without.id, limit=1
        )

    assert list(everything) == sorted([without.id, outdated.id, hidden.id])
    assert list(page) == [sorted([outdated.id, hidden.id])[0]]


async def test_passages_of_another_statement_are_refused(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    first = await stored_statement(uow, author)
    second = await stored_statement(uow, author)

    async with uow:
        with pytest.raises(InvariantViolationError, match="belong to the statement"):
            await uow.passages.replace_for_statement(first.id, segment_statement(second))

    assert await _count(session_factory) == 0


# E5 (review): `paroles segment` read a statement, an import revised it, then the catch-up wrote
# passages cut from the old text. Passages that are not slices of the current text are refused.
async def test_passages_cut_from_an_older_text_are_refused(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement = await stored_statement(uow, author)
    async with uow:
        await uow.statements.update(
            replace(statement, text=sentences(3)), ChangeContext(author.id, "corrected text")
        )
        await uow.commit()

    async with uow:
        with pytest.raises(ConflictError, match="current text"):
            await uow.passages.replace_for_statement(statement.id, segment_statement(statement))

    assert await _count(session_factory) == 0


# E6 (schema review): new rules that cut the same way keep the passages, and what refers to them
# (embeddings, stance judgments), and only record the version.
async def test_same_cut_by_newer_rules_keeps_the_passage_ids(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    statement = await stored_statement(uow, author)
    older = [replace(p, segmenter_version="0") for p in segment_statement(statement)]
    async with uow:
        await uow.passages.replace_for_statement(statement.id, older)
        await uow.commit()

    async with uow:
        changed = await uow.passages.replace_for_statement(
            statement.id, segment_statement(statement)
        )
        await uow.commit()
    async with uow:
        stored = await uow.passages.list_for_statement(statement.id)

    assert changed is True
    assert list(stored) == [replace(p, segmenter_version=SEGMENTER_VERSION) for p in older]


# E7 (review): the statement stays locked until its new passages are committed, so an import
# cannot revise its text in between.
async def test_the_statement_stays_locked_until_its_passages_are_written(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement = await stored_statement(uow, author)
    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        async with session_factory() as other:
            await other.execute(text("SET lock_timeout = '100ms'"))
            with pytest.raises(DBAPIError, match="lock timeout"):
                await other.execute(
                    text("UPDATE statement SET text = text WHERE id = :id"), {"id": statement.id}
                )
            await other.rollback()
        await uow.commit()


# --- Catch-up: `paroles segment` -------------------------------------------------------------


def catch_up(session_factory: async_sessionmaker[AsyncSession]) -> SegmentStatements:
    return SegmentStatements(lambda: SqlUnitOfWork(session_factory), batch_size=2)


# G1
async def test_catch_up_segments_statements_without_passages(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statements = [
        await stored_statement(uow, author, text=sentences(count)) for count in (1, 5, 10)
    ]

    report = await catch_up(session_factory).run()

    # 40, 200 and 400 words: 1 passage, 1 (the short tail joins the first), 3 (160, 160, 80).
    assert (report.statements, report.passages) == (3, 1 + 1 + 3)
    async with uow:
        for statement in statements:
            assert list(await uow.passages.list_for_statement(statement.id)) != []


# G2
async def test_catch_up_twice_changes_nothing_the_second_time(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await stored_statement(uow, author)
    await catch_up(session_factory).run()

    report = await catch_up(session_factory).run()

    assert (report.statements, report.passages) == (0, 0)


# G3
async def test_catch_up_cuts_again_the_passages_of_older_rules(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement = await stored_statement(uow, author)
    async with uow:
        await uow.passages.replace_for_statement(
            statement.id,
            [replace(p, segmenter_version="0") for p in segment_statement(statement)],
        )
        await uow.commit()

    report = await catch_up(session_factory).run()

    assert report.statements == 1
    async with uow:
        stored = await uow.passages.list_for_statement(statement.id)
    assert {passage.segmenter_version for passage in stored} == {SEGMENTER_VERSION}


# G4 (second review): an import revising a listed statement (text appended, new time span) while
# `paroles segment` runs. The catch-up locks the statement before cutting it, so it cuts the
# revised text, not the one it would have read before the import committed.
async def test_catch_up_waits_for_an_import_revising_the_statement(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement = await stored_statement(uow, author, start_ms=1_000, end_ms=2_000)
    async with uow:
        await uow.passages.replace_for_statement(
            statement.id, [replace(p, segmenter_version="0") for p in segment_statement(statement)]
        )
        await uow.commit()

    importer = SqlUnitOfWork(session_factory)
    async with importer:
        revised = await importer.statements.update(
            replace(
                statement, text=f"{statement.text} {sentences(4)}", start_ms=3_000, end_ms=8_000
            ),
            ChangeContext(author.id, "appended"),
        )
        running = asyncio.create_task(catch_up(session_factory).run())
        await asyncio.sleep(0.5)  # the catch-up lists the statement and waits for its lock
        await importer.passages.replace_for_statement(revised.id, segment_statement(revised))
        await importer.commit()
    await running

    async with uow:
        stored = await uow.passages.list_for_statement(statement.id)
    expected = segment_statement(revised)
    assert [(p.char_start, p.char_end, p.start_ms, p.end_ms) for p in stored] == [
        (p.char_start, p.char_end, p.start_ms, p.end_ms) for p in expected
    ]


async def test_passages_follow_the_time_span_of_their_statement(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    statement = await stored_statement(uow, author, start_ms=1_000, end_ms=2_000)
    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        await uow.commit()

    async with uow:
        await uow.statements.update(
            replace(statement, start_ms=None, end_ms=None), ChangeContext(author.id, "no time")
        )
        await uow.commit()
    async with uow:
        stored = await uow.passages.list_for_statement(statement.id)

    assert {(passage.start_ms, passage.end_ms) for passage in stored} == {(None, None)}


async def _judgments(session_factory: async_sessionmaker[AsyncSession]) -> int:
    async with session_factory() as session:
        return int(await session.scalar(text("SELECT count(*) FROM stance_judgment")) or 0)


# S10-T48: a passage cut again from a changed text is a new passage; the labels of the old one
# judged words that are gone, and go with it.
async def test_resegmenting_drops_the_stance_judgments_of_old_passages(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement = await stored_statement(uow, author)
    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        await uow.commit()
    async with uow:
        judged = (await uow.passages.list_for_statement(statement.id))[0]
    async with session_factory() as session:
        await session.execute(
            text(
                "INSERT INTO stance_judgment (passage_id, hypothesis_hash, label, engine,"
                " engine_version, prompt_version) VALUES (:passage, :hash, 'supports', 'test',"
                " 'scripted@1', 'script@1')"
            ),
            {"passage": judged.id, "hash": "0" * 64},
        )
        await session.commit()
    async with uow:
        revised = await uow.statements.update(
            replace(statement, text=sentences(3)), ChangeContext(author.id, "corrected text")
        )
        await uow.commit()

    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(revised))
        await uow.commit()

    assert await _judgments(session_factory) == 0


# R13: a kept passage was judged with its neighbours, which a new cut may have changed; its labels
# go too. Only the ID stays.
async def test_a_new_cut_drops_the_stance_labels_of_the_passages_it_keeps(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement = await stored_statement(uow, author, text=numbered(15))
    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        await uow.commit()
    async with uow:
        first = (await uow.passages.list_for_statement(statement.id))[0]
    async with session_factory() as session:
        await session.execute(
            text(
                "INSERT INTO stance_judgment (passage_id, hypothesis_hash, label, engine,"
                " engine_version, prompt_version) VALUES (:passage, :hash, 'supports', 'test',"
                " 'scripted@1', 'script@1')"
            ),
            {"passage": first.id, "hash": "0" * 64},
        )
        await session.commit()
    corrected = statement.text.replace("Phrase 7 mot", "Phrase 7 mots")
    async with uow:
        revised = await uow.statements.update(
            replace(statement, text=corrected), ChangeContext(author.id, "corrected word")
        )
        await uow.commit()

    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(revised))
        await uow.commit()
    async with uow:
        stored = await uow.passages.list_for_statement(statement.id)

    assert stored[0].id == first.id
    assert await _judgments(session_factory) == 0


# R13: a kept passage keeps its vector; only the passage with the correction needs one.
async def test_a_passage_kept_by_a_new_cut_keeps_its_vector(
    uow: SqlUnitOfWork,
    author: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
) -> None:
    statement = await stored_statement(uow, author, text=numbered(15))
    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        await uow.commit()
    await EmbedPassages(lambda: SqlUnitOfWork(session_factory), hashing_embedder()).run()
    corrected = statement.text.replace("Phrase 7 mot", "Phrase 7 mots")
    async with uow:
        revised = await uow.statements.update(
            replace(statement, text=corrected), ChangeContext(author.id, "corrected word")
        )
        await uow.commit()

    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(revised))
        await uow.commit()

    async with session_factory() as session:
        without = await session.scalar(text("SELECT count(*) FROM passage WHERE embedding IS NULL"))
        total = await session.scalar(text("SELECT count(*) FROM passage"))
    assert (without, total) == (1, len(segment_statement(revised)))


# R13 review: what the same unit of work reads after a new cut is the new cut, not stale rows.
async def test_the_new_cut_is_read_back_in_the_same_unit_of_work(
    uow: SqlUnitOfWork, author: AppUser
) -> None:
    statement = await stored_statement(uow, author, text=numbered(20))
    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        await uow.commit()
    corrected = statement.text.replace("Phrase 7 mot", "Phrase 7 mots")
    async with uow:
        revised = await uow.statements.update(
            replace(statement, text=corrected), ChangeContext(author.id, "corrected word")
        )
        await uow.commit()
    new = segment_statement(revised)

    async with uow:
        await uow.passages.replace_for_statement(statement.id, new)
        read = list(await uow.passages.list_for_statement(statement.id))
        await uow.commit()
    async with uow:
        stored = list(await uow.passages.list_for_statement(statement.id))

    assert read == stored
    assert [(p.ordinal, p.char_start, p.char_end) for p in read] == [
        (p.ordinal, p.char_start, p.char_end) for p in new
    ]


async def _cut_corrected(uow: SqlUnitOfWork, author: AppUser, statement: Statement) -> None:
    """Correct a word of sentence 7 (second passage of ``numbered(20)``), then cut again."""
    corrected = statement.text.replace("Phrase 7 mot", "Phrase 7 mots")
    async with uow:
        revised = await uow.statements.update(
            replace(statement, text=corrected), ChangeContext(author.id, "corrected word")
        )
        await uow.commit()
    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(revised))
        await uow.commit()


async def _cut(uow: SqlUnitOfWork, author: AppUser) -> tuple[Statement, list[Any]]:
    statement = await stored_statement(uow, author, text=numbered(20))
    async with uow:
        await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        await uow.commit()
    async with uow:
        return statement, list(await uow.passages.list_for_statement(statement.id))


# R16 (review m-01): a topic label is derived from its passage, and goes with it.
async def test_a_tagged_passage_can_be_cut_again(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement, passages = await _cut(uow, author)
    async with session_factory() as session:
        topic = await session.scalar(
            text(
                "INSERT INTO topic (slug, label_fr, taxonomy_version) "
                "VALUES ('exemple', 'Exemple', 't@1') RETURNING id"
            )
        )
        await session.execute(
            text(
                "INSERT INTO topic_method (version, taxonomy_version, embedding_model,"
                " threshold, margin) VALUES ('m@1', 't@1', 'test/hashing@1', 0.5, 0)"
            )
        )
        await session.execute(
            text(
                "INSERT INTO passage_topic (passage_id, topic_id, score, method_version) "
                "VALUES (:passage, :topic, 0.9, 'm@1')"
            ),
            [
                {"passage": passages[0].id, "topic": topic},
                {"passage": passages[1].id, "topic": topic},
            ],
        )
        await session.commit()

    await _cut_corrected(uow, author, statement)

    async with session_factory() as session:
        tagged = set(await session.scalars(text("SELECT passage_id FROM passage_topic")))
    assert tagged == {passages[0].id}  # the passage with the corrected word is gone


# R16 (review m-01): feedback on a stance label goes with the label, whether the passage goes or
# stays with its labels dropped (R13).
async def test_feedback_follows_its_judgment(
    uow: SqlUnitOfWork, author: AppUser, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement, passages = await _cut(uow, author)
    async with session_factory() as session:
        for passage in passages[:2]:  # kept, then replaced by the correction
            judgment = await session.scalar(
                text(
                    "INSERT INTO stance_judgment (passage_id, hypothesis_hash, label, engine,"
                    " engine_version, prompt_version) VALUES (:passage, :hash, 'supports',"
                    " 'test', 'scripted@1', 'script@1') RETURNING id"
                ),
                {"passage": passage.id, "hash": "0" * 64},
            )
            await session.execute(
                text(
                    "INSERT INTO stance_feedback (stance_judgment_id, comment) "
                    "VALUES (:judgment, 'Avis synthétique.')"
                ),
                {"judgment": judgment},
            )
        await session.commit()

    await _cut_corrected(uow, author, statement)

    assert await _judgments(session_factory) == 0
    async with session_factory() as session:
        assert await session.scalar(text("SELECT count(*) FROM stance_feedback")) == 0


# R16: a passage something else still points to is refused with a domain error, never a raw
# database error (a table added later without a deletion rule).
async def test_a_passage_still_referenced_is_refused_with_a_domain_error(
    uow: SqlUnitOfWork, author: AppUser, owner_engine: Any
) -> None:
    statement, passages = await _cut(uow, author)
    with owner_engine.begin() as connection:
        connection.execute(text("CREATE TABLE later_table (passage_id uuid REFERENCES passage)"))
        connection.execute(
            text("INSERT INTO later_table VALUES (:passage)"), {"passage": passages[1].id}
        )

    with pytest.raises(ConflictError, match="later_table"):
        await _cut_corrected(uow, author, statement)
