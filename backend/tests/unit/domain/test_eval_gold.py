# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gold labels from the annotations (roadmap S08, docs/07-evaluation.md §7.1)."""

from datetime import UTC, datetime
from typing import Any

from paroles.domain.eval_gold import settle_gold
from paroles.domain.eval_set import Annotation, Flag, JudgedItem, Label, Relevance, Stance

AT = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


def item(item_id: str, *annotations: Annotation) -> JudgedItem:
    return JudgedItem(
        item_id=item_id,
        hypothesis_id="v1-001",
        person_qid="Q42",
        passage_id="01938c3e-0000-7000-8000-000000000001",
        statement_id="01938c3e-0000-7000-8000-000000000002",
        segmenter_version="sentences/1",
        text="Un passage.",
        source_url="https://example.org/seance",
        source_kind="parliament_record",
        annotations=annotations,
    )


def label(annotator: str, relevance: int, stance: str | None, *flags: str) -> Annotation:
    values: dict[str, Any] = {
        "annotator": annotator,
        "relevance": relevance,
        "stance": stance,
        "flags": flags,
        "annotated_at": AT,
    }
    return Annotation.model_validate(values)


# 9
def test_gold_on_agreement_conflict_listed_adjudication_wins() -> None:
    single = item("i-000000000001", label("ann1", 2, "supports"))
    agreed = item(
        "i-000000000002",
        label("ann1", 1, "nuanced", "conditional"),
        label("ann2", 1, "nuanced", "reported_speech"),
    )
    disputed = item("i-000000000003", label("ann1", 2, "supports"), label("ann2", 2, "contradicts"))
    settled = item(
        "i-000000000004",
        label("ann1", 2, "supports"),
        label("ann2", 2, "contradicts"),
        label("adjudication", 2, "nuanced", "irony_suspected"),
    )
    unlabelled = item("i-000000000005")

    report = settle_gold([single, agreed, disputed, settled, unlabelled])
    gold = {judged.item_id: judged.gold for judged in report.items}

    assert gold["i-000000000001"] == Label(relevance=Relevance.DIRECT, stance=Stance.SUPPORTS)
    # Flags raised by any annotator are kept: each is a hint worth measuring.
    assert gold["i-000000000002"] == Label(
        relevance=Relevance.PERIPHERAL,
        stance=Stance.NUANCED,
        flags=(Flag.CONDITIONAL, Flag.REPORTED_SPEECH),
    )
    assert gold["i-000000000003"] is None
    assert gold["i-000000000004"] == Label(
        relevance=Relevance.DIRECT, stance=Stance.NUANCED, flags=(Flag.IRONY_SUSPECTED,)
    )
    assert gold["i-000000000005"] is None
    assert [judged.item_id for judged in report.conflicts] == ["i-000000000003"]
    assert report.unlabelled == 1
    # The original labels stay in the file, next to the gold one.
    settled_after = next(j for j in report.items if j.item_id == "i-000000000004")
    assert settled_after.annotations == settled.annotations


def test_gold_conflict_on_relevance_alone() -> None:
    graded = item("i-000000000006", label("ann1", 1, "supports"), label("ann2", 2, "supports"))

    report = settle_gold([graded])

    assert report.items[0].gold is None
    assert [judged.item_id for judged in report.conflicts] == ["i-000000000006"]
