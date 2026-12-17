# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance evaluation (roadmap S10, docs/07-evaluation.md §7.2–7.4, ADR-0017).

A config names one classifier: the majority baseline, the NLI baseline or a Mistral model, with
the options of that classifier only. A run classifies the relevant passages of a split (or the
synthetic smoke cases) and measures the labels against the gold ones.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)

from paroles.domain.enums import StanceFlag, StanceLabel
from paroles.domain.errors import InvariantViolationError
from paroles.domain.eval_retrieval import ConfigName
from paroles.domain.eval_set import EvalSetError, Flag, Hypothesis, HypothesisId, JudgedItem, Text
from paroles.domain.ir_metrics import bootstrap_groups, percentile
from paroles.domain.stance import (
    NLI_MARGIN,
    NLI_OFF_TOPIC_AT,
    StanceInput,
    StanceOutcome,
    check_pinned_model,
    shown_label,
)
from paroles.domain.stance_metrics import (
    Pair,
    accuracy,
    class_score,
    critical_flip_rate,
    expected_calibration_error,
    flag_detection,
    macro_f1,
)

CaseId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]

Probability = Annotated[float, Field(ge=0, le=1)]


class Classifier(StrEnum):
    MAJORITY = "majority"
    NLI = "nli"
    MISTRAL = "mistral"


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Prices(_Record):
    """Euros per million tokens, as the provider bills them."""

    input_eur_per_mtok: float = Field(gt=0)
    output_eur_per_mtok: float = Field(gt=0)


# The options each classifier takes; any other classifier's option is refused.
_OPTIONS = {
    Classifier.MAJORITY: {"majority_label"},
    Classifier.NLI: {"off_topic_at", "margin"},
    Classifier.MISTRAL: {"model", "prices", "examples", "reasoning_effort"},
}


