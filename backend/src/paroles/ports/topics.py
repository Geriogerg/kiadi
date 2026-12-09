# SPDX-License-Identifier: AGPL-3.0-or-later
"""Topic ports (roadmap S14, docs/02-tech-study.md §2.6): who gives a passage its themes."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from paroles.domain.registry import RegistryTopic
from paroles.domain.stance import LlmUsage
from paroles.domain.topics import Decision, Taxonomy, Vector


@dataclass(frozen=True, slots=True)
class TopicInput:
    """A passage as an assigner reads it: its words and their stored vector."""

    text: str
    vector: Vector


class TopicAssigner(Protocol):
    """Says which themes of the taxonomy a passage has, and which are too close to call.

    Calls are blocking (CPU work, and the model on first use): run them in a thread from
    async code. What shapes a decision is named, to be stored with every label.
    """

    @property
    def taxonomy(self) -> Taxonomy: ...

    @property
    def embedding_model(self) -> str:
        """The model of the vectors it compares: the passages' vectors must come from it."""
        ...

    @property
    def threshold(self) -> float: ...

    @property
    def margin(self) -> float: ...

    def assign(self, passages: Sequence[TopicInput]) -> list[Decision]:
        """One decision per passage, in order.

        Raises:
            ConfigurationError: If a vector is not of the size of the model's.
        """
        ...


@dataclass(frozen=True, slots=True)
class ArbiterOutcome:
    """The themes an arbiter kept among those offered, or why there is no answer (an error
    code, never text), and what every answer cost."""

    chosen: frozenset[str] | None
    error: str | None
    usage: LlmUsage


class TopicArbiter(Protocol):
    """Decides the themes similarity could not call. It answers with slugs only: it never
    writes text, and never chooses outside the themes it is offered."""

    @property
    def engine(self) -> str: ...

    @property
    def engine_version(self) -> str: ...

    @property
    def prompt_version(self) -> str: ...

    async def arbitrate(self, passage: str, candidates: Sequence[RegistryTopic]) -> ArbiterOutcome:
        """Which of ``candidates`` the passage is about: a subset of their slugs, maybe empty.

        Raises:
            ConfigurationError: If no call can succeed (a refused key, an unknown model).
        """
        ...

    async def aclose(self) -> None: ...
