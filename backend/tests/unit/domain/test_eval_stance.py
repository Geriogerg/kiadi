# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance evaluation: configs, cases, metrics, leaderboard (roadmap S10, ADR-0017)."""

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from paroles.domain.enums import SourceKind, StanceFlag, StanceLabel
from paroles.domain.errors import InvariantViolationError
from paroles.domain.eval_set import EvalSetError, Flag, Hypothesis, JudgedItem, Label, Relevance
from paroles.domain.eval_stance import (
    Bound,
    Classifier,
    StanceCase,
    StanceConfig,
    cases_from_split,
    check_thresholds,
    measure_stance,
)
from paroles.domain.stance import (
    NLI_MARGIN,
    NLI_OFF_TOPIC_AT,
    LlmUsage,
    Span,
    StanceInput,
    StanceOutcome,
    StanceResult,
)

SMOKE = Path(__file__).parents[2] / "fixtures/stance/smoke.jsonl"

PRICES = {"input_eur_per_mtok": 0.17, "output_eur_per_mtok": 0.66}
SMALL = {"classifier": "mistral", "model": "mistral-small-2603", "prices": PRICES}


# S10-T33
def test_a_config_holds_its_classifier_and_the_options_of_that_classifier_only() -> None:
    mistral = StanceConfig(name="mistral-small", **SMALL)
    majority = StanceConfig(name="majority", classifier="majority", majority_label="nuanced")
    nli = StanceConfig(name="nli", classifier="nli")

    assert mistral.classifier is Classifier.MISTRAL
    assert (mistral.examples, mistral.reasoning_effort, mistral.min_confidence) == (
        True,
        "none",
        None,
    )
    assert mistral.prices is not None
    assert mistral.prices.output_eur_per_mtok == 0.66
    assert majority.majority_label is StanceLabel.NUANCED
    assert (nli.off_topic_at, nli.margin) == (NLI_OFF_TOPIC_AT, NLI_MARGIN)
    assert (nli.passages_per_search, nli.resamples, nli.seed) == (20, 1000, 42)


