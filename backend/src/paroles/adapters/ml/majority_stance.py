# SPDX-License-Identifier: AGPL-3.0-or-later
"""The majority baseline of the stance evaluation (roadmap S10, ADR-0017).

It gives every passage the same label, the most frequent one of the dev split: a classifier that
does no better than it has learned nothing. It costs nothing and never fails. Its evidence is the
whole passage, since a label other than ``off_topic`` must show one.
"""

from paroles.domain.enums import StanceLabel
from paroles.domain.stance import LlmUsage, Span, StanceInput, StanceOutcome, StanceResult

ENGINE = "majority"


class MajorityStanceClassifier:
    """Answers ``label`` for any hypothesis and passage."""

    def __init__(self, label: StanceLabel) -> None:
        self._label = label

    @property
    def engine(self) -> str:
        return ENGINE

    @property
    def engine_version(self) -> str:
        return f"{ENGINE}@1"

    @property
    def prompt_version(self) -> str:
        return f"always-{self._label}"

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        """The configured label; the hypothesis is not read."""
        del hypothesis
        evidence = None if self._label is StanceLabel.OFF_TOPIC else Span(0, len(passage.text))
        result = StanceResult(label=self._label, flags=(), confidence=None, evidence=evidence)
        return StanceOutcome(result=result, error=None, usage=LlmUsage())

    async def aclose(self) -> None:
        """Nothing to release."""
