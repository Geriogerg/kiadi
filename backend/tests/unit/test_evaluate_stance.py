# SPDX-License-Identifier: AGPL-3.0-or-later
"""An evaluation run of a stance classifier over cases (roadmap S10). Synthetic, fictional."""

import asyncio
from typing import Any

import pytest

from paroles.application.evaluate_stance import EvaluateStance
from paroles.domain.enums import StanceLabel
from paroles.domain.errors import ConfigurationError
from paroles.domain.eval_stance import StanceCase
from paroles.domain.stance import LlmUsage, Span, StanceInput, StanceOutcome, StanceResult


def case(
    number: int,
    passage: str,
    hypothesis: str = "L\u2019orateur veut \u00ab réduire \u00bb la dette",
) -> StanceCase:
    return StanceCase(
        case_id=f"c{number}",
        hypothesis_id="h1",
        hypothesis=hypothesis,
        passage=passage,
        context_before=("Le président : La parole est à l'orateur.",),
        gold=StanceLabel.SUPPORTS,
    )


CASES = [
    case(1, "Nous réduirons la dette de moitié."),
    case(2, "Réduire la dette maintenant serait une faute."),
    case(3, "La piscine rouvrira au printemps."),
]


# S10-T59
async def test_a_run_classifies_every_case_and_reports_its_systems_and_cost(
    scripted_stance: Any,
) -> None:
    classifier = scripted_stance(
        {CASES[0].passage: (StanceLabel.SUPPORTS, "Nous réduirons la dette", 0.9)}
    )

    run = await EvaluateStance(classifier, concurrency=2).run(CASES)

    assert sorted(run.outcomes) == ["c1", "c2", "c3"]
    outcome = run.outcomes["c1"].result
    assert outcome is not None
    assert outcome.label is StanceLabel.SUPPORTS
    assert {hypothesis for hypothesis, _ in classifier.calls} == {
        'L\'orateur veut "réduire" la dette'
    }
    assert classifier.calls[0][1] == CASES[0].input
    assert run.systems == {
        "engine": "test",
        "engine_version": "scripted@1",
        "prompt_version": "script@1",
    }
    assert run.cost_eur == pytest.approx(4 * 0.001)  # the warm-up call is paid for


def answer(passage: StanceInput, seconds: float) -> StanceOutcome:
    result = StanceResult(
        label=StanceLabel.NUANCED, flags=(), confidence=0.5, evidence=Span(0, len(passage.text))
    )
    return StanceOutcome(
        result=result, error=None, usage=LlmUsage(cost_eur=0.001, attempts=1, latency_s=seconds)
    )


class Warming:
    """A first call that loads a model (3 s), then calls of 0.1 s."""

    engine, engine_version, prompt_version = "test", "warming@1", "none@1"

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        self.calls.append(passage.text)
        return answer(passage, 3.0 if len(self.calls) == 1 else 0.1)

    async def aclose(self) -> None:
        return None


# S10-T71 (evaluation review): as the retrieval harness does, a warm-up call before the timed
# run keeps the loading of a model (or the first connection) out of the latency of a case.
async def test_a_warm_up_call_keeps_the_first_load_out_of_the_latency_and_is_paid_for() -> None:
    classifier = Warming()

    run = await EvaluateStance(classifier, concurrency=2).run(CASES)

    assert classifier.calls[0] == CASES[0].passage
    assert sorted(classifier.calls[1:]) == sorted(c.passage for c in CASES)
    assert [run.outcomes[c.case_id].usage.latency_s for c in CASES] == [0.1, 0.1, 0.1]
    assert run.cost_eur == pytest.approx(4 * 0.001)  # what the run paid, warm-up included


# S10-T91 (fourth round): with a cassette, the warm-up sent the first request twice; a recording
# could then keep an answer that its measured call never got.
async def test_a_run_without_warm_up_classifies_each_case_once() -> None:
    classifier = Warming()

    run = await EvaluateStance(classifier, concurrency=2, warm_up=False).run(CASES)

    assert sorted(classifier.calls) == sorted(c.passage for c in CASES)
    assert run.cost_eur == pytest.approx(3 * 0.001)


async def test_a_run_without_cases_makes_no_call() -> None:
    classifier = Warming()

    run = await EvaluateStance(classifier, concurrency=2).run([])

    assert (classifier.calls, run.outcomes, run.cost_eur) == ([], {}, 0.0)


class Refusing:
    """Answers the first case, refuses the second at once; the others wait until cancelled."""

    engine, engine_version, prompt_version = "test", "refusing@1", "none@1"

    def __init__(self) -> None:
        self.cancelled = 0

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        if passage.text == CASES[0].passage:
            return answer(passage, 0.1)
        if passage.text == CASES[1].passage:
            await asyncio.sleep(0)
            raise ConfigurationError("Mistral refused the request (HTTP 401, unauthorized)")
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        raise AssertionError("never answered")

    async def aclose(self) -> None:
        return None


# S10-T60
async def test_a_configuration_error_stops_the_run_and_cancels_the_calls_in_flight() -> None:
    classifier = Refusing()

    with pytest.raises(ConfigurationError, match="HTTP 401"):
        await asyncio.wait_for(EvaluateStance(classifier, concurrency=3).run(CASES), timeout=5)

    assert classifier.cancelled == 1


async def test_a_configuration_error_at_the_warm_up_stops_before_any_other_call() -> None:
    classifier = Refusing()

    with pytest.raises(ConfigurationError, match="HTTP 401"):
        await asyncio.wait_for(
            EvaluateStance(classifier, concurrency=3).run([CASES[1], CASES[2]]), timeout=5
        )

    assert classifier.cancelled == 0
