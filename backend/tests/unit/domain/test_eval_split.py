# SPDX-License-Identifier: AGPL-3.0-or-later
"""The dev/test split of the evaluation set (roadmap S08, docs/07-evaluation.md §7.1)."""

import random
from collections import Counter
from uuid import UUID

import pytest

from paroles.domain.enums import SourceKind
from paroles.domain.eval_set import (
    Annotation,
    Hypothesis,
    JudgedItem,
    Label,
    Phrasing,
    Relevance,
    Stance,
)
from paroles.domain.eval_split import leaked_examples, split_by_hypothesis

STANCES = [Stance.SUPPORTS, Stance.CONTRADICTS, Stance.NUANCED, Stance.OFF_TOPIC]


def synthetic_set(seed: int = 7) -> tuple[list[Hypothesis], list[JudgedItem]]:
    """60 hypotheses, 3 to 12 gold items each; one in four sensitive, one in six out of corpus."""
    rng = random.Random(seed)  # noqa: S311 (a reproducible split, not a secret)
    hypotheses: list[Hypothesis] = []
    items: list[JudgedItem] = []
    for h in range(60):
        hypothesis = Hypothesis(
            id=f"v1-{h:03d}",
            person_qid=f"Q{h + 1}",
            text=f"hypothèse numéro {h}",
            sensitive=h % 4 == 0,
            expected_in_corpus=h % 6 != 0,
            phrasing=Phrasing.AFFIRMATIVE,
        )
        hypotheses.append(hypothesis)
        for _ in range(rng.randint(3, 12)):
            n = len(items)
            relevant = hypothesis.expected_in_corpus and rng.random() < 0.6
            gold = (
                Label(relevance=Relevance.DIRECT, stance=rng.choice(STANCES))
                if relevant
                else Label(relevance=Relevance.OFF_SUBJECT)
            )
            items.append(
                JudgedItem.model_validate(
                    {
                        "item_id": f"i-{n:012x}",
                        "hypothesis_id": hypothesis.id,
                        "person_qid": hypothesis.person_qid,
                        "passage_id": f"01938c3e-0000-7000-8000-{n:012x}",
                        "statement_id": f"01938c3e-0000-7000-8000-{n:012x}",
                        "segmenter_version": "sentences/1",
                        "text": "Un passage.",
                        "source_url": "https://example.org/seance",
                        "source_kind": "parliament_record" if n % 5 else "speech_text",
                        "annotations": [
                            gold.model_dump()
                            | {"annotator": "ann1", "annotated_at": "2026-12-07T10:00:00+00:00"}
                        ],
                        "gold": gold,
                    }
                )
            )
    return hypotheses, items


# 10
def test_split_groups_by_hypothesis_ratio_and_seed() -> None:
    hypotheses, items = synthetic_set()

    split = split_by_hypothesis(items, hypotheses, test_ratio=0.6, seed=42)

    dev_ids = {item.hypothesis_id for item in split.dev}
    test_ids = {item.hypothesis_id for item in split.test}
    assert not dev_ids & test_ids  # no hypothesis in both: no leakage
    assert set(split.dev_hypotheses) | set(split.test_hypotheses) == {h.id for h in hypotheses}
    assert not set(split.dev_hypotheses) & set(split.test_hypotheses)
    assert len(split.dev) + len(split.test) == len(items)
    assert len(split.test) / len(items) == pytest.approx(0.6, abs=0.03)
    assert split_by_hypothesis(items, hypotheses, test_ratio=0.6, seed=42) == split
    other = split_by_hypothesis(items, hypotheses, test_ratio=0.6, seed=43)
    assert other.test_hypotheses != split.test_hypotheses


# 11
def test_split_stratifies_labels_source_kind_and_sensitive() -> None:
    hypotheses, items = synthetic_set()
    by_id = {h.id: h for h in hypotheses}

    split = split_by_hypothesis(items, hypotheses, test_ratio=0.6, seed=42)

    def strata(chosen: list[JudgedItem]) -> Counter[tuple[str, str]]:
        return Counter(
            (
                str(item.gold.stance) if item.gold and item.gold.stance else "off_subject",
                str(item.source_kind),
            )
            for item in chosen
        )

    everything, test = strata(items), strata(list(split.test))
    for stratum, total in everything.items():
        assert test[stratum] / total == pytest.approx(0.6, abs=0.1), stratum
    for trait in ("sensitive", "expected_in_corpus"):
        in_test = sum(getattr(by_id[h], trait) for h in split.test_hypotheses)
        overall = sum(getattr(h, trait) for h in hypotheses)
        assert in_test / overall == pytest.approx(0.6, abs=0.1), trait


