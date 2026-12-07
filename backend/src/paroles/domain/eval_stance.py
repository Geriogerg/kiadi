# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance evaluation (roadmap S10, docs/07-evaluation.md §7.2–7.4, ADR-0017).

A config names one classifier: the majority baseline, the NLI baseline or a Mistral model, with
the options of that classifier only. A run classifies the relevant passages of a split (or the
synthetic smoke cases) and measures the labels against the gold ones.
"""

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from paroles.domain.enums import StanceLabel
from paroles.domain.eval_retrieval import ConfigName
from paroles.domain.stance import NLI_MARGIN, NLI_OFF_TOPIC_AT, check_pinned_model

Probability = Annotated[float, Field(ge=0, le=1)]


class Classifier(StrEnum):
    MAJORITY = "majority"
    NLI = "nli"
    MISTRAL = "mistral"


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Prices(_Record):
    """Euros per million tokens, as the provider bills them."""

    input_eur_per_mtok: float = Field(gt=0)
    output_eur_per_mtok: float = Field(gt=0)


# The options each classifier takes; any other classifier's option is refused.
_OPTIONS = {
    Classifier.MAJORITY: {"majority_label"},
    Classifier.NLI: {"off_topic_at", "margin"},
    Classifier.MISTRAL: {"model", "prices", "examples", "reasoning_effort"},
}


class StanceConfig(_Record):
    """One classifier to evaluate, read from ``evals/configs/stance/<name>.yaml``.

    - majority: ``majority_label``, the most frequent gold label of the dev split.
    - nli: the thresholds of :func:`paroles.domain.stance.nli_label`.
    - mistral: a dated ``model`` (never an alias), its ``prices``, few-shot ``examples`` or
      zero-shot, and the ``reasoning_effort`` the model accepts.

    ``min_confidence`` shows a strong label below it as ``nuanced`` (off by default; set from
    the dev split at S08b). ``passages_per_search`` turns the cost of a passage into the cost of
    a search. ``concurrency`` bounds the calls in flight.
    """

    name: ConfigName
    classifier: Classifier
    majority_label: StanceLabel | None = None
    off_topic_at: Probability = NLI_OFF_TOPIC_AT
    margin: Probability = NLI_MARGIN
    model: Annotated[str, AfterValidator(check_pinned_model)] | None = None
    prices: Prices | None = None
    examples: bool = True
    reasoning_effort: Literal["none", "low", "medium"] = "none"
    min_confidence: Probability | None = None
    passages_per_search: int = Field(default=20, ge=1)
    concurrency: int = Field(default=4, ge=1)
    resamples: int = Field(default=1000, ge=1)
    seed: int = 42

    @model_validator(mode="after")
    def _options_fit_the_classifier(self) -> Self:
        others = set().union(*_OPTIONS.values()) - _OPTIONS[self.classifier]
        if foreign := sorted(others & self.model_fields_set):
            raise ValueError(f"not an option of {self.classifier}: {', '.join(foreign)}")
        if self.classifier is Classifier.MAJORITY and self.majority_label is None:
            raise ValueError("the majority baseline needs its majority_label")
        if self.classifier is Classifier.MISTRAL and (self.model is None or self.prices is None):
            raise ValueError("a mistral config needs a dated model and its prices")
        return self
