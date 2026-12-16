# SPDX-License-Identifier: AGPL-3.0-or-later
"""Classify passages against a hypothesis: cache, storage, spending, budget (roadmap S10).

In-memory repositories and the scripted classifier; synthetic text, a fictional speaker.
"""

import asyncio
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Self

import pytest

from paroles.application.classify_stance import Classified, ClassifyStance, Unclassified
from paroles.domain.enums import LlmOutcome, LlmPurpose, StanceLabel
from paroles.domain.errors import ConfigurationError
from paroles.domain.hypothesis import hypothesis_hash, normalize_hypothesis
from paroles.domain.ids import PassageId, uuid7
from paroles.domain.stance import (
    ClassifierRefusedError,
    JudgmentKey,
    LlmSpending,
    LlmUsage,
    Span,
    StanceInput,
    StanceOutcome,
    StanceResult,
)

NOW = datetime(2026, 12, 7, 15, 30, tzinfo=UTC)
HYPOTHESIS = "L'orateur veut \u00ab réduire \u00bb la dette"
OTHER_SPELLING = 'L\u2019orateur veut  "réduire" la dette '
COST = 0.001  # what the scripted classifier charges per call


def passage(text: str) -> tuple[PassageId, StanceInput]:
    return PassageId(uuid7()), StanceInput(text=text)


FOR = passage("Nous réduirons la dette de moitié avant la fin du mandat.")
AGAINST = passage("Réduire la dette maintenant serait une faute.")
OFF = passage("La piscine rouvrira au printemps.")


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
        self.asked: list[datetime] = []

    async def add(self, spending: LlmSpending) -> None:
        self.rows.append(spending)

    async def spent_since(self, since: datetime) -> float:
        self.asked.append(since)
        return self.spent_before + sum(row.usage.cost_eur for row in self.rows)


class Store:
    """One in-memory database; each unit of work sees it, and counts its commits."""

    def __init__(self, spent_before: float = 0.0) -> None:
        self.stance_judgments = Judgments()
        self.llm_usage = Ledger(spent_before)
        self.commits = 0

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
        self.commits += 1


def key(classifier: Any, hypothesis: str = HYPOTHESIS) -> JudgmentKey:
    return JudgmentKey(
        hypothesis_hash=hypothesis_hash(hypothesis),
        engine=classifier.engine,
        engine_version=classifier.engine_version,
        prompt_version=classifier.prompt_version,
    )


def classify(store: Store, classifier: Any, *, budget: float | None = 10.0) -> ClassifyStance:
    uow_factory: Any = store  # only the two repositories the use case touches
    return ClassifyStance(
        uow_factory, classifier, monthly_budget_eur=budget, clock=lambda: NOW, concurrency=1
    )


@pytest.fixture
def classifier(scripted_stance: Any) -> Any:
    return scripted_stance(
        {
            FOR[1].text: (StanceLabel.SUPPORTS, "Nous réduirons la dette", 0.9),
            AGAINST[1].text: (StanceLabel.CONTRADICTS, "serait une faute", 0.8),
        }
    )


# S10-T54
async def test_a_judgment_stored_under_another_spelling_is_reused(classifier: Any) -> None:
    store = Store()
    cached = StanceResult(label=StanceLabel.SUPPORTS, flags=(), confidence=0.7, evidence=Span(0, 5))
    store.stance_judgments.rows[(FOR[0], key(classifier))] = cached

    results = await classify(store, classifier).run(OTHER_SPELLING, [FOR, AGAINST])

    assert results[FOR[0]] == Classified(cached, cached=True)
    against = results[AGAINST[0]]
    assert isinstance(against, Classified)
    assert against.cached is False
    assert classifier.calls == [(normalize_hypothesis(HYPOTHESIS), AGAINST[1])]


# S10-T55
async def test_a_new_judgment_is_stored_with_its_versions_and_its_cost(classifier: Any) -> None:
    store = Store()

    results = await classify(store, classifier).run(HYPOTHESIS, [FOR])

    stored = store.stance_judgments.rows[(FOR[0], key(classifier))]
    assert results == {FOR[0]: Classified(stored, cached=False)}
    assert stored.label is StanceLabel.SUPPORTS
    assert store.llm_usage.rows == [
        LlmSpending(
            purpose=LlmPurpose.STANCE,
            engine="test",
            engine_version="scripted@1",
            prompt_version="script@1",
            usage=classifier.usage,
            outcome=LlmOutcome.OK,
        )
    ]
    assert store.commits == 1


# S32-T1: the NLI model runs on this machine: it has no budget, and no call of it is paid for.
async def test_a_local_classifier_records_no_spending_and_has_no_budget(classifier: Any) -> None:
    store = Store(spent_before=1_000.0)  # far over any budget

    results = await classify(store, classifier, budget=None).run(HYPOTHESIS, [FOR, AGAINST])

    assert {passage_id: type(outcome) for passage_id, outcome in results.items()} == {
        FOR[0]: Classified,
        AGAINST[0]: Classified,
    }
    assert len(store.stance_judgments.rows) == 2
    assert store.llm_usage.rows == []
    assert store.llm_usage.asked == []


