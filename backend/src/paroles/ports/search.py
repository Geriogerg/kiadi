# SPDX-License-Identifier: AGPL-3.0-or-later
"""Search ports (roadmap S07): the embedding model and the indexes of passages."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from paroles.domain.ids import PassageId

Vector = Sequence[float]


class Embedder(Protocol):
    """Turns texts into vectors of one model; documents and queries may be treated differently.

    Calls are blocking (CPU or GPU work): run them in a thread from async code.
    """

    @property
    def model_id(self) -> str:
        """``<repository>@<revision>``: stored with every vector, so it names exact weights."""
        ...

    @property
    def dimensions(self) -> int: ...

    @property
    def query_prompt_version(self) -> str | None:
        """Version of the instruction added to queries, None if queries get none."""
        ...

    def embed_documents(self, texts: Sequence[str]) -> list[Vector]:
        """One unit-length vector per text, in order."""
        ...

    def embed_query(self, text: str) -> Vector:
        """The unit-length vector of a search query."""
        ...


class VectorIndex(Protocol):
    """The vectors of passages; they all come from one model, the model of the index."""

    @property
    def dimensions(self) -> int: ...

    async def model(self) -> str | None:
        """The model whose vectors fill the index; None before the first one."""
        ...

    async def replace_model(self, model_id: str) -> None:
        """Make ``model_id`` the model of the index; every vector of another model is cleared."""
        ...

    async def missing(
        self, *, after: PassageId | None, limit: int
    ) -> Sequence[tuple[PassageId, str]]:
        """Public passages without a vector, by ID: (ID, text)."""
        ...

    async def store(self, model_id: str, vectors: Mapping[PassageId, Vector]) -> int:
        """Write the vectors of passages that are public and still have none; return how many.

        Raises:
            ConflictError: If ``model_id`` is not the model of the index (it may have been
                replaced meanwhile).
        """
        ...
