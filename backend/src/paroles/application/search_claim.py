# SPDX-License-Identifier: AGPL-3.0-or-later
"""Test a hypothesis against one person's passages (roadmap S11, docs/03-architecture.md §3.3.5).

The stream of a recorded search classifies its passages in batches, best first, and sends each
batch as it ends; then the conclusion, computed by code from the labels shown; then the summary;
then what was examined.

With ``locks``, one stream at a time pays for a search (roadmap R07): a second stream of the same
search (a reload, another tab) waits for each batch and for the summary, then reads what the
first stored. A batch already stored takes no lock.
"""

import math
from collections import Counter
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from uuid import uuid4

from paroles.application.classify_stance import Classified, ClassifyStance, Unclassified
from paroles.application.write_summary import Summarized, WriteSummary
from paroles.domain.claims import ClaimQuery, MethodVersion, PassageCard
from paroles.domain.conclusion import Conclusion, conclude
from paroles.domain.entities import Passage
from paroles.domain.enums import PersonStatus, SourceKind, StanceLabel
from paroles.domain.errors import (
    ConfigurationError,
    MethodChangedError,
    NotFoundError,
    RateLimitedError,
)
from paroles.domain.hypothesis import hypothesis_hash, normalize_hypothesis
from paroles.domain.ids import ClaimQueryId, PassageId, PersonId
from paroles.domain.search import SearchFilters, SearchHit
from paroles.domain.stance import JudgmentKey, StanceInput, StanceResult, shown_label
from paroles.domain.summary import Summary, SummaryPassage
from paroles.ports.claims import StreamLocks
from paroles.ports.repositories import UnitOfWork

# Why a passage shows no label: over the monthly budget, a classifier error, no classifier
# configured, or (in a stored result) not judged yet.
UnclassifiedReason = Literal["budget", "error", "unavailable", "pending"]
# Why a search shows no summary: those of ``WriteSummary``, or no writer configured.
SummaryMissing = Literal["no_passages", "budget", "invalid", "error", "outdated", "unavailable"]

_BEARING = frozenset({StanceLabel.SUPPORTS, StanceLabel.CONTRADICTS, StanceLabel.NUANCED})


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
    unclassified: UnclassifiedReason | None = None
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
    reason: SummaryMissing | None
    cached: bool


@dataclass(frozen=True, slots=True)
class ClaimStats:
    """What the search examined: the passages shown, those off topic, those left unclassified
    by reason (``budget``, ``error``, ``unavailable``, ``pending``), how many per kind of
    source, and how many of its passages are ``missing``: hidden or cut again since."""

    examined: int
    off_topic: int
    unclassified: dict[UnclassifiedReason, int]
    source_kinds: dict[SourceKind, int]
    missing: int


@dataclass(frozen=True, slots=True)
class ClaimDone:
    stats: ClaimStats
    method: MethodVersion


@dataclass(frozen=True, slots=True)
class ClaimFailed:
    """The stream stops: ``classifier_refused`` when the provider refuses every request (key,
    model, billing). What was classified before is stored; the next search resumes from it."""

    code: Literal["classifier_refused"]


ClaimEvent = (
    PassageClassified | Progress | ConclusionReached | SummaryReady | ClaimDone | ClaimFailed
)


