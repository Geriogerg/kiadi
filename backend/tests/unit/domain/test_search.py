# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fusion of rankings and search filters (roadmap S07)."""

import math
from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from paroles.domain.errors import InvariantViolationError
from paroles.domain.search import SearchFilters, reciprocal_rank_fusion
from paroles.domain.segmentation import MIN_WORDS


# T1
def test_rrf_scores_one_ranking_by_rank() -> None:
    fused = reciprocal_rank_fusion([["a", "b", "c"]])

    assert [hit.item for hit in fused] == ["a", "b", "c"]
    assert [hit.score for hit in fused] == [1 / 61, 1 / 62, 1 / 63]
    assert [hit.ranks for hit in fused] == [(1,), (2,), (3,)]


# T2
def test_rrf_adds_the_scores_of_an_item_both_rankings_found() -> None:
    fused = reciprocal_rank_fusion([["top", "p", "both"], ["q", "r", "both"]])

    assert fused[0].item == "both"
    assert fused[0].score == pytest.approx(2 / 63)
    assert fused[0].ranks == (3, 3)
    assert next(hit for hit in fused if hit.item == "top").ranks == (1, None)


# T3
@pytest.mark.parametrize(
    ("rankings", "expected"),
    [
        ([["a", "b"], ["c", "d"]], ["a", "c", "b", "d"]),
        # Same score, both best at rank 1: the first ranking decides.
        ([["a", "c"], ["c", "a"]], ["a", "c"]),
        ([["c", "a"], ["a", "c"]], ["c", "a"]),
    ],
)
def test_rrf_breaks_ties_by_best_rank_then_ranking_order(
    rankings: list[list[str]], expected: list[str]
) -> None:
    assert [hit.item for hit in reciprocal_rank_fusion(rankings)] == expected


# T4
def test_rrf_refuses_a_repeated_item_or_k_below_1() -> None:
    with pytest.raises(InvariantViolationError, match="twice"):
        reciprocal_rank_fusion([["a", "b", "a"]])
    with pytest.raises(InvariantViolationError, match="k"):
        reciprocal_rank_fusion([["a"]], k=0)


unique_lists = st.lists(st.integers(0, 30), unique=True, max_size=12)


# T5
@given(rankings=st.lists(unique_lists, max_size=4), k=st.integers(1, 100))
def test_rrf_returns_each_item_once_best_first(rankings: list[list[int]], k: int) -> None:
    fused = reciprocal_rank_fusion(rankings, k=k)

    assert sorted(hit.item for hit in fused) == sorted({item for r in rankings for item in r})
    assert [hit.score for hit in fused] == sorted((hit.score for hit in fused), reverse=True)
    for hit in fused:
        assert len(hit.ranks) == len(rankings)
        expected = math.fsum(1 / (k + rank) for rank in hit.ranks if rank is not None)
        assert hit.score == expected


# T6
def test_search_filters_refuse_a_date_range_ending_before_it_starts() -> None:
    SearchFilters(spoken_from=date(2025, 1, 1), spoken_to=date(2025, 1, 1))

    with pytest.raises(InvariantViolationError, match="spoken_to"):
        SearchFilters(spoken_from=date(2025, 1, 2), spoken_to=date(2025, 1, 1))


# R11: up to the shortest statement the segmenter cuts in two, the minimum can be read on each
# passage (adapters/db/search.py).
def test_search_filters_take_a_word_minimum_from_0_to_the_shortest_cut_statement() -> None:
    assert SearchFilters().min_statement_words == 0  # no statement left out
    assert SearchFilters(min_statement_words=MIN_WORDS).min_statement_words == MIN_WORDS

    for wrong in (-1, MIN_WORDS + 1):
        with pytest.raises(InvariantViolationError, match="min_statement_words"):
            SearchFilters(min_statement_words=wrong)
