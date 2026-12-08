# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stored claim searches and their summaries (roadmap S11), as the application role.

Synthetic passages of a fictional sitting (``tests/fixtures/search``).
"""

import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.domain.claims import ClaimQuery, LlmSystem, MethodVersion
from paroles.domain.enums import SourceKind
from paroles.domain.hypothesis import hypothesis_hash, normalize_hypothesis
from paroles.domain.ids import ClaimQueryId, PassageId
from paroles.domain.search import SearchFilters
from paroles.domain.summary import StoredSummary, Summary, SummarySentence

pytestmark = pytest.mark.integration

HYPOTHESIS = "L’orateur veut  « réduire » la dette"
SYSTEM = LlmSystem("mistral", "mistral-small-2603", "summary_v1@0123abcd")
METHOD = MethodVersion(
    embedder="test/hashing@1",
    reranker=None,
    passages=20,
    stance=LlmSystem("mistral", "mistral-small-2603", "stance_v1@0123abcd"),
    min_confidence=None,
    conclusion_minimum=3,
    summary=SYSTEM,
)
FILTERS = SearchFilters(
    include_unverifiable=True,
    spoken_from=date(2025, 1, 1),
    spoken_to=date(2026, 6, 30),
    source_kinds=frozenset({SourceKind.PARLIAMENT_RECORD}),
)


async def passage_ids(
    session_factory: async_sessionmaker[AsyncSession], count: int
) -> list[PassageId]:
    async with session_factory() as session:
        rows = await session.scalars(
            text("SELECT id FROM passage ORDER BY id LIMIT :count"), {"count": count}
        )
        return [PassageId(row) for row in rows]


async def count(session_factory: async_sessionmaker[AsyncSession], table: str) -> int:
    async with session_factory() as session:
        return int(await session.scalar(text(f"SELECT count(*) FROM {table}")) or 0)  # noqa: S608 (a constant)


def query(
    sitting: Any, passages: tuple[PassageId, ...] = (), *, fingerprint: str = "a" * 64
) -> ClaimQuery:
    return ClaimQuery(
        id=ClaimQueryId(uuid4()),
        person_id=sitting.persons["A"].id,
        hypothesis_raw=HYPOTHESIS,
        hypothesis_norm=normalize_hypothesis(HYPOTHESIS),
        hypothesis_hash=hypothesis_hash(HYPOTHESIS),
        filters=FILTERS,
        passage_ids=passages,
        method=METHOD,
        client_fingerprint_hash=fingerprint,
    )


def stored(passages: list[PassageId], key: str = "k" * 64) -> StoredSummary:
    sentences = (
        SummarySentence("Il veut « réduire la dette ».", (passages[1], passages[0])),
        SummarySentence("Il refuse une hausse des impôts.", (passages[1],)),
    )
    return StoredSummary(
        summary=Summary(sentences), passage_ids=tuple(passages), system=SYSTEM, key=key
    )


# S11-T41
async def test_deleting_a_claim_query_deletes_its_summary(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    passages = await passage_ids(session_factory, 2)
    kept, purged = query(sitting, tuple(passages)), query(sitting, tuple(passages))
    async with uow_factory() as uow:
        for search in (kept, purged):
            await uow.claim_queries.add(search)
            await uow.claim_summaries.add(search.id, stored(passages))
        await uow.commit()

    # The retention purge (S16) deletes the search, as the application role: its summary goes.
    async with session_factory() as session:
        await session.execute(text("DELETE FROM claim_query WHERE id = :id"), {"id": purged.id})
        await session.commit()

    assert await count(session_factory, "claim_summary") == 1
    async with uow_factory() as uow:
        assert await uow.claim_summaries.get(purged.id) is None
        assert await uow.claim_summaries.get(kept.id) == stored(passages)


# S11-T42
async def test_a_claim_query_round_trips_with_its_filters_passages_and_method(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    passages = tuple(await passage_ids(session_factory, 3))
    search = query(sitting, (passages[2], passages[0], passages[1]))  # in rank order
    bare = replace(query(sitting), filters=SearchFilters(), client_fingerprint_hash=None)
    async with uow_factory() as uow:
        await uow.claim_queries.add(search)
        await uow.claim_queries.add(bare)
        await uow.commit()

    async with uow_factory() as uow:
        found = await uow.claim_queries.get(search.id)
        found_bare = await uow.claim_queries.get(bare.id)
        missing = await uow.claim_queries.get(ClaimQueryId(uuid4()))

    assert found is not None
    assert found.created_at is not None
    assert replace(found, created_at=None) == search
    assert found_bare is not None
    assert replace(found_bare, created_at=None) == bare
    assert missing is None


# S11-T43
async def test_recent_searches_are_counted_per_fingerprint_in_the_window(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    old, recent, other = query(sitting), query(sitting), query(sitting, fingerprint="b" * 64)
    async with uow_factory() as uow:
        for search in (old, recent, other):
            await uow.claim_queries.add(search)
        await uow.commit()
    async with session_factory() as session:
        await session.execute(
            text("UPDATE claim_query SET created_at = now() - interval '2 hours' WHERE id = :id"),
            {"id": old.id},
        )
        await session.commit()

    since = datetime.now(UTC) - timedelta(hours=1)
    async with uow_factory() as uow:
        mine = await uow.claim_queries.recent("a" * 64, since=since)
        theirs = await uow.claim_queries.recent("b" * 64, since=since)
        nobody = await uow.claim_queries.recent("c" * 64, since=since)
        stored_recent = await uow.claim_queries.get(recent.id)

    assert stored_recent is not None
    assert mine == (1, stored_recent.created_at)  # the older search is out of the window
    assert theirs[0] == 1
    assert nobody == (0, None)


# R07: a stream opened again counts as one more search of the client that opened it.
async def test_every_opening_of_a_stream_but_the_first_counts(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    mine, theirs = query(sitting), query(sitting, fingerprint="b" * 64)
    async with uow_factory() as uow:
        for search in (mine, theirs):
            await uow.claim_queries.add(search)
        await uow.commit()
    async with uow_factory() as uow:
        never = await uow.claim_queries.opened(mine.id)
        await uow.claim_queries.add_opening(mine.id, "a" * 64)  # part of the search
        await uow.commit()
    async with uow_factory() as uow:
        once = await uow.claim_queries.opened(mine.id)
        await uow.claim_queries.add_opening(mine.id, "a" * 64)  # again: counts
        await uow.claim_queries.add_opening(theirs.id, "a" * 64)  # the first of theirs
        await uow.claim_queries.add_opening(theirs.id, "a" * 64)  # again: counts for "a"
        await uow.commit()

    since = datetime.now(UTC) - timedelta(hours=1)
    async with uow_factory() as uow:
        counted = await uow.claim_queries.recent("a" * 64, since=since)
        theirs_counted = await uow.claim_queries.recent("b" * 64, since=since)
    assert (never, once) == (False, True)
    assert counted[0] == 1 + 2  # its search, and two openings again
    assert theirs_counted[0] == 1  # the openings were not theirs
    # The retention purge deletes a search, as the application role: its openings go with it.
    async with session_factory() as session:
        await session.execute(text("DELETE FROM claim_query WHERE id = :id"), {"id": mine.id})
        await session.commit()
    assert await count(session_factory, "claim_stream_opening") == 2


async def test_one_client_is_locked_while_its_search_is_recorded(uow_factory: Any) -> None:
    async with uow_factory() as holder:
        await holder.claim_queries.lock_client("a" * 64)
        async with uow_factory() as other_client:
            await asyncio.wait_for(other_client.claim_queries.lock_client("b" * 64), timeout=5)
        async with uow_factory() as same_client:
            waiting = asyncio.ensure_future(same_client.claim_queries.lock_client("a" * 64))
            await asyncio.sleep(0.3)
            assert not waiting.done()  # the same client waits for the first search
            await holder.commit()  # the transaction ends: the lock goes with it
            await asyncio.wait_for(waiting, timeout=5)


# S11-T44
async def test_summaries_are_found_by_their_key(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    passages = await passage_ids(session_factory, 2)
    search = query(sitting, tuple(passages))
    first, second = stored(passages, key="k" * 64), stored(passages[::-1], key="k" * 64)
    async with uow_factory() as uow:
        await uow.claim_queries.add(search)
        await uow.claim_summaries.add(search.id, first)
        await uow.claim_summaries.add(search.id, second)  # one summary per search: the first stays
        await uow.commit()

    async with uow_factory() as uow:
        found = await uow.claim_summaries.find("k" * 64)
        unknown = await uow.claim_summaries.find("z" * 64)
        by_query = await uow.claim_summaries.get(search.id)

    assert found == first
    assert by_query == first
    assert unknown is None
    assert await count(session_factory, "claim_summary") == 1


# S11-T45
async def test_passage_cards_join_source_publisher_and_contributor(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        dated, hidden, plain = (
            await session.execute(
                text(
                    "SELECT DISTINCT ON (p.statement_id) p.id, p.statement_id FROM passage p "
                    "ORDER BY p.statement_id, p.ordinal LIMIT 3"
                )
            )
        ).all()
        # The sitting gets a publisher; one statement a contributor and a date known to the
        # month; another is hidden by moderation.
        publisher = await session.scalar(
            text(
                "INSERT INTO publisher (name, domain, kind, trust_tier) VALUES "
                "('Assemblée fictive', 'exemple.example', 'parliament', 'official') RETURNING id"
            )
        )
        await session.execute(text("UPDATE source SET publisher_id = :id"), {"id": publisher})
        user = await session.scalar(text("SELECT id FROM app_user LIMIT 1"))
        await session.execute(
            text(
                "UPDATE statement SET contributor_id = :user, spoken_at = '2026-11-01', "
                "spoken_at_precision = 'month' WHERE id = :id"
            ),
            {"user": user, "id": dated.statement_id},
        )
        await session.execute(
            text("UPDATE statement SET visibility = 'hidden_moderated' WHERE id = :id"),
            {"id": hidden.statement_id},
        )
        await session.commit()

    async with uow_factory() as uow:
        cards = await uow.passages.cards([PassageId(row.id) for row in (dated, hidden, plain)])

    assert set(cards) == {dated.id, plain.id}  # a hidden passage has no card
    card = cards[dated.id]
    assert card.passage.id == dated.id
    assert card.source_kind is SourceKind.PARLIAMENT_RECORD
    assert card.source_url == "https://exemple.example/seance/1"
    assert card.publisher == "Assemblée fictive"
    assert card.contributor == "bot:exemple"
    assert card.spoken == "2026-11"  # only the known parts of the date
    assert (cards[plain.id].contributor, cards[plain.id].spoken) == (None, None)


# S11-T45b (schema review): a share link of a default search showed a passage found
# unverifiable since, which no default search shows (ADR-0009).
async def test_passage_cards_follow_the_visibility_rules_of_the_search(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT DISTINCT ON (p.statement_id) p.id, p.statement_id, p.person_id "
                    "FROM passage p ORDER BY p.statement_id, p.ordinal"
                )
            )
        ).all()
        of_a = [row for row in rows if row.person_id == sitting.persons["A"].id]
        of_b = next(row for row in rows if row.person_id == sitting.persons["B"].id)
        doubted, kept = of_a[0], of_a[1]
        await session.execute(
            text("UPDATE statement SET verification_level = 'unverifiable' WHERE id = :id"),
            {"id": doubted.statement_id},
        )
        # A person no longer active: nothing of theirs is shown.
        await session.execute(
            text("UPDATE person SET status = 'proposed', wikidata_qid = NULL WHERE id = :id"),
            {"id": sitting.persons["B"].id},
        )
        await session.commit()
    asked = [PassageId(row.id) for row in (doubted, kept, of_b)]

    async with uow_factory() as uow:
        default = await uow.passages.cards(asked)
        opted_in = await uow.passages.cards(asked, include_unverifiable=True)

    assert set(default) == {kept.id}
    assert set(opted_in) == {doubted.id, kept.id}
