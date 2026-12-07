# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pool of candidate passages to annotate (roadmap S08, docs/07-evaluation.md §7.1).

For each hypothesis, the union of the top ``k`` of the full-text index, the vector index and
the hybrid search, without duplicates. Candidates are shuffled within their hypothesis, and
which system proposed each one is returned apart (the origins), so that annotators cannot tell.

The pool grows: candidates already in the pool are skipped, so a new system (another model, a
reranker on top of the hybrid search) only adds the passages it is the first to propose. Each
candidate is a snapshot of what the annotator sees: the passage, one neighbouring passage on
each side, its source.
"""

import asyncio
import hashlib
import random
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from paroles.application.hypothesis_persons import persons_by_qid
from paroles.application.search_passages import SearchPassages
from paroles.domain.entities import Passage, Statement
from paroles.domain.eval_set import Hypothesis, JudgedItem, PoolOrigin
from paroles.domain.ids import PassageId, PersonId
from paroles.domain.search import SearchFilters
from paroles.ports.repositories import UnitOfWork
from paroles.ports.reranker import Reranker
from paroles.ports.search import Embedder

LEXICAL = "lexical"


@dataclass(frozen=True, slots=True)
class Pool:
    """What a run adds: new items (unannotated) and new origins."""

    items: tuple[JudgedItem, ...]
    origins: tuple[PoolOrigin, ...]


def item_id(hypothesis_id: str, passage_id: PassageId) -> str:
    """An ID that says nothing of the systems or of the ranks."""
    digest = hashlib.sha256(f"{hypothesis_id}\n{passage_id}".encode()).hexdigest()
    return f"i-{digest[:12]}"


class BuildPool:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        embedder: Embedder,
        *,
        k: int = 10,
        reranker: Reranker | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._embedder = embedder
        self._k = k
        self._reranker = reranker
        self._filters = SearchFilters()

    async def run(
        self,
        hypotheses: Sequence[Hypothesis],
        *,
        existing: Iterable[JudgedItem],
        seed: int = 0,
        existing_origins: Iterable[PoolOrigin] = (),
    ) -> Pool:
        """The candidates and origins of ``hypotheses`` that the pool does not hold yet.

        Raises:
            NotFoundError: If a hypothesis names a person who is not in the database; nothing
                is searched then.
            ConfigurationError: If the vector index holds another model than the embedder's.
        """
        persons = await persons_by_qid(self._uow_factory, (h.person_qid for h in hypotheses))
        pooled = {(item.hypothesis_id, item.passage_id) for item in existing}
        known_origins = {(o.item_id, tuple(sorted(o.ranks.items()))) for o in existing_origins}
        rng = random.Random(seed)  # noqa: S311 (a reproducible order, not a secret)
        items: list[JudgedItem] = []
        origins: list[PoolOrigin] = []
        for hypothesis in hypotheses:
            ranks = await self._candidates(persons[hypothesis.person_qid].id, hypothesis.text)
            for passage_id in sorted(ranks):
                origin = PoolOrigin(
                    item_id=item_id(hypothesis.id, passage_id), ranks=ranks[passage_id]
                )
                if (origin.item_id, tuple(sorted(origin.ranks.items()))) not in known_origins:
                    origins.append(origin)
            new = [p for p in sorted(ranks) if (hypothesis.id, p) not in pooled]
            rng.shuffle(new)
            items.extend(await self._snapshots(hypothesis, new))
        return Pool(items=tuple(items), origins=tuple(origins))

    async def _candidates(self, person_id: PersonId, query: str) -> dict[PassageId, dict[str, int]]:
        """Each candidate passage and its rank in each system that proposed it."""
        model_id = self._embedder.model_id
        # First: it checks that the index holds the embedder's model.
        hybrid = await SearchPassages(self._uow_factory, self._embedder).run(
            person_id, query, self._filters, limit=self._k
        )
        vector = await asyncio.to_thread(self._embedder.embed_query, query)
        async with self._uow_factory() as uow:
            lexical = await uow.lexical_index.search(person_id, query, self._filters, limit=self._k)
            dense = await uow.vector_index.search(
                person_id, model_id, vector, self._filters, limit=self._k
            )
        rankings = {
            LEXICAL: list(lexical),
            f"dense:{model_id}": list(dense),
            f"hybrid:{model_id}": [hit.passage.id for hit in hybrid],
        }
        if self._reranker is not None:
            reranked = await SearchPassages(
                self._uow_factory, self._embedder, reranker=self._reranker
            ).run(person_id, query, self._filters, limit=self._k)
            system = f"hybrid:{model_id}+rerank:{self._reranker.model_id}"
            rankings[system] = [hit.passage.id for hit in reranked]
        ranks: dict[PassageId, dict[str, int]] = {}
        for system, ranking in rankings.items():
            for rank, passage_id in enumerate(ranking, start=1):
                ranks.setdefault(passage_id, {})[system] = rank
        return ranks

    async def _snapshots(
        self, hypothesis: Hypothesis, passage_ids: Sequence[PassageId]
    ) -> list[JudgedItem]:
        items: list[JudgedItem] = []
        async with self._uow_factory() as uow:
            passages = await uow.passages.get_many(passage_ids)
            for passage_id in passage_ids:
                passage = passages.get(passage_id)
                if passage is None:  # cut again since the search
                    continue
                statement = await uow.statements.get_public(passage.statement_id)
                source = None if statement is None else await uow.sources.get(statement.source_id)
                if statement is None or source is None:  # hidden since the search
                    continue
                before, after = await _context(uow, passage, statement)
                items.append(
                    JudgedItem(
                        item_id=item_id(hypothesis.id, passage.id),
                        hypothesis_id=hypothesis.id,
                        person_qid=hypothesis.person_qid,
                        passage_id=passage.id,
                        statement_id=passage.statement_id,
                        char_start=passage.char_start,
                        char_end=passage.char_end,
                        segmenter_version=passage.segmenter_version,
                        text=passage.text,
                        context_before=before,
                        context_after=after,
                        source_url=source.canonical_url,
                        source_kind=source.kind,
                        spoken=statement.spoken_display(),
                    )
                )
        return items


async def _context(
    uow: UnitOfWork, passage: Passage, statement: Statement
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """One passage before and one after, as the annotator reads them.

    Inside the statement, its neighbouring passages. At an edge of the statement, the nearest
    passage of the neighbouring statement in the source, named after its speaker.
    """
    previous, following = passage.prev_passage_id, passage.next_passage_id
    inside = await uow.passages.get_many([link for link in (previous, following) if link])
    around: tuple[Sequence[Passage], Sequence[Passage]] = ((), ())
    if previous is None or following is None:
        around = await uow.passages.context_of(statement, count=1)

    async def side(link: PassageId | None, outside: Sequence[Passage]) -> tuple[str, ...]:
        if link is None:
            return tuple([await _spoken_by(uow, neighbour) for neighbour in outside])
        return (inside[link].text,) if link in inside else ()  # () if no longer public

    return await side(previous, around[0]), await side(following, around[1])


async def _spoken_by(uow: UnitOfWork, passage: Passage) -> str:
    person = await uow.persons.get(passage.person_id)
    name = "?" if person is None else person.display_name
    return f"{name} : {passage.text}"