@dataclass(frozen=True, slots=True)
class ClaimResult:
    """The stored result of a search, as a share link shows it. A passage without a stored
    judgment is ``pending``: its stream did not reach it, or could not classify it."""

    query: ClaimQuery
    items: tuple[PassageClassified, ...]
    conclusion: Conclusion | None
    summary: Summary | None
    stats: ClaimStats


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
        min_statement_words: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        locks: StreamLocks | None = None,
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
        self._min_statement_words = min_statement_words
        self._rate_limit = rate_limit
        self._rate_window_s = rate_window_s
        self._clock = clock
        self._locks = locks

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
            min_statement_words=self._min_statement_words,
        )

    async def submit(
        self, person_id: PersonId, hypothesis: str, filters: SearchFilters, *, fingerprint: str
    ) -> ClaimQuery:
        """Record a search: its best passages for the hypothesis, under the current method.

        Raises:
            NotFoundError: If the person is unknown, or not reviewed yet.
            RateLimitedError: If the client already made ``rate_limit`` searches in the window.
            ConfigurationError: If the passages cannot be searched (empty or foreign index).
        """
        async with self._uow_factory() as uow:
            person = await uow.persons.get(person_id)
            if person is None or person.status is not PersonStatus.ACTIVE:
                raise NotFoundError(f"no person {person_id}")
            # A first look: a client over its limit costs no search.
            await self._refuse_over_limit(uow, fingerprint)
        text = normalize_hypothesis(hypothesis)
        # Short statements ("Défavorable.") take their meaning from what no context gives: the
        # method leaves them out (R11). The filters stored stay the user's.
        narrowed = replace(filters, min_statement_words=self._min_statement_words)
        hits = await self._search.run(person_id, text, narrowed, limit=self._passages)
        query = ClaimQuery(
            id=ClaimQueryId(uuid4()),
            person_id=person_id,
            hypothesis_raw=hypothesis,
            hypothesis_norm=text,
            hypothesis_hash=hypothesis_hash(hypothesis),
            filters=filters,
            passage_ids=tuple(hit.passage.id for hit in hits),
            method=self.method,
            client_fingerprint_hash=fingerprint,
        )
        async with self._uow_factory() as uow:
            # Counted again under the client's lock: its other searches may have been recorded
            # meanwhile, and two at once must not both pass the limit.
            await uow.claim_queries.lock_client(fingerprint)
            await self._refuse_over_limit(uow, fingerprint)
            await uow.claim_queries.add(query)
            await uow.commit()
        return query

    async def _refuse_over_limit(self, uow: UnitOfWork, fingerprint: str) -> None:
        now = self._clock()
        window = timedelta(seconds=self._rate_window_s)
        count, oldest = await uow.claim_queries.recent(fingerprint, since=now - window)
        if count < self._rate_limit:
            return
        # The oldest search of the window leaves it first; never later than the window, though
        # the database that stamped it may run a moment ahead of this clock.
        free_at = (oldest or now) + window
        left = math.ceil((free_at - now).total_seconds())
        raise RateLimitedError(max(1, min(left, self._rate_window_s)))

    async def result(self, query_id: ClaimQueryId) -> ClaimResult:
        """The stored result of a search, under the method it was made with: nothing is
        classified nor written, whatever the current method.

        Raises:
            NotFoundError: If there is no such search (or it was purged).
        """
        async with self._uow_factory() as uow:
            query = await uow.claim_queries.get(query_id)
            if query is None:
                raise NotFoundError(f"no search {query_id}")
            cards = await _cards(uow, query)
            judged = await _judgments(uow, query, list(cards))
            stored = await uow.claim_summaries.get(query_id)
        items: list[PassageClassified] = []
        for rank, card in _ranked(query, cards):
            found = judged.get(card.passage.id)
            if found is None:
                items.append(
                    PassageClassified(rank=rank, card=card, label=None, unclassified="pending")
                )
            else:
                label = shown_label(found, query.method.min_confidence)
                items.append(
                    PassageClassified(rank=rank, card=card, label=label, result=found, cached=True)
                )
        labels = [item.label for item in items if item.label is not None]
        bearing = {item.card.passage.id for item in items if item.label in _BEARING}
        summary = None if stored is None else stored.summary
        return ClaimResult(
            query=query,
            items=tuple(items),
            conclusion=conclude(labels, minimum=query.method.conclusion_minimum),
            # Never a summary resting on a passage no longer shown.
            summary=summary if summary is not None and summary.cites_only(bearing) else None,
            stats=_stats(query, items),
        )

    async def streamable(
        self, query_id: ClaimQueryId, *, fingerprint: str | None = None
    ) -> ClaimQuery:
        """The search, if its stream can run now.

        Opened by the client of ``fingerprint`` while passages are left to classify, the stream
        is counted (roadmap R07): its first opening is part of the search, any other counts as
        one more search of that client. A stream with nothing left to pay for is not counted.

        Raises:
            NotFoundError: If there is no such search (or it was purged).
            MethodChangedError: If it was made with another method than the current one.
            RateLimitedError: If the opening counts and the client reached its limit.
        """
        async with self._uow_factory() as uow:
            query = await uow.claim_queries.get(query_id)
        if query is None:
            raise NotFoundError(f"no search {query_id}")
        if query.method != self.method:
            raise MethodChangedError(f"search {query_id} was made with another method")
        if fingerprint is not None and await self._left_to_classify(query):
            async with self._uow_factory() as uow:
                await uow.claim_queries.lock_client(fingerprint)
                if await uow.claim_queries.opened(query.id):
                    await self._refuse_over_limit(uow, fingerprint)
                await uow.claim_queries.add_opening(query.id, fingerprint)
                await uow.commit()
        return query

    async def _left_to_classify(self, query: ClaimQuery) -> bool:
        if self._classify is None:
            return False
        stored = await self._classify.stored(query.hypothesis_norm, query.passage_ids)
        return len(stored) < len(query.passage_ids)

    async def stream(self, query_id: ClaimQueryId) -> AsyncIterator[ClaimEvent]:
        """The passages of the search classified batch by batch, best first; then the
        conclusion, the summary and what was examined. A passage already judged under the same
        method is not classified again."""
        query = await self.streamable(query_id)
        async with self._uow_factory() as uow:
            cards = await _cards(uow, query)
        ranked = _ranked(query, cards)
        shown: list[PassageClassified] = []
        for start in range(0, len(ranked), self._batch_size):
            batch = ranked[start : start + self._batch_size]
            try:
                outcomes = await self._classified(
                    query.id, query.hypothesis_norm, [card for _, card in batch]
                )
            except ConfigurationError:
                yield ClaimFailed("classifier_refused")
                return
            for rank, card in batch:
                item = self._item(rank, card, outcomes[card.passage.id])
                shown.append(item)
                yield item
            yield Progress(min(start + self._batch_size, len(ranked)), len(ranked))
        labelled = [(item.card, item.label) for item in shown if item.label is not None]
        yield ConclusionReached(
            conclude([label for _, label in labelled], minimum=self._conclusion_minimum)
        )
        yield await self._summary(query.id, query.hypothesis_norm, labelled)
        yield ClaimDone(_stats(query, shown), self.method)

    def _item(
        self, rank: int, card: PassageCard, outcome: Classified | Unclassified
    ) -> PassageClassified:
        if isinstance(outcome, Classified):
            return PassageClassified(
                rank=rank,
                card=card,
                label=shown_label(outcome.result, self._min_confidence),
                result=outcome.result,
                cached=outcome.cached,
            )
        return PassageClassified(
            rank=rank, card=card, label=None, unclassified=outcome.reason, error=outcome.error
        )

    async def _summary(
        self,
        query_id: ClaimQueryId,
        hypothesis: str,
        labelled: Sequence[tuple[PassageCard, StanceLabel]],
    ) -> SummaryReady:
        if self._summarize is None:
            return SummaryReady(None, "unavailable", cached=False)
        async with self._held(query_id):
            written = await self._summarize.run(
                query_id,
                hypothesis,
                [
                    SummaryPassage(card.passage.id, card.passage.text, label)
                    for card, label in labelled
                ],
            )
        if isinstance(written, Summarized):
            return SummaryReady(written.summary, None, written.cached)
        return SummaryReady(None, written.reason, cached=False)

    def _held(self, query_id: ClaimQueryId) -> AbstractAsyncContextManager[None]:
        return nullcontext() if self._locks is None else self._locks.hold(query_id)

    async def _classified(
        self, query_id: ClaimQueryId, hypothesis: str, cards: Sequence[PassageCard]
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
            # Another stream of this search waits here; the run reads the store again under the
            # lock, so it pays only for what the other did not store meanwhile.
            async with self._held(query_id):
                outcomes |= await self._classify.run(
                    hypothesis, [(passage.id, inputs[passage.id]) for passage in missing]
                )
        return outcomes


def _ranked(
    query: ClaimQuery, cards: Mapping[PassageId, PassageCard]
) -> list[tuple[int, PassageCard]]:
    """The passages of the search that can still be shown, at their rank. A passage hidden or
    replaced since the search keeps its rank empty: the ranks are those of the search."""
    return [
        (rank, cards[passage_id])
        for rank, passage_id in enumerate(query.passage_ids, start=1)
        if passage_id in cards
    ]


def _stats(query: ClaimQuery, items: Sequence[PassageClassified]) -> ClaimStats:
    return ClaimStats(
        examined=len(items),
        off_topic=sum(item.label is StanceLabel.OFF_TOPIC for item in items),
        unclassified=dict(
            Counter(item.unclassified for item in items if item.unclassified is not None)
        ),
        source_kinds=dict(Counter(item.card.source_kind for item in items)),
        missing=len(query.passage_ids) - len(items),
    )


async def _judgments(
    uow: UnitOfWork, query: ClaimQuery, passage_ids: Sequence[PassageId]
) -> Mapping[PassageId, StanceResult]:
    """The judgments stored for the search under the classifier of its own method."""
    stance = query.method.stance
    if stance is None:
        return {}
    key = JudgmentKey(
        hypothesis_hash=query.hypothesis_hash,
        engine=stance.engine,
        engine_version=stance.engine_version,
        prompt_version=stance.prompt_version,
    )
    return await uow.stance_judgments.get_many(passage_ids, key)


async def _cards(uow: UnitOfWork, query: ClaimQuery) -> Mapping[PassageId, PassageCard]:
    """The passages of the search that it may still show, by its own visibility rules."""
    return await uow.passages.cards(
        query.passage_ids, include_unverifiable=query.filters.include_unverifiable
    )
