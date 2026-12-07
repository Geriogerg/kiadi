# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retrieval metrics on hand-computed cases (roadmap S09, docs/07-evaluation.md §7.2)."""

import math
import statistics
from collections.abc import Callable, Sequence

import pytest

from paroles.domain.errors import InvariantViolationError
from paroles.domain.ir_metrics import (
    Estimate,
    bootstrap,
    bootstrap_groups,
    ndcg_at,
    percentile,
    precision_at,
    recall_at,
    reciprocal_rank,
)

# a, d and e relevant (grade 2, 1, 2); b judged off the subject; c never judged.
GRADES = {"a": 2, "b": 0, "d": 1, "e": 2}


# T1
def test_recall_at_k_counts_relevant_found_in_the_top_k() -> None:
    ranking = ["a", "b", "c", "d"]

    assert recall_at(ranking, GRADES, 2) == pytest.approx(1 / 3)
    assert recall_at(ranking, GRADES, 4) == pytest.approx(2 / 3)
    assert recall_at(ranking, GRADES, 50) == pytest.approx(2 / 3)


def test_recall_is_undefined_without_any_relevant_passage() -> None:
    with pytest.raises(InvariantViolationError, match="no relevant"):
        recall_at(["a"], {"a": 0}, 5)


# T2
def test_precision_at_k_divides_by_k_even_for_a_short_ranking() -> None:
    assert precision_at(["a", "b"], {"a": 2}, 5) == pytest.approx(0.2)
    assert precision_at(["a", "b", "d"], GRADES, 2) == pytest.approx(0.5)


# T3
def test_ndcg_at_k_matches_a_hand_computed_case() -> None:
    grades = {"a": 2, "b": 0, "c": 1, "e": 2}
    # DCG = 0/log2(2) + 2/log2(3) + 1/log2(4); ideal order: e/a (2), a/e (2), c (1).
    dcg = 2 / math.log2(3) + 1 / 2
    ideal = 2 + 2 / math.log2(3) + 1 / 2

    assert ndcg_at(["b", "a", "c"], grades, 3) == pytest.approx(dcg / ideal)
    assert ndcg_at(["b", "a", "c"], grades, 3) == pytest.approx(0.46835, abs=1e-5)


# T4
def test_ndcg_is_one_for_the_ideal_ranking_and_zero_without_relevant_in_top_k() -> None:
    assert ndcg_at(["a", "e", "d"], GRADES, 3) == pytest.approx(1.0)
    assert ndcg_at(["b", "c", "a"], GRADES, 2) == 0.0


# T5
def test_reciprocal_rank_of_first_relevant_or_zero() -> None:
    assert reciprocal_rank(["b", "c", "d", "a"], GRADES) == pytest.approx(1 / 3)
    assert reciprocal_rank(["b", "c"], GRADES) == 0.0


# T6
def test_unjudged_count_as_irrelevant_and_min_relevance_sets_the_threshold() -> None:
    ranking = ["c", "d"]  # c unjudged, d peripheral (grade 1)

    assert recall_at(ranking, GRADES, 2) == pytest.approx(1 / 3)
    assert recall_at(ranking, GRADES, 2, min_relevance=2) == 0.0
    assert precision_at(ranking, GRADES, 2, min_relevance=2) == 0.0
    assert reciprocal_rank(ranking, GRADES) == pytest.approx(1 / 2)
    assert reciprocal_rank(ranking, GRADES, min_relevance=2) == 0.0


# T7
@pytest.mark.parametrize(
    "metric",
    [
        lambda r: recall_at(r, GRADES, 3),
        lambda r: precision_at(r, GRADES, 3),
        lambda r: ndcg_at(r, GRADES, 3),
        lambda r: reciprocal_rank(r, GRADES),
    ],
)
def test_a_ranking_holding_a_passage_twice_is_refused(metric: Callable[[list[str]], float]) -> None:
    with pytest.raises(InvariantViolationError, match="twice"):
        metric(["a", "b", "a"])


def test_k_must_be_positive() -> None:
    with pytest.raises(InvariantViolationError, match="k must be"):
        precision_at(["a"], GRADES, 0)


# T8
def test_percentile_interpolates_linearly() -> None:
    values = [float(v) for v in range(20, 0, -1)]  # order does not matter

    assert percentile(values, 50) == pytest.approx(10.5)
    assert percentile(values, 95) == pytest.approx(19.05)
    assert percentile([3.0], 95) == 3.0
    with pytest.raises(InvariantViolationError):
        percentile([], 50)


# T9
def test_bootstrap_is_reproducible_and_brackets_the_estimate() -> None:
    values = [0.0, 0.2, 0.5, 0.5, 0.7, 1.0, 1.0, 0.1]

    first = bootstrap(values, statistics.fmean, seed=7)
    again = bootstrap(values, statistics.fmean, seed=7)

    assert first == again
    assert first is not None
    assert first.value == pytest.approx(statistics.fmean(values))
    assert first.low <= first.value <= first.high
    assert first.low > 0.0
    assert first.high < 1.0
    assert bootstrap([0.5, 0.5, 0.5], statistics.fmean) == Estimate(0.5, 0.5, 0.5)
    assert bootstrap([], statistics.fmean) is None


def test_bootstrap_takes_any_statistic() -> None:
    values = [float(v) for v in range(1, 21)]

    p95 = bootstrap(values, lambda sample: percentile(sample, 95), resamples=200)

    assert p95 is not None
    assert p95.value == pytest.approx(19.05)
    assert p95.low <= p95.value <= p95.high <= 20.0


# S10-T39
def test_bootstrap_groups_resamples_whole_groups_and_drops_undefined_resamples() -> None:
    groups = [[1, 1], [0, 0, 0]]
    sizes: list[int] = []

    def mean_with_a_one(sample: Sequence[int]) -> float | None:
        sizes.append(len(sample))
        return statistics.fmean(sample) if 1 in sample else None

    estimate = bootstrap_groups(groups, mean_with_a_one, resamples=1000, seed=7)

    assert estimate is not None
    assert estimate.value == pytest.approx(2 / 5)
    assert set(sizes) == {4, 5, 6}  # two groups drawn: 2+2, 2+3 or 3+3 cases, never one by one
    assert 150 < estimate.undefined < 350  # both draws the group without a one: about 1 in 4
    assert estimate.low <= estimate.value <= estimate.high
    assert bootstrap_groups(groups, mean_with_a_one, resamples=1000, seed=7) == estimate
    assert bootstrap_groups([[0]], mean_with_a_one) is None
    assert bootstrap_groups([], mean_with_a_one) is None


def test_bootstrap_of_values_is_bootstrap_of_one_value_groups() -> None:
    values = [0.1, 0.5, 0.9, 0.4]

    single = bootstrap(values, statistics.fmean, resamples=200, seed=3)

    assert single == bootstrap_groups(
        [[v] for v in values], statistics.fmean, resamples=200, seed=3
    )
