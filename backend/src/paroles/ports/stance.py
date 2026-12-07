# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance classifier port (roadmap S10, docs/02-tech-study.md §2.5)."""

from typing import Protocol

from paroles.domain.stance import StanceInput, StanceOutcome


class StanceClassifier(Protocol):
    """Labels the relation between one passage and a user's hypothesis, never the person.

    Every judgment it gives is stored with ``engine``, ``engine_version`` and
    ``prompt_version`` (CLAUDE.md, principle 3); they key the cache of ``stance_judgment``.
    """

    @property
    def engine(self) -> str:
        """The family: ``mistral``, ``nli``, ``majority``."""
        ...

    @property
    def engine_version(self) -> str:
        """The exact model: a dated model name, or ``<repository>@<revision>``."""
        ...

    @property
    def prompt_version(self) -> str:
        """``<prompt file>@<short hash>`` of everything that shapes the request."""
        ...

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        """The stance of ``passage`` towards ``hypothesis``: a result or an error code.

        Raises:
            ConfigurationError: If no classification can succeed (a refused key, an unknown
                model): the caller stops instead of failing passage after passage.
        """
        ...

    async def aclose(self) -> None:
        """Release what the classifier holds (connections); nothing for most."""
        ...
