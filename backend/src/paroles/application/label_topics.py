# SPDX-License-Identifier: AGPL-3.0-or-later
"""Give a passage its themes (roadmap S14): similarity first, an arbiter for the close calls.

The assigner sorts the themes of a passage by similarity. Those too close to the threshold go
to the arbiter, if there is one: it keeps some of them, with slugs only. Without an arbiter,
after an error, or after an answer naming a theme it was not offered, the threshold decides.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from paroles.domain.claims import LlmSystem
from paroles.domain.errors import ConfigurationError
from paroles.domain.stance import LlmUsage
from paroles.domain.topics import (
    Decision,
    InvalidTopicsReason,
    Taxonomy,
    TopicLabel,
    TopicMethod,
)
from paroles.ports.topics import TopicArbiter, TopicAssigner, TopicInput


@dataclass(frozen=True, slots=True)
class Labelled:
    """The themes of one passage; what the arbiter cost if it was asked, and its error code
    when the threshold decided in its place."""

    labels: tuple[TopicLabel, ...]
    usage: LlmUsage | None = None
    error: str | None = None


class LabelTopics:
    """Raises:
    ConfigurationError: For an arbiter without a margin to work in.
    """

    def __init__(self, assigner: TopicAssigner, arbiter: TopicArbiter | None = None) -> None:
        if arbiter is not None and assigner.margin <= 0:
            raise ConfigurationError("an arbiter decides within a margin: give one over 0")
        self._assigner = assigner
        self._arbiter = arbiter
        self._topics = {topic.slug: topic for topic in assigner.taxonomy.topics}

    @property
    def arbiter(self) -> TopicArbiter | None:
        return self._arbiter

    @property
    def taxonomy(self) -> Taxonomy:
        return self._assigner.taxonomy

    @property
    def method(self) -> TopicMethod:
        """What shapes every label; a margin without an arbiter decides nothing and is left out."""
        arbiter = self._arbiter
        return TopicMethod(
            taxonomy_version=self._assigner.taxonomy.version,
            embedding_model=self._assigner.embedding_model,
            threshold=self._assigner.threshold,
            margin=0.0 if arbiter is None else self._assigner.margin,
            arbiter=None
            if arbiter is None
            else LlmSystem(arbiter.engine, arbiter.engine_version, arbiter.prompt_version),
        )

    def decide(self, passages: Sequence[TopicInput]) -> list[Decision]:
        """What similarity says of each passage. Blocking: run it in a thread."""
        return self._assigner.assign(passages)

    def needs_arbiter(self, decision: Decision) -> bool:
        """Whether settling this decision calls the arbiter (a paid call)."""
        return self._arbiter is not None and bool(decision.uncertain)

    async def settle(self, passage: str, decision: Decision) -> Labelled:
        """The labels of a passage, asking the arbiter if a theme is uncertain.

        Raises:
            ConfigurationError: If the arbiter cannot answer anyone (a refused key).
        """
        threshold = self._assigner.threshold
        if self._arbiter is None or not decision.uncertain:
            return Labelled(decision.by_similarity(threshold=threshold))
        candidates = [self._topics[item.slug] for item in decision.uncertain]
        outcome = await self._arbiter.arbitrate(passage, candidates)
        error = outcome.error
        if outcome.chosen is not None:
            if outcome.chosen <= {topic.slug for topic in candidates}:
                return Labelled(decision.arbitrated_by(outcome.chosen), usage=outcome.usage)
            error = InvalidTopicsReason.OUTSIDE_CANDIDATES.value
        return Labelled(
            decision.by_similarity(threshold=threshold), usage=outcome.usage, error=error
        )
