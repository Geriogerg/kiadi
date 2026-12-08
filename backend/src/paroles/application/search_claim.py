# SPDX-License-Identifier: AGPL-3.0-or-later
"""Test a hypothesis against one person's passages (roadmap S11, docs/03-architecture.md §3.3.5).

The stream of a recorded search classifies its passages in batches, best first, and sends each
batch as it ends; then the conclusion, computed by code from the labels shown; then the summary;
then what was examined.
"""

from collections import Counter
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from paroles.application.classify_stance import Classified, ClassifyStance, Unclassified
from paroles.application.write_summary import Summarized, WriteSummary
from paroles.domain.claims import ClaimQuery, MethodVersion, PassageCard
from paroles.domain.conclusion import Conclusion, conclude
from paroles.domain.entities import Passage
from paroles.domain.enums import SourceKind, StanceLabel
from paroles.domain.errors import ConfigurationError, MethodChangedError, NotFoundError
from paroles.domain.ids import ClaimQueryId, PassageId, PersonId
from paroles.domain.search import SearchFilters, SearchHit
from paroles.domain.stance import StanceInput, StanceResult, shown_label
from paroles.domain.summary import Summary, SummaryPassage
from paroles.ports.repositories import UnitOfWork


class PassageSearch(Protocol):
    """The hybrid search of one person's passages (``SearchPassages``), with the exact models
    it runs: they are part of the search's method."""

    @property
    def embedder_id(self) -> str: ...

    @property
    def reranker_id(self) -> str | None: ...

    async def run(
        self, person_id: PersonId, query: str, filters: SearchFilters, *, limit: int
    ) -> Sequence[SearchHit]: ...


class ContextReader(Protocol):
    """What the classifier reads around each passage: the statement before, the question asked."""

    async def inputs(self, passages: Sequence[Passage]) -> dict[PassageId, StanceInput]: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class PassageClassified:
    """One passage of the search, at its rank, with the label shown (``None`` when it could
    not be classified: ``unclassified`` says why)."""

    rank: int
    card: PassageCard
    label: StanceLabel | None
    result: StanceResult | None = None
    cached: bool = False
    unclassified: str | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class Progress:
    classified: int
    total: int


@dataclass(frozen=True, slots=True)
class ConclusionReached:
    conclusion: Conclusion | None


@dataclass(frozen=True, slots=True)
class SummaryReady:
    summary: Summary | None
    reason: str | None
    cached: bool


@dataclass(frozen=True, slots=True)
class ClaimStats:
    """What the search examined: the passages shown, those off topic, those left unclassified
    by reason (``budget``, ``error``, ``unavailable``), and how many per kind of source."""

    examined: int
    off_topic: int
    unclassified: dict[str, int]
    source_kinds: dict[SourceKind, int]


@dataclass(frozen=True, slots=True)
class ClaimDone:
    stats: ClaimStats
    method: MethodVersion


@dataclass(frozen=True, slots=True)
class ClaimFailed:
    """The stream stops: ``classifier_refused`` when the provider refuses every request (key,
    model, billing). What was classified before is stored; the next search resumes from it."""

    code: str


ClaimEvent = (
    PassageClassified | Progress | ConclusionReached | SummaryReady | ClaimDone | ClaimFailed
)


