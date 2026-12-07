# SPDX-License-Identifier: AGPL-3.0-or-later
"""The majority baseline of the stance evaluation (roadmap S10, ADR-0017): one label for all."""

import pytest

from paroles.adapters.ml.majority_stance import MajorityStanceClassifier
from paroles.domain.enums import StanceLabel
from paroles.domain.stance import LlmUsage, Span, StanceInput

PASSAGE = StanceInput(text="La forêt domaniale sera replantée après la tempête.")


# S10-T25
@pytest.mark.parametrize(
    ("label", "evidence"),
    [
        (StanceLabel.OFF_TOPIC, None),
        (StanceLabel.NUANCED, Span(0, len(PASSAGE.text))),
        (StanceLabel.SUPPORTS, Span(0, len(PASSAGE.text))),
    ],
)
async def test_the_majority_baseline_answers_its_label_without_cost(
    label: StanceLabel, evidence: Span | None
) -> None:
    classifier = MajorityStanceClassifier(label)

    outcome = await classifier.classify("L'orateur veut replanter la forêt", PASSAGE)

    assert outcome.result is not None
    assert outcome.result.label is label
    assert outcome.result.evidence == evidence
    assert outcome.result.flags == ()
    assert outcome.result.confidence is None
    assert outcome.usage == LlmUsage()
    assert (classifier.engine, classifier.prompt_version) == ("majority", f"always-{label}")