def test_split_refuses_items_without_gold_or_unknown_hypothesis() -> None:
    hypotheses, items = synthetic_set()

    unsettled = [items[0].model_copy(update={"gold": None}), *items[1:]]
    with pytest.raises(ValueError, match="no gold label"):
        split_by_hypothesis(unsettled, hypotheses, test_ratio=0.6, seed=42)
    with pytest.raises(ValueError, match="unknown hypothesis"):
        split_by_hypothesis(items, hypotheses[1:], test_ratio=0.6, seed=42)
    with pytest.raises(ValueError, match="test_ratio"):
        split_by_hypothesis(items, hypotheses, test_ratio=1.0, seed=42)


def test_split_refuses_a_gold_label_its_annotations_no_longer_give() -> None:
    hypotheses, items = synthetic_set()
    first = items[0].model_copy(
        update={
            "annotations": (
                Annotation.model_validate(
                    {
                        "annotator": "ann1",
                        "relevance": 2,
                        "stance": "supports",
                        "annotated_at": "2026-12-07T10:00:00+00:00",
                    }
                ),
                Annotation.model_validate(
                    {
                        "annotator": "ann2",
                        "relevance": 2,
                        "stance": "contradicts",
                        "annotated_at": "2026-12-07T10:00:00+00:00",
                    }
                ),
            ),
            "gold": Label(relevance=Relevance.DIRECT, stance=Stance.SUPPORTS),
        }
    )

    with pytest.raises(ValueError, match="paroles eval gold"):
        split_by_hypothesis([first, *items[1:]], hypotheses, test_ratio=0.6, seed=42)


def test_split_refuses_to_leave_a_side_without_items() -> None:
    hypotheses, items = synthetic_set()

    with pytest.raises(ValueError, match="no item"):
        split_by_hypothesis([], hypotheses, test_ratio=0.6, seed=42)
    only = [item for item in items if item.hypothesis_id == "v1-001"]
    with pytest.raises(ValueError, match="no item"):
        split_by_hypothesis(only, hypotheses, test_ratio=0.6, seed=42)


def said(item_id: str, statement: int, text: str) -> JudgedItem:
    return JudgedItem(
        item_id=item_id,
        hypothesis_id="v1-000",
        person_qid="Q1",
        passage_id=UUID(int=int(item_id[2:], 16)),
        statement_id=UUID(int=statement),
        segmenter_version="1",
        text=text,
        source_url="https://exemple.example/seance",
        source_kind=SourceKind.PARLIAMENT_RECORD,
    )


# R13: an example drawn from a dev passage must not come from a statement of the test split, or
# the classifier would have seen part of what it is measured on.
def test_prompt_examples_quoting_a_passage_of_a_test_statement_are_found() -> None:
    quoted = (
        "Les jardins partagés seront ouverts dans chaque quartier de la ville dès le printemps."
    )
    other = "Le budget des transports scolaires augmentera de quatre pour cent l'an prochain."
    short = "Nous verrons bien ce que le conseil votera demain matin."
    test = [said("i-000000000001", 1, "Un autre passage de la même intervention.")]
    items = [
        said("i-000000000002", 1, quoted),  # dev passage of a test statement
        said("i-000000000003", 2, other),  # dev passage of a statement out of the test split
        said("i-000000000004", 1, short),  # quoted on seven words only
        *test,
    ]
    examples = (
        f"Passage : « {quoted.upper()} »\nPassage : « {other} »\n"
        "Passage : « Nous verrons bien ce que le conseil décidera, sans doute. »"
    )

    assert leaked_examples(examples, items, test=test) == ("i-000000000002",)
    assert leaked_examples("", items, test=test) == ()
