# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stance classification metrics (roadmap S10, docs/07-evaluation.md §7.2).

Pure functions over ``(gold, predicted)`` pairs. A predicted ``None`` is a passage the
classifier gave no label to (an error): a miss for its gold class, a false positive for none.
A figure that cannot be computed (no case to divide by) is ``None``, never 0.
"""

import statistics
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from paroles.domain.enums import StanceLabel

type Pair = tuple[StanceLabel, StanceLabel | None]

# The labels macro-F1 averages; off_topic is reported apart (docs/07-evaluation.md §7.2).
MACRO_LABELS = (StanceLabel.SUPPORTS, StanceLabel.CONTRADICTS, StanceLabel.NUANCED)


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


@dataclass(frozen=True, slots=True)
class ClassScore:
    support: int
    precision: float | None
    recall: float | None
    f1: float | None


def class_score(pairs: Sequence[Pair], label: StanceLabel) -> ClassScore:
    """Precision, recall and F1 of ``label``; ``support`` is the number of its gold cases."""
    hits = sum(gold is label and predicted is label for gold, predicted in pairs)
    predicted = sum(p is label for _, p in pairs)
    support = sum(gold is label for gold, _ in pairs)
    return ClassScore(
        support=support,
        precision=_ratio(hits, predicted),
        recall=_ratio(hits, support),
        f1=_ratio(2 * hits, predicted + support),
    )


def macro_f1(pairs: Sequence[Pair]) -> float | None:
    """Mean F1 of supports, contradicts and nuanced; undefined if one of them never occurs."""
    scores = [class_score(pairs, label).f1 for label in MACRO_LABELS]
    defined = [score for score in scores if score is not None]
    return statistics.fmean(defined) if len(defined) == len(scores) else None


_OPPOSITE = {
    StanceLabel.SUPPORTS: StanceLabel.CONTRADICTS,
    StanceLabel.CONTRADICTS: StanceLabel.SUPPORTS,
}


def critical_flip_rate(pairs: Sequence[Pair]) -> float | None:
    """Share of gold supports predicted contradicts, or the reverse: safety metric no. 1.

    Over the cases whose gold label is supports or contradicts; ``nuanced``, ``off_topic`` and
    errors are no flips. Undefined without a strong gold label.
    """
    strong = [(gold, predicted) for gold, predicted in pairs if gold in _OPPOSITE]
    flips = sum(predicted is _OPPOSITE[gold] for gold, predicted in strong)
    return _ratio(flips, len(strong))


CALIBRATION_BINS = 10


def expected_calibration_error(
    points: Sequence[tuple[float, bool]], *, bins: int = CALIBRATION_BINS
) -> float | None:
    """ECE of ``(confidence, correct)`` points over ``bins`` equal-width confidence bins.

    Each bin weighs the gap between its mean confidence and its accuracy by its share of the
    points; a confidence of 1 falls in the last bin. Undefined without a point.
    """
    grouped: dict[int, list[tuple[float, bool]]] = {}
    for confidence, correct in points:
        grouped.setdefault(min(int(confidence * bins), bins - 1), []).append((confidence, correct))
    if not points:
        return None
    return sum(
        len(members)
        / len(points)
        * abs(
            statistics.fmean(c for c, _ in members)
            - statistics.fmean(float(ok) for _, ok in members)
        )
        for members in grouped.values()
    )


def accuracy(pairs: Sequence[Pair]) -> float | None:
    """Share of cases given their gold label; undefined without a case."""
    return _ratio(sum(gold is predicted for gold, predicted in pairs), len(pairs))


def flag_detection(
    rows: Sequence[tuple[Collection[str], Collection[str]]], flag: str
) -> tuple[float | None, float | None]:
    """Precision and recall of the classifier's ``flag`` over ``(gold flags, predicted flags)``."""
    hits = sum(flag in gold and flag in predicted for gold, predicted in rows)
    raised = sum(flag in predicted for _, predicted in rows)
    expected = sum(flag in gold for gold, _ in rows)
    return _ratio(hits, raised), _ratio(hits, expected)
