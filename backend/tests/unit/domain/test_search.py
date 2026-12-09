# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fusion of rankings and search filters (roadmap S07)."""

import math
import re
from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from paroles.domain.errors import InvariantViolationError
from paroles.domain.search import SearchFilters, full_text_words, reciprocal_rank_fusion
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


def words(query: str) -> list[str]:
    return re.findall(r"\w+", query.lower())


# R12: a hypothesis names its person and says what the person thinks of the subject; the
# person's own passages hold neither. Left in the full-text query, they put half of its words
# out of reach (review M-07). Fictional person.
def test_the_person_name_is_not_a_search_word() -> None:
    names = ["Élise Exemple", "Élise d'Exemple", "Lili Exemple"]

    for hypothesis in (
        "Élise Exemple veut interdire la corrida.",
        "élise exemple veut interdire la corrida",
        "ELISE EXEMPLE veut interdire la corrida",
        "Exemple veut interdire la corrida.",
        "Lili veut interdire la corrida.",
    ):
        assert words(full_text_words(hypothesis, names=names)) == ["interdire", "la", "corrida"]
    # Only whole words: a word that holds a name stays.
    assert words(full_text_words("Les exemples de Lilian", names=names)) == [
        "les",
        "exemples",
        "de",
        "lilian",
    ]


def test_stance_verbs_are_not_search_words() -> None:
    cases = {
        "Personne Exemple est contre l'allongement du délai.": "est l allongement du délai",
        "Personne Exemple serait prête à voter le budget.": "serait à voter le budget",
        "Personne Exemple soutient la loi.": "la loi",
        "Personne Exemple est favorable à la taxe.": "est à la taxe",
        "Personne Exemple accepterait un avantage fiscal.": "un avantage fiscal",
        "Personne Exemple ne veut pas supprimer de postes.": "ne pas supprimer de postes",
        "Personne Exemple pourrait être favorable aux caméras.": "être aux caméras",
        "Personne Exemple trouve que la dette est un danger.": "que la dette est un danger",
        "Personne Exemple refuse de censurer le gouvernement.": "de censurer le gouvernement",
        "Personne Exemple souhaite que l'État construise.": "que l état construise",
    }

    for hypothesis, kept in cases.items():
        assert words(full_text_words(hypothesis, names=["Personne Exemple"])) == kept.split()
