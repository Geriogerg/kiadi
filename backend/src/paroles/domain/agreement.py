# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agreement between annotators (roadmap S08, docs/07-evaluation.md §7.1).

- Krippendorff's alpha, nominal, on the stance: any number of annotators per item, missing
  labels allowed. Computed from the coincidence matrix (Krippendorff 2011, "Computing
  Krippendorff's Alpha-Reliability").
- Cohen's kappa, weighted, on the graded relevance (two annotators): a 0 against a 2 is a worse
  disagreement than a 0 against a 1.

Computed in exact fractions: equal inputs in any order give the same value.
"""

from collections import Counter, defaultdict
from collections.abc import Hashable, Iterable, Sequence
from fractions import Fraction
from itertools import permutations
from typing import Literal

from paroles.domain.errors import DomainError


class UndefinedAgreementError(DomainError):
    """Agreement cannot be measured on these labels (nothing to compare, or no variation)."""


def krippendorff_alpha_nominal(units: Iterable[Sequence[Hashable]]) -> float:
    """Alpha of the labels of each unit (one value per annotator who labelled it).

    1 is perfect agreement, 0 agreement by chance; it can be negative. A unit labelled once is
    left out: there is nothing to compare it to.

    Raises:
        UndefinedAgreementError: If no unit has two labels, or all labels are the same value.
    """
    coincidences: defaultdict[tuple[Hashable, Hashable], Fraction] = defaultdict(Fraction)
    for values in units:
        if len(values) < 2:  # noqa: PLR2004 (a pair)
            continue
        weight = Fraction(1, len(values) - 1)
        for first, second in permutations(values, 2):
            coincidences[first, second] += weight
    if not coincidences:
        raise UndefinedAgreementError("no value is shared by two annotators")
    totals: defaultdict[Hashable, Fraction] = defaultdict(Fraction)
    for (first, _), count in coincidences.items():
        totals[first] += count
    if len(totals) < 2:  # noqa: PLR2004 (a pair)
        raise UndefinedAgreementError("every label has one value: there is no variation")
    pairable = sum(totals.values(), Fraction(0))
    observed = sum(
        (count for (first, second), count in coincidences.items() if first != second), Fraction(0)
    )
    expected = sum((totals[a] * totals[b] for a, b in permutations(totals, 2)), Fraction(0))
    return float(1 - (pairable - 1) * observed / expected)


def cohen_kappa[T: Hashable](
    pairs: Sequence[tuple[T, T]],
    *,
    categories: Sequence[T],
    weights: Literal["linear", "quadratic"] | None = "linear",
) -> float:
    """Kappa between two annotators; ``categories`` in their order (for the weights).

    Without weights, every disagreement counts the same.

    Raises:
        UndefinedAgreementError: If there is no pair, or chance alone would never disagree.
    """
    if not pairs:
        raise UndefinedAgreementError("no item was labelled by both annotators")
    index = {category: position for position, category in enumerate(categories)}
    span = max(len(categories) - 1, 1)

    def disagreement(first: T, second: T) -> Fraction:
        distance = Fraction(abs(index[first] - index[second]), span)
        if weights is None:
            return Fraction(distance != 0)
        return distance if weights == "linear" else distance**2

    rows = Counter(first for first, _ in pairs)
    columns = Counter(second for _, second in pairs)
    observed = sum((disagreement(first, second) for first, second in pairs), Fraction(0))
    expected = sum(
        (disagreement(a, b) * rows[a] * columns[b] for a in categories for b in categories),
        Fraction(0),
    ) / len(pairs)
    if expected == 0:
        raise UndefinedAgreementError("both annotators used one same value: no variation")
    return float(1 - observed / expected)


def confusion_matrix[T: Hashable](
    pairs: Iterable[tuple[T, T]], labels: Sequence[T]
) -> list[list[int]]:
    """Counts of (first annotator's label, second's): rows and columns in ``labels`` order.

    Raises:
        ValueError: If a pair holds a label missing from ``labels``.
    """
    index = {label: position for position, label in enumerate(labels)}
    matrix = [[0] * len(labels) for _ in labels]
    for first, second in pairs:
        for label in (first, second):
            if label not in index:
                raise ValueError(f"unknown label {label!r}")
        matrix[index[first]][index[second]] += 1
    return matrix
