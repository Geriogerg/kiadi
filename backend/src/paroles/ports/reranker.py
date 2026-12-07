# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reranker port (roadmap S09): scores passages against a query, pair by pair."""

from collections.abc import Sequence
from typing import Protocol


class Reranker(Protocol):
    """A cross-encoder: reads the query and each passage together, and scores their match.

    Calls are blocking (CPU or GPU work): run them in a thread from async code.
    """

    @property
    def model_id(self) -> str:
        """``<repository>@<revision>``: the exact weights."""
        ...

    @property
    def prompt_version(self) -> str | None:
        """Version of the instruction given to the model, None if it takes none."""
        ...

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        """One score per text, in order: the higher, the better the text matches the query."""
        ...
