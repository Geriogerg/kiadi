# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tasks for Label Studio and its JSON export (roadmap S08, ADR-0014).

The export shape is the one of Label Studio 1.23.2 (``GET /api/projects/{id}/export``,
``exportType=JSON``): ``completed_by`` is the user's numeric ID, a choice stores its ``alias``.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from defusedxml import ElementTree

from paroles.adapters.label_studio import TASK_FIELDS, LabelStudioError, from_export, to_tasks
from paroles.domain.eval_set import (
    Annotation,
    Flag,
    Hypothesis,
    JudgedItem,
    Phrasing,
    Relevance,
    Stance,
)

CONFIG = Path(__file__).resolve().parents[3] / "evals" / "annotation" / "label_studio.xml"
AT = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
HYPOTHESIS = Hypothesis(
    id="v1-001",
    person_qid="Q42",
    text="Personne A veut augmenter le salaire minimum",
    sensitive=False,
    expected_in_corpus=True,
    phrasing=Phrasing.AFFIRMATIVE,
)


def judged(**overrides: Any) -> JudgedItem:
    return JudgedItem.model_validate(
        {
            "item_id": "i-0123456789ab",
            "hypothesis_id": "v1-001",
            "person_qid": "Q42",
            "passage_id": "01938c3e-0000-7000-8000-000000000001",
            "statement_id": "01938c3e-0000-7000-8000-000000000002",
            "segmenter_version": "1",
            "text": "Nous proposons d'augmenter le salaire minimum.",
            "context_before": ["Premier.", "Personne B : Second."],
            "context_after": ["Après."],
            "source_url": "https://example.org/seance",
            "source_kind": "parliament_record",
        }
        | overrides
    )


# 14
def test_tasks_hide_origin_and_carry_context() -> None:
    tasks = to_tasks([judged()], [HYPOTHESIS])

    assert tasks == [
        {
            "data": {
                "item_id": "i-0123456789ab",
                "hypothesis": "Personne A veut augmenter le salaire minimum",
                "context_before": "Premier.\n\nPersonne B : Second.",
                "passage": "Nous proposons d'augmenter le salaire minimum.",
                "context_after": "Après.",
                "earlier": "",
            }
        }
    ]
    assert set(tasks[0]["data"]) == set(TASK_FIELDS)
    shown = json.dumps(tasks)
    for hidden in ("lexical", "dense", "hybrid", "rank", "passage_id", "source_url", "Q42"):
        assert hidden not in shown


def test_adjudication_tasks_show_the_earlier_labels() -> None:
    labels = [
        Annotation(
            annotator="ann1",
            relevance=Relevance.DIRECT,
            stance=Stance.SUPPORTS,
            flags=(Flag.CONDITIONAL,),
            annotated_at=AT,
        ),
        Annotation(annotator="ann2", relevance=Relevance.OFF_SUBJECT, annotated_at=AT),
        # An earlier adjudication is not one of the labels to settle.
        Annotation(
            annotator="adjudication",
            relevance=Relevance.DIRECT,
            stance=Stance.NUANCED,
            annotated_at=AT,
        ),
    ]

    tasks = to_tasks([judged(annotations=labels)], [HYPOTHESIS], show_earlier=True)

    assert tasks[0]["data"]["earlier"] == (
        "Étiquettes précédentes : ann1 : 2, supports (conditional) ; ann2 : 0"
    )
    with pytest.raises(LabelStudioError, match="v1-002"):
        to_tasks([judged(hypothesis_id="v1-002")], [HYPOTHESIS])


def result(name: str, *choices: str) -> dict[str, Any]:
    return {
        "id": f"r-{name}",
        "type": "choices",
        "value": {"choices": list(choices)},
        "origin": "manual",
        "to_name": "passage",
        "from_name": name,
    }


def annotation(user: int, *results: dict[str, Any], cancelled: bool = False) -> dict[str, Any]:
    return {
        "id": 500 + user,
        "completed_by": user,
        "result": list(results),
        "was_cancelled": cancelled,
        "ground_truth": False,
        "created_at": "2026-12-07T10:00:00.123456Z",
        "updated_at": "2026-12-07T10:02:13.654321Z",
        "lead_time": 41.27,
        "task": 123,
        "project": 7,
    }


def task(task_id: int, item_id: str, *annotations: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": task_id,
        "annotations": list(annotations),
        "drafts": [],
        "predictions": [],
        "data": {"item_id": item_id, "passage": "…", "hypothesis": "…"},
        "meta": {},
        "inner_id": 1,
        "project": 7,
    }


