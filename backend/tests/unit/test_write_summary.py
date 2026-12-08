# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write the summary of a search: cache, budget, check, storage, spending (roadmap S11).

In-memory repositories and the scripted writer; synthetic text, a fictional speaker.
"""

import asyncio
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Self
from uuid import uuid4

import pytest

from paroles.application.write_summary import NotSummarized, Summarized, WriteSummary
from paroles.domain.claims import LlmSystem
from paroles.domain.enums import LlmOutcome, LlmPurpose, StanceLabel
from paroles.domain.hypothesis import normalize_hypothesis
from paroles.domain.ids import ClaimQueryId, PassageId, uuid7
from paroles.domain.stance import LlmSpending, LlmUsage
from paroles.domain.summary import (
    StoredSummary,
    Summary,
    SummaryPassage,
    SummarySentence,
    WriterRefusedError,
    summary_key,
)

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
HYPOTHESIS = "L’orateur veut  « réduire » la dette"
QUERY, OTHER_QUERY = ClaimQueryId(uuid4()), ClaimQueryId(uuid4())


def passage(text: str, label: StanceLabel) -> SummaryPassage:
    return SummaryPassage(passage_id=PassageId(uuid7()), text=text, label=label)


FOR = passage("Nous réduirons la dette de moitié.", StanceLabel.SUPPORTS)
AGAINST = passage("Réduire la dette maintenant serait une faute.", StanceLabel.CONTRADICTS)
NUANCED = passage("Réduire la dette, oui, sans toucher aux écoles.", StanceLabel.NUANCED)
OFF = passage("La piscine rouvrira au printemps.", StanceLabel.OFF_TOPIC)
BEARING = [FOR, AGAINST, NUANCED]


class Summaries:
    def __init__(self) -> None:
        self.rows: dict[ClaimQueryId, StoredSummary] = {}

    async def get(self, query_id: ClaimQueryId) -> StoredSummary | None:
        return self.rows.get(query_id)

    async def find(self, key: str) -> StoredSummary | None:
        return next((row for row in self.rows.values() if row.key == key), None)

    async def add(self, query_id: ClaimQueryId, stored: StoredSummary) -> None:
        self.rows.setdefault(query_id, stored)


class Ledger:
    def __init__(self, spent_before: float = 0.0) -> None:
        self.rows: list[LlmSpending] = []
        self.spent_before = spent_before

    async def add(self, spending: LlmSpending) -> None:
        self.rows.append(spending)

    async def spent_since(self, since: datetime) -> float:
        return self.spent_before + sum(row.usage.cost_eur for row in self.rows)


class Store:
    """One in-memory database; each unit of work sees it, and counts its commits."""

    def __init__(self, spent_before: float = 0.0) -> None:
        self.claim_summaries = Summaries()
        self.llm_usage = Ledger(spent_before)
        self.commits = 0

    def __call__(self) -> Self:
        return self

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        self.commits += 1


def write(store: Store, writer: Any, *, budget: float = 10.0) -> WriteSummary:
    uow_factory: Any = store  # only the two repositories the use case touches
    return WriteSummary(uow_factory, writer, monthly_budget_eur=budget, clock=lambda: NOW)


def system(writer: Any) -> LlmSystem:
    return LlmSystem(writer.engine, writer.engine_version, writer.prompt_version)


# S11-T17
async def test_a_summary_is_written_from_the_bearing_passages_and_stored_with_its_versions(
    scripted_summary: Any,
) -> None:
    store, writer = Store(), scripted_summary()

    result = await write(store, writer).run(QUERY, HYPOTHESIS, [FOR, OFF, AGAINST, NUANCED])

    # Off-topic passages are not shown, so the summary never rests on them.
    assert writer.calls == [(normalize_hypothesis(HYPOTHESIS), BEARING)]
    expected = writer.answer(BEARING)
    assert result == Summarized(expected, cached=False)
    assert store.claim_summaries.rows == {
        QUERY: StoredSummary(
            summary=expected,
            passage_ids=(FOR.passage_id, AGAINST.passage_id, NUANCED.passage_id),
            system=system(writer),
            key=summary_key(HYPOTHESIS, BEARING, system(writer)),
        )
    }
    assert store.llm_usage.rows == [
        LlmSpending(
            purpose=LlmPurpose.SUMMARY,
            engine="test",
            engine_version="scripted@1",
            prompt_version="summary@1",
            usage=writer.usage,
            outcome=LlmOutcome.OK,
        )
    ]
    assert store.commits == 1


# S11-T18
async def test_an_identical_summary_is_copied_without_a_call(scripted_summary: Any) -> None:
    store, writer = Store(), scripted_summary()
    earlier = StoredSummary(
        summary=writer.answer(BEARING),
        passage_ids=(FOR.passage_id, AGAINST.passage_id, NUANCED.passage_id),
        system=system(writer),
        key=summary_key(HYPOTHESIS, BEARING, system(writer)),
    )
    store.claim_summaries.rows[OTHER_QUERY] = earlier

    # Another search, another spelling of the same hypothesis, the same passages and labels.
    copied = await write(store, writer).run(QUERY, "L'orateur veut “réduire” la dette", BEARING)
    # The same search again (a reconnected stream): its own summary.
    again = await write(store, writer).run(QUERY, HYPOTHESIS, BEARING)

    assert copied == Summarized(earlier.summary, cached=True)
    assert again == Summarized(earlier.summary, cached=True)
    assert writer.calls == []
    assert store.claim_summaries.rows[QUERY] == earlier  # each search owns its copy
    assert store.llm_usage.rows == []


# S11-T19
async def test_over_budget_no_summary_is_written(scripted_summary: Any) -> None:
    store, writer = Store(spent_before=10.0), scripted_summary()

    result = await write(store, writer, budget=10.0).run(QUERY, HYPOTHESIS, BEARING)

    assert result == NotSummarized("budget")
    assert writer.calls == []
    assert store.claim_summaries.rows == {}
    assert store.llm_usage.rows == []


async def test_over_budget_an_identical_summary_is_still_copied(scripted_summary: Any) -> None:
    store, writer = Store(spent_before=10.0), scripted_summary()
    earlier = StoredSummary(
        summary=writer.answer(BEARING),
        passage_ids=(FOR.passage_id, AGAINST.passage_id, NUANCED.passage_id),
        system=system(writer),
        key=summary_key(HYPOTHESIS, BEARING, system(writer)),
    )
    store.claim_summaries.rows[OTHER_QUERY] = earlier

    result = await write(store, writer, budget=10.0).run(QUERY, HYPOTHESIS, BEARING)

    assert result == Summarized(earlier.summary, cached=True)  # a copy costs nothing


def quoting(quote: str) -> Any:
    """A writer's answer that quotes ``quote`` from the first passage it was given."""

    def answer(passages: Any) -> Summary:
        cited = (passages[0].passage_id,)
        return Summary((SummarySentence(f"Il dit : « {quote} ».", cited),))

    return answer


