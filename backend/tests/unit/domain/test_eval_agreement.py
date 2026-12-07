# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agreement of the annotators of an evaluation set (roadmap S08, docs/07-evaluation.md §7.1)."""

from datetime import UTC, datetime

import pytest

from paroles.domain.eval_agreement import measure_agreement
from paroles.domain.eval_set import Annotation, JudgedItem

AT = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


def item(n: int, *labels: tuple[str, int, str | None]) -> JudgedItem:
    return JudgedItem.model_validate(
        {
            "item_id": f"i-{n:012x}",
            "hypothesis_id": "v1-001",
            "person_qid": "Q42",
            "passage_id": f"01938c3e-0000-7000-8000-{n:012x}",
            "statement_id": f"01938c3e-0000-7000-8000-{n:012x}",
            "segmenter_version": "1",
            "text": "Un passage.",
            "source_url": "https://example.org/seance",
            "source_kind": "parliament_record",
            "annotations": [
                Annotation.model_validate(
                    {"annotator": who, "relevance": grade, "stance": stance, "annotated_at": AT}
                )
                for who, grade, stance in labels
            ],
        }
    )


def test_stance_alpha_counts_only_passages_both_annotators_found_relevant() -> None:
    """Agreeing that a passage is off the subject says nothing of the stance labels.

    90 passages both annotators judged off the subject, and 10 relevant ones on which the
    stances agree no better than chance: 4 agreements, 6 disagreements. Stance alpha:
    totals supports 10, contradicts 10 (n = 20); 1 - 19 * 12 / (400 - 200) = -0.14.
    """
    off = [item(n, ("ann1", 0, None), ("ann2", 0, None)) for n in range(90)]
    pairs = [("supports", "supports")] * 2 + [("contradicts", "contradicts")] * 2
    pairs += [("supports", "contradicts")] * 3 + [("contradicts", "supports")] * 3
    relevant = [
        item(90 + n, ("ann1", 2, first), ("ann2", 2, second))
        for n, (first, second) in enumerate(pairs)
    ]

    report = measure_agreement([*off, *relevant], [])

    assert report.stance_units == 10
    assert report.stance_alpha == pytest.approx(-0.14)
    # With off_subject as a value, the 90 agreements hide it.
    assert report.label_alpha is not None
    assert report.label_alpha > 0.67  # the threshold of the guide


def test_agreement_leaves_out_the_adjudicator() -> None:
    settled = item(
        1, ("ann1", 2, "supports"), ("ann2", 2, "contradicts"), ("adjudication", 2, "nuanced")
    )
    agreed = item(2, ("ann1", 2, "supports"), ("ann2", 2, "supports"))
    once = item(3, ("ann1", 1, "nuanced"), ("adjudication", 1, "nuanced"))

    report = measure_agreement([settled, agreed, once], [])

    assert report.double == 2  # the adjudicator is not a second annotator
    assert report.stance_units == 2
    # supports 3, contradicts 1 (n = 4), one disagreeing pair: 1 - 3 * 2 / (16 - 10) = 0.
    assert report.stance_alpha == pytest.approx(0.0)