@pytest.mark.parametrize(
    "bad",
    [
        {**SMALL, "model": "mistral-small-latest"},
        {**SMALL, "model": "mistral-small"},
        {"classifier": "mistral", "model": "mistral-small-2603"},
        {"classifier": "mistral", "prices": PRICES},
        {**SMALL, "prices": {"input_eur_per_mtok": 0, "output_eur_per_mtok": 0.66}},
        {**SMALL, "min_confidence": 1.5},
        {**SMALL, "majority_label": "nuanced"},
        {**SMALL, "margin": 0.1},
        {**SMALL, "off_topic_at": NLI_OFF_TOPIC_AT},  # given at all, even at its default
        {"classifier": "nli", "examples": True},
        {"classifier": "majority"},
        {"classifier": "majority", "majority_label": "nuanced", "examples": False},
        {"classifier": "nli", "model": "mistral-small-2603"},
        {"classifier": "nli", "reasoning_effort": "low"},
        {"classifier": "nli", "unknown": 1},
        {"classifier": "llama"},
    ],
)
def test_a_config_refuses_an_alias_a_missing_price_or_another_classifier_option(
    bad: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        StanceConfig(name="bad", **bad)


# S10-T75 (final review): a result file held every option, those of the other classifiers at
# their defaults; changing such a default (the NLI thresholds at S08b) made every stored result
# of the other classifiers unreadable, and with them the leaderboard.
@pytest.mark.parametrize(
    ("config", "foreign"),
    [
        (SMALL, {"majority_label", "off_topic_at", "margin"}),
        (
            {"classifier": "nli"},
            {"majority_label", "model", "prices", "examples", "reasoning_effort"},
        ),
        (
            {"classifier": "majority", "majority_label": "off_topic"},
            {"off_topic_at", "margin", "model", "prices", "examples", "reasoning_effort"},
        ),
    ],
)
def test_a_config_is_stored_with_the_options_of_its_own_classifier_only(
    config: dict[str, Any], foreign: set[str]
) -> None:
    stance = StanceConfig(name="stored", **config)

    stored = stance.model_dump(mode="json")

    assert foreign.isdisjoint(stored)
    assert StanceConfig.model_validate(stored) == stance


HYPOTHESIS = Hypothesis(
    id="v1-001",
    person_qid="Q1",
    text="L'orateur veut replanter la forêt.",
    sensitive=False,
    expected_in_corpus=True,
    phrasing="affirmative",
)


def item(number: int, gold: Label | None, hypothesis: str = "v1-001") -> JudgedItem:
    return JudgedItem(
        item_id=f"i-{number:012x}",
        hypothesis_id=hypothesis,
        person_qid="Q1",
        passage_id=UUID(int=number),
        statement_id=UUID(int=1000 + number),
        segmenter_version="s@1",
        text=f"Passage synthétique {number}.",
        context_before=("Le président : La parole est à l'orateur.",),
        source_url="https://exemple.example/1",
        source_kind=SourceKind.PARLIAMENT_RECORD,
        gold=gold,
    )


# S10-T34
def test_cases_are_the_gold_items_of_a_split_and_an_off_subject_item_is_off_topic() -> None:
    items = [
        item(1, Label(relevance=Relevance.DIRECT, stance="supports", flags=("conditional",))),
        item(2, Label(relevance=Relevance.OFF_SUBJECT)),
        item(3, Label(relevance=Relevance.PERIPHERAL, stance="off_topic")),
    ]

    cases = cases_from_split(items, [HYPOTHESIS])

    assert [(c.case_id, c.gold, c.gold_flags) for c in cases] == [
        ("i-000000000001", StanceLabel.SUPPORTS, (Flag.CONDITIONAL,)),
        ("i-000000000002", StanceLabel.OFF_TOPIC, ()),
        ("i-000000000003", StanceLabel.OFF_TOPIC, ()),
    ]
    assert cases[0].hypothesis == HYPOTHESIS.text
    assert cases[0].hypothesis_id == "v1-001"
    assert cases[0].input == StanceInput(
        text="Passage synthétique 1.",
        context_before=("Le président : La parole est à l'orateur.",),
    )


def test_cases_refuse_an_item_without_gold_or_of_an_unknown_hypothesis() -> None:
    with pytest.raises(EvalSetError, match="i-000000000001"):
        cases_from_split([item(1, None)], [HYPOTHESIS])
    with pytest.raises(EvalSetError, match="v1-404"):
        cases_from_split([item(2, Label(relevance=Relevance.OFF_SUBJECT), "v1-404")], [HYPOTHESIS])


def test_the_smoke_set_holds_valid_cases() -> None:
    lines = SMOKE.read_text(encoding="utf-8").splitlines()

    cases = [StanceCase.model_validate_json(line) for line in lines]

    assert len({case.case_id for case in cases}) == len(cases) == 32  # 30, then 2 injections (R03)
    assert {case.gold for case in cases} == set(StanceLabel)


def case(number: int, hypothesis: str, gold: str, flags: tuple[str, ...] = ()) -> StanceCase:
    return StanceCase.model_validate(
        {
            "case_id": f"c{number}",
            "hypothesis_id": hypothesis,
            "hypothesis": f"Hypothèse {hypothesis}",
            "passage": f"Passage synthétique numéro {number}.",
            "gold": gold,
            "gold_flags": flags,
        }
    )


def labelled(
    label: StanceLabel, confidence: float, cost: float, seconds: float, *flags: StanceFlag
) -> StanceOutcome:
    evidence = None if label is StanceLabel.OFF_TOPIC else Span(0, 7)
    return StanceOutcome(
        result=StanceResult(label=label, flags=flags, confidence=confidence, evidence=evidence),
        error=None,
        usage=LlmUsage(cost_eur=cost, latency_s=seconds, attempts=1),
    )


CASES = [
    case(1, "h1", "supports", ("conditional",)),
    case(2, "h1", "contradicts"),
    case(3, "h2", "nuanced", ("needs_context",)),
    case(4, "h2", "off_topic"),
]
OUTCOMES = {
    "c1": labelled(StanceLabel.SUPPORTS, 0.9, 0.002, 0.5, StanceFlag.CONDITIONAL),
    "c2": labelled(StanceLabel.SUPPORTS, 0.55, 0.002, 1.5),
    "c3": StanceOutcome(
        result=None, error="unreachable", usage=LlmUsage(cost_eur=0.001, latency_s=2.0)
    ),
    "c4": labelled(StanceLabel.OFF_TOPIC, 0.95, 0.001, 0.25),
}


# S10-T40
def test_a_report_measures_the_labels_errors_flags_cost_and_latency() -> None:
    config = StanceConfig(name="m", classifier="majority", majority_label="nuanced", resamples=200)

    report = measure_stance(config, CASES, OUTCOMES)

    m = report.metrics
    assert (report.cases, report.hypotheses, report.errors) == (4, 2, 1)
    assert m["macro_f1"].value == pytest.approx(2 / 9)  # supports 2/3, contradicts 0, nuanced 0
    assert m["critical_flip_rate"].value == pytest.approx(1 / 2)
    assert m["precision_supports"].value == pytest.approx(1 / 2)
    assert "precision_contradicts" not in m  # never predicted: undefined, not 0
    assert m["f1_off_topic"].value == pytest.approx(1.0)
    assert m["ece"].value == pytest.approx(2 / 3 * 0.075 + 1 / 3 * 0.55)
    assert all(v.low <= v.value <= v.high for v in m.values())
    assert report.per_class[StanceLabel.SUPPORTS].support == 1
    assert report.flags[Flag.CONDITIONAL].model_dump() == {
        "cases": 1,
        "label_accuracy": 1.0,
        "precision": 1.0,
        "recall": 1.0,
    }
    needs_context = report.flags[Flag.NEEDS_CONTEXT]
    assert (needs_context.cases, needs_context.label_accuracy) == (1, 0.0)
    assert (needs_context.precision, needs_context.recall) == (None, None)  # gold only
    assert report.cost_eur == pytest.approx(0.006)
    assert report.cost_per_search_eur == pytest.approx(0.006 / 4 * 20)
    assert report.latency_ms["p50"].value == pytest.approx(1000)
    assert [(c.case_id, c.label, c.shown, c.error) for c in report.per_case] == [
        ("c1", StanceLabel.SUPPORTS, StanceLabel.SUPPORTS, None),
        ("c2", StanceLabel.SUPPORTS, StanceLabel.SUPPORTS, None),
        ("c3", None, None, "unreachable"),
        ("c4", StanceLabel.OFF_TOPIC, StanceLabel.OFF_TOPIC, None),
    ]


# S10-T69 (evaluation review): the confusion matrix the roadmap asks for.
def test_a_report_crosses_gold_and_shown_labels_with_errors_in_their_own_column() -> None:
    config = StanceConfig(name="m", classifier="majority", majority_label="nuanced", resamples=10)

    report = measure_stance(config, CASES, OUTCOMES)

    zero = dict.fromkeys(["supports", "contradicts", "nuanced", "off_topic", "error"], 0)
    assert report.confusion == {
        StanceLabel.SUPPORTS: zero | {"supports": 1},
        StanceLabel.CONTRADICTS: zero | {"supports": 1},
        StanceLabel.NUANCED: zero | {"error": 1},
        StanceLabel.OFF_TOPIC: zero | {"off_topic": 1},
    }


def test_a_confidence_floor_measures_the_labels_as_they_would_be_shown() -> None:
    config = StanceConfig(
        name="m", classifier="majority", majority_label="nuanced", min_confidence=0.6
    )

    report = measure_stance(config, CASES, OUTCOMES)

    assert (report.per_case[1].label, report.per_case[1].shown) == (
        StanceLabel.SUPPORTS,
        StanceLabel.NUANCED,
    )
    assert report.metrics["critical_flip_rate"].value == 0.0
    assert report.metrics["macro_f1"].value == pytest.approx(1 / 3)


def test_a_report_refuses_a_case_without_an_outcome() -> None:
    config = StanceConfig(name="m", classifier="majority", majority_label="nuanced")

    with pytest.raises(InvariantViolationError, match="c4"):
        measure_stance(config, CASES, {k: v for k, v in OUTCOMES.items() if k != "c4"})


# S10-T41
def test_thresholds_name_every_figure_out_of_bounds_or_undefined() -> None:
    config = StanceConfig(name="m", classifier="majority", majority_label="nuanced", resamples=50)
    report = measure_stance(config, CASES, OUTCOMES)  # macro-F1 2/9, flip rate 1/2

    assert (
        check_thresholds(report, {"macro_f1": Bound(min=0.2), "critical_flip_rate": Bound(max=0.5)})
        == []
    )
    assert check_thresholds(
        report,
        {
            "macro_f1": Bound(min=0.7),
            "critical_flip_rate": Bound(max=0.03),
            "precision_contradicts": Bound(min=0.5),
        },
    ) == [
        "macro_f1 = 0.222, under its minimum 0.7",
        "critical_flip_rate = 0.500, over its maximum 0.03",
        "precision_contradicts could not be computed",
    ]
    with pytest.raises(ValidationError):
        Bound()