# S11-T20
@pytest.mark.parametrize(
    "answer",
    [
        quoting("doublerons la dette"),  # not in the passage
        lambda passages: Summary((SummarySentence("Il parle.", (PassageId(uuid7()),)),)),
        lambda passages: Summary((SummarySentence("Il parle.", (OFF.passage_id,)),)),  # not given
    ],
)
async def test_a_summary_failing_the_check_is_never_returned_nor_stored(
    scripted_summary: Any, answer: Any
) -> None:
    store, writer = Store(), scripted_summary(answer)

    result = await write(store, writer).run(QUERY, HYPOTHESIS, [FOR, AGAINST, OFF])

    assert result == NotSummarized("invalid")
    assert store.claim_summaries.rows == {}
    assert [row.outcome for row in store.llm_usage.rows] == [LlmOutcome.INVALID_OUTPUT]


async def test_a_summary_quoting_its_passages_is_shown_in_their_characters(
    scripted_summary: Any,
) -> None:
    store, writer = Store(), scripted_summary(quoting("nous réduirons LA DETTE"))

    result = await write(store, writer).run(QUERY, HYPOTHESIS, BEARING)

    shown = SummarySentence("Il dit : « Nous réduirons la dette ».", (FOR.passage_id,))
    expected = Summary((shown,))
    assert result == Summarized(expected, cached=False)
    assert store.claim_summaries.rows[QUERY].summary == expected


# S11-T21
@pytest.mark.parametrize("passages", [[], [OFF]])
async def test_no_bearing_passage_means_no_call(scripted_summary: Any, passages: list) -> None:
    store, writer = Store(), scripted_summary()

    result = await write(store, writer).run(QUERY, HYPOTHESIS, passages)

    assert result == NotSummarized("no_passages")
    assert writer.calls == []
    assert store.llm_usage.rows == []


# S11-T22
@pytest.mark.parametrize(
    ("answer", "ledger"),
    [
        ("not_json", LlmOutcome.INVALID_OUTPUT),  # refused twice by the writer's own check
        ("unreachable", LlmOutcome.FAILED),
    ],
)
async def test_a_writer_error_gives_no_summary_and_records_the_paid_call(
    scripted_summary: Any, answer: str, ledger: LlmOutcome
) -> None:
    store, writer = Store(), scripted_summary(answer)

    result = await write(store, writer).run(QUERY, HYPOTHESIS, BEARING)

    assert result == NotSummarized("error")
    assert store.claim_summaries.rows == {}
    assert [row.outcome for row in store.llm_usage.rows] == [ledger]


async def test_a_refused_writer_gives_no_summary_and_records_what_was_paid(
    scripted_summary: Any,
) -> None:
    paid = LlmUsage(input_tokens=900, output_tokens=60, cost_eur=0.0002, attempts=1)
    refused = scripted_summary(WriterRefusedError("HTTP 401", usage=paid))
    unpaid = scripted_summary(WriterRefusedError("HTTP 401", usage=LlmUsage()))
    store = Store()

    first = await write(store, refused).run(QUERY, HYPOTHESIS, BEARING)
    second = await write(store, unpaid).run(OTHER_QUERY, HYPOTHESIS, BEARING)

    assert first == second == NotSummarized("error")
    assert [(row.usage, row.outcome) for row in store.llm_usage.rows] == [
        (paid, LlmOutcome.FAILED)  # nothing recorded for a refusal that cost nothing
    ]


# R07 (review M-10): the summary is one more paid call; it takes a slot of the classifier's
# semaphore, so the limit counts every call in flight.
async def test_a_summary_waits_for_a_free_slot_of_the_shared_limit(scripted_summary: Any) -> None:
    store, writer = Store(), scripted_summary()
    uow_factory: Any = store
    slots = asyncio.Semaphore(1)
    summary = WriteSummary(
        uow_factory, writer, monthly_budget_eur=10.0, clock=lambda: NOW, slots=slots
    )

    async with slots:  # a classification holds the only slot
        writing = asyncio.create_task(summary.run(QUERY, HYPOTHESIS, BEARING))
        for _ in range(10):
            await asyncio.sleep(0)
        assert writer.calls == []
    result = await writing

    assert isinstance(result, Summarized)
    assert len(writer.calls) == 1