NOTE = {
    "id": "r-note",
    "type": "textarea",
    "value": {"text": ["à revoir"]},
    "origin": "manual",
    "to_name": "passage",
    "from_name": "note",
}


# 15
def test_import_export_maps_choices_and_rejects_unknown_labels() -> None:
    export = [
        task(
            123,
            "i-0123456789ab",
            annotation(
                2,
                result("relevance", "2"),
                result("stance", "nuanced"),
                result("flags", "reported_speech", "conditional"),
                NOTE,
            ),
            annotation(3, result("relevance", "0")),
            annotation(4, cancelled=True),  # skipped: not a label
        )
    ]

    imported = from_export(export, annotators={2: "ann1", 3: "ann2"})

    moment = datetime(2026, 12, 7, 10, 2, 13, 654321, tzinfo=UTC)
    assert imported.labels == [
        (
            "i-0123456789ab",
            Annotation(
                annotator="ann1",
                relevance=Relevance.DIRECT,
                stance=Stance.NUANCED,
                flags=(Flag.CONDITIONAL, Flag.REPORTED_SPEECH),
                note="à revoir",
                annotated_at=moment,
            ),
        ),
        (
            "i-0123456789ab",
            Annotation(annotator="ann2", relevance=Relevance.OFF_SUBJECT, annotated_at=moment),
        ),
    ]
    assert imported.cancelled == 1

    broken = [
        task(124, "i-0123456789ac", annotation(9, result("relevance", "1"))),
        task(125, "i-0123456789ad", annotation(2, result("relevance", "1"), result("stance", "x"))),
        task(126, "i-0123456789ae", annotation(2, result("stance", "supports"))),
        task(
            127,
            "i-0123456789af",
            annotation(2, result("relevance", "0"), result("stance", "nuanced")),
        ),
        task(128, "not-an-item", annotation(2, result("relevance", "0"))),
    ]
    with pytest.raises(LabelStudioError) as error:
        from_export(broken, annotators={2: "ann1"})
    message = str(error.value)
    assert "task 124: user 9 has no pseudonym" in message
    assert "task 125: " in message
    assert "stance" in message
    assert "task 126: no relevance" in message
    assert "task 127: " in message
    assert "task 128: " in message
    with pytest.raises(LabelStudioError, match="pseudonym"):
        from_export([], annotators={2: "gregoire"})


# 16
def test_labeling_config_lists_exactly_the_schema_labels() -> None:
    root = ElementTree.parse(CONFIG).getroot()
    choices = {node.get("name"): node for node in root.iter("Choices")}

    def aliases(name: str) -> set[str | None]:
        return {choice.get("alias") for choice in choices[name].iter("Choice")}

    assert set(choices) == {"relevance", "stance", "flags"}
    assert aliases("relevance") == {str(int(grade)) for grade in Relevance}
    assert aliases("stance") == {str(stance) for stance in Stance}
    assert aliases("flags") == {str(flag) for flag in Flag}
    assert choices["relevance"].get("required") == "true"
    assert choices["flags"].get("choice") == "multiple"
    for name in ("stance", "flags"):
        assert choices[name].get("visibleWhen") == "choice-selected"
        assert choices[name].get("whenTagName") == "relevance"
        assert choices[name].get("whenChoiceValue") == "1,2"  # no space: not trimmed
    assert choices["stance"].get("required") == "true"  # only while it is shown
    # A displayed label equal to another choice's alias would confuse the visibility rule.
    for node in choices.values():
        values = {choice.get("value") for choice in node.iter("Choice")}
        assert not values & {choice.get("alias") for choice in node.iter("Choice")}
    shown = {node.get("value") for node in root.iter("Text")}
    assert shown == {f"${field}" for field in TASK_FIELDS if field != "item_id"}
    for header in root.iter("Header"):
        assert 1 <= int(header.get("size", "4")) <= 5  # Label Studio clamps to 1..5


def test_an_export_of_unexpected_shape_is_reported_not_a_crash() -> None:
    with pytest.raises(LabelStudioError, match="a JSON list of tasks"):
        from_export({"sha256": "0"}, annotators={2: "ann1"})
    empty_choice = annotation(2, result("relevance"))  # no choice selected
    odd = [
        1,
        {"id": 130, "data": None, "annotations": []},
        task(131, "i-0123456789ab", empty_choice),
        task(132, "i-0123456789ab", {"completed_by": 2, "result": "x"}),
    ]
    with pytest.raises(LabelStudioError) as error:
        from_export(odd, annotators={2: "ann1"})
    message = str(error.value)
    assert "task 1 of the file: not an object" in message
    assert "task 130: no valid item_id" in message
    assert "task 131: " in message
    assert "task 132: " in message
