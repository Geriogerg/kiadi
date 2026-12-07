# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agreement between annotators (roadmap S08, docs/07-evaluation.md §7.1)."""

import pytest

from paroles.domain.agreement import (
    UndefinedAgreementError,
    cohen_kappa,
    confusion_matrix,
    krippendorff_alpha_nominal,
)


# 5
def test_alpha_perfect_agreement_is_one() -> None:
    units = [["supports", "supports"], ["nuanced", "nuanced", "nuanced"], ["contradicts"] * 2]

    assert krippendorff_alpha_nominal(units) == 1.0


# 6
def test_alpha_matches_krippendorff_reference_example() -> None:
    """Krippendorff (2011), "Computing Krippendorff's Alpha-Reliability", nominal example.

    Four observers, twelve units, missing values left out: nominal alpha = 0.743.
    """
    observers = {
        "A": [1, 2, 3, 3, 2, 1, 4, 1, 2, None, None, None],
        "B": [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, None, 3],
        "C": [None, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, None],
        "D": [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, None],
    }
    units = [
        [values[unit] for values in observers.values() if values[unit] is not None]
        for unit in range(12)
    ]

    assert krippendorff_alpha_nominal(units) == pytest.approx(0.743, abs=5e-4)


# 7
def test_alpha_ignores_single_coded_units_and_handles_no_variation() -> None:
    disagreeing = [["supports", "contradicts"], ["supports", "supports"]]
    # A unit coded once cannot be compared: it changes nothing.
    assert krippendorff_alpha_nominal([*disagreeing, ["nuanced"]]) == pytest.approx(
        krippendorff_alpha_nominal(disagreeing)
    )
    with pytest.raises(UndefinedAgreementError, match="no value is shared"):
        krippendorff_alpha_nominal([["supports"], ["nuanced"]])
    with pytest.raises(UndefinedAgreementError, match="one value"):
        krippendorff_alpha_nominal([["supports", "supports"], ["supports", "supports"]])


# 8
def test_weighted_kappa_on_hand_computed_table() -> None:
    """Rows: first annotator, columns: second; grades 0, 1, 2; linear weights |i - j| / 2.

        [[2, 1, 0],
         [0, 2, 1],
         [0, 0, 4]]   n = 10, rows (3, 3, 4), columns (2, 3, 5)

    Observed disagreement: (0.5 + 0.5) / 10 = 0.1.
    Expected: (0.5·3·3 + 1·3·5 + 0.5·3·2 + 0.5·3·5 + 1·4·2 + 0.5·4·3) / 100 = 0.44.
    Kappa: 1 - 0.1 / 0.44 = 17 / 22.
    """
    table = [[2, 1, 0], [0, 2, 1], [0, 0, 4]]
    pairs = [(row, column) for row in range(3) for column in range(3)]
    pairs = [pair for pair in pairs for _ in range(table[pair[0]][pair[1]])]

    assert cohen_kappa(pairs, categories=[0, 1, 2], weights="linear") == pytest.approx(17 / 22)
    assert cohen_kappa([(0, 0), (1, 1), (2, 2)], categories=[0, 1, 2]) == 1.0
    with pytest.raises(UndefinedAgreementError):
        cohen_kappa([(1, 1), (1, 1)], categories=[0, 1, 2])


def test_confusion_matrix() -> None:
    pairs = [("supports", "supports"), ("supports", "nuanced"), ("contradicts", "nuanced")]
    labels = ["supports", "contradicts", "nuanced"]

    assert confusion_matrix(pairs, labels) == [[1, 0, 1], [0, 0, 1], [0, 0, 0]]
    with pytest.raises(ValueError, match="unknown label"):
        confusion_matrix([("supports", "maybe")], labels)


def test_alpha_matches_the_wikipedia_example() -> None:
    """Wikipedia, "Krippendorff's alpha", computational example: nominal alpha = 56/81."""
    coders = {
        "A": [None, None, None, None, None, 3, 4, 1, 2, 1, 1, 3, 3, None, 3],
        "B": [1, None, 2, 1, 3, 3, 4, 3, None, None, None, None, None, None, None],
        "C": [None, None, 2, 1, 3, 4, 4, None, 2, 1, 1, 3, 3, None, 4],
    }
    units = [[v[u] for v in coders.values() if v[u] is not None] for u in range(15)]

    assert krippendorff_alpha_nominal(units) == pytest.approx(56 / 81)


def test_weighted_kappa_matches_a_published_table() -> None:
    """Siskel and Ebert, 160 films (Agresti and Winner 1997): linear weighted kappa 0.4269."""
    table = [[24, 8, 13], [8, 13, 11], [10, 9, 64]]
    pairs = [(r, c) for r in range(3) for c in range(3) for _ in range(table[r][c])]

    assert cohen_kappa(pairs, categories=[0, 1, 2]) == pytest.approx(2443 / 5723)
    assert cohen_kappa(pairs, categories=[0, 1, 2], weights=None) == pytest.approx(3003 / 7723)
