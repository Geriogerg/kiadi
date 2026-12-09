# SPDX-License-Identifier: AGPL-3.0-or-later
"""Label Studio for the themes (roadmap S14): tasks, labelling config and export."""

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from paroles.adapters.label_studio import (
    NO_TOPIC,
    LabelStudioError,
    topic_tasks,
    topics_from_export,
    topics_labeling_config,
)
from paroles.adapters.sources.registry_files import load_topics
from paroles.domain.eval_topics import SampledPassage
from paroles.domain.topics import Taxonomy

TAXONOMY = Taxonomy(load_topics(Path(__file__).parents[1] / "fixtures" / "topics" / "topics.yaml"))
FIRST, SECOND = UUID(int=1), UUID(int=2)
SAMPLE = [
    SampledPassage(passage_id=FIRST, text="Les urgences de l'hôpital ferment la nuit."),
    SampledPassage(passage_id=SECOND, text="La séance est suspendue."),
]


def _annotated(passage_id: UUID, *choices: str, cancelled: bool = False) -> dict[str, Any]:
    return {
        "id": passage_id.int,
        "data": {"item_id": str(passage_id), "passage": "…"},
        "annotations": [
            {
                "completed_by": 1,
                "was_cancelled": cancelled,
                "result": [
                    {"from_name": "topics", "type": "choices", "value": {"choices": list(choices)}}
                ],
            }
        ],
    }


def test_topic_tasks_and_export_round_trip() -> None:
    tasks = topic_tasks(SAMPLE)

    assert tasks == [
        {"data": {"item_id": str(FIRST), "passage": "Les urgences de l'hôpital ferment la nuit."}},
        {"data": {"item_id": str(SECOND), "passage": "La séance est suspendue."}},
    ]
    export = [_annotated(FIRST, "sante", "ecole"), _annotated(SECOND, NO_TOPIC)]
    assert topics_from_export(export, TAXONOMY.slugs) == {
        FIRST: ("ecole", "sante"),
        SECOND: (),  # "none of these themes" is an answer; no answer at all is not
    }


def test_an_export_that_cannot_be_trusted_names_every_task() -> None:
    export = [
        _annotated(FIRST, "sante", "inconnu"),
        _annotated(SECOND, NO_TOPIC, "sante"),
        _annotated(UUID(int=3)),
        _annotated(UUID(int=4), "sante", cancelled=True),
        {"id": 5, "data": {}, "annotations": []},
        {**_annotated(UUID(int=6), "sante"), "annotations": [{}, {}]},
    ]

    with pytest.raises(LabelStudioError) as caught:
        topics_from_export(export, TAXONOMY.slugs)

    assert str(caught.value).splitlines() == [
        "task 1: unknown theme inconnu",
        "task 2: both themes and 'none of these themes'",
        "task 3: no theme chosen (choose 'none of these themes' when none fits)",
        "task 4: not annotated",
        "task 5: no valid item_id in its data",
        "task 6: annotated 2 times, once is expected",
    ]
    with pytest.raises(LabelStudioError, match="JSON list"):
        topics_from_export({"tasks": []}, TAXONOMY.slugs)


def test_the_labelling_config_lists_every_topic() -> None:
    root = ET.fromstring(topics_labeling_config(TAXONOMY))  # noqa: S314 (generated just above)

    (choices,) = root.iter("Choices")
    listed = [(choice.get("alias"), choice.get("value")) for choice in choices.iter("Choice")]
    assert (choices.get("name"), choices.get("toName"), choices.get("choice")) == (
        "topics",
        "passage",
        "multiple",
    )
    assert choices.get("required") == "true"
    assert [alias for alias, _ in listed] == [*TAXONOMY.slugs, NO_TOPIC]
    assert listed[1] == (
        "sante",
        "Santé : L'hôpital, les urgences, la maternité, les médecins et les déserts médicaux.",
    )
    assert [text.get("value") for text in root.iter("Text")] == ["$passage"]