# S10-T56
async def test_an_error_is_paid_for_but_never_cached(scripted_stance: Any) -> None:
    classifier = scripted_stance(
        {FOR[1].text: "evidence_not_in_passage", AGAINST[1].text: "unreachable"}
    )
    store = Store()

    results = await classify(store, classifier).run(HYPOTHESIS, [FOR, AGAINST])

    assert results == {
        FOR[0]: Unclassified("error", "evidence_not_in_passage"),
        AGAINST[0]: Unclassified("error", "unreachable"),
    }
    assert store.stance_judgments.rows == {}
    assert [row.outcome for row in store.llm_usage.rows] == [
        LlmOutcome.INVALID_OUTPUT,
        LlmOutcome.FAILED,
    ]


# S10-T57
async def test_the_budget_stops_the_calls_once_the_month_has_spent_it(classifier: Any) -> None:
    store = Store(spent_before=0.007)
    passages = [passage(f"Passage synthétique {n}.") for n in range(5)]

    results = await classify(store, classifier, budget=0.01).run(HYPOTHESIS, passages)

    # Spent 0.007, 0.008, 0.009: under the budget, three calls; then 0.010 is the budget.
    assert len(classifier.calls) == 3
    assert [results[p].reason for p, _ in passages[3:]] == ["budget", "budget"]  # type: ignore[union-attr]  # Unclassified
    assert store.llm_usage.asked == [datetime(2026, 12, 1, tzinfo=UTC)]


async def test_a_zero_budget_classifies_nothing_but_still_serves_the_cache(
    classifier: Any,
) -> None:
    store = Store()
    cached = StanceResult(label=StanceLabel.OFF_TOPIC, flags=(), confidence=None, evidence=None)
    store.stance_judgments.rows[(OFF[0], key(classifier))] = cached

    results = await classify(store, classifier, budget=0.0).run(HYPOTHESIS, [FOR, OFF])

    assert results == {FOR[0]: Unclassified("budget"), OFF[0]: Classified(cached, cached=True)}
    assert classifier.calls == []


# S10-T58
async def test_a_configuration_error_stops_the_classification(scripted_stance: Any) -> None:
    refused = ConfigurationError("Mistral refused the request (HTTP 401, unauthorized)")
    classifier = scripted_stance(
        {
            FOR[1].text: (StanceLabel.SUPPORTS, "Nous réduirons la dette", 0.9),
            AGAINST[1].text: refused,
        }
    )
    store = Store()

    with pytest.raises(ConfigurationError, match="HTTP 401"):
        await classify(store, classifier).run(HYPOTHESIS, [FOR, AGAINST, OFF])

    assert [call[1] for call in classifier.calls] == [FOR[1], AGAINST[1]]
    assert len(store.stance_judgments.rows) == 1  # what was paid for before is kept
    assert len(store.llm_usage.rows) == 1
    assert store.llm_usage.rows[0].usage == LlmUsage(
        input_tokens=120, output_tokens=12, cost_eur=COST, attempts=1
    )


async def test_a_refusal_records_what_was_paid_before_it_then_stops(scripted_stance: Any) -> None:
    paid = LlmUsage(input_tokens=1500, output_tokens=40, cost_eur=0.0003, attempts=1)
    refused = ClassifierRefusedError(
        "Mistral refused the request (HTTP 402, payment_required)", usage=paid
    )
    classifier = scripted_stance({FOR[1].text: refused})
    store = Store()

    with pytest.raises(ConfigurationError, match="HTTP 402"):
        await classify(store, classifier).run(HYPOTHESIS, [FOR])

    assert [(row.outcome, row.usage) for row in store.llm_usage.rows] == [(LlmOutcome.FAILED, paid)]
    assert store.stance_judgments.rows == {}
    assert store.commits == 1


class Staged:
    """Rows a unit of work adds, kept apart until it commits."""

    def __init__(self, target: Any) -> None:
        self.target = target
        self.rows: list[tuple[Any, ...]] = []

    async def add(self, *row: Any) -> None:
        self.rows.append(row)

    async def get_many(self, ids: Any, key: JudgmentKey) -> dict[PassageId, StanceResult]:
        return await self.target.get_many(ids, key)  # type: ignore[no-any-return]

    async def spent_since(self, since: datetime) -> float:
        return await self.target.spent_since(since)  # type: ignore[no-any-return]


