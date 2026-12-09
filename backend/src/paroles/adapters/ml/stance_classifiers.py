# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build the stance classifier a config names (roadmap S10, ADR-0017).

The baselines load nothing when built (the NLI model loads on first use); a Mistral classifier
needs the key, except to replay cassettes.
"""

import httpx

from paroles.adapters.ml.majority_stance import MajorityStanceClassifier
from paroles.adapters.ml.mistral_stance import PROMPT, mistral_stance
from paroles.adapters.ml.nli_stance import NliStanceClassifier
from paroles.adapters.ml.stance_prompt import StancePrompt
from paroles.domain.eval_stance import Classifier, StanceConfig
from paroles.ports.stance import StanceClassifier
from paroles.settings import Settings


def build_stance_classifier(
    config: StanceConfig,
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    replay: bool = False,
) -> StanceClassifier:
    """The classifier of ``config``; ``transport`` and ``replay`` serve Mistral's cassettes.

    Raises:
        ConfigurationError: For a Mistral config without a key, unless it replays cassettes.
    """
    match config.classifier:
        case Classifier.MAJORITY:
            assert config.majority_label is not None  # noqa: S101 (checked by the config)
            return MajorityStanceClassifier(config.majority_label)
        case Classifier.NLI:
            return NliStanceClassifier(
                revision=settings.nli_revision,
                off_topic_at=config.off_topic_at,
                margin=config.margin,
            )
        case Classifier.MISTRAL:
            assert config.prices is not None  # noqa: S101 (checked by the config)
            return mistral_stance(
                settings,
                model=config.model,
                prices=(config.prices.input_eur_per_mtok, config.prices.output_eur_per_mtok),
                examples=config.examples,
                reasoning_effort=config.reasoning_effort,
                transport=transport,
                replay=replay,
            )


def prompt_examples(config: StanceConfig) -> str:
    """The few-shot examples the classifier of ``config`` is shown; empty if it has none.

    Raises:
        ConfigurationError: If the prompt file lacks a section.
    """
    if config.classifier is not Classifier.MISTRAL or not config.examples:
        return ""
    return StancePrompt.load(PROMPT, examples=True).examples
