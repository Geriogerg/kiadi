# SPDX-License-Identifier: AGPL-3.0-or-later
"""Passes of annotation over the pool (roadmap S08, docs/07-evaluation.md §7.1).

1. First pass: every item, by one annotator.
2. Second pass, by another annotator, without seeing the first labels: every item of a sensitive
   hypothesis, and a sample of the others drawn from the seed, until ``share`` of the annotated
   items have two labels.
3. Adjudication: the items in conflict (``paroles.domain.eval_gold``), labels shown.

The labels of each pass are merged back into the items: one label per annotator and item, the
latest one.
"""

import math
import random
from collections.abc import Iterable, Sequence

from paroles.domain.eval_set import ADJUDICATOR, Annotation, Hypothesis, JudgedItem


def _labellers(item: JudgedItem) -> set[str]:
    return {a.annotator for a in item.annotations if a.annotator != ADJUDICATOR}


def first_pass(items: Iterable[JudgedItem]) -> list[JudgedItem]:
    """The items nobody has labelled yet."""
    return [item for item in items if not item.annotations]


def second_pass(
    items: Sequence[JudgedItem], hypotheses: Sequence[Hypothesis], *, share: float, seed: int
) -> list[JudgedItem]:
    """The items labelled once that a second annotator should label, in input order.

    Raises:
        ValueError: If ``share`` is not between 0 and 1.
    """
    if not 0 <= share <= 1:
        raise ValueError(f"share must be between 0 and 1, got {share}")
    sensitive = {hypothesis.id for hypothesis in hypotheses if hypothesis.sensitive}
    annotated = [item for item in items if _labellers(item)]
    double = sum(1 for item in annotated if len(_labellers(item)) > 1)
    once = [item for item in annotated if len(_labellers(item)) == 1]
    chosen = {item.item_id for item in once if item.hypothesis_id in sensitive}
    others = sorted(item.item_id for item in once if item.item_id not in chosen)
    random.Random(seed).shuffle(others)  # noqa: S311 (a reproducible sample, not a secret)
    missing = max(0, math.ceil(share * len(annotated)) - double - len(chosen))
    chosen.update(others[:missing])
    return [item for item in once if item.item_id in chosen]


def merge_annotations(
    items: Sequence[JudgedItem], incoming: Iterable[tuple[str, Annotation]]
) -> list[JudgedItem]:
    """The items with the incoming labels, keyed by item ID; for an annotator who labelled an
    item already, the latest label is kept. An item whose labels change loses its gold label.

    Raises:
        ValueError: If a label is for an item that is not in ``items``.
    """
    labels = {item.item_id: {a.annotator: a for a in item.annotations} for item in items}
    changed: set[str] = set()
    for item_id, annotation in incoming:
        if item_id not in labels:
            raise ValueError(f"{item_id} is not an item of this set")
        current = labels[item_id].get(annotation.annotator)
        if current is None or annotation.annotated_at > current.annotated_at:
            labels[item_id][annotation.annotator] = annotation
            changed.add(item_id)
    # A gold label rests on the labels: when they change, it must be settled again.
    return [
        item.model_copy(update={"annotations": tuple(labels[item.item_id].values()), "gold": None})
        if item.item_id in changed
        else item
        for item in items
    ]
