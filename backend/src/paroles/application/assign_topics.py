# SPDX-License-Identifier: AGPL-3.0-or-later
"""Themes of passages (roadmap S14): label the public passages a method has not examined.

Runs by hand (``paroles topics assign``), in batches, one transaction each: run again, it
continues. The passages come with their stored vectors, which must be of the model the method
compares them with. A passage is marked as examined whether it gets a theme or not.

With an arbiter, each call is paid: it is recorded in the ledger of LLM spending (purpose
``topics``) in a transaction of its own, whatever its outcome, and the run stops calling once
its budget is spent. The passages left are examined by the next run.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from paroles.application.label_topics import Labelled, LabelTopics
from paroles.domain.enums import LlmOutcome, LlmPurpose
from paroles.domain.errors import ConfigurationError, ConflictError
from paroles.domain.ids import PassageId
from paroles.domain.stance import LlmSpending, LlmUsage
from paroles.domain.topics import (
    ArbiterRefusedError,
    InvalidTopicsReason,
    TopicLabel,
    TopicMethod,
)
from paroles.ports.repositories import UnitOfWork
from paroles.ports.topics import TopicInput


@dataclass(slots=True)
class AssignReport:
    method_version: str
    passages: int = 0  # examined and marked
    labelled: int = 0  # of which with at least one theme
    labels: int = 0
    arbitrated: int = 0  # passages sent to the arbiter
    errors: int = 0  # of which decided by the threshold after all
    cost_eur: float = 0.0
    stopped_by_budget: bool = False


def _outcome(settled: Labelled) -> LlmOutcome:
    if settled.error is None:
        return LlmOutcome.OK
    if settled.error in set(InvalidTopicsReason):
        return LlmOutcome.INVALID_OUTPUT
    return LlmOutcome.FAILED


class AssignTopics:
    """Args:
    budget_eur: The most the arbiter's calls of one run may cost; needed with an arbiter.

    Raises:
        ConfigurationError: For an arbiter without a budget.
    """

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        labelling: LabelTopics,
        *,
        batch_size: int = 200,
        budget_eur: float | None = None,
    ) -> None:
        if labelling.arbiter is not None and budget_eur is None:
            raise ConfigurationError("an arbiter is paid: give the budget of the run")
        self._uow_factory = uow_factory
        self._labelling = labelling
        self._batch_size = batch_size
        self._budget = budget_eur

    @property
    def method(self) -> TopicMethod:
        return self._labelling.method

    async def run(self) -> AssignReport:
        """Label batch after batch; return what was done.

        Raises:
            ConflictError: If the vector index holds vectors of another model than the method's.
            ConfigurationError: If the arbiter cannot answer anyone (a refused key); what was
                settled before is kept.
        """
        method = self.method
        report = AssignReport(method_version=method.version)
        async with self._uow_factory() as uow:
            indexed = await uow.vector_index.model()
            if indexed != method.embedding_model:
                raise ConflictError(
                    f"the vector index holds vectors of {indexed}; themes computed with "
                    f"{method.embedding_model} cannot be compared with them"
                )
            await uow.topics.sync(self._labelling.taxonomy)
            await uow.topics.record_method(method)
            await uow.commit()
        after: PassageId | None = None
        while not report.stopped_by_budget:
            async with self._uow_factory() as uow:
                batch = await uow.topics.unlabelled(
                    method.version, method.embedding_model, after=after, limit=self._batch_size
                )
            if not batch:
                break
            # Outside any transaction: scoring is CPU work, an arbiter's call takes seconds.
            decisions = await asyncio.to_thread(
                self._labelling.decide, [TopicInput(item.text, item.vector) for item in batch]
            )
            settled: dict[PassageId, tuple[TopicLabel, ...]] = {}
            try:
                for item, decision in zip(batch, decisions, strict=True):
                    paid = self._labelling.needs_arbiter(decision)
                    if paid and self._budget is not None and report.cost_eur >= self._budget:
                        report.stopped_by_budget = True
                        break
                    result = await self._labelling.settle(item.text, decision)
                    if result.usage is not None:
                        await self._record(result.usage, _outcome(result))
                        report.arbitrated += 1
                        report.errors += result.error is not None
                        report.cost_eur += result.usage.cost_eur
                    settled[item.passage_id] = result.labels
            except ArbiterRefusedError as refused:
                await self._record(refused.usage, LlmOutcome.FAILED)
                await self._store(method.version, settled, report)
                raise
            await self._store(method.version, settled, report)
            after = batch[-1].passage_id
        return report

    async def _store(
        self, version: str, settled: dict[PassageId, tuple[TopicLabel, ...]], report: AssignReport
    ) -> None:
        async with self._uow_factory() as uow:
            report.passages += await uow.topics.store(version, settled)
            await uow.commit()
        report.labelled += sum(1 for labels in settled.values() if labels)
        report.labels += sum(len(labels) for labels in settled.values())

    async def _record(self, usage: LlmUsage, outcome: LlmOutcome) -> None:
        """Every call sent is paid: in the ledger at once, whatever happens to the labels."""
        arbiter = self._labelling.arbiter
        if arbiter is None or usage.attempts == 0:
            return
        async with self._uow_factory() as uow:
            await uow.llm_usage.add(
                LlmSpending(
                    purpose=LlmPurpose.TOPICS,
                    engine=arbiter.engine,
                    engine_version=arbiter.engine_version,
                    prompt_version=arbiter.prompt_version,
                    usage=usage,
                    outcome=outcome,
                )
            )
            await uow.commit()