class StanceConfig(_Record):
    """One classifier to evaluate, read from ``evals/configs/stance/<name>.yaml``.

    - majority: ``majority_label``, the most frequent gold label of the dev split.
    - nli: the thresholds of :func:`paroles.domain.stance.nli_label`.
    - mistral: a dated ``model`` (never an alias), its ``prices``, few-shot ``examples`` or
      zero-shot, and the ``reasoning_effort`` the model accepts.

    ``min_confidence`` shows a strong label below it as ``nuanced`` (off by default; set from
    the dev split at S08b). ``passages_per_search`` turns the cost of a passage into the cost of
    a search. ``concurrency`` bounds the calls in flight.
    """

    name: ConfigName
    classifier: Classifier
    majority_label: StanceLabel | None = None
    off_topic_at: Probability = NLI_OFF_TOPIC_AT
    margin: Probability = NLI_MARGIN
    model: Annotated[str, AfterValidator(check_pinned_model)] | None = None
    prices: Prices | None = None
    examples: bool = True
    reasoning_effort: Literal["none", "low", "medium"] = "none"
    min_confidence: Probability | None = None
    passages_per_search: int = Field(default=20, ge=1)
    concurrency: int = Field(default=4, ge=1)
    resamples: int = Field(default=1000, ge=1)
    seed: int = 42

    def _foreign_options(self) -> set[str]:
        return set().union(*_OPTIONS.values()) - _OPTIONS[self.classifier]

    @model_validator(mode="after")
    def _options_fit_the_classifier(self) -> Self:
        if foreign := sorted(self._foreign_options() & self.model_fields_set):
            raise ValueError(f"not an option of {self.classifier}: {', '.join(foreign)}")
        if self.classifier is Classifier.MAJORITY and self.majority_label is None:
            raise ValueError("the majority baseline needs its majority_label")
        if self.classifier is Classifier.MISTRAL and (self.model is None or self.prices is None):
            raise ValueError("a mistral config needs a dated model and its prices")
        return self

    @model_serializer(mode="wrap")
    def _own_options_only(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # A stored result holds the options of its own classifier only: what another
        # classifier's defaults become later (the NLI thresholds, set at S08b) cannot make it
        # unreadable.
        stored: dict[str, Any] = handler(self)
        foreign = self._foreign_options()
        return {name: value for name, value in stored.items() if name not in foreign}


class StanceCase(_Record):
    """A passage, the hypothesis it is judged against, and its gold label and flags.

    The lines of the smoke set (``tests/fixtures/stance/smoke.jsonl``) have this form; the items
    of a split become cases through :func:`cases_from_split`.
    """

    case_id: CaseId
    hypothesis_id: HypothesisId
    hypothesis: Text
    passage: Text
    context_before: tuple[str, ...] = ()
    context_after: tuple[str, ...] = ()
    gold: StanceLabel
    gold_flags: tuple[Flag, ...] = ()

    @field_validator("gold_flags")
    @classmethod
    def _sorted_flags(cls, flags: tuple[Flag, ...]) -> tuple[Flag, ...]:
        return tuple(sorted(set(flags)))

    @property
    def input(self) -> StanceInput:
        """What the classifier reads."""
        return StanceInput(
            text=self.passage, context_before=self.context_before, context_after=self.context_after
        )


def cases_from_split(
    items: Iterable[JudgedItem], hypotheses: Iterable[Hypothesis]
) -> list[StanceCase]:
    """One case per item, in order. An off-subject item (relevance 0) is gold ``off_topic``:
    the classifier sees every retrieved passage, relevant or not.

    Raises:
        EvalSetError: Naming the items without a gold label and the unknown hypotheses.
    """
    texts = {hypothesis.id: hypothesis.text for hypothesis in hypotheses}
    cases: list[StanceCase] = []
    problems: list[str] = []
    for item in items:
        if item.gold is None:
            problems.append(f"{item.item_id}: no gold label")
            continue
        if item.hypothesis_id not in texts:
            problems.append(f"{item.item_id}: unknown hypothesis {item.hypothesis_id}")
            continue
        stance = item.gold.stance
        cases.append(
            StanceCase(
                case_id=item.item_id,
                hypothesis_id=item.hypothesis_id,
                hypothesis=texts[item.hypothesis_id],
                passage=item.text,
                context_before=item.context_before,
                context_after=item.context_after,
                gold=StanceLabel.OFF_TOPIC if stance is None else StanceLabel(stance),
                gold_flags=item.gold.flags,
            )
        )
    if problems:
        raise EvalSetError("; ".join(problems))
    return cases


class Measure(_Record):
    """A figure, its 95 % bootstrap interval over hypotheses, and the resamples left out
    because the figure was undefined in them."""

    value: float
    low: float
    high: float
    undefined: int = 0


class CaseResult(_Record):
    """What the classifier said of one case. ``label`` is its answer, ``shown`` the label
    shown after the confidence floor (the one measured); both are None after an error."""

    case_id: CaseId
    hypothesis_id: HypothesisId
    gold: StanceLabel
    gold_flags: tuple[Flag, ...] = ()
    label: StanceLabel | None
    shown: StanceLabel | None
    flags: tuple[StanceFlag, ...] = ()
    confidence: float | None = None
    evidence: tuple[int, int] | None = None
    error: str | None = None
    cost_eur: float
    latency_ms: float
    attempts: int


ERROR_COLUMN = "error"


class ClassResult(_Record):
    support: int
    precision: float | None
    recall: float | None
    f1: float | None


class FlagResult(_Record):
    """The cases carrying a gold flag, the accuracy of their labels, and how well the classifier
    raises the flag itself (none for ``needs_context``, an annotation flag only)."""

    cases: int
    label_accuracy: float | None
    precision: float | None = None
    recall: float | None = None


class StanceMetrics(_Record):
    cases: int
    hypotheses: int
    errors: int
    metrics: dict[str, Measure]
    per_class: dict[StanceLabel, ClassResult]
    # Rows: the gold label; columns: the label shown, or "error" for a case without one.
    confusion: dict[StanceLabel, dict[str, int]]
    flags: dict[Flag, FlagResult]
    cost_eur: float
    cost_per_search_eur: float
    latency_ms: dict[str, Measure]
    per_case: tuple[CaseResult, ...]


def _pairs(results: Sequence[CaseResult]) -> list[Pair]:
    return [(result.gold, result.shown) for result in results]


def _confusion(results: Sequence[CaseResult]) -> dict[StanceLabel, dict[str, int]]:
    columns = [*(str(label) for label in StanceLabel), ERROR_COLUMN]
    matrix = {label: dict.fromkeys(columns, 0) for label in StanceLabel}
    for result in results:
        matrix[result.gold][ERROR_COLUMN if result.shown is None else str(result.shown)] += 1
    return matrix


def _ece(results: Sequence[CaseResult]) -> float | None:
    return expected_calibration_error(
        [
            (result.confidence, result.label is result.gold)
            for result in results
            if result.label is not None and result.confidence is not None
        ]
    )


# The headline figures, each a statistic of the case results; an undefined one is left out.
_FIGURES: dict[str, Callable[[Sequence[CaseResult]], float | None]] = {
    "macro_f1": lambda results: macro_f1(_pairs(results)),
    "critical_flip_rate": lambda results: critical_flip_rate(_pairs(results)),
    "precision_supports": lambda results: (
        class_score(_pairs(results), StanceLabel.SUPPORTS).precision
    ),
    "precision_contradicts": lambda results: (
        class_score(_pairs(results), StanceLabel.CONTRADICTS).precision
    ),
    "f1_off_topic": lambda results: class_score(_pairs(results), StanceLabel.OFF_TOPIC).f1,
    "accuracy": lambda results: accuracy(_pairs(results)),
    "ece": _ece,
}


def _case_result(case: StanceCase, outcome: StanceOutcome, config: StanceConfig) -> CaseResult:
    result = outcome.result
    evidence = None if result is None else result.evidence
    return CaseResult(
        case_id=case.case_id,
        hypothesis_id=case.hypothesis_id,
        gold=case.gold,
        gold_flags=case.gold_flags,
        label=None if result is None else result.label,
        shown=None if result is None else shown_label(result, config.min_confidence),
        flags=() if result is None else result.flags,
        confidence=None if result is None else result.confidence,
        evidence=None if evidence is None else (evidence.start, evidence.end),
        error=outcome.error,
        cost_eur=outcome.usage.cost_eur,
        latency_ms=outcome.usage.latency_s * 1000,
        attempts=outcome.usage.attempts,
    )


def _flags(results: Sequence[CaseResult]) -> dict[Flag, FlagResult]:
    raised = {Flag(flag) for result in results for flag in result.flags}
    expected = {flag for result in results for flag in result.gold_flags}
    detectable = {Flag(flag) for flag in StanceFlag}
    rows = [
        ({str(f) for f in result.gold_flags}, {str(f) for f in result.flags}) for result in results
    ]
    report: dict[Flag, FlagResult] = {}
    for flag in sorted(raised | expected):
        carrying = [result for result in results if flag in result.gold_flags]
        precision, recall = flag_detection(rows, flag) if flag in detectable else (None, None)
        report[flag] = FlagResult(
            cases=len(carrying),
            label_accuracy=accuracy(_pairs(carrying)),
            precision=precision,
            recall=recall,
        )
    return report


def measure_stance(
    config: StanceConfig, cases: Sequence[StanceCase], outcomes: Mapping[str, StanceOutcome]
) -> StanceMetrics:
    """Measure the outcomes of ``cases`` (by case ID) against their gold labels.

    Figures use the labels as shown (after ``min_confidence``); calibration uses the
    classifier's own label and confidence. Intervals resample whole hypotheses.

    Raises:
        InvariantViolationError: If a case has no outcome.
    """
    if missing := [case.case_id for case in cases if case.case_id not in outcomes]:
        raise InvariantViolationError(f"no outcome for {', '.join(missing)}")
    results = [_case_result(case, outcomes[case.case_id], config) for case in cases]
    grouped: dict[str, list[CaseResult]] = {}
    for result in results:
        grouped.setdefault(result.hypothesis_id, []).append(result)
    groups = list(grouped.values())

    def measure(statistic: Callable[[Sequence[CaseResult]], float | None]) -> Measure | None:
        estimate = bootstrap_groups(groups, statistic, resamples=config.resamples, seed=config.seed)
        if estimate is None:
            return None
        return Measure(
            value=estimate.value,
            low=estimate.low,
            high=estimate.high,
            undefined=estimate.undefined,
        )

    def latency(q: float) -> Callable[[Sequence[CaseResult]], float | None]:
        return lambda sample: percentile([r.latency_ms for r in sample], q) if sample else None

    figures = {name: measure(statistic) for name, statistic in _FIGURES.items()}
    latencies = {f"p{q}": measure(latency(q)) for q in (50, 95)}
    cost = sum(result.cost_eur for result in results)
    pairs = _pairs(results)
    return StanceMetrics(
        cases=len(results),
        hypotheses=len(groups),
        errors=sum(result.label is None for result in results),
        metrics={name: value for name, value in figures.items() if value is not None},
        per_class={
            label: ClassResult(**asdict(class_score(pairs, label))) for label in StanceLabel
        },
        confusion=_confusion(results),
        flags=_flags(results),
        cost_eur=cost,
        cost_per_search_eur=cost / len(results) * config.passages_per_search if results else 0.0,
        latency_ms={name: value for name, value in latencies.items() if value is not None},
        per_case=tuple(results),
    )


class StanceEvalResult(_Record):
    """One run, as written to ``evals/results/<date>_<revision>_<dataset>-<split>_<config>.json``.

    ``systems`` holds the engine, the exact model and the prompt version that ran.
    """

    task: Literal["stance"] = "stance"
    config: StanceConfig
    dataset: str
    split: Literal["dev", "test"]
    split_sha256: str
    git_revision: str
    run_at: AwareDatetime
    systems: dict[str, str]
    report: StanceMetrics


class Bound(_Record):
    """The bounds a figure must stay within (``evals/thresholds.yaml``)."""

    min: float | None = None
    max: float | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> Self:
        if self.min is None and self.max is None:
            raise ValueError("a bound needs a min, a max or both")
        return self


def check_thresholds(report: StanceMetrics, bounds: Mapping[str, Bound]) -> list[str]:
    """One message per figure out of its bounds or that could not be computed; none if all hold."""
    return check_bounds(report.metrics, bounds)


def describe_bounds(bounds: Mapping[str, Bound]) -> str:
    """The bounds in words: ``micro_f1 at least 0.75, ece at most 0.1``."""
    return ", ".join(
        f"{name} "
        + " and ".join(
            part
            for part in (
                None if bound.min is None else f"at least {bound.min}",
                None if bound.max is None else f"at most {bound.max}",
            )
            if part
        )
        for name, bound in bounds.items()
    )


def check_bounds(metrics: Mapping[str, Measure], bounds: Mapping[str, Bound]) -> list[str]:
    """As :func:`check_thresholds`, for the figures of any task."""
    failures: list[str] = []
    for name, bound in bounds.items():
        measure = metrics.get(name)
        if measure is None:
            failures.append(f"{name} could not be computed")
        elif bound.min is not None and measure.value < bound.min:
            failures.append(f"{name} = {measure.value:.3f}, under its minimum {bound.min}")
        elif bound.max is not None and measure.value > bound.max:
            failures.append(f"{name} = {measure.value:.3f}, over its maximum {bound.max}")
    return failures
