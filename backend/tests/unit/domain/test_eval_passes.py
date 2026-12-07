# SPDX-License-Identifier: AGPL-3.0-or-later
"""Passes of annotation: which items each pass shows, and merging labels back (S08)."""

import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from paroles.domain.eval_passes import merge_annotations, second_pass
from paroles.domain.eval_set import (
    Annotation,
    Hypothesis,
    JudgedItem,
    Label,
    Phrasing,
    Relevance,
    Stance,
)

AT = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


def hypothesis(n: int, *, sensitive: bool) -> Hypothesis:
    return Hypothesis(
        id=f"v1-{n:03d}",
        person_qid="Q42",
        text=f"hypothèse {n}",
        sensitive=sensitive,
        expected_in_corpus=True,
        phrasing=Phrasing.AFFIRMATIVE,
    )


def label(annotator: str, relevance: int = 0, at: datetime = AT, **extra: Any) -> Annotation:
    return Annotation.model_validate(
        {"annotator": annotator, "relevance": relevance, "annotated_at": at} | extra
    )


def judged(n: int, hypothesis_id: str, *annotations: Annotation) -> JudgedItem:
    return JudgedItem.model_validate(
        {
            "item_id": f"i-{n:012x}",
            "hypothesis_id": hypothesis_id,
            "person_qid": "Q42",
            "passage_id": f"01938c3e-0000-7000-8000-{n:012x}",
            "statement_id": f"01938c3e-0000-7000-8000-{n:012x}",
            "segmenter_version": "1",
            "text": "Un passage.",
            "source_url": "https://example.org/seance",
            "source_kind": "parliament_record",
            "annotations": annotations,
        }
    )


def test_second_pass_selects_sensitive_items_and_a_share_of_the_rest() -> None:
    hypotheses = [hypothesis(0, sensitive=True), hypothesis(1, sensitive=False)]
    sensitive = [judged(n, "v1-000", label("ann1")) for n in range(5)]
    others = [judged(n, "v1-001", label("ann1")) for n in range(5, 45)]
    double = [judged(45, "v1-001", label("ann1"), label("ann2"))]
    fresh = [judged(46, "v1-001")]  # not annotated once yet: not for the second pass
    items = [*sensitive, *others, *double, *fresh]

    chosen = second_pass(items, hypotheses, share=0.3, seed=42)

    ids = {item.item_id for item in chosen}
    assert {item.item_id for item in sensitive} <= ids  # every sensitive item
    assert not ids & {item.item_id for item in [*double, *fresh]}
    annotated = 46
    assert len(chosen) + len(double) == math.ceil(0.3 * annotated)
    assert second_pass(items, hypotheses, share=0.3, seed=42) == chosen
    assert second_pass(items, hypotheses, share=0.3, seed=7) != chosen
    with pytest.raises(ValueError, match="share"):
        second_pass(items, hypotheses, share=1.5, seed=42)


def test_merge_annotations_replaces_same_annotator_and_refuses_unknown_items() -> None:
    item = judged(1, "v1-000", label("ann1", at=AT))
    later = label("ann1", 2, AT + timedelta(minutes=5), stance="supports")
    older = label("ann1", 1, AT - timedelta(minutes=5), stance="nuanced")
    second = label("ann2", 0, AT)

    merged = merge_annotations([item], [(item.item_id, later), (item.item_id, second)])

    assert merged[0].annotations == (later, second)
    # An older label never replaces a newer one: exports can be imported in any order.
    assert merge_annotations(merged, [(item.item_id, older)]) == merged
    with pytest.raises(ValueError, match="i-00000000abcd"):
        merge_annotations([item], [("i-00000000abcd", second)])


def test_merge_clears_the_gold_label_of_an_item_whose_labels_change() -> None:
    settled = judged(1, "v1-000", label("ann1", 2, AT, stance="supports"))
    settled = settled.model_copy(
        update={"gold": Label(relevance=Relevance.DIRECT, stance=Stance.SUPPORTS)}
    )
    other = judged(2, "v1-000", label("ann1", 0, AT))
    other = other.model_copy(update={"gold": Label(relevance=Relevance.OFF_SUBJECT)})
    older = label("ann1", 1, AT - timedelta(minutes=5), stance="nuanced")
    second = label("ann2", 2, AT, stance="contradicts")

    merged = merge_annotations([settled, other], [(settled.item_id, second)])

    # Its gold label no longer says what its labels say: settle it again.
    assert merged[0].gold is None
    assert merged[1].gold == other.gold
    assert merge_annotations([settled], [(settled.item_id, older)])[0].gold == settled.gold


def test_second_pass_does_not_count_the_adjudicator_as_an_annotator() -> None:
    hypotheses = [hypothesis(0, sensitive=True)]
    adjudicated_once = judged(1, "v1-000", label("ann1"), label("adjudication"))

    chosen = second_pass([adjudicated_once], hypotheses, share=0.3, seed=42)

    assert [item.item_id for item in chosen] == [adjudicated_once.item_id]
