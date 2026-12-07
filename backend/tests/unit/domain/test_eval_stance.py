# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance evaluation: configs, cases, metrics, leaderboard (roadmap S10, ADR-0017)."""

from typing import Any

import pytest
from pydantic import ValidationError

from paroles.domain.enums import StanceLabel
from paroles.domain.eval_stance import Classifier, StanceConfig
from paroles.domain.stance import NLI_MARGIN, NLI_OFF_TOPIC_AT

PRICES = {"input_eur_per_mtok": 0.17, "output_eur_per_mtok": 0.66}
SMALL = {"classifier": "mistral", "model": "mistral-small-2603", "prices": PRICES}


# S10-T33
def test_a_config_holds_its_classifier_and_the_options_of_that_classifier_only() -> None:
    mistral = StanceConfig(name="mistral-small", **SMALL)
    majority = StanceConfig(name="majority", classifier="majority", majority_label="nuanced")
    nli = StanceConfig(name="nli", classifier="nli")

    assert mistral.classifier is Classifier.MISTRAL
    assert (mistral.examples, mistral.reasoning_effort, mistral.min_confidence) == (
        True,
        "none",
        None,
    )
    assert mistral.prices is not None
    assert mistral.prices.output_eur_per_mtok == 0.66
    assert majority.majority_label is StanceLabel.NUANCED
    assert (nli.off_topic_at, nli.margin) == (NLI_OFF_TOPIC_AT, NLI_MARGIN)
    assert (nli.passages_per_search, nli.resamples, nli.seed) == (20, 1000, 42)


@pytest.mark.parametrize(
    "bad",
    [
        {**SMALL, "model": "mistral-small-latest"},
        {**SMALL, "model": "mistral-small"},
        {"classifier": "mistral", "model": "mistral-small-2603"},
        {"classifier": "mistral", "prices": PRICES},
        {**SMALL, "prices": {"input_eur_per_mtok": 0, "output_eur_per_mtok": 0.66}},
        {**SMALL, "min_confidence": 1.5},
        {**SMALL, "majority_label": "nuanced"},
        {**SMALL, "margin": 0.1},
        {"classifier": "majority"},
        {"classifier": "majority", "majority_label": "nuanced", "examples": False},
        {"classifier": "nli", "model": "mistral-small-2603"},
        {"classifier": "nli", "reasoning_effort": "low"},
        {"classifier": "nli", "unknown": 1},
        {"classifier": "llama"},
    ],
)
def test_a_config_refuses_an_alias_a_missing_price_or_another_classifier_option(
    bad: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        StanceConfig(name="bad", **bad)
