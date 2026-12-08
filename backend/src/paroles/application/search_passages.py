# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hybrid search of the passages of one person (roadmap S07, reranking S09).

The full-text index and the vector index each rank up to ``candidates`` passages; reciprocal
rank fusion merges the two rankings, and the best ``limit`` passages are returned. Both indexes
filter the same way (person, visibility, filters), so fusion never brings back a passage that
one of them would have left out.

With a reranker, the first ``rerank_depth`` passages of the fused ranking are scored against
the query and reordered by that score (equal scores keep their fused order); the passages after
them keep their fused order.
"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import replace

from paroles.domain.errors import ConfigurationError
from paroles.domain.ids import PersonId
from paroles.domain.search import SearchFilters, SearchHit, reciprocal_rank_fusion
from paroles.ports.repositories import UnitOfWork
from paroles.ports.reranker import Reranker
from paroles.ports.search import Embedder

CANDIDATES = 100
RERANK_DEPTH = 50


async def check_index_model(uow: UnitOfWork, model_id: str) -> None:
    """Refuse to compare a query vector of ``model_id`` with the vectors of another model.

    Raises:
        ConfigurationError: If the vector index is empty or holds another model's vectors.
    """
    current = await uow.vector_index.model()
    if current is None:
        raise ConfigurationError("the vector index is empty: run `paroles index embed`")
    if current != model_id:
        raise ConfigurationError(
            f"the vector index holds vectors of {current}, but queries are embedded with "
            f"{model_id}: set PAROLES_EMBEDDER to the model of the index, or rebuild it "
            "with `paroles index embed --replace`"
        )


class SearchPassages:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        embedder: Embedder,
        *,
        candidates: int = CANDIDATES,
        reranker: Reranker | None = None,
        rerank_depth: int = RERANK_DEPTH,
    ) -> None:
        self._uow_factory = uow_factory
        self._embedder = embedder
        self._candidates = candidates
        self._reranker = reranker
        self._rerank_depth = rerank_depth

    @property
    def embedder_id(self) -> str:
        """The embedder's exact weights, and the instruction it adds to queries if any."""
        return _named(self._embedder.model_id, self._embedder.query_prompt_version)

    @property
    def reranker_id(self) -> str | None:
        """The reranker's exact weights and instruction; None without a reranker."""
        if self._reranker is None:
            return None
        return _named(self._reranker.model_id, self._reranker.prompt_version)

    async def run(
        self, person_id: PersonId, query: str, filters: SearchFilters, *, limit: int
    ) -> Sequence[SearchHit]:
        """The ``limit`` passages of the person that best match ``query``, best first.

        Raises:
            ConfigurationError: If the vector index is empty, or holds the vectors of another
                model than the embedder's: a query vector is only comparable to its own model's.
        """
        model_id = self._embedder.model_id
        # Outside any transaction: the model may take a moment, and loads on first use.
        vector = await asyncio.to_thread(self._embedder.embed_query, query)
        async with self._uow_factory() as uow:
            await check_index_model(uow, model_id)
            lexical = await uow.lexical_index.search(
                person_id, query, filters, limit=self._candidates
            )
            semantic = await uow.vector_index.search(
                person_id, model_id, vector, filters, limit=self._candidates
            )
            depth = limit if self._reranker is None else max(limit, self._rerank_depth)
            fused = reciprocal_rank_fusion([lexical, semantic])[:depth]
            passages = await uow.passages.get_many([hit.item for hit in fused])
        # A passage replaced since the search (its statement was revised) is no longer there.
        hits = [
            SearchHit(passages[hit.item], hit.score, hit.ranks[0], hit.ranks[1])
            for hit in fused
            if hit.item in passages
        ]
        if self._reranker is not None:
            hits = await self._rerank(self._reranker, query, hits)
        return hits[:limit]

    async def _rerank(
        self, reranker: Reranker, query: str, hits: list[SearchHit]
    ) -> list[SearchHit]:
        head, tail = hits[: self._rerank_depth], hits[self._rerank_depth :]
        texts = [hit.passage.text for hit in head]
        # Outside any transaction: scoring takes seconds on a CPU.
        scores = await asyncio.to_thread(reranker.score, query, texts)
        scored = [replace(hit, rerank_score=score) for hit, score in zip(head, scores, strict=True)]
        # sorted() is stable: equal scores keep their fused order.
        return sorted(scored, key=lambda hit: -(hit.rerank_score or 0.0)) + tail


def _named(model_id: str, prompt_version: str | None) -> str:
    return model_id if prompt_version is None else f"{model_id}+{prompt_version}"
