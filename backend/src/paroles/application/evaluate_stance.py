# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run a stance classifier over the cases of an evaluation (roadmap S10, ADR-0017).

Each case is classified as in production: the classifier reads the normalized hypothesis, the
passage and its context. An evaluation run is neither capped by the monthly budget nor recorded
in the ledger, and stores no label: what it costs is reported with its result. A
``ConfigurationError`` (refused key, unknown model) stops the run and cancels the calls in
flight, so that a broken setting is not paid for case after case.

As in the retrieval harness, the first case is classified once before the timed run: loading a
model or opening the first connection stays out of the latency of the cases. That warm-up call
is paid for (in ``cost_eur``) but measures nothing. A run over a cassette makes none
(``warm_up=False``): the first request is not sent an extra time, so a replay gives the figures
of its recording.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

from paroles.domain.errors import ConfigurationError
from paroles.domain.eval_stance import StanceCase
from paroles.domain.hypothesis import normalize_hypothesis
from paroles.domain.stance import StanceOutcome
from paroles.ports.stance import StanceClassifier


@dataclass(frozen=True, slots=True)
class StanceRun:
    """The outcome of each case (by case ID), the system that ran, and what the run cost."""

    outcomes: dict[str, StanceOutcome]
    systems: dict[str, str]
    cost_eur: float


class EvaluateStance:
    def __init__(
        self, classifier: StanceClassifier, *, concurrency: int, warm_up: bool = True
    ) -> None:
        self._classifier = classifier
        self._concurrency = concurrency
        self._warm_up = warm_up

    async def run(self, cases: Sequence[StanceCase]) -> StanceRun:
        """Raises:
        ConfigurationError: If the classifier cannot work at all.
        """
        classifier = self._classifier
        outcomes: dict[str, StanceOutcome] = {}
        warm_up = 0.0
        if cases and self._warm_up:
            first = cases[0]
            warmed = await classifier.classify(normalize_hypothesis(first.hypothesis), first.input)
            warm_up = warmed.usage.cost_eur
        slots = asyncio.Semaphore(self._concurrency)
        stopped = False

        async def classify(case: StanceCase) -> None:
            nonlocal stopped
            async with slots:
                if stopped:
                    return
                try:
                    outcomes[case.case_id] = await classifier.classify(
                        normalize_hypothesis(case.hypothesis), case.input
                    )
                except ConfigurationError:
                    stopped = True
                    raise

        try:
            async with asyncio.TaskGroup() as group:
                for case in cases:
                    group.create_task(classify(case))
        except* ConfigurationError as stop:
            raise stop.exceptions[0] from None
        return StanceRun(
            outcomes={case.case_id: outcomes[case.case_id] for case in cases},
            systems={
                "engine": classifier.engine,
                "engine_version": classifier.engine_version,
                "prompt_version": classifier.prompt_version,
            },
            cost_eur=warm_up + sum(outcome.usage.cost_eur for outcome in outcomes.values()),
        )
