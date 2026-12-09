# SPDX-License-Identifier: AGPL-3.0-or-later
"""The evaluation of themes (roadmap S14): figures, sample and split. Synthetic text only."""

from uuid import UUID

import pytest
from pydantic import ValidationError

from paroles.domain.eval_set import EvalSetError
from paroles.domain.eval_topics import (
    PoolPassage,
    TopicItem,
    TopicsConfig,
    check_gold,
    draw_sample,
    measure_topics,
    split_halves,
)


def _id(number: int) -> UUID:
    return UUID(int=number)


def _item(number: int, *topics: str) -> TopicItem:
    return TopicItem(passage_id=_id(number), text=f"Passage {number}.", topics=topics)


CONFIG = TopicsConfig(name="centroid", embedder="qwen3-embedding-0.6b", threshold=0.5)
GOLD = [_item(1, "a", "b"), _item(2, "a"), _item(3), _item(4, "c")]
PREDICTED = {_id(1): {"a"}, _id(2): {"a", "c"}, _id(3): set(), _id(4): set()}


def test_micro_f1_counts_every_label_decision() -> None:
    report = measure_topics(CONFIG, GOLD, PREDICTED)

    # a: found twice. c: one wrong (passage 2), one missed (passage 4). b: missed (passage 1).
    assert (report.true_positives, report.false_positives, report.false_negatives) == (2, 1, 2)
    assert report.metrics["micro_precision"].value == pytest.approx(2 / 3)
    assert report.metrics["micro_recall"].value == pytest.approx(2 / 4)
    assert report.metrics["micro_f1"].value == pytest.approx(4 / 7)
    assert report.passages == len(GOLD)
    low, high = report.metrics["micro_f1"].low, report.metrics["micro_f1"].high
    assert 0 <= low <= 4 / 7 <= high <= 1  # bootstrap over passages


def test_macro_f1_averages_topics_with_support() -> None:
    report = measure_topics(CONFIG, GOLD, PREDICTED | {_id(3): {"d"}})

    by_topic = {figures.slug: figures for figures in report.per_topic}
    assert (by_topic["a"].support, by_topic["a"].f1) == (2, 1.0)
    assert (by_topic["b"].support, by_topic["b"].precision, by_topic["b"].recall) == (1, None, 0.0)
    assert (by_topic["c"].support, by_topic["c"].f1) == (1, 0.0)
    # d was predicted once and is in no gold label: it counts in micro, not in macro.
    assert (by_topic["d"].support, by_topic["d"].predicted, by_topic["d"].f1) == (0, 1, None)
    assert report.metrics["macro_f1"].value == pytest.approx((1.0 + 0.0 + 0.0) / 3)
    assert report.false_positives == 2


def test_a_passage_without_topic_on_both_sides_counts_nothing() -> None:
    nothing = measure_topics(CONFIG, [_item(1), _item(2)], {_id(1): set(), _id(2): set()})

    # No decision to count: the figures are undefined, never 0 or 1.
    assert nothing.metrics == {}
    assert (nothing.without_gold_topic, nothing.without_predicted_topic) == (2, 2)
    report = measure_topics(CONFIG, GOLD, PREDICTED)
    assert (report.without_gold_topic, report.without_predicted_topic) == (1, 2)
    with pytest.raises(EvalSetError, match="no prediction"):
        measure_topics(CONFIG, GOLD, {_id(1): {"a"}})


def test_topics_config_is_validated() -> None:
    arbitrated = TopicsConfig(
        name="centroid-arbiter", embedder="bge-m3", threshold=0.5, arbiter=True, margin=0.05
    )

    assert (CONFIG.arbiter, CONFIG.margin) == (False, 0.0)
    assert arbitrated.margin == 0.05
    for wrong in (
        {"threshold": 1.5},
        {"arbiter": True},  # an arbiter works within a margin
        {"margin": 0.05},  # and a margin without an arbiter decides nothing
        {"name": "Centroid!"},
        {"seuil": 0.5},
    ):
        with pytest.raises(ValidationError):
            TopicsConfig.model_validate(CONFIG.model_dump() | wrong)


def test_the_sample_is_spread_over_persons_and_reproducible() -> None:
    person_a, person_b, person_c = _id(1001), _id(1002), _id(1003)
    pool = (
        [PoolPassage(passage_id=_id(n), person_id=person_a, text=f"A{n}") for n in range(1, 61)]
        + [PoolPassage(passage_id=_id(n), person_id=person_b, text=f"B{n}") for n in range(61, 71)]
        + [PoolPassage(passage_id=_id(n), person_id=person_c, text=f"C{n}") for n in range(71, 74)]
    )
    excluded = {_id(71)}

    sample = draw_sample(pool, size=20, seed=1, exclude=excluded)

    ids = [item.passage_id for item in sample]
    by_person = {
        person: sum(1 for item in pool if item.passage_id in ids and item.person_id == person)
        for person in (person_a, person_b, person_c)
    }
    assert len(ids) == len(set(ids)) == 20
    assert not set(ids) & excluded
    # Each person in turn: the one with 60 passages does not fill the sample, and the one with
    # two passages left gives both.
    assert by_person == {person_a: 9, person_b: 9, person_c: 2}
    assert sample == draw_sample(list(reversed(pool)), size=20, seed=1, exclude=excluded)
    assert sample != draw_sample(pool, size=20, seed=2, exclude=excluded)
    assert len(draw_sample(pool, size=500, seed=1)) == len(pool)  # never more than there is


def test_dev_and_test_halves_are_stable_and_disjoint() -> None:
    items = [_item(n, "a") for n in range(1, 12)]

    dev, test = split_halves(items)

    assert len(test) == 5  # the smaller half when the count is odd: more to tune with
    assert len(dev) == 6
    assert {item.passage_id for item in dev} | {item.passage_id for item in test} == {
        item.passage_id for item in items
    }
    assert not {item.passage_id for item in dev} & {item.passage_id for item in test}
    # A passage falls on the same side whatever the order of the file.
    assert split_halves(list(reversed(items))) == (dev, test)


def test_gold_labels_must_be_themes_of_the_taxonomy() -> None:
    check_gold(GOLD, {"a", "b", "c"})

    with pytest.raises(EvalSetError, match="c"):
        check_gold(GOLD, {"a", "b"})
    with pytest.raises(EvalSetError, match="twice"):
        check_gold([*GOLD, _item(1, "a")], {"a", "b", "c"})
