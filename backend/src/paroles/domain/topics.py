# SPDX-License-Identifier: AGPL-3.0-or-later
"""Themes of passages (roadmap S14, docs/02-tech-study.md §2.6): a controlled taxonomy.

A passage gets every theme it is close enough to; nothing here reads a model or a database.
"""

import hashlib
import json
import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from paroles.domain.claims import LlmSystem
from paroles.domain.errors import ConfigurationError, DomainError, InvariantViolationError
from paroles.domain.registry import RegistryTopic
from paroles.domain.stance import LlmUsage

Vector = Sequence[float]

_VERSION_CHARS = 12
# Bounds are compared at this many decimals: 0.5 + 0.05 must be 0.55, not a float just above.
_DECIMALS = 9


@dataclass(frozen=True, slots=True)
class Taxonomy:
    """The themes of ``topics.yaml``, in the order of the file."""

    topics: tuple[RegistryTopic, ...]

    @property
    def slugs(self) -> tuple[str, ...]:
        return tuple(topic.slug for topic in self.topics)

    @property
    def version(self) -> str:
        """A short hash of what a label is computed from: slugs, definitions and examples.

        The order of the file and the labels shown to readers do not change it.
        """
        content = sorted(
            (topic.slug, topic.definition_fr, list(topic.examples)) for topic in self.topics
        )
        text = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(text.encode()).hexdigest()[:_VERSION_CHARS]


def _norm(vector: Vector) -> float:
    return math.sqrt(math.sumprod(vector, vector))


def similarity(a: Vector, b: Vector) -> float:
    """The cosine of two vectors; 0 if one of them is null."""
    norms = _norm(a) * _norm(b)
    return 0.0 if norms == 0 else math.sumprod(a, b) / norms


def centroid(vectors: Sequence[Vector]) -> list[float]:
    """The mean direction of the vectors, of unit length; each weighs the same.

    Raises:
        InvariantViolationError: Without a vector, or if they have no mean direction.
    """
    if not vectors:
        raise InvariantViolationError("a centroid needs at least one vector")
    total = [0.0] * len(vectors[0])
    for vector in vectors:
        norm = _norm(vector)
        if norm == 0:
            raise InvariantViolationError("a null vector has no direction")
        total = [sum_ + value / norm for sum_, value in zip(total, vector, strict=True)]
    norm = _norm(total)
    if norm < 10**-_DECIMALS:
        raise InvariantViolationError("these vectors have no mean direction")
    return [value / norm for value in total]


@dataclass(frozen=True, slots=True)
class TopicScore:
    slug: str
    score: float


@dataclass(frozen=True, slots=True)
class TopicLabel:
    """A theme given to a passage: how close it was, and whether an arbiter decided."""

    slug: str
    score: float
    arbitrated: bool = False


@dataclass(frozen=True, slots=True)
class Decision:
    """What similarity alone says of one passage, best first: the themes it surely has, and
    those too close to the threshold to call."""

    assigned: tuple[TopicScore, ...] = ()
    uncertain: tuple[TopicScore, ...] = ()

    def by_similarity(self, *, threshold: float) -> tuple[TopicLabel, ...]:
        """The labels when nobody arbitrates: the threshold decides the uncertain themes."""
        kept = [item for item in self.uncertain if item.score >= threshold]
        return tuple(TopicLabel(item.slug, item.score) for item in (*self.assigned, *kept))

    def arbitrated_by(self, chosen: frozenset[str]) -> tuple[TopicLabel, ...]:
        """The labels once an arbiter chose among the uncertain themes.

        Raises:
            InvariantViolationError: If it chose a theme it was not offered.
        """
        offered = {item.slug for item in self.uncertain}
        if not chosen <= offered:
            unknown = ", ".join(sorted(chosen - offered))
            raise InvariantViolationError(f"the arbiter chose themes it was not offered: {unknown}")
        return (
            *(TopicLabel(item.slug, item.score) for item in self.assigned),
            *(
                TopicLabel(item.slug, item.score, arbitrated=True)
                for item in self.uncertain
                if item.slug in chosen
            ),
        )


def decide(scores: Mapping[str, float], *, threshold: float, margin: float) -> Decision:
    """Sort the themes of a passage by their score: sure from ``threshold + margin``,
    uncertain from ``threshold - margin``, absent under it. A passage may have several."""
    sure = round(threshold + margin, _DECIMALS)
    doubt = round(threshold - margin, _DECIMALS)
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return Decision(
        assigned=tuple(TopicScore(slug, score) for slug, score in ranked if score >= sure),
        uncertain=tuple(TopicScore(slug, score) for slug, score in ranked if doubt <= score < sure),
    )


@dataclass(frozen=True, slots=True)
class TopicMethod:
    """Everything that shapes a theme label; ``version`` is stored with every label."""

    taxonomy_version: str
    embedding_model: str
    threshold: float
    margin: float = 0.0
    arbiter: LlmSystem | None = None

    def __post_init__(self) -> None:
        if not -1 <= self.threshold <= 1 or not 0 <= self.margin <= 1:
            raise InvariantViolationError("a threshold is a cosine, a margin a part of it")
        if (self.margin > 0) != (self.arbiter is not None):
            raise InvariantViolationError("a margin and an arbiter come together, or not at all")

    @property
    def version(self) -> str:
        arbiter = self.arbiter
        content = [
            self.taxonomy_version,
            self.embedding_model,
            round(self.threshold, _DECIMALS),
            round(self.margin, _DECIMALS),
            None
            if arbiter is None
            else [arbiter.engine, arbiter.engine_version, arbiter.prompt_version],
        ]
        digest = hashlib.sha256(json.dumps(content, separators=(",", ":")).encode()).hexdigest()
        return f"centroid-{digest[:_VERSION_CHARS]}"


class InvalidTopicsReason(StrEnum):
    """Why an arbiter's answer was refused. A closed list: its own words are never repeated."""

    NOT_JSON = "not_json"
    MALFORMED = "malformed"
    OUTSIDE_CANDIDATES = "outside_candidates"


class InvalidTopicsOutputError(DomainError):
    """An arbiter's answer breaks the contract; the message is the reason code only."""

    def __init__(self, reason: InvalidTopicsReason) -> None:
        super().__init__(f"invalid topics output: {reason}")
        self.reason = reason


class ArbiterRefusedError(ConfigurationError):
    """The provider refused a request (key, model, billing): every passage would fail the same
    way. ``usage`` is what had already been paid before the refusal."""

    def __init__(self, message: str, *, usage: LlmUsage) -> None:
        super().__init__(message)
        self.usage = usage


def parse_topics_output(content: str, offered: Collection[str]) -> frozenset[str]:
    """The slugs an arbiter kept: ``{"topics": [...]}``, each among those ``offered``.

    Raises:
        InvalidTopicsOutputError: If the answer is not that object, or names another theme.
    """
    try:
        data = json.loads(content)
    except ValueError:
        raise InvalidTopicsOutputError(InvalidTopicsReason.NOT_JSON) from None
    chosen = data.get("topics") if isinstance(data, dict) else None
    if not isinstance(chosen, list) or not all(isinstance(slug, str) for slug in chosen):
        raise InvalidTopicsOutputError(InvalidTopicsReason.MALFORMED)
    if not set(chosen) <= set(offered):
        raise InvalidTopicsOutputError(InvalidTopicsReason.OUTSIDE_CANDIDATES)
    return frozenset(chosen)
