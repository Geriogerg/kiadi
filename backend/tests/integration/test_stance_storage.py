# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stored stance judgments and the ledger of LLM spending (roadmap S10), as the application role.

Synthetic passages of a fictional sitting (``tests/fixtures/search``).
"""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.domain.enums import LlmOutcome, LlmPurpose, StanceFlag, StanceLabel
from paroles.domain.ids import PassageId
from paroles.domain.stance import JudgmentKey, LlmSpending, LlmUsage, Span, StanceResult

pytestmark = pytest.mark.integration

KEY = JudgmentKey(
    hypothesis_hash="a" * 64,
    engine="mistral",
    engine_version="mistral-small-2603",
    prompt_version="stance_v1@0123abcd",
)
FOR = StanceResult(
    label=StanceLabel.SUPPORTS,
    flags=(StanceFlag.CONDITIONAL,),
    confidence=0.8,
    evidence=Span(3, 12),
)
OFF = StanceResult(label=StanceLabel.OFF_TOPIC, flags=(), confidence=None, evidence=None)
SPENDING = LlmSpending(
    purpose=LlmPurpose.STANCE,
    engine="mistral",
    engine_version="mistral-small-2603",
    prompt_version="stance_v1@0123abcd",
    usage=LlmUsage(input_tokens=1200, output_tokens=40, cost_eur=0.000231, attempts=1),
    outcome=LlmOutcome.OK,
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


# S10-T50
async def test_a_judgment_is_found_again_by_its_full_key_only(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    first, second, unjudged = await passage_ids(session_factory, 3)
    async with uow_factory() as uow:
        await uow.stance_judgments.add(first, KEY, FOR)
        await uow.stance_judgments.add(second, KEY, OFF)
        await uow.commit()

    async with uow_factory() as uow:
        found = await uow.stance_judgments.get_many([first, second, unjudged], KEY)
        elsewhere = [
            await uow.stance_judgments.get_many([first], replace(KEY, **{field: value}))
            for field, value in [
                ("hypothesis_hash", "b" * 64),
                ("engine", "nli"),
                ("engine_version", "mistral-small-2609"),
                ("prompt_version", "stance_v1@fedcba98"),
            ]
        ]

    assert found == {first: FOR, second: OFF}
    assert elsewhere == [{}, {}, {}, {}]


# S10-T51: two searches may classify the same passage at once; the first label stays.
async def test_adding_a_judgment_twice_keeps_one_row_and_the_first_label(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    [passage] = await passage_ids(session_factory, 1)
    for result in (FOR, OFF):
        async with uow_factory() as uow:
            await uow.stance_judgments.add(passage, KEY, result)
            await uow.commit()

    async with uow_factory() as uow:
        found = await uow.stance_judgments.get_many([passage], KEY)

    assert found == {passage: FOR}
    assert await count(session_factory, "stance_judgment") == 1


# S10-T52
async def test_spending_since_an_instant_sums_the_calls_recorded_from_then_on(
    uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    failed = replace(
        SPENDING, usage=LlmUsage(cost_eur=0.0001, attempts=0), outcome=LlmOutcome.FAILED
    )
    async with uow_factory() as uow:
        await uow.llm_usage.add(SPENDING)
        await uow.llm_usage.add(failed)
        await uow.commit()
    async with session_factory() as session:
        await session.execute(
            text(
                "INSERT INTO llm_usage (created_at, purpose, engine, engine_version,"
                " prompt_version, input_tokens, output_tokens, attempts, cost_eur, outcome) VALUES"
                " (now() - interval '40 days', 'stance', 'mistral', 'mistral-small-2603', 'p@1',"
                " 1, 1, 1, 5, 'ok')"
            )
        )
        await session.commit()
    now = datetime.now(UTC)

    async with uow_factory() as uow:
        today = await uow.llm_usage.spent_since(now - timedelta(days=1))
        quarter = await uow.llm_usage.spent_since(now - timedelta(days=90))
        future = await uow.llm_usage.spent_since(now + timedelta(days=1))

    assert today == pytest.approx(0.000331)
    assert quarter == pytest.approx(5.000331)
    assert future == 0.0
    assert await count(session_factory, "llm_usage") == 3


async def judge_and_pay(uow_factory: Any, passage_id: PassageId) -> None:
    async with uow_factory() as uow:
        await uow.stance_judgments.add(passage_id, KEY, FOR)
        await uow.llm_usage.add(SPENDING)
        await uow.commit()


# S10-T77 (final review): a passage deleted while its call ran (re-segmentation) made the insert
# of its judgment fail, which rolled back the ledger row of a call already paid for.
async def test_the_judgment_of_a_deleted_passage_is_not_stored_but_its_cost_is(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    [gone] = await passage_ids(session_factory, 1)
    async with session_factory() as session:
        await session.execute(text("DELETE FROM passage WHERE id = :id"), {"id": gone})
        await session.commit()

    await judge_and_pay(uow_factory, gone)

    assert await count(session_factory, "stance_judgment") == 0
    assert await count(session_factory, "llm_usage") == 1


async def test_a_judgment_waits_for_a_deletion_in_flight_then_stores_nothing(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    [gone] = await passage_ids(session_factory, 1)
    async with session_factory() as deleter:
        await deleter.execute(text("DELETE FROM passage WHERE id = :id"), {"id": gone})
        judging = asyncio.create_task(judge_and_pay(uow_factory, gone))
        await asyncio.sleep(0.3)
        waited = not judging.done()  # the passage row is locked by the deletion
        await deleter.commit()
        await asyncio.wait_for(judging, timeout=10)

    assert waited
    assert await count(session_factory, "stance_judgment") == 0
    assert await count(session_factory, "llm_usage") == 1


async def judge(uow_factory: Any, passage_id: PassageId, key: JudgmentKey) -> None:
    async with uow_factory() as uow:
        await uow.stance_judgments.add(passage_id, key, FOR)
        await uow.commit()


# S10-T84 (verification of the fixes): the passage lock is FOR KEY SHARE, which only a deletion
# waits for; FOR NO KEY UPDATE made two searches judging one passage wait for each other.
async def test_two_judgments_of_one_passage_do_not_wait_for_each_other(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    [passage] = await passage_ids(session_factory, 1)
    async with uow_factory() as first:
        await first.stance_judgments.add(passage, KEY, FOR)  # its lock held until it commits
        second = asyncio.create_task(judge(uow_factory, passage, replace(KEY, engine="nli")))
        done, _ = await asyncio.wait({second}, timeout=3)
        await first.commit()
    await second

    assert done == {second}
    assert await count(session_factory, "stance_judgment") == 2
