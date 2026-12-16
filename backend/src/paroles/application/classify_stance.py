# SPDX-License-Identifier: AGPL-3.0-or-later
"""Classify passages against a user's hypothesis (roadmap S10, docs/03-architecture.md §3.3.5).

The hypothesis is normalized: the classifier reads the normalized text, and its hash, with the
exact system (engine, model, prompt), keys the stored judgments. A passage judged before under
that key is served from storage at no cost; another spelling of the same hypothesis finds it.

The other passages go to the classifier while the month's spending (UTC month, from the ledger)
stays under the budget; beyond it, they stay unclassified. Every call is recorded in the ledger
with what it cost, whatever its outcome. A classifier that runs on this machine (the NLI model,
ADR-0030) has no budget (``monthly_budget_eur=None``): nothing of it is paid, nor recorded.

A label is stored with its versions; an error is never stored as a label, so the next search
tries again. A ``ConfigurationError`` (refused key,
unknown model) stops at once: no other call is sent, and the calls already out are waited for and
recorded, as is a call out when its stream is cancelled (roadmap R07): every call sent is paid.

At most ``concurrency`` calls run at once, across every run of the instance: the app builds one
for the whole process, so the limit holds across streams (roadmap R07), and the summary writer
takes its slots from the same semaphore (``slots``). The budget is checked when a call starts,
against the spending recorded so far: the calls in flight may overshoot it by their own cost
(about 0.0003 € each).
"""

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from paroles.domain.claims import LlmSystem
from paroles.domain.enums import LlmOutcome, LlmPurpose
from paroles.domain.errors import ConfigurationError
from paroles.domain.hypothesis import hypothesis_hash, normalize_hypothesis
from paroles.domain.ids import PassageId
from paroles.domain.stance import (
    ClassifierRefusedError,
    InvalidOutputReason,
    JudgmentKey,
    LlmSpending,
    LlmUsage,
    StanceInput,
    StanceOutcome,
    StanceResult,
    month_start,
    over_budget,
)
from paroles.ports.repositories import UnitOfWork
from paroles.ports.stance import StanceClassifier

CONCURRENCY = 4


@dataclass(frozen=True, slots=True)
class Classified:
    result: StanceResult
    cached: bool


@dataclass(frozen=True, slots=True)
class Unclassified:
    """No label: over the monthly ``budget``, an ``error`` (its reason code, never text), or no
    classifier configured (``unavailable``, set by the claim search)."""

    reason: Literal["budget", "error", "unavailable"]
    error: str | None = None


def _ledger_outcome(outcome: StanceOutcome) -> LlmOutcome:
    if outcome.result is not None:
        return LlmOutcome.OK
    if outcome.error in set(InvalidOutputReason):
        return LlmOutcome.INVALID_OUTPUT
    return LlmOutcome.FAILED


class ClassifyStance:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        classifier: StanceClassifier,
        *,
        monthly_budget_eur: float | None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        concurrency: int = CONCURRENCY,
    ) -> None:
        self._uow_factory = uow_factory
        self._classifier = classifier
        self._budget = monthly_budget_eur
        self._clock = clock
        self._slots = asyncio.Semaphore(concurrency)

    @property
    def uow_factory(self) -> Callable[[], UnitOfWork]:
        return self._uow_factory

    @property
    def classifier(self) -> StanceClassifier:
        return self._classifier

    @property
    def monthly_budget_eur(self) -> float | None:
        """None: a local classifier, which costs nothing and is not in the ledger."""
        return self._budget

    @property
    def slots(self) -> asyncio.Semaphore:
        """The calls the process may have in flight: shared with the summary writer."""
        return self._slots

    @property
    def system(self) -> LlmSystem:
        """The exact classifier: its judgments are stored and found again under it."""
        classifier = self._classifier
        return LlmSystem(classifier.engine, classifier.engine_version, classifier.prompt_version)

    def _key(self, hypothesis: str) -> JudgmentKey:
        classifier = self._classifier
        return JudgmentKey(
            hypothesis_hash=hypothesis_hash(hypothesis),
            engine=classifier.engine,
            engine_version=classifier.engine_version,
            prompt_version=classifier.prompt_version,
        )

    async def stored(
        self, hypothesis: str, passage_ids: Sequence[PassageId]
    ) -> Mapping[PassageId, StanceResult]:
        """The judgments already stored for these passages under this classifier; no call."""
        async with self._uow_factory() as uow:
            return await uow.stance_judgments.get_many(passage_ids, self._key(hypothesis))

    async def run(
        self, hypothesis: str, passages: Sequence[tuple[PassageId, StanceInput]]
    ) -> dict[PassageId, Classified | Unclassified]:
        """The label of each passage, or why it has none, in the order of ``passages``.

        Raises:
            ConfigurationError: If the classifier cannot work at all (refused key, model).
        """
        text = normalize_hypothesis(hypothesis)
        key = self._key(text)
        ids = [passage_id for passage_id, _ in passages]
        async with self._uow_factory() as uow:
            stored = await uow.stance_judgments.get_many(ids, key)
            spent = 0.0
            if self._budget is not None:
                spent = await uow.llm_usage.spent_since(month_start(self._clock()))
        run = _Run(self, key, text, spent)
        run.results |= {
            passage_id: Classified(result, cached=True) for passage_id, result in stored.items()
        }
        try:
            async with asyncio.TaskGroup() as group:
                for passage_id, passage in passages:
                    if passage_id not in stored:
                        group.create_task(run.classify(passage_id, passage))
        except* ConfigurationError as stop:
            raise stop.exceptions[0] from None
        return {passage_id: run.results[passage_id] for passage_id in ids}


