# SPDX-License-Identifier: AGPL-3.0-or-later
"""An evaluation run of a stance classifier over cases (roadmap S10). Synthetic, fictional."""

import asyncio
from typing import Any

import pytest

from paroles.application.evaluate_stance import EvaluateStance
from paroles.domain.enums import StanceLabel
from paroles.domain.errors import ConfigurationError
from paroles.domain.eval_stance import StanceCase
from paroles.domain.stance import StanceInput, StanceOutcome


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
    assert run.cost_eur == pytest.approx(3 * 0.001)


class Refusing:
    """Refuses the first case at once; the others wait until cancelled."""

    engine, engine_version, prompt_version = "test", "refusing@1", "none@1"

    def __init__(self) -> None:
        self.cancelled = 0

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        if passage.text == CASES[0].passage:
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

    assert classifier.cancelled == 2
