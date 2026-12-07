# SPDX-License-Identifier: AGPL-3.0-or-later
"""The gold label of each judged item (roadmap S08, docs/07-evaluation.md §7.1).

- An ``adjudication`` annotation is the gold label: it settles a disagreement.
- Otherwise, annotators who agree on the relevance and the stance give the gold label; the
  flags are those raised by any of them (each is a hint worth measuring).
- Otherwise the item is a conflict: no gold label until it is adjudicated.

The annotations themselves are never changed: both original labels stay next to the gold one.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from paroles.domain.eval_set import ADJUDICATOR, JudgedItem, Label


@dataclass(frozen=True, slots=True)
class GoldReport:
    items: Sequence[JudgedItem]
    conflicts: Sequence[JudgedItem]
    unlabelled: int


def settle_gold(items: Iterable[JudgedItem]) -> GoldReport:
    """Every item with its gold label (None if unlabelled or in conflict), in input order."""
    settled: list[JudgedItem] = []
    conflicts: list[JudgedItem] = []
    unlabelled = 0
    for item in items:
        gold = _gold(item)
        if not item.annotations:
            unlabelled += 1
        elif gold is None:
            conflicts.append(item)
        settled.append(item.model_copy(update={"gold": gold}))
    return GoldReport(items=settled, conflicts=conflicts, unlabelled=unlabelled)


def _gold(item: JudgedItem) -> Label | None:
    adjudications = [a for a in item.annotations if a.annotator == ADJUDICATOR]
    if adjudications:
        last = max(adjudications, key=lambda annotation: annotation.annotated_at)
        return Label(relevance=last.relevance, stance=last.stance, flags=last.flags)
    if not item.annotations:
        return None
    verdicts = {(a.relevance, a.stance) for a in item.annotations}
    if len(verdicts) > 1:
        return None
    ((relevance, stance),) = verdicts
    flags = {flag for annotation in item.annotations for flag in annotation.flags}
    return Label(relevance=relevance, stance=stance, flags=tuple(flags))
