# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every stance classifier passes the same suite (roadmap S10, docs/04-quality.md §4.4).

The scripted fake runs everywhere. Synthetic French text with a fictional speaker only.
"""

from typing import Any

import pytest

from paroles.domain.enums import StanceFlag, StanceLabel
from paroles.domain.stance import StanceInput

HYPOTHESIS = "L'orateur veut repousser l'âge de départ à la retraite"
FOR = StanceInput(
    text="Je propose de repousser progressivement l'âge légal de départ à soixante-quatre ans.",
    context_before=("Le président : La parole est à l'orateur.",),
)
AGAINST = StanceInput(
    text="Il n'est pas question de reculer l'âge de départ : soixante-deux ans, c'est assez.",
)
OFF = StanceInput(text="La forêt domaniale sera replantée après la tempête de l'hiver dernier.")
PASSAGES = (FOR, AGAINST, OFF)


@pytest.fixture(params=["scripted"])
def classifier(request: pytest.FixtureRequest) -> Any:
    script = request.getfixturevalue("scripted_stance")
    return script(
        {
            FOR.text: (StanceLabel.SUPPORTS, "repousser progressivement l'âge légal", 0.9),
            AGAINST.text: (StanceLabel.CONTRADICTS, "Il n'est pas question de reculer", 0.8),
            OFF.text: (StanceLabel.OFF_TOPIC, None, 0.95),
        }
    )


# S10-T11
@pytest.mark.parametrize("passage", PASSAGES, ids=["for", "against", "off"])
async def test_labels_that_bear_on_the_hypothesis_show_a_span_inside_the_passage(
    classifier: Any, passage: StanceInput
) -> None:
    outcome = await classifier.classify(HYPOTHESIS, passage)

    assert outcome.error is None
    result = outcome.result
    assert result is not None
    assert result.label in StanceLabel
    assert set(result.flags) <= set(StanceFlag)
    assert result.confidence is None or 0 <= result.confidence <= 1
    if result.label is StanceLabel.OFF_TOPIC:
        assert result.evidence is None
    else:
        assert result.evidence is not None
        assert 0 <= result.evidence.start < result.evidence.end <= len(passage.text)
    assert outcome.usage.attempts >= 0
    assert outcome.usage.cost_eur >= 0


# S10-T12
def test_every_classifier_names_its_engine_engine_version_and_prompt_version(
    classifier: Any,
) -> None:
    assert classifier.engine.strip()
    assert classifier.engine_version.strip()
    assert classifier.prompt_version.strip()
