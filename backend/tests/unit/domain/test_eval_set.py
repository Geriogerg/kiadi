# SPDX-License-Identifier: AGPL-3.0-or-later
"""Schema of the evaluation set files (roadmap S08, docs/07-evaluation.md §7.1)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from paroles.domain.eval_set import (
    Annotation,
    EvalSetError,
    Flag,
    Hypothesis,
    JudgedItem,
    Stance,
    check_unique_ids,
    dump_jsonl,
    parse_jsonl,
)

AT = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


def hypothesis(**overrides: Any) -> dict[str, Any]:
    return {
        "id": "v1-001",
        "person_qid": "Q42",
        "text": "veut augmenter le salaire minimum",
        "sensitive": False,
        "expected_in_corpus": True,
        "phrasing": "affirmative",
    } | overrides


def annotation(**overrides: Any) -> dict[str, Any]:
    return {
        "annotator": "ann1",
        "relevance": 2,
        "stance": "supports",
        "flags": [],
        "annotated_at": AT.isoformat(),
    } | overrides


def judged_item(**overrides: Any) -> dict[str, Any]:
    return {
        "item_id": "i-0123456789ab",
        "hypothesis_id": "v1-001",
        "person_qid": "Q42",
        "passage_id": "01938c3e-0000-7000-8000-000000000001",
        "statement_id": "01938c3e-0000-7000-8000-000000000002",
        "char_start": 0,
        "char_end": 42,
        "segmenter_version": "sentences/1",
        "text": "Écoutez : nous proposons d'augmenter le salaire minimum.",
        "context_before": ["Avant."],
        "context_after": [],
        "source_url": "https://www.assemblee-nationale.fr/dyn/17/comptes-rendus/seance/x",
        "source_kind": "parliament_record",
        "spoken": "2025-03-04",
        "annotations": [],
    } | overrides


# 1
def test_hypothesis_rejects_unknown_fields_and_bad_qid() -> None:
    assert Hypothesis.model_validate(hypothesis()).person_qid == "Q42"

    with pytest.raises(ValidationError, match="extra"):
        Hypothesis.model_validate(hypothesis(label="supports"))
    with pytest.raises(ValidationError, match="person_qid"):
        Hypothesis.model_validate(hypothesis(person_qid="42"))
    with pytest.raises(ValidationError, match="phrasing"):
        Hypothesis.model_validate(hypothesis(phrasing="ironic"))
    with pytest.raises(ValidationError, match="text"):
        Hypothesis.model_validate(hypothesis(text="  "))


# 2
def test_annotation_requires_stance_iff_relevant() -> None:
    assert Annotation.model_validate(annotation()).stance is Stance.SUPPORTS
    off = Annotation.model_validate(annotation(relevance=0, stance=None))
    assert off.stance is None

    with pytest.raises(ValidationError, match="stance is required"):
        Annotation.model_validate(annotation(relevance=1, stance=None))
    with pytest.raises(ValidationError, match="no stance"):
        Annotation.model_validate(annotation(relevance=0, stance="contradicts"))
    with pytest.raises(ValidationError, match="no flag"):
        Annotation.model_validate(annotation(relevance=0, stance=None, flags=["question"]))
    with pytest.raises(ValidationError, match="relevance"):
        Annotation.model_validate(annotation(relevance=3))


# 3
def test_annotation_flags_and_annotator_pseudonym() -> None:
    flagged = Annotation.model_validate(
        annotation(stance="nuanced", flags=["reported_speech", "conditional", "reported_speech"])
    )
    assert flagged.flags == (Flag.CONDITIONAL, Flag.REPORTED_SPEECH)  # sorted, unique
    assert Annotation.model_validate(annotation(annotator="adjudication")).annotator == (
        "adjudication"
    )

    with pytest.raises(ValidationError, match="flags"):
        Annotation.model_validate(annotation(flags=["sarcasm"]))
    # A public repository: annotators appear under a pseudonym only, never a name or an e-mail.
    for name in ("gregoire", "someone@example.org", "Ann1", "ann"):
        with pytest.raises(ValidationError, match="annotator"):
            Annotation.model_validate(annotation(annotator=name))
    with pytest.raises(ValidationError, match="annotated_at"):
        Annotation.model_validate(annotation(annotated_at="2026-12-07T10:00:00"))


# 4
def test_jsonl_round_trip_and_line_numbered_errors() -> None:
    item = JudgedItem.model_validate(
        judged_item(annotations=[annotation(), annotation(annotator="ann2", stance="nuanced")])
    )
    lines = list(dump_jsonl([item, item]))

    assert all(line.endswith("\n") and line.count("\n") == 1 for line in lines)
    assert "Écoutez" in lines[0]  # real characters, not \u escapes
    assert parse_jsonl(lines, JudgedItem, source="items.jsonl") == [item, item]
    assert parse_jsonl(["\n", *lines[:1]], JudgedItem, source="items.jsonl") == [item]

    broken = [lines[0], "{not json\n", lines[0].replace('"relevance":2', '"relevance":7')]
    with pytest.raises(EvalSetError) as error:
        parse_jsonl(broken, JudgedItem, source="items.jsonl")
    message = str(error.value)
    assert "items.jsonl:2:" in message
    assert "items.jsonl:3:" in message
    assert "items.jsonl:1:" not in message


def test_hypothesis_ids_must_be_unique() -> None:
    first = Hypothesis.model_validate(hypothesis())
    copy = Hypothesis.model_validate(hypothesis(text="un copier-coller mal relu"))
    other = Hypothesis.model_validate(hypothesis(id="v1-002"))

    check_unique_ids([first, other])
    with pytest.raises(EvalSetError, match="v1-001"):
        check_unique_ids([first, other, copy])
