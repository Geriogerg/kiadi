# SPDX-License-Identifier: AGPL-3.0-or-later
"""Search ports (roadmap S07): the embedding model and the indexes of passages."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from paroles.domain.ids import PassageId, PersonId
from paroles.domain.search import SearchFilters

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


class LexicalIndex(Protocol):
    """Full-text search of passages."""

    async def search(
        self, person_id: PersonId, query: str, filters: SearchFilters, *, limit: int
    ) -> Sequence[PassageId]:
        """Passages of the person sharing words with the query, best first.

        The person's names (attribution names and search aliases) and the stance words of
        ``paroles.domain.search`` are not looked for (R12): a query left without a word
        finds nothing.
        """
        ...


class VectorIndex(Protocol):
    """The vectors of passages; they all come from one model, the model of the index."""

    @property
    def dimensions(self) -> int: ...

    async def model(self) -> str | None:
        """The model whose vectors fill the index; None before the first one."""
        ...

    async def claim_model(self, model_id: str) -> str | None:
        """Lock the model of the index until the transaction ends; return it.

        If the index has no model yet, ``model_id`` becomes its model and None is returned. Of
        two transactions claiming at once, the second waits for the first to end.
        """
        ...

    async def replace_model(self, model_id: str) -> None:
        """Make ``model_id`` the model of the index; every vector of another model is cleared."""
        ...

    async def missing(
        self, *, after: PassageId | None, limit: int
    ) -> Sequence[tuple[PassageId, str]]:
        """Public passages of active persons without a vector, by ID: (ID, text)."""
        ...

    async def search(
        self,
        person_id: PersonId,
        model_id: str,
        vector: Vector,
        filters: SearchFilters,
        *,
        limit: int,
    ) -> Sequence[PassageId]:
        """Passages of the person nearest to ``vector`` (cosine), nearest first.

        Only vectors of ``model_id`` are compared: a query embedded by another model finds
        nothing rather than meaningless neighbours.
        """
        ...

    async def store(self, model_id: str, vectors: Mapping[PassageId, Vector]) -> int:
        """Write the vectors of passages that are public and still have none; return how many.

        Raises:
            ConflictError: If ``model_id`` is not the model of the index (it may have been
                replaced meanwhile).
        """
        ...