class _Run:
    """One run of :class:`ClassifyStance`: its spending so far, whether a refusal stopped it,
    and the outcome of each passage."""

    def __init__(self, owner: ClassifyStance, key: JudgmentKey, text: str, spent: float) -> None:
        self._owner = owner
        self._key = key
        self._text = text
        self._spent = spent
        self._stopped = False
        self.results: dict[PassageId, Classified | Unclassified] = {}

    async def classify(self, passage_id: PassageId, passage: StanceInput) -> None:
        owner = self._owner
        async with owner.slots:
            if self._stopped:  # a refused call: the passages waiting for a slot are not sent
                return
            budget = owner.monthly_budget_eur
            if budget is not None and over_budget(self._spent, budget):
                self.results[passage_id] = Unclassified("budget")
                return
            call = asyncio.ensure_future(owner.classifier.classify(self._text, passage))
            try:
                outcome = await asyncio.shield(call)
            except asyncio.CancelledError:
                # The stream closed while the call was out: it is paid for, so its answer is
                # waited for and recorded before the cancellation goes on (review M-09).
                await self._settle(passage_id, call)
                raise
            except ConfigurationError as refused:
                self._stopped = True
                await self._record_refusal(refused)
                raise
            self._spent += outcome.usage.cost_eur
            await self._keep(passage_id, outcome)
            self.results[passage_id] = (
                Unclassified("error", outcome.error)
                if outcome.result is None
                else Classified(outcome.result, cached=False)
            )

    async def _settle(self, passage_id: PassageId, call: asyncio.Future[StanceOutcome]) -> None:
        try:
            outcome = await call
        except ConfigurationError as refused:
            await self._record_refusal(refused)
        else:
            await self._keep(passage_id, outcome)

    async def _keep(self, passage_id: PassageId, outcome: StanceOutcome) -> None:
        judgment = None if outcome.result is None else (passage_id, outcome.result)
        await self._record(judgment, outcome.usage, _ledger_outcome(outcome))

    async def _record_refusal(self, refused: ConfigurationError) -> None:
        if isinstance(refused, ClassifierRefusedError) and refused.usage.attempts:
            await self._record(None, refused.usage, LlmOutcome.FAILED)

    async def _record(
        self, judgment: tuple[PassageId, StanceResult] | None, usage: LlmUsage, outcome: LlmOutcome
    ) -> None:
        """The judgment, if any, and what the call cost, in one transaction that a refusal
        elsewhere (which cancels this task) does not interrupt: the call is paid for."""
        writing = asyncio.ensure_future(self._write(judgment, usage, outcome))
        try:
            await asyncio.shield(writing)
        except asyncio.CancelledError:
            await writing
            raise

    async def _write(
        self, judgment: tuple[PassageId, StanceResult] | None, usage: LlmUsage, outcome: LlmOutcome
    ) -> None:
        key = self._key
        async with self._owner.uow_factory() as uow:
            if judgment is not None:
                await uow.stance_judgments.add(judgment[0], key, judgment[1])
            if self._owner.monthly_budget_eur is not None:  # a local call is not paid for
                await uow.llm_usage.add(
                    LlmSpending(
                        purpose=LlmPurpose.STANCE,
                        engine=key.engine,
                        engine_version=key.engine_version,
                        prompt_version=key.prompt_version,
                        usage=usage,
                        outcome=outcome,
                    )
                )
            await uow.commit()
