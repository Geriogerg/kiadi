# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stream of a claim search: batches, cache, conclusion, summary, stats (roadmap S11).

In-memory repositories, the real stance and summary use cases with the scripted model fakes;
synthetic text, a fictional speaker.
"""

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Any, Self
from uuid import uuid4

import pytest

from paroles.application.classify_stance import ClassifyStance
from paroles.application.search_claim import (
    ClaimDone,
    ClaimFailed,
    ClaimStats,
    ConclusionReached,
    PassageClassified,
    Progress,
    SearchClaim,
    SummaryReady,
)
from paroles.application.write_summary import WriteSummary
from paroles.domain.claims import ClaimQuery, PassageCard
from paroles.domain.entities import Passage, Person
from paroles.domain.enums import (
    DataLayer,
    LlmPurpose,
    PersonKind,
    PersonStatus,
    SourceKind,
    StanceLabel,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import MethodChangedError, NotFoundError, RateLimitedError
from paroles.domain.hypothesis import hypothesis_hash, normalize_hypothesis
from paroles.domain.ids import ClaimQueryId, PassageId, PersonId, StatementId, uuid7
from paroles.domain.search import SearchFilters, SearchHit
from paroles.domain.stance import (
    ClassifierRefusedError,
    JudgmentKey,
    LlmSpending,
    LlmUsage,
    StanceInput,
    StanceResult,
)
from paroles.domain.summary import StoredSummary, WriterRefusedError

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
HYPOTHESIS = "L’orateur veut réduire la dette"
PERSON = PersonId(uuid7())

TEXTS = [
    "Nous réduirons la dette de moitié avant la fin du mandat.",  # 1 pour
    "Réduire la dette maintenant serait une faute.",  # 2 contre
    "La piscine rouvrira au printemps.",  # 3 hors sujet
    "Réduire la dette, oui, mais sans toucher aux écoles.",  # 4 nuancé
    "Il faut réduire la dette, et vite.",  # 5 pour
    "La dette baissera grâce à nos économies.",  # 6 pour
    "Les routes seront refaites cet été.",  # 7 hors sujet
]
SCRIPT = {
    TEXTS[0]: (StanceLabel.SUPPORTS, "Nous réduirons la dette", 0.9),
    TEXTS[1]: (StanceLabel.CONTRADICTS, "serait une faute", 0.8),
    TEXTS[3]: (StanceLabel.NUANCED, "sans toucher aux écoles", 0.7),
    TEXTS[4]: (StanceLabel.SUPPORTS, "Il faut réduire la dette", 0.9),
    TEXTS[5]: (StanceLabel.SUPPORTS, "La dette baissera", 0.6),
}


def card(text: str, kind: SourceKind = SourceKind.PARLIAMENT_RECORD) -> PassageCard:
    passage = Passage(
        id=PassageId(uuid7()),
        statement_id=StatementId(uuid7()),
        person_id=PERSON,
        ordinal=0,
        text=text,
        language="fr",
        layer=DataLayer.CURATED,
        verification_level=VerificationLevel.OFFICIAL,
        visibility=Visibility.PUBLIC,
        segmenter_version="1",
    )
    return PassageCard(
        passage=passage,
        source_kind=kind,
        source_url="https://exemple.example/seance/1",
        source_title=None,
        source_license="etalab-2.0",
        spoken="2026-11",
        publisher="Assemblée fictive",
        contributor="bot:exemple",
    )


class Queries:
    def __init__(self) -> None:
        self.rows: dict[ClaimQueryId, ClaimQuery] = {}
        self.locked: list[str] = []
        self.openings: list[tuple[ClaimQueryId, str]] = []

    async def add(self, query: ClaimQuery) -> None:
        self.rows[query.id] = query

    async def get(self, query_id: ClaimQueryId) -> ClaimQuery | None:
        found = self.rows.get(query_id)
        # The database dates each search as it records it.
        return found if found is None or found.created_at else replace(found, created_at=NOW)

    async def lock_client(self, fingerprint: str) -> None:
        self.locked.append(fingerprint)

    async def recent(self, fingerprint: str, *, since: datetime) -> tuple[int, datetime | None]:
        times = [
            row.created_at or NOW
            for row in self.rows.values()
            if row.client_fingerprint_hash == fingerprint and (row.created_at or NOW) >= since
        ]
        # Every opening of a stream but the first of its search; all made now.
        reopened = [
            NOW
            for n, (query_id, opener) in enumerate(self.openings)
            if opener == fingerprint and query_id in {q for q, _ in self.openings[:n]}
        ]
        times += reopened if since <= NOW else []
        return len(times), min(times, default=None)

    async def add_opening(self, query_id: ClaimQueryId, fingerprint: str) -> None:
        self.openings.append((query_id, fingerprint))

    async def opened(self, query_id: ClaimQueryId) -> bool:
        return any(opened == query_id for opened, _ in self.openings)


class Persons:
    def __init__(self) -> None:
        self.rows: dict[PersonId, Person] = {
            PERSON: Person(
                id=PERSON,
                display_name="Orateur fictif",
                kind=PersonKind.POLITICIAN,
                layer=DataLayer.CURATED,
                wikidata_qid="Q100000001",
            )
        }

    async def get(self, person_id: PersonId) -> Person | None:
        return self.rows.get(person_id)


class Passages:
    def __init__(self) -> None:
        self.rows: dict[PassageId, PassageCard] = {}
        self.unverifiable_asked: list[bool] = []

    async def cards(
        self, ids: Sequence[PassageId], *, include_unverifiable: bool = False
    ) -> dict[PassageId, PassageCard]:
        self.unverifiable_asked.append(include_unverifiable)
        return {i: self.rows[i] for i in ids if i in self.rows}


class Judgments:
    def __init__(self) -> None:
        self.rows: dict[tuple[PassageId, JudgmentKey], StanceResult] = {}

    async def get_many(self, ids: Any, key: JudgmentKey) -> dict[PassageId, StanceResult]:
        return {i: self.rows[(i, key)] for i in ids if (i, key) in self.rows}

    async def add(self, passage_id: PassageId, key: JudgmentKey, result: StanceResult) -> None:
        self.rows.setdefault((passage_id, key), result)


class Ledger:
    def __init__(self, spent_before: float = 0.0) -> None:
        self.rows: list[LlmSpending] = []
        self.spent_before = spent_before

    async def add(self, spending: LlmSpending) -> None:
        self.rows.append(spending)

    async def spent_since(self, since: datetime) -> float:
        return self.spent_before + sum(row.usage.cost_eur for row in self.rows)


class Summaries:
    def __init__(self) -> None:
        self.rows: dict[ClaimQueryId, StoredSummary] = {}

    async def get(self, query_id: ClaimQueryId) -> StoredSummary | None:
        return self.rows.get(query_id)

    async def find(self, key: str) -> StoredSummary | None:
        return next((row for row in self.rows.values() if row.key == key), None)

    async def add(self, query_id: ClaimQueryId, stored: StoredSummary) -> None:
        self.rows.setdefault(query_id, stored)


class Store:
    """One in-memory database; each unit of work sees it."""

    def __init__(self, spent_before: float = 0.0) -> None:
        self.claim_queries = Queries()
        self.persons = Persons()
        self.passages = Passages()
        self.stance_judgments = Judgments()
        self.llm_usage = Ledger(spent_before)
        self.claim_summaries = Summaries()

    def __call__(self) -> Self:
        return self

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        return None


class Contexts:
    """Reads no context: every passage is read alone. Records what it was asked for."""

    def __init__(self) -> None:
        self.calls: list[list[PassageId]] = []

    async def inputs(self, passages: Sequence[Passage]) -> dict[PassageId, StanceInput]:
        self.calls.append([passage.id for passage in passages])
        return {passage.id: StanceInput(text=passage.text) for passage in passages}


class NoSearch:
    """The stream never searches: the passages are those the search recorded."""

    embedder_id = "test/hashing@1"
    reranker_id: str | None = None

    async def run(self, *args: Any, **kwargs: Any) -> list[Any]:
        raise AssertionError("the stream reads the recorded passages")


class Search:
    """Finds ``texts``, best first; records each search, and may run ``during`` meanwhile."""

    embedder_id = "test/hashing@1"
    reranker_id: str | None = None

    def __init__(
        self,
        store: Store,
        texts: Sequence[str] = TEXTS,
        *,
        during: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.cards = [card(text) for text in texts]
        for item in self.cards:
            store.passages.rows[item.passage.id] = item
        self.calls: list[tuple[PersonId, str, SearchFilters, int]] = []
        self.during = during

    async def run(
        self, person_id: PersonId, query: str, filters: SearchFilters, *, limit: int
    ) -> list[SearchHit]:
        self.calls.append((person_id, query, filters, limit))
        if self.during is not None:
            await self.during()
        return [
            SearchHit(item.passage, 1 / rank, rank, rank)
            for rank, item in enumerate(self.cards[:limit], start=1)
        ]


def claim(
    store: Store,
    *,
    classifier: Any | None,
    writer: Any | None,
    budget: float = 10.0,
    min_confidence: float | None = None,
    contexts: Contexts | None = None,
    search: Search | None = None,
    rate_limit: int = 30,
    locks: Any | None = None,
    min_statement_words: int = 0,
) -> SearchClaim:
    uow_factory: Any = store
    classify = (
        None
        if classifier is None
        else ClassifyStance(uow_factory, classifier, monthly_budget_eur=budget, clock=lambda: NOW)
    )
    summarize = (
        None
        if writer is None
        else WriteSummary(uow_factory, writer, monthly_budget_eur=budget, clock=lambda: NOW)
    )
    return SearchClaim(
        uow_factory,
        search or NoSearch(),
        classify,
        summarize,
        contexts or Contexts(),
        passages=20,
        batch_size=5,
        min_confidence=min_confidence,
        conclusion_minimum=3,
        rate_limit=rate_limit,
        rate_window_s=3600,
        clock=lambda: NOW,
        locks=locks,
        min_statement_words=min_statement_words,
    )


def searched(
    store: Store,
    search: SearchClaim,
    texts: Sequence[str] = TEXTS,
    *,
    fingerprint: str | None = None,
) -> ClaimQueryId:
    """A search recorded with ``texts`` as its passages, best first."""
    cards = [card(text) for text in texts]
    for item in cards:
        store.passages.rows[item.passage.id] = item
    query = ClaimQuery(
        id=ClaimQueryId(uuid4()),
        person_id=PERSON,
        hypothesis_raw=HYPOTHESIS,
        hypothesis_norm=normalize_hypothesis(HYPOTHESIS),
        hypothesis_hash=hypothesis_hash(HYPOTHESIS),
        filters=SearchFilters(),
        passage_ids=tuple(item.passage.id for item in cards),
        method=search.method,
        client_fingerprint_hash=fingerprint,
    )
    store.claim_queries.rows[query.id] = query
    return query.id


async def events(search: SearchClaim, query_id: ClaimQueryId) -> list[Any]:
    return [event async for event in search.stream(query_id)]


@pytest.fixture
def classifier(scripted_stance: Any) -> Any:
    return scripted_stance(SCRIPT)


# S11-T23
async def test_events_come_in_order(classifier: Any, scripted_summary: Any) -> None:
    store = Store()
    search = claim(store, classifier=classifier, writer=scripted_summary())
    query_id = searched(store, search)

    stream = await events(search, query_id)

    kinds = [type(event).__name__ for event in stream]
    assert kinds == [
        *["PassageClassified"] * 5,
        "Progress",
        *["PassageClassified"] * 2,
        "Progress",
        "ConclusionReached",
        "SummaryReady",
        "ClaimDone",
    ]
    classified = [event for event in stream if isinstance(event, PassageClassified)]
    assert [event.rank for event in classified] == [1, 2, 3, 4, 5, 6, 7]
    assert [event.card.passage.text for event in classified] == TEXTS
    assert [event.label for event in classified] == [
        StanceLabel.SUPPORTS,
        StanceLabel.CONTRADICTS,
        StanceLabel.OFF_TOPIC,
        StanceLabel.NUANCED,
        StanceLabel.SUPPORTS,
        StanceLabel.SUPPORTS,
        StanceLabel.OFF_TOPIC,
    ]
    assert [(e.classified, e.total) for e in stream if isinstance(e, Progress)] == [(5, 7), (7, 7)]
    [conclusion] = [event for event in stream if isinstance(event, ConclusionReached)]
    assert conclusion.conclusion is not None
    # 3 pour, 1 contre: 3 / 4 = 75 % pour.
    assert (conclusion.conclusion.majority, conclusion.conclusion.share_percent) == (
        StanceLabel.SUPPORTS,
        75,
    )
    [summary] = [event for event in stream if isinstance(event, SummaryReady)]
    assert summary.summary is not None
    assert summary.reason is None
    assert isinstance(stream[-1], ClaimDone)
    assert stream[-1].method == search.method


# S11-T24
async def test_passages_are_streamed_as_each_batch_ends(
    classifier: Any, scripted_summary: Any
) -> None:
    store = Store()
    search = claim(store, classifier=classifier, writer=scripted_summary())
    query_id = searched(store, search)
    stream = search.stream(query_id)

    first = await anext(stream)

    # The first passage is out while the second batch is not even sent to the classifier.
    assert isinstance(first, PassageClassified)
    assert first.rank == 1
    assert [passage.text for _, passage in classifier.calls] == TEXTS[:5]
    rest = [event async for event in stream]
    assert [passage.text for _, passage in classifier.calls] == TEXTS
    assert sum(isinstance(event, PassageClassified) for event in rest) == 6


# S11-T25
async def test_cached_passages_need_no_context_and_no_call(
    classifier: Any, scripted_summary: Any
) -> None:
    store, contexts, writer = Store(), Contexts(), scripted_summary()
    search = claim(store, classifier=classifier, writer=writer, contexts=contexts)
    first = await events(search, searched(store, search))
    calls, read, ledger = len(classifier.calls), len(contexts.calls), len(store.llm_usage.rows)

    # The same hypothesis on the same passages, in another search (another spelling).
    again = searched(store, search)
    store.claim_queries.rows[again] = replace(
        store.claim_queries.rows[again],
        passage_ids=next(iter(store.claim_queries.rows.values())).passage_ids,
    )
    second = await events(search, again)

    assert (len(classifier.calls), len(contexts.calls)) == (calls, read)
    assert len(writer.calls) == 1  # the summary is copied
    assert len(store.llm_usage.rows) == ledger
    classified = [event for event in second if isinstance(event, PassageClassified)]
    assert all(event.cached for event in classified)
    labels = [event.label for event in first if isinstance(event, PassageClassified)]
    assert [event.label for event in classified] == labels
    [summary] = [event for event in second if isinstance(event, SummaryReady)]
    assert summary.cached


# S11-T26
async def test_budget_exhaustion_streams_unclassified_passages_and_no_conclusion(
    classifier: Any, scripted_summary: Any
) -> None:
    store, writer = Store(spent_before=10.0), scripted_summary()
    search = claim(store, classifier=classifier, writer=writer, budget=10.0)

    stream = await events(search, searched(store, search))

    classified = [event for event in stream if isinstance(event, PassageClassified)]
    assert [(event.label, event.unclassified) for event in classified] == [(None, "budget")] * 7
    [conclusion] = [event for event in stream if isinstance(event, ConclusionReached)]
    assert conclusion.conclusion is None
    [summary] = [event for event in stream if isinstance(event, SummaryReady)]
    assert (summary.summary, summary.reason) == (None, "no_passages")
    assert (classifier.calls, writer.calls) == ([], [])
    assert isinstance(stream[-1], ClaimDone)


async def test_over_budget_judged_passages_still_count_but_no_summary_is_written(
    classifier: Any, scripted_summary: Any
) -> None:
    store, writer = Store(), scripted_summary()
    search = claim(store, classifier=classifier, writer=writer, budget=10.0)
    await events(search, searched(store, search))
    judged = next(iter(store.claim_queries.rows.values())).passage_ids
    store.llm_usage.spent_before = 10.0  # the month's budget is now spent
    later = searched(store, search, ["Une phrase nouvelle sur la dette publique."])
    store.claim_queries.rows[later] = replace(
        store.claim_queries.rows[later],
        # Not the first passage: the summary's input differs, so it is not a copy.
        passage_ids=(*judged[1:], *store.claim_queries.rows[later].passage_ids),
    )

    stream = await events(search, later)

    classified = [event for event in stream if isinstance(event, PassageClassified)]
    assert [event.unclassified for event in classified] == [None] * 6 + ["budget"]
    [conclusion] = [event for event in stream if isinstance(event, ConclusionReached)]
    assert conclusion.conclusion is not None  # from the passages judged before
    [summary] = [event for event in stream if isinstance(event, SummaryReady)]
    assert (summary.summary, summary.reason) == (None, "budget")


# S11-T27
async def test_the_conclusion_does_not_depend_on_the_summary_writer(
    scripted_stance: Any, scripted_summary: Any
) -> None:
    writers = [
        scripted_summary(),
        scripted_summary("unreachable"),
        scripted_summary(WriterRefusedError("HTTP 401", usage=LlmUsage())),
        None,
    ]
    conclusions = []
    summaries = []
    for writer in writers:
        store = Store()
        search = claim(store, classifier=scripted_stance(SCRIPT), writer=writer)
        stream = await events(search, searched(store, search))
        conclusions += [event for event in stream if isinstance(event, ConclusionReached)]
        summaries += [event.reason for event in stream if isinstance(event, SummaryReady)]

    assert len(conclusions) == 4
    assert all(event == conclusions[0] for event in conclusions)
    assert summaries == [None, "error", "error", "unavailable"]


# S11-T28
async def test_labels_below_the_confidence_floor_are_shown_and_counted_as_nuanced(
    classifier: Any, scripted_summary: Any
) -> None:
    store, writer = Store(), scripted_summary()
    search = claim(store, classifier=classifier, writer=writer, min_confidence=0.7)

    stream = await events(search, searched(store, search))

    sixth = [event for event in stream if isinstance(event, PassageClassified)][5]
    assert sixth.result is not None
    assert sixth.result.label is StanceLabel.SUPPORTS  # what the classifier said, kept
    assert sixth.label is StanceLabel.NUANCED  # shown: its confidence, 0.6, is under 0.7
    [conclusion] = [event for event in stream if isinstance(event, ConclusionReached)]
    assert conclusion.conclusion is not None
    # 2 pour, 1 contre, 2 nuancés: 2 / 3 = 66.67 % -> 67 % pour.
    assert conclusion.conclusion.share_percent == 67
    assert conclusion.conclusion.counts.nuanced == 2
    [(_, given)] = writer.calls
    assert [item.label for item in given][-1] is StanceLabel.NUANCED


# S11-T29
async def test_done_reports_transparency_stats(scripted_stance: Any, scripted_summary: Any) -> None:
    # The fourth passage fails (an error code), the last one comes from another kind of source.
    classifier = scripted_stance({**SCRIPT, TEXTS[3]: "unreachable"})
    store = Store()
    search = claim(store, classifier=classifier, writer=scripted_summary())
    query_id = searched(store, search)
    last = store.claim_queries.rows[query_id].passage_ids[-1]
    store.passages.rows[last] = replace(store.passages.rows[last], source_kind=SourceKind.VIDEO)
    hidden = store.claim_queries.rows[query_id].passage_ids[2]
    del store.passages.rows[hidden]  # hidden since the search: not shown, not examined

    stream = await events(search, query_id)

    done = stream[-1]
    assert isinstance(done, ClaimDone)
    assert done.stats == ClaimStats(
        examined=6,
        off_topic=1,
        unclassified={"error": 1},
        source_kinds={SourceKind.PARLIAMENT_RECORD: 5, SourceKind.VIDEO: 1},
        missing=1,
    )
    errored = [event for event in stream if isinstance(event, PassageClassified)][2]
    assert (errored.unclassified, errored.error) == ("error", "unreachable")


# S11-T30
async def test_without_a_classifier_passages_are_streamed_unclassified() -> None:
    store, contexts = Store(), Contexts()
    search = claim(store, classifier=None, writer=None, contexts=contexts)

    stream = await events(search, searched(store, search))

    classified = [event for event in stream if isinstance(event, PassageClassified)]
    assert [(e.label, e.unclassified) for e in classified] == [(None, "unavailable")] * 7
    [conclusion] = [event for event in stream if isinstance(event, ConclusionReached)]
    assert conclusion.conclusion is None
    [summary] = [event for event in stream if isinstance(event, SummaryReady)]
    assert summary.reason == "unavailable"
    assert contexts.calls == []
    assert (search.method.stance, search.method.summary) == (None, None)
    assert isinstance(stream[-1], ClaimDone)
    assert stream[-1].stats.unclassified == {"unavailable": 7}


# S11-T31
async def test_a_refused_classifier_ends_the_stream_with_an_error_event(
    scripted_stance: Any, scripted_summary: Any
) -> None:
    # The sixth passage meets a refusal (a revoked key): the stream says so and stops.
    refused = ClassifierRefusedError("HTTP 401", usage=LlmUsage())
    classifier = scripted_stance({**SCRIPT, TEXTS[5]: refused})
    store, writer = Store(), scripted_summary()
    search = claim(store, classifier=classifier, writer=writer)

    stream = await events(search, searched(store, search))

    assert [type(event).__name__ for event in stream] == [
        *["PassageClassified"] * 5,
        "Progress",
        "ClaimFailed",
    ]
    assert stream[-1] == ClaimFailed("classifier_refused")
    assert writer.calls == []


# S11-T32
async def test_a_search_made_with_another_method_is_not_streamed_again(
    classifier: Any, scripted_summary: Any
) -> None:
    store = Store()
    before = claim(store, classifier=classifier, writer=scripted_summary())
    query_id = searched(store, before)
    # A new summary prompt since the search: its stream would mix two methods.
    after = claim(store, classifier=classifier, writer=scripted_summary(prompt_version="v2"))

    with pytest.raises(MethodChangedError):
        await after.streamable(query_id)
    with pytest.raises(MethodChangedError):
        await events(after, query_id)
    with pytest.raises(NotFoundError):
        await before.streamable(ClaimQueryId(uuid4()))
    assert (await before.streamable(query_id)).id == query_id
    assert classifier.calls == []


def earlier(store: Store, fingerprint: str, at: datetime) -> None:
    """A search the client recorded at ``at``."""
    query = ClaimQuery(
        id=ClaimQueryId(uuid4()),
        person_id=PERSON,
        hypothesis_raw=HYPOTHESIS,
        hypothesis_norm=normalize_hypothesis(HYPOTHESIS),
        hypothesis_hash=hypothesis_hash(HYPOTHESIS),
        filters=SearchFilters(),
        passage_ids=(),
        method=claim(store, classifier=None, writer=None).method,
        client_fingerprint_hash=fingerprint,
        created_at=at,
    )
    store.claim_queries.rows[query.id] = query


# S11-T46 (use case)
async def test_a_submitted_search_is_recorded_with_its_passages_and_method(
    classifier: Any, scripted_summary: Any
) -> None:
    store = Store()
    search = Search(store)
    claimant = claim(store, classifier=classifier, writer=scripted_summary(), search=search)
    filters = SearchFilters(include_unverifiable=True)
    typed = "  L’orateur veut  « réduire » la dette "

    query = await claimant.submit(PERSON, typed, filters, fingerprint="f" * 64)

    # The search reads the hypothesis as the classifier will: normalized.
    assert search.calls == [(PERSON, normalize_hypothesis(typed), filters, 20)]
    assert store.claim_queries.rows[query.id] == query
    assert query.id.version == 4  # random: a share link cannot be guessed
    assert (query.hypothesis_raw, query.hypothesis_norm) == (typed, normalize_hypothesis(typed))
    assert query.hypothesis_hash == hypothesis_hash(typed)
    assert query.passage_ids == tuple(item.passage.id for item in search.cards)
    assert (query.filters, query.method) == (filters, claimant.method)
    assert query.client_fingerprint_hash == "f" * 64
    assert store.claim_queries.locked == ["f" * 64]
    assert isinstance((await events(claimant, query.id))[-1], ClaimDone)


# R11: "Défavorable.", "Même avis." take their meaning from an amendment no context gives.
async def test_short_statements_are_left_out_of_the_search_by_its_method(
    classifier: Any, scripted_summary: Any
) -> None:
    store = Store()
    search = Search(store)
    claimant = claim(
        store,
        classifier=classifier,
        writer=scripted_summary(),
        search=search,
        min_statement_words=10,
    )
    filters = SearchFilters(include_unverifiable=True)

    query = await claimant.submit(PERSON, HYPOTHESIS, filters, fingerprint="f" * 64)

    assert [call[2] for call in search.calls] == [replace(filters, min_statement_words=10)]
    # The filters stored are the user's; the minimum belongs to the method.
    assert query.filters == filters
    assert query.method.min_statement_words == 10


# S11-T51 (use case)
async def test_a_client_over_the_rate_limit_is_refused_before_any_search() -> None:
    store = Store()
    search = Search(store)
    claimant = claim(store, classifier=None, writer=None, search=search, rate_limit=2)
    earlier(store, "f" * 64, NOW - timedelta(hours=2))  # out of the window
    earlier(store, "f" * 64, NOW - timedelta(minutes=50))
    earlier(store, "f" * 64, NOW - timedelta(minutes=10))

    with pytest.raises(RateLimitedError) as refused:
        await claimant.submit(PERSON, HYPOTHESIS, SearchFilters(), fingerprint="f" * 64)

    assert refused.value.retry_after_s == 600  # when the search of 50 minutes ago leaves it
    assert search.calls == []
    assert len(store.claim_queries.rows) == 3
    # Another client is not limited by this one.
    await claimant.submit(PERSON, HYPOTHESIS, SearchFilters(), fingerprint="g" * 64)
    assert len(search.calls) == 1


# The searches are stamped by the database's clock, the limit reads the application's: a
# database a moment ahead never makes the wait longer than the window (seen on 2026-12-20,
# Retry-After 3601 once the clock of Docker's machine drifted ahead after a sleep).
async def test_the_wait_never_exceeds_the_window_when_the_database_clock_is_ahead() -> None:
    store = Store()
    claimant = claim(store, classifier=None, writer=None, search=Search(store), rate_limit=2)
    earlier(store, "f" * 64, NOW + timedelta(seconds=1))
    earlier(store, "f" * 64, NOW + timedelta(seconds=1))

    with pytest.raises(RateLimitedError) as refused:
        await claimant.submit(PERSON, HYPOTHESIS, SearchFilters(), fingerprint="f" * 64)

    assert refused.value.retry_after_s == 3600


async def test_a_client_that_reached_the_limit_while_searching_is_refused() -> None:
    store = Store()

    async def another_search_recorded_meanwhile() -> None:
        earlier(store, "f" * 64, NOW)

    search = Search(store, during=another_search_recorded_meanwhile)
    claimant = claim(store, classifier=None, writer=None, search=search, rate_limit=1)

    with pytest.raises(RateLimitedError) as refused:
        await claimant.submit(PERSON, HYPOTHESIS, SearchFilters(), fingerprint="f" * 64)

    assert refused.value.retry_after_s == 3600
    assert len(store.claim_queries.rows) == 1  # only the other search
    assert store.claim_queries.locked == ["f" * 64]


# S11-T52 (use case)
async def test_a_search_of_an_unknown_or_unreviewed_person_is_refused() -> None:
    store = Store()
    search = Search(store)
    claimant = claim(store, classifier=None, writer=None, search=search)
    proposed = PersonId(uuid7())
    store.persons.rows[proposed] = replace(
        store.persons.rows[PERSON], id=proposed, status=PersonStatus.PROPOSED, wikidata_qid=None
    )

    for person_id in (proposed, PersonId(uuid7())):
        with pytest.raises(NotFoundError):
            await claimant.submit(person_id, HYPOTHESIS, SearchFilters(), fingerprint="f" * 64)

    assert search.calls == []
    assert store.claim_queries.rows == {}


# S11-T50 (use case)
async def test_the_result_of_a_search_is_read_from_storage_under_its_own_method(
    classifier: Any, scripted_stance: Any, scripted_summary: Any
) -> None:
    store = Store()
    before = claim(store, classifier=classifier, writer=scripted_summary())
    query_id = searched(store, before)
    streamed = await events(before, query_id)
    # A share link opened after the models changed: the stored result, nothing classified.
    classifier_now, writer_now = scripted_stance({}, prompt_version="v2"), scripted_summary()
    after = claim(store, classifier=classifier_now, writer=writer_now)

    result = await after.result(query_id)

    shown = [event for event in streamed if isinstance(event, PassageClassified)]
    assert result.query.id == query_id
    assert [(item.rank, item.card, item.label) for item in result.items] == [
        (event.rank, event.card, event.label) for event in shown
    ]
    assert [item.result for item in result.items] == [event.result for event in shown]
    assert all(item.cached for item in result.items)
    assert ConclusionReached(result.conclusion) in streamed
    summary = next(event for event in streamed if isinstance(event, SummaryReady)).summary
    assert result.summary == summary is not None
    assert result.stats == next(event for event in streamed if isinstance(event, ClaimDone)).stats
    assert (classifier_now.calls, writer_now.calls) == ([], [])


async def test_passages_never_classified_are_pending_in_the_result(classifier: Any) -> None:
    store = Store()
    search = claim(store, classifier=classifier, writer=None)
    query_id = searched(store, search, TEXTS[:4])

    result = await search.result(query_id)

    assert [item.label for item in result.items] == [None] * 4
    assert {item.unclassified for item in result.items} == {"pending"}
    assert (result.conclusion, result.summary) == (None, None)
    assert result.stats.unclassified == {"pending": 4}
    assert classifier.calls == []
    with pytest.raises(NotFoundError):
        await search.result(ClaimQueryId(uuid4()))


# S11-T45b (schema review): the passages shown follow the search's own visibility rules.
async def test_the_passages_shown_follow_the_search_s_opt_in_to_unverifiable_content() -> None:
    store = Store()
    search = claim(store, classifier=None, writer=None)
    default, opted_in = searched(store, search), searched(store, search)
    query = store.claim_queries.rows[opted_in]
    store.claim_queries.rows[opted_in] = replace(
        query, filters=SearchFilters(include_unverifiable=True)
    )

    for query_id in (default, opted_in):
        await events(search, query_id)
        await search.result(query_id)

    assert store.passages.unverifiable_asked == [False, False, True, True]


# S11-T50b (schema review): a share link still showed the summary of a search after a passage
# it cites was hidden or cut again, quoting words no longer shown (ADR-0010).
async def test_a_summary_citing_a_passage_no_longer_shown_is_not_shown(
    classifier: Any, scripted_summary: Any
) -> None:
    store = Store()
    writer = scripted_summary()
    search = claim(store, classifier=classifier, writer=writer)
    query_id = searched(store, search)
    first = await events(search, query_id)
    gone = store.claim_queries.rows[query_id].passage_ids[0]  # cited by the summary
    del store.passages.rows[gone]

    result = await search.result(query_id)
    again = await events(search, query_id)

    assert next(e for e in first if isinstance(e, SummaryReady)).summary is not None
    assert result.summary is None
    assert next(e for e in again if isinstance(e, SummaryReady)) == SummaryReady(
        None, "outdated", cached=False
    )
    assert len(writer.calls) == 1  # nothing written again: the search keeps its summary row
    # The search says how many of its passages it can no longer show.
    assert result.stats.missing == 1
    assert next(e for e in again if isinstance(e, ClaimDone)).stats.missing == 1
    assert next(e for e in first if isinstance(e, ClaimDone)).stats.missing == 0


class Locks:
    """The stream locks of one process: one holder per search at a time."""

    def __init__(self) -> None:
        self.locks: defaultdict[ClaimQueryId, asyncio.Lock] = defaultdict(asyncio.Lock)

    @asynccontextmanager
    async def hold(self, query_id: ClaimQueryId) -> AsyncIterator[None]:
        async with self.locks[query_id]:
            yield


async def two_streams(store: Store, classifier: Any, writer: Any) -> tuple[list[Any], list[Any]]:
    """Two streams of one search, opened at once (a reload, a second tab)."""
    classifier.yields = 5
    search = claim(store, classifier=classifier, writer=writer, locks=Locks())
    query_id = searched(store, search)
    first, second = await asyncio.gather(events(search, query_id), events(search, query_id))
    return first, second


# R07 (review M-09): both streams read the store before either had written to it, and both paid
# for every passage.
async def test_two_streams_of_one_search_classify_once(
    classifier: Any, scripted_summary: Any
) -> None:
    store = Store()

    await two_streams(store, classifier, scripted_summary())

    assert len(classifier.calls) == len(TEXTS)
    stance = [row for row in store.llm_usage.rows if row.purpose is LlmPurpose.STANCE]
    assert len(stance) == len(TEXTS)


async def test_the_second_stream_replays_what_the_first_stored(
    classifier: Any, scripted_summary: Any
) -> None:
    store, writer = Store(), scripted_summary()

    first, second = await two_streams(store, classifier, writer)

    shown = [[e for e in stream if isinstance(e, PassageClassified)] for stream in (first, second)]
    # Each passage was paid for once: one stream classified it, the other read what it stored.
    assert [one.cached != other.cached for one, other in zip(*shown, strict=True)] == [True] * 7
    assert [e.label for e in shown[0]] == [e.label for e in shown[1]]
    summaries = [e for stream in (first, second) for e in stream if isinstance(e, SummaryReady)]
    assert len(writer.calls) == 1
    assert sorted(summary.cached for summary in summaries) == [False, True]
    assert summaries[0].summary == summaries[1].summary


CLIENT = "f" * 64


# R07 (review M-09): only the search counted, so its stream could be opened again and again.
async def test_stream_openings_count_towards_the_client_limit(
    classifier: Any, scripted_summary: Any
) -> None:
    store = Store()
    search = claim(store, classifier=classifier, writer=scripted_summary(), rate_limit=2)
    query_id = searched(store, search, fingerprint=CLIENT)  # the search counts: 1

    await search.streamable(query_id, fingerprint=CLIENT)  # its first opening is part of it
    await search.streamable(query_id, fingerprint=CLIENT)  # opened again: 2

    with pytest.raises(RateLimitedError) as refused:
        await search.streamable(query_id, fingerprint=CLIENT)
    assert refused.value.retry_after_s == 3600
    # Nothing left to classify: opening it again costs nothing, and counts for nothing.
    await events(search, query_id)
    opened = len(store.claim_queries.openings)
    await search.streamable(query_id, fingerprint=CLIENT)
    assert len(store.claim_queries.openings) == opened
