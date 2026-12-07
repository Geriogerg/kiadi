# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every stance classifier passes the same suite (roadmap S10, docs/04-quality.md §4.4).

The scripted fake, the majority baseline and the Mistral classifier (behind a fake API) run
everywhere; the NLI baseline runs with its real model, under the ``ml`` marker. Synthetic
French text with a fictional speaker only.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from paroles.adapters.ml.stance_classifiers import build_stance_classifier
from paroles.domain.enums import StanceFlag, StanceLabel
from paroles.domain.eval_stance import StanceConfig
from paroles.domain.stance import StanceInput
from paroles.settings import Settings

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


ANSWERS = {
    FOR.text: (StanceLabel.SUPPORTS, "repousser progressivement l'âge légal", 0.9),
    AGAINST.text: (StanceLabel.CONTRADICTS, "Il n'est pas question de reculer", 0.8),
    OFF.text: (StanceLabel.OFF_TOPIC, None, 0.95),
}
SETTINGS = Settings(
    _env_file=None,
    database_url="postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test",
    mistral_api_key="not-a-real-mistral-key",
)
SMALL = StanceConfig(
    name="mistral-small",
    classifier="mistral",
    model=SETTINGS.stance_model,
    prices={"input_eur_per_mtok": 0.17, "output_eur_per_mtok": 0.66},
)


def fake_mistral(request: httpx.Request) -> httpx.Response:
    """Answers the passage of the last user message as ``ANSWERS`` says."""
    asked = json.loads(request.content)["messages"][-1]["content"]
    label, quote, confidence = next(
        answer for text, answer in ANSWERS.items() if f"\n{text}\n" in asked
    )
    content = {"evidence": quote or "", "label": label, "flags": [], "confidence": confidence}
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"role": "assistant", "content": json.dumps(content)}}],
            "usage": {"prompt_tokens": 1500, "completion_tokens": 40},
        },
    )


@pytest.fixture(
    params=["scripted", "majority", "mistral", pytest.param("nli", marks=pytest.mark.ml)]
)
async def classifier(request: pytest.FixtureRequest) -> AsyncIterator[Any]:
    match request.param:
        case "scripted":
            built = request.getfixturevalue("scripted_stance")(ANSWERS)
        case "majority":
            config = StanceConfig(name="majority", classifier="majority", majority_label="nuanced")
            built = build_stance_classifier(config, SETTINGS)
        case "mistral":
            transport = httpx.MockTransport(fake_mistral)
            built = build_stance_classifier(SMALL, SETTINGS, transport=transport)
        case _:
            built = build_stance_classifier(StanceConfig(name="nli", classifier="nli"), SETTINGS)
    yield built
    await built.aclose()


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
