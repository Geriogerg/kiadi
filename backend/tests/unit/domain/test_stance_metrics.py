# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stance metrics (roadmap S10, docs/07-evaluation.md §7.2), checked against hand counts."""

import pytest

from paroles.domain.enums import StanceLabel
from paroles.domain.stance_metrics import (
    accuracy,
    class_score,
    critical_flip_rate,
    expected_calibration_error,
    flag_detection,
    macro_f1,
)

S, C, N, OFF = (
    StanceLabel.SUPPORTS,
    StanceLabel.CONTRADICTS,
    StanceLabel.NUANCED,
    StanceLabel.OFF_TOPIC,
)
# (gold, predicted); None: the classifier gave no label (an error), a miss for its gold class.
PAIRS = [(S, S), (S, S), (S, N), (C, C), (C, S), (N, N), (N, None), (OFF, N), (OFF, OFF)]


# S10-T35
def test_macro_f1_averages_supports_contradicts_and_nuanced_and_an_error_is_a_miss() -> None:
    supports = class_score(PAIRS, S)

    assert (supports.support, supports.precision, supports.recall) == (3, 2 / 3, 2 / 3)
    assert class_score(PAIRS, N).f1 == pytest.approx(2 / 5)  # TP 1, FP 2, FN 1 (the error)
    assert class_score(PAIRS, OFF).f1 == pytest.approx(2 / 3)
    assert macro_f1(PAIRS) == pytest.approx((2 / 3 + 2 / 3 + 2 / 5) / 3)


def test_a_class_absent_from_gold_and_predictions_leaves_macro_f1_undefined() -> None:
    pairs = [(S, S), (C, C), (OFF, OFF)]

    assert class_score(pairs, N).f1 is None
    assert class_score(pairs, N).precision is None
    assert macro_f1(pairs) is None
    assert macro_f1([]) is None


# S10-T36
def test_the_critical_flip_rate_counts_strong_gold_labels_predicted_the_other_way() -> None:
    # Strong gold: (S,S) (S,S) (S,N) (C,C) (C,S); one flip, C predicted S. Nuanced is no flip.
    assert critical_flip_rate(PAIRS) == pytest.approx(1 / 5)
    assert critical_flip_rate([(S, C), (C, S), (S, None), (C, OFF)]) == pytest.approx(2 / 4)
    assert critical_flip_rate([(N, S), (OFF, C)]) is None


# S10-T37
def test_calibration_error_weighs_each_confidence_bin_by_its_cases() -> None:
    # Bin 0.9-1.0: confidence 0.95 (and 1.0, kept in the last bin), accuracy 1/3.
    # Bin 0.3-0.4: confidence 0.35, accuracy 1. ECE = 3/5 * |0.9667 - 1/3| + 2/5 * |0.35 - 1|.
    points = [(0.95, True), (0.95, False), (1.0, False), (0.35, True), (0.35, True)]

    expected = 3 / 5 * abs((0.95 + 0.95 + 1.0) / 3 - 1 / 3) + 2 / 5 * abs(0.35 - 1)
    assert expected_calibration_error(points) == pytest.approx(expected)
    assert expected_calibration_error([(0.8, True)] * 4 + [(0.8, False)]) == pytest.approx(0.0)
    assert expected_calibration_error([]) is None


# S10-T38
def test_flags_are_scored_by_label_accuracy_and_by_detection() -> None:
    rows = [
        ({"conditional"}, {"conditional"}),
        ({"conditional"}, set()),
        (set(), {"conditional", "question"}),
        (set(), set()),
    ]

    assert flag_detection(rows, "conditional") == (0.5, 0.5)
    assert flag_detection(rows, "question") == (0.0, None)
    assert flag_detection(rows, "irony_suspected") == (None, None)
    assert accuracy([(S, S), (S, None), (N, N)]) == pytest.approx(2 / 3)
    assert accuracy([]) is None