class SearchClaim:
    """A search for a hypothesis: recorded with its passages, then streamed, then read again."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        search: PassageSearch,
        classify: ClassifyStance | None,
        summarize: WriteSummary | None,
        contexts: ContextReader,
        *,
        passages: int,
        batch_size: int,
        min_confidence: float | None,
        conclusion_minimum: int,
        rate_limit: int,
        rate_window_s: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._search = search
        self._classify = classify
        self._summarize = summarize
        self._contexts = contexts
        self._passages = passages
        self._batch_size = batch_size
        self._min_confidence = min_confidence
        self._conclusion_minimum = conclusion_minimum
        self._rate_limit = rate_limit
        self._rate_window_s = rate_window_s
        self._clock = clock

    @property
    def method(self) -> MethodVersion:
        """Everything that decides a result: a search is streamed only under its own method."""
        return MethodVersion(
            embedder=self._search.embedder_id,
            reranker=self._search.reranker_id,
            passages=self._passages,
            stance=None if self._classify is None else self._classify.system,
            min_confidence=self._min_confidence,
            conclusion_minimum=self._conclusion_minimum,
            summary=None if self._summarize is None else self._summarize.system,
        )

    async def streamable(self, query_id: ClaimQueryId) -> ClaimQuery:
        """The search, if its stream can run now.

        Raises:
            NotFoundError: If there is no such search (or it was purged).
            MethodChangedError: If it was made with another method than the current one.
        """
        async with self._uow_factory() as uow:
            query = await uow.claim_queries.get(query_id)
        if query is None:
            raise NotFoundError(f"no search {query_id}")
        if query.method != self.method:
            raise MethodChangedError(f"search {query_id} was made with another method")
        return query

    async def stream(self, query_id: ClaimQueryId) -> AsyncIterator[ClaimEvent]:
        """The passages of the search classified batch by batch, best first; then the
        conclusion, the summary and what was examined. A passage already judged under the same
        method is not classified again."""
        query = await self.streamable(query_id)
        async with self._uow_factory() as uow:
            cards = await uow.passages.cards(query.passage_ids)
        ranked = [
            (rank, cards[passage_id])
            for rank, passage_id in enumerate(query.passage_ids, start=1)
            if passage_id in cards
        ]
        labelled: list[tuple[PassageCard, StanceLabel]] = []
        unclassified: Counter[str] = Counter()
        for start in range(0, len(ranked), self._batch_size):
            batch = ranked[start : start + self._batch_size]
            try:
                outcomes = await self._classified(
                    query.hypothesis_norm, [card for _, card in batch]
                )
            except ConfigurationError:
                yield ClaimFailed("classifier_refused")
                return
            for rank, card in batch:
                outcome = outcomes[card.passage.id]
                if isinstance(outcome, Classified):
                    shown = shown_label(outcome.result, self._min_confidence)
                    labelled.append((card, shown))
                    yield PassageClassified(
                        rank=rank,
                        card=card,
                        label=shown,
                        result=outcome.result,
                        cached=outcome.cached,
                    )
                else:
                    unclassified[outcome.reason] += 1
                    yield PassageClassified(
                        rank=rank,
                        card=card,
                        label=None,
                        unclassified=outcome.reason,
                        error=outcome.error,
                    )
            yield Progress(min(start + self._batch_size, len(ranked)), len(ranked))
        yield ConclusionReached(
            conclude([label for _, label in labelled], minimum=self._conclusion_minimum)
        )
        yield await self._summary(query.id, query.hypothesis_norm, labelled)
        stats = ClaimStats(
            examined=len(ranked),
            off_topic=sum(label is StanceLabel.OFF_TOPIC for _, label in labelled),
            unclassified=dict(unclassified),
            source_kinds=dict(Counter(card.source_kind for _, card in ranked)),
        )
        yield ClaimDone(stats, self.method)

    async def _summary(
        self,
        query_id: ClaimQueryId,
        hypothesis: str,
        labelled: Sequence[tuple[PassageCard, StanceLabel]],
    ) -> SummaryReady:
        if self._summarize is None:
            return SummaryReady(None, "unavailable", cached=False)
        written = await self._summarize.run(
            query_id,
            hypothesis,
            [SummaryPassage(card.passage.id, card.passage.text, label) for card, label in labelled],
        )
        if isinstance(written, Summarized):
            return SummaryReady(written.summary, None, written.cached)
        return SummaryReady(None, written.reason, cached=False)

    async def _classified(
        self, hypothesis: str, cards: Sequence[PassageCard]
    ) -> dict[PassageId, Classified | Unclassified]:
        if self._classify is None:
            return {card.passage.id: Unclassified("unavailable") for card in cards}
        stored = await self._classify.stored(hypothesis, [card.passage.id for card in cards])
        outcomes: dict[PassageId, Classified | Unclassified] = {
            passage_id: Classified(result, cached=True) for passage_id, result in stored.items()
        }
        # Only a passage to classify needs its context.
        missing = [card.passage for card in cards if card.passage.id not in stored]
        if missing:
            inputs = await self._contexts.inputs(missing)
            outcomes |= await self._classify.run(
                hypothesis, [(passage.id, inputs[passage.id]) for passage in missing]
            )
        return outcomes
