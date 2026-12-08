# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write the summary of a search (roadmap S11, ADR-0010, docs/03-architecture.md §3.3.5).

The writer reads the passages shown for the hypothesis ("pour", "contre", "nuancé"), never the
off-topic ones, in the order of the search. What it returns is checked again here, whatever the
writer: a summary that cites a passage it was not given or quotes what its passages do not say
is never stored nor returned.

A search that has its summary gets it again (a reconnected stream); a search whose hypothesis,
passages, labels and writer are those of an earlier one gets a copy of that summary, without a
call: each search owns its row, purged with it. Otherwise the writer is called while the month's
spending stays under the budget. Every paid call is recorded in the ledger with what it cost,
in one transaction with the summary it wrote, which a cancelled stream does not interrupt.
"""

import asyncio
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from paroles.domain.claims import LlmSystem
from paroles.domain.enums import LlmOutcome, LlmPurpose, StanceLabel
from paroles.domain.hypothesis import normalize_hypothesis
from paroles.domain.ids import ClaimQueryId, PassageId
from paroles.domain.stance import LlmSpending, LlmUsage, month_start, over_budget
from paroles.domain.summary import (
    InvalidSummaryError,
    StoredSummary,
    Summary,
    SummaryOutcome,
    SummaryPassage,
    SummaryRefusal,
    WriterRefusedError,
    check_summary,
    summary_key,
)
from paroles.ports.repositories import UnitOfWork
from paroles.ports.summary import SummaryWriter

_BEARING = (StanceLabel.SUPPORTS, StanceLabel.CONTRADICTS, StanceLabel.NUANCED)


@dataclass(frozen=True, slots=True)
class Summarized:
    summary: Summary
    cached: bool


@dataclass(frozen=True, slots=True)
class NotSummarized:
    """No summary: no passage bears on the hypothesis, the monthly ``budget`` is spent, the
    summary failed the check (``invalid``), the writer failed (``error``), or the search's
    summary cites a passage no longer shown (``outdated``: hidden or cut again since)."""

    reason: Literal["no_passages", "budget", "invalid", "error", "outdated"]


class WriteSummary:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        writer: SummaryWriter,
        *,
        monthly_budget_eur: float,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        slots: asyncio.Semaphore | None = None,
    ) -> None:
        """``slots``: the calls the process may have in flight, the classifier's (roadmap R07);
        without it, a summary call waits for nothing."""
        self._uow_factory = uow_factory
        self._writer = writer
        self._budget = monthly_budget_eur
        self._clock = clock
        self._slots = slots

    @property
    def system(self) -> LlmSystem:
        """The exact writer: its summaries are stored and found again under it."""
        writer = self._writer
        return LlmSystem(writer.engine, writer.engine_version, writer.prompt_version)

    async def run(
        self, query_id: ClaimQueryId, hypothesis: str, passages: Sequence[SummaryPassage]
    ) -> Summarized | NotSummarized:
        """The summary of the search ``query_id`` from its labelled ``passages``, best first."""
        bearing = [item for item in passages if item.label in _BEARING]
        if not bearing:
            return NotSummarized("no_passages")
        text = normalize_hypothesis(hypothesis)
        key = summary_key(text, bearing, self.system)
        found = await self._stored(query_id, key, {item.passage_id for item in bearing})
        if isinstance(found, Summarized | NotSummarized):
            return found
        if over_budget(found, self._budget):
            return NotSummarized("budget")
        return await self._written(query_id, text, bearing, key)

    async def _stored(
        self, query_id: ClaimQueryId, key: str, shown: Collection[PassageId]
    ) -> Summarized | NotSummarized | float:
        """The search's own summary, or a copy of an identical one; else the month's spending.

        A search keeps its first summary: one that cites a passage no longer ``shown`` is not
        written again, it is ``outdated``.
        """
        async with self._uow_factory() as uow:
            own = await uow.claim_summaries.get(query_id)
            if own is not None:
                if not own.summary.cites_only(shown):
                    return NotSummarized("outdated")
                return Summarized(own.summary, cached=True)
            earlier = await uow.claim_summaries.find(key)
            if earlier is not None:
                await uow.claim_summaries.add(query_id, earlier)
                await uow.commit()
                return Summarized(earlier.summary, cached=True)
            return await uow.llm_usage.spent_since(month_start(self._clock()))

    async def _written(
        self, query_id: ClaimQueryId, text: str, bearing: list[SummaryPassage], key: str
    ) -> Summarized | NotSummarized:
        """A new summary from the writer, checked, then stored with what it cost."""
        system = self.system
        try:
            async with self._slots or nullcontext():
                outcome = await self._writer.write(text, bearing)
        except WriterRefusedError as refused:
            if refused.usage.attempts:
                await self._record(_spending(system, refused.usage, LlmOutcome.FAILED))
            return NotSummarized("error")
        given = {item.passage_id: item.text for item in bearing}
        summary = _checked(outcome, given)
        stored = None
        if summary is not None:
            stored = StoredSummary(
                summary=summary, passage_ids=tuple(given), system=system, key=key
            )
        await self._record(
            _spending(system, outcome.usage, _ledger_outcome(outcome, summary)),
            (query_id, stored) if stored is not None else None,
        )
        if summary is not None:
            return Summarized(summary, cached=False)
        return NotSummarized("error" if outcome.summary is None else "invalid")

    async def _record(
        self, spending: LlmSpending, summary: tuple[ClaimQueryId, StoredSummary] | None = None
    ) -> None:
        """What the call cost, and the summary it wrote if any, in one transaction that a
        cancelled stream does not interrupt: the call is paid for."""
        writing = asyncio.ensure_future(self._write(spending, summary))
        try:
            await asyncio.shield(writing)
        except asyncio.CancelledError:
            await writing
            raise

    async def _write(
        self, spending: LlmSpending, summary: tuple[ClaimQueryId, StoredSummary] | None
    ) -> None:
        async with self._uow_factory() as uow:
            await uow.llm_usage.add(spending)
            if summary is not None:
                await uow.claim_summaries.add(*summary)
            await uow.commit()


def _spending(system: LlmSystem, usage: LlmUsage, outcome: LlmOutcome) -> LlmSpending:
    return LlmSpending(
        purpose=LlmPurpose.SUMMARY,
        engine=system.engine,
        engine_version=system.engine_version,
        prompt_version=system.prompt_version,
        usage=usage,
        outcome=outcome,
    )


def _checked(outcome: SummaryOutcome, given: Mapping[PassageId, str]) -> Summary | None:
    """The writer's summary checked against the passages it was given; None if it fails."""
    if outcome.summary is None:
        return None
    try:
        return check_summary(outcome.summary, given)
    except InvalidSummaryError:
        return None


def _ledger_outcome(outcome: SummaryOutcome, summary: Summary | None) -> LlmOutcome:
    if summary is not None:
        return LlmOutcome.OK
    if outcome.summary is not None or outcome.error in set(SummaryRefusal):
        return LlmOutcome.INVALID_OUTPUT
    return LlmOutcome.FAILED
