# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retrieval metrics and their confidence intervals (roadmap S09, docs/07-evaluation.md §7.2).

A ranking is a sequence of passages, best first. ``grades`` holds the graded judgments of one
hypothesis (0 off the subject, 1 peripheral, 2 direct); a passage without a judgment counts as
off the subject. A passage is relevant when its grade reaches ``min_relevance`` (1 by default:
peripheral passages count, ADR-0016).

nDCG uses the grade as gain and ``log2(rank + 1)`` as discount, as trec_eval does; the ideal
ranking is built from every judged passage of the hypothesis, found or not.
"""

import math
import random
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass

from paroles.domain.errors import InvariantViolationError

MIN_RELEVANCE = 1


def _check(ranking: Sequence[Hashable], k: int | None = None) -> None:
    if k is not None and k < 1:
        raise InvariantViolationError(f"k must be at least 1, got {k}")
    seen: set[Hashable] = set()
    for item in ranking:
        if item in seen:
            raise InvariantViolationError(f"the ranking holds {item!r} twice")
        seen.add(item)


def _relevant[T: Hashable](grades: Mapping[T, int], min_relevance: int) -> set[T]:
    return {item for item, grade in grades.items() if grade >= min_relevance}


def recall_at[T: Hashable](
    ranking: Sequence[T], grades: Mapping[T, int], k: int, *, min_relevance: int = MIN_RELEVANCE
) -> float:
    """Share of the relevant passages found in the top ``k``.

    Raises:
        InvariantViolationError: If no passage is relevant (recall is undefined), ``k`` is
            below 1 or the ranking holds a passage twice.
    """
    _check(ranking, k)
    relevant = _relevant(grades, min_relevance)
    if not relevant:
        raise InvariantViolationError("no relevant passage: recall is undefined")
    return len(relevant.intersection(ranking[:k])) / len(relevant)


def precision_at[T: Hashable](
    ranking: Sequence[T], grades: Mapping[T, int], k: int, *, min_relevance: int = MIN_RELEVANCE
) -> float:
    """Share of relevant passages among the top ``k``; a shorter ranking still divides by ``k``."""
    _check(ranking, k)
    relevant = _relevant(grades, min_relevance)
    return len(relevant.intersection(ranking[:k])) / k


def ndcg_at[T: Hashable](ranking: Sequence[T], grades: Mapping[T, int], k: int) -> float:
    """Discounted cumulative gain of the top ``k``, over that of the ideal ranking; 0 if none."""
    _check(ranking, k)
    gains = [max(grades.get(item, 0), 0) for item in ranking[:k]]
    ideal = sorted((g for g in grades.values() if g > 0), reverse=True)[:k]
    best = _dcg(ideal)
    return _dcg(gains) / best if best > 0 else 0.0


def _dcg(gains: Sequence[int]) -> float:
    return math.fsum(gain / math.log2(rank + 1) for rank, gain in enumerate(gains, start=1))


def reciprocal_rank[T: Hashable](
    ranking: Sequence[T], grades: Mapping[T, int], *, min_relevance: int = MIN_RELEVANCE
) -> float:
    """1 / rank of the first relevant passage; 0 if the ranking holds none."""
    _check(ranking)
    for rank, item in enumerate(ranking, start=1):
        if grades.get(item, 0) >= min_relevance:
            return 1 / rank
    return 0.0


def percentile(values: Sequence[float], p: float) -> float:
    """The ``p``-th percentile (0 to 100), interpolated linearly between the closest values.

    Raises:
        InvariantViolationError: If there is no value or ``p`` is out of 0 to 100.
    """
    if not values:
        raise InvariantViolationError("no value: the percentile is undefined")
    if not 0 <= p <= 100:  # noqa: PLR2004
        raise InvariantViolationError(f"p must be between 0 and 100, got {p}")
    ordered = sorted(values)
    position = (len(ordered) - 1) * p / 100
    below = math.floor(position)
    above = min(below + 1, len(ordered) - 1)
    return ordered[below] + (ordered[above] - ordered[below]) * (position - below)


@dataclass(frozen=True, slots=True)
class Estimate:
    """A statistic of the sample and its percentile bootstrap confidence interval.

    ``undefined`` counts the resamples where the statistic could not be computed (a class
    missing from the resample): they are left out of the interval.
    """

    value: float
    low: float
    high: float
    undefined: int = 0


def bootstrap(
    values: Sequence[float],
    statistic: Callable[[Sequence[float]], float],
    *,
    resamples: int = 1000,
    seed: int = 42,
    confidence: float = 0.95,
) -> Estimate | None:
    """``statistic`` of ``values`` with a percentile bootstrap interval; None without values.

    Values are resampled with replacement (one value per hypothesis), ``resamples`` times, from
    a generator seeded with ``seed``: the same call gives the same interval.
    """
    return bootstrap_groups(
        [[value] for value in values],
        statistic,
        resamples=resamples,
        seed=seed,
        confidence=confidence,
    )


def bootstrap_groups[T](
    groups: Sequence[Sequence[T]],
    statistic: Callable[[Sequence[T]], float | None],
    *,
    resamples: int = 1000,
    seed: int = 42,
    confidence: float = 0.95,
) -> Estimate | None:
    """``statistic`` of all the members, with an interval from resampling whole groups.

    The passages of one hypothesis are not independent: the groups (hypotheses) are drawn with
    replacement, ``resamples`` times, from a generator seeded with ``seed``, and the statistic
    is computed on the members of the groups drawn. Resamples where it is undefined (None) are
    dropped and counted. None without groups or if the statistic of the whole sample is
    undefined; if every resample is undefined, the interval is the value itself.
    """
    whole = statistic([member for group in groups for member in group]) if groups else None
    if whole is None:
        return None
    rng = random.Random(seed)  # noqa: S311 (a reproducible sample, not a secret)
    samples: list[float] = []
    undefined = 0
    for _ in range(resamples):
        drawn = rng.choices(groups, k=len(groups))
        value = statistic([member for group in drawn for member in group])
        if value is None:
            undefined += 1
        else:
            samples.append(value)
    if not samples:
        return Estimate(value=whole, low=whole, high=whole, undefined=undefined)
    tail = (1 - confidence) / 2 * 100
    return Estimate(
        value=whole,
        low=percentile(samples, tail),
        high=percentile(samples, 100 - tail),
        undefined=undefined,
    )
