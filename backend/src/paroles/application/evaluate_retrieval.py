# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rank the passages of each hypothesis with one system, and time it (roadmap S09).

The systems of docs/07-evaluation.md §7.3: full text alone, vectors alone, hybrid (RRF), and
hybrid reranked. Each ranking is ``config.depth`` passages long, searched with the default
filters (what a user sees). The latency of a hypothesis covers the whole search: embedding the
query, the database, and reranking. The first hypothesis is searched once before timing, so
that loading a model is not counted as the latency of a search.
"""

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from paroles.application.hypothesis_persons import persons_by_qid
from paroles.application.search_passages import SearchPassages, check_index_model
from paroles.domain.errors import ConfigurationError
from paroles.domain.eval_retrieval import RetrievalConfig, Retriever
from paroles.domain.eval_set import Hypothesis
from paroles.domain.ids import PassageId, PersonId
from paroles.domain.search import SearchFilters
from paroles.ports.repositories import UnitOfWork
from paroles.ports.reranker import Reranker
from paroles.ports.search import Embedder


@dataclass(frozen=True, slots=True)
class RetrievalRun:
    """The ranking and latency (seconds) of each hypothesis, and the models that ran."""

    rankings: dict[str, tuple[PassageId, ...]]
    latencies: dict[str, float]
    systems: dict[str, str]


class EvaluateRetrieval:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        config: RetrievalConfig,
        *,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Raises:
        ConfigurationError: If the config names an embedder or a reranker not given here.
        """
        if config.embedder is not None and embedder is None:
            raise ConfigurationError(f"{config.name} needs an embedder ({config.embedder})")
        if config.reranker is not None and reranker is None:
            raise ConfigurationError(f"{config.name} needs a reranker ({config.reranker})")
        self._uow_factory = uow_factory
        self._config = config
        self._embedder = embedder if config.embedder is not None else None
        self._reranker = reranker if config.reranker is not None else None
        self._clock = clock
        self._filters = SearchFilters()

    @property
    def systems(self) -> dict[str, str]:
        """The exact models and prompt versions of the run."""
        systems: dict[str, str] = {}
        if self._embedder is not None:
            systems["embedder"] = self._embedder.model_id
            if self._embedder.query_prompt_version is not None:
                systems["embedder_prompt"] = self._embedder.query_prompt_version
        if self._reranker is not None:
            systems["reranker"] = self._reranker.model_id
            if self._reranker.prompt_version is not None:
                systems["reranker_prompt"] = self._reranker.prompt_version
        return systems

    async def run(self, hypotheses: Sequence[Hypothesis]) -> RetrievalRun:
        """Rank and time every hypothesis.

        Raises:
            NotFoundError: If a hypothesis names a person who is not in the database; nothing
                is searched then.
            ConfigurationError: If the vector index holds another model than the embedder's.
        """
        persons = await persons_by_qid(self._uow_factory, (h.person_qid for h in hypotheses))
        await self._check_index()
        if hypotheses:  # warm-up, not timed
            first = hypotheses[0]
            await self._rank(persons[first.person_qid].id, first.text)
        rankings: dict[str, tuple[PassageId, ...]] = {}
        latencies: dict[str, float] = {}
        for hypothesis in hypotheses:
            start = self._clock()
            ranking = await self._rank(persons[hypothesis.person_qid].id, hypothesis.text)
            latencies[hypothesis.id] = self._clock() - start
            rankings[hypothesis.id] = ranking
        return RetrievalRun(rankings=rankings, latencies=latencies, systems=self.systems)

    async def _check_index(self) -> None:
        """Refuse a config whose embedder is not the model of the index, with the way out."""
        if self._embedder is None:
            return
        async with self._uow_factory() as uow:
            current = await uow.vector_index.model()
        model_id = self._embedder.model_id
        if current != model_id:
            held = "no vector" if current is None else f"vectors of {current}"
            raise ConfigurationError(
                f"{self._config.name} embeds queries with {model_id}, but the vector index "
                f"holds {held}: rebuild it with `paroles index embed --model "
                f"{self._config.embedder} --replace` (docs/ops/eval-retrieval.md §2)"
            )

    async def _rank(self, person_id: PersonId, query: str) -> tuple[PassageId, ...]:
        depth = self._config.depth
        match self._config.retriever:
            case Retriever.LEXICAL:
                async with self._uow_factory() as uow:
                    found = await uow.lexical_index.search(
                        person_id, query, self._filters, limit=depth
                    )
                return tuple(found)
            case Retriever.DENSE:
                embedder = self._query_embedder()
                vector = await asyncio.to_thread(embedder.embed_query, query)
                async with self._uow_factory() as uow:
                    await check_index_model(uow, embedder.model_id)
                    found = await uow.vector_index.search(
                        person_id, embedder.model_id, vector, self._filters, limit=depth
                    )
                return tuple(found)
            case Retriever.HYBRID:
                search = SearchPassages(
                    self._uow_factory,
                    self._query_embedder(),
                    candidates=self._config.candidates,
                    reranker=self._reranker,
                    rerank_depth=self._config.rerank_depth,
                )
                hits = await search.run(person_id, query, self._filters, limit=depth)
                return tuple(hit.passage.id for hit in hits)

    def _query_embedder(self) -> Embedder:
        if self._embedder is None:  # checked in __init__
            raise ConfigurationError(f"{self._config.name} needs an embedder")
        return self._embedder
