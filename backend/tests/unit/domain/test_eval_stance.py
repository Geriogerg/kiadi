# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stance evaluation: configs, cases, metrics, leaderboard (roadmap S10, ADR-0017)."""

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from paroles.domain.enums import SourceKind, StanceLabel
from paroles.domain.eval_set import EvalSetError, Flag, Hypothesis, JudgedItem, Label, Relevance
from paroles.domain.eval_stance import Classifier, StanceCase, StanceConfig, cases_from_split
from paroles.domain.stance import NLI_MARGIN, NLI_OFF_TOPIC_AT, StanceInput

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

    assert len({case.case_id for case in cases}) == 30
    assert {case.gold for case in cases} == set(StanceLabel)