class SlowUnit:
    """A unit of work whose rows reach the store only when its commit, 10 ms long, ends."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.stance_judgments = Staged(store.stance_judgments)
        self.llm_usage = Staged(store.llm_usage)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def commit(self) -> None:
        await asyncio.sleep(0.01)
        for row in self.stance_judgments.rows:
            await self.store.stance_judgments.add(*row)
        for row in self.llm_usage.rows:
            await self.store.llm_usage.add(*row)
        self.store.commits += 1


class SlowStore(Store):
    def __call__(self) -> Any:  # type: ignore[override]  # a unit of work of its own
        return SlowUnit(self)


PAID = LlmUsage(input_tokens=1500, output_tokens=40, cost_eur=0.0003, attempts=1)


class RefusedThenAnswered:
    """Refuses FOR after 2 ms, with an answer it paid for; answers AGAINST after 4 ms. FOR's
    refusal is recorded by 12 ms, while AGAINST's answer is still being recorded (4 to 14 ms)."""

    engine, engine_version, prompt_version = "test", "timed@1", "none@1"

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        if passage.text == FOR[1].text:
            await asyncio.sleep(0.002)
            raise ClassifierRefusedError("Mistral refused (HTTP 402, payment_required)", usage=PAID)
        await asyncio.sleep(0.004)
        result = StanceResult(
            label=StanceLabel.CONTRADICTS, flags=(), confidence=0.8, evidence=Span(0, 7)
        )
        return StanceOutcome(result=result, error=None, usage=LlmUsage(cost_eur=0.001, attempts=1))

    async def aclose(self) -> None:
        return None


# S10-T83 (verification of the fixes): a refusal cancels the other tasks; one that was recording
# a call already paid for lost its ledger row when cancelled mid-transaction.
async def test_a_refusal_lets_the_calls_already_paid_for_finish_recording() -> None:
    store = SlowStore()
    uow_factory: Any = store
    classify_stance = ClassifyStance(
        uow_factory,
        RefusedThenAnswered(),
        monthly_budget_eur=10.0,
        clock=lambda: NOW,
        concurrency=2,
    )

    with pytest.raises(ConfigurationError, match="HTTP 402"):
        await classify_stance.run(HYPOTHESIS, [FOR, AGAINST])

    assert sorted(row.outcome for row in store.llm_usage.rows) == [LlmOutcome.FAILED, LlmOutcome.OK]
    assert list(store.stance_judgments.rows) == [(AGAINST[0], key(RefusedThenAnswered()))]


# S11-T16
async def test_stored_returns_the_cached_judgments_without_calling(classifier: Any) -> None:
    store = Store()
    cached = StanceResult(label=StanceLabel.SUPPORTS, flags=(), confidence=0.7, evidence=Span(0, 5))
    store.stance_judgments.rows[(FOR[0], key(classifier))] = cached

    stored = await classify(store, classifier).stored(OTHER_SPELLING, [FOR[0], AGAINST[0]])

    assert stored == {FOR[0]: cached}
    assert classifier.calls == []
    assert store.llm_usage.rows == []


class InFlight:
    """A classifier that counts its calls in flight: each one holds its slot for a few turns of
    the event loop, so the calls of every run start before any ends."""

    engine, engine_version, prompt_version = "test", "inflight@1", "none@1"

    def __init__(self) -> None:
        self.now = 0
        self.most = 0

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        self.now += 1
        self.most = max(self.most, self.now)
        for _ in range(5):
            await asyncio.sleep(0)
        self.now -= 1
        result = StanceResult(
            label=StanceLabel.SUPPORTS, flags=(), confidence=0.9, evidence=Span(0, 4)
        )
        return StanceOutcome(result=result, error=None, usage=LlmUsage(cost_eur=COST, attempts=1))

    async def aclose(self) -> None:
        return None


# R07 (review M-10): the semaphore was made in run(), so ten streams made fifty calls at once.
async def test_calls_in_flight_never_exceed_the_limit_across_streams() -> None:
    counted = InFlight()
    uow_factory: Any = Store()
    classify_stance = ClassifyStance(
        uow_factory, counted, monthly_budget_eur=10.0, clock=lambda: NOW, concurrency=2
    )
    hypotheses = [f"L'orateur veut la mesure numéro {n}" for n in range(3)]

    await asyncio.gather(*(classify_stance.run(text, [FOR, AGAINST, OFF]) for text in hypotheses))

    assert counted.most == 2


class Blocking:
    """A classifier whose call goes out, then waits for ``release``: a stream closed meanwhile
    cancels the run while the call is in flight, already paid for."""

    engine, engine_version, prompt_version = "test", "blocking@1", "none@1"

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        self.started.set()
        await self.release.wait()
        result = StanceResult(
            label=StanceLabel.SUPPORTS, flags=(), confidence=0.9, evidence=Span(0, 4)
        )
        return StanceOutcome(result=result, error=None, usage=PAID)

    async def aclose(self) -> None:
        return None


# R07 (review M-09): a call cancelled by a disconnection never reached record(): paid, not counted.
async def test_a_cancelled_call_is_recorded() -> None:
    store, blocking = Store(), Blocking()
    uow_factory: Any = store
    classify_stance = ClassifyStance(
        uow_factory, blocking, monthly_budget_eur=10.0, clock=lambda: NOW, concurrency=1
    )
    running = asyncio.create_task(classify_stance.run(HYPOTHESIS, [FOR, AGAINST]))
    await blocking.started.wait()

    running.cancel()
    for _ in range(5):
        await asyncio.sleep(0)  # the cancellation reaches the call in flight
    blocking.release.set()  # its answer comes back
    with pytest.raises(asyncio.CancelledError):
        await running

    assert [row.usage for row in store.llm_usage.rows] == [PAID]  # AGAINST was never sent
    assert list(store.stance_judgments.rows) == [(FOR[0], key(Blocking()))]
