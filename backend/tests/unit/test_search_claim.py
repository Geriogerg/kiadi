# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stream of a claim search: batches, cache, conclusion, summary, stats (roadmap S11).

In-memory repositories, the real stance and summary use cases with the scripted model fakes;
synthetic text, a fictional speaker.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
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
from paroles.domain.entities import Passage
from paroles.domain.enums import (
    DataLayer,
    SourceKind,
    StanceLabel,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import MethodChangedError, NotFoundError
from paroles.domain.hypothesis import hypothesis_hash, normalize_hypothesis
from paroles.domain.ids import ClaimQueryId, PassageId, PersonId, StatementId, uuid7
from paroles.domain.search import SearchFilters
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
        spoken="2026-11",
        publisher="Assemblée fictive",
        contributor="bot:exemple",
    )


class Queries:
    def __init__(self) -> None:
        self.rows: dict[ClaimQueryId, ClaimQuery] = {}

    async def add(self, query: ClaimQuery) -> None:
        self.rows[query.id] = query

    async def get(self, query_id: ClaimQueryId) -> ClaimQuery | None:
        return self.rows.get(query_id)


class Passages:
    def __init__(self) -> None:
        self.rows: dict[PassageId, PassageCard] = {}

    async def cards(self, ids: Sequence[PassageId]) -> dict[PassageId, PassageCard]:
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


def claim(
    store: Store,
    *,
    classifier: Any | None,
    writer: Any | None,
    budget: float = 10.0,
    min_confidence: float | None = None,
    contexts: Contexts | None = None,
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
        NoSearch(),
        classify,
        summarize,
        contexts or Contexts(),
        passages=20,
        batch_size=5,
        min_confidence=min_confidence,
        conclusion_minimum=3,
        rate_limit=30,
        rate_window_s=3600,
        clock=lambda: NOW,
    )


def searched(store: Store, search: SearchClaim, texts: Sequence[str] = TEXTS) -> ClaimQueryId:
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
        client_fingerprint_hash=None,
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
