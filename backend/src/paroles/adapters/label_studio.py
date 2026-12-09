# SPDX-License-Identifier: AGPL-3.0-or-later
"""Label Studio, the annotation tool of the evaluation set (roadmap S08, ADR-0014).

Tasks go in as a JSON list of ``{"data": {...}}`` whose fields are the ``$variables`` of
``evals/annotation/label_studio.xml`` plus ``item_id``, which comes back unchanged in the
export. They hold what the annotator judges and nothing else: no system, rank or source.

The export read here is Label Studio's JSON export (1.23.2): one object per task, its
``annotations`` each with ``completed_by`` (the numeric ID of a Label Studio user), ``result``
(one entry per answered field; a choice stores its ``alias``) and ``was_cancelled``. User IDs
become pseudonyms through a mapping given at import: names and e-mails never enter the files.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID
from xml.sax.saxutils import quoteattr

from pydantic import TypeAdapter, ValidationError

from paroles.domain.errors import DomainError
from paroles.domain.eval_set import (
    ADJUDICATOR,
    Annotation,
    Annotator,
    Hypothesis,
    ItemId,
    JudgedItem,
)
from paroles.domain.eval_topics import SampledPassage
from paroles.domain.topics import Taxonomy

TASK_FIELDS = ("item_id", "hypothesis", "context_before", "passage", "context_after", "earlier")
_PSEUDONYM: TypeAdapter[str] = TypeAdapter(Annotator)
_ITEM_ID: TypeAdapter[str] = TypeAdapter(ItemId)


class LabelStudioError(DomainError):
    """Tasks cannot be written, or an export cannot be read; the message names every task."""


@dataclass(frozen=True, slots=True)
class LabelStudioImport:
    labels: list[tuple[str, Annotation]]  # (item ID, label)
    cancelled: int  # annotations skipped by the annotator


def to_tasks(
    items: Sequence[JudgedItem], hypotheses: Sequence[Hypothesis], *, show_earlier: bool = False
) -> list[dict[str, Any]]:
    """One task per item; ``show_earlier`` adds the labels so far (for the adjudication).

    Raises:
        LabelStudioError: If an item is about a hypothesis missing from ``hypotheses``.
    """
    texts = {hypothesis.id: hypothesis.text for hypothesis in hypotheses}
    missing = sorted({item.hypothesis_id for item in items} - texts.keys())
    if missing:
        raise LabelStudioError(f"unknown hypotheses: {', '.join(missing)}")
    return [
        {
            "data": {
                "item_id": item.item_id,
                "hypothesis": texts[item.hypothesis_id],
                "context_before": "\n\n".join(item.context_before),
                "passage": item.text,
                "context_after": "\n\n".join(item.context_after),
                "earlier": _earlier(item) if show_earlier else "",
            }
        }
        for item in items
    ]


def _earlier(item: JudgedItem) -> str:
    labels = []
    for annotation in item.annotations:
        if annotation.annotator == ADJUDICATOR:
            continue
        label = f"{annotation.annotator} : {int(annotation.relevance)}"
        if annotation.stance is not None:
            label += f", {annotation.stance}"
        if annotation.flags:
            label += f" ({', '.join(annotation.flags)})"
        labels.append(label)
    return "Étiquettes précédentes : " + " ; ".join(labels)


def from_export(export: object, *, annotators: Mapping[int, str]) -> LabelStudioImport:
    """The labels of a JSON export (the parsed file), with their item IDs.

    Raises:
        LabelStudioError: If a pseudonym is malformed, if the export is not a list of tasks,
            or naming every task whose annotations cannot be read: unknown user, missing
            relevance, unknown choice, stance on an off-subject passage, item ID absent or
            malformed, unexpected shape.
    """
    for pseudonym in annotators.values():
        try:
            _PSEUDONYM.validate_python(pseudonym)
        except ValidationError:
            raise LabelStudioError(
                f"{pseudonym!r} is not a pseudonym: use ann1, ann2… or {ADJUDICATOR}"
            ) from None
    if not isinstance(export, list):
        raise LabelStudioError("the file is not a JSON list of tasks: use Export > JSON")
    labels: list[tuple[str, Annotation]] = []
    errors: list[str] = []
    cancelled = 0
    for index, task in enumerate(export, start=1):
        if not isinstance(task, dict):
            errors.append(f"task {index} of the file: not an object")
            continue
        where = f"task {task.get('id')}"
        data = task.get("data")
        try:
            item_id = _ITEM_ID.validate_python(
                data.get("item_id") if isinstance(data, dict) else None
            )
        except ValidationError:
            errors.append(f"{where}: no valid item_id in its data")
            continue
        annotations = task.get("annotations", [])
        if not isinstance(annotations, list):
            errors.append(f"{where}: its annotations are not a list")
            continue
        for annotation in annotations:
            if isinstance(annotation, dict) and annotation.get("was_cancelled"):
                cancelled += 1
                continue
            try:
                labels.append((item_id, _label(annotation, annotators)))
            except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
                errors.append(f"{where}: {_reason(exc)}")
    if errors:
        raise LabelStudioError("\n".join(errors))
    return LabelStudioImport(labels=labels, cancelled=cancelled)


def _label(annotation: Any, annotators: Mapping[int, str]) -> Annotation:
    """One annotation of the export as a label; any unexpected shape raises."""
    user = annotation.get("completed_by")
    if not isinstance(user, int) or user not in annotators:
        raise ValueError(f"user {user} has no pseudonym: map it with --annotator {user}=annN")
    answers = {result["from_name"]: result["value"] for result in annotation.get("result", [])}
    if not answers.get("relevance", {}).get("choices"):
        raise ValueError("no relevance")
    stance = (answers.get("stance", {}).get("choices") or [None])[0]
    note = "\n".join(answers.get("note", {}).get("text", [])) or None
    return Annotation.model_validate(
        {
            "annotator": annotators[user],
            "relevance": int(answers["relevance"]["choices"][0]),
            "stance": stance,
            "flags": answers.get("flags", {}).get("choices", []),
            "note": note,
            "annotated_at": datetime.fromisoformat(
                annotation.get("updated_at") or annotation["created_at"]
            ),
        }
    )


def _reason(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'label'}: {error['msg']}"
            for error in exc.errors()
        )
    return str(exc)


# --- Themes (roadmap S14): one annotator ticks the themes of each passage --------------------

# The alias of the choice "none of these themes": an explicit answer, unlike an empty one.
NO_TOPIC = "none"


def topic_tasks(sample: Sequence[SampledPassage]) -> list[dict[str, Any]]:
    """One task per passage of the sample: its words, and its ID as ``item_id``."""
    return [
        {"data": {"item_id": str(passage.passage_id), "passage": passage.text}}
        for passage in sample
    ]


def topics_labeling_config(taxonomy: Taxonomy) -> str:
    """The labelling config of the themes: one choice per theme of the taxonomy, with its
    definition, and "none of these themes". A choice stores its alias, the slug."""
    choices = "\n".join(
        f"    <Choice alias={quoteattr(topic.slug)}"
        f" value={quoteattr(f'{topic.label_fr} : {topic.definition_fr}')}/>"
        for topic in taxonomy.topics
    )
    return f"""<!--
  Labeling config of the themes (roadmap S14), generated by `paroles eval topics-sample` from
  topics.yaml (taxonomy {taxonomy.version}): do not edit by hand. A choice stores its alias.
-->
<View>
  <Header value="Passage" size="3"/>
  <Text name="passage" value="$passage"/>

  <Choices name="topics" toName="passage" choice="multiple" required="true"
           requiredMessage="Cochez les thèmes du passage, ou « Aucun de ces thèmes ».">
    <Header value="De quels thèmes le passage traite-t-il vraiment ?" size="4"/>
{choices}
    <Choice alias="{NO_TOPIC}" value="Aucun de ces thèmes"/>
  </Choices>
</View>
"""


def topics_from_export(export: object, slugs: Collection[str]) -> dict[UUID, tuple[str, ...]]:
    """The themes ticked for each passage of a JSON export, sorted; ``()`` for "none".

    Raises:
        LabelStudioError: If the export is not a list of tasks, or naming every task that is
            not annotated exactly once with themes of ``slugs``.
    """
    if not isinstance(export, list):
        raise LabelStudioError("the file is not a JSON list of tasks: use Export > JSON")
    themes: dict[UUID, tuple[str, ...]] = {}
    errors: list[str] = []
    for index, task in enumerate(export, start=1):
        where = f"task {task.get('id', index) if isinstance(task, dict) else index}"
        try:
            passage_id, chosen = _topics_of(task, slugs)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            errors.append(f"{where}: {exc}")
            continue
        if passage_id in themes:
            errors.append(f"{where}: passage {passage_id} is in the export twice")
            continue
        themes[passage_id] = chosen
    if errors:
        raise LabelStudioError("\n".join(errors))
    return themes


def _topics_of(task: Any, slugs: Collection[str]) -> tuple[UUID, tuple[str, ...]]:
    """The passage and the themes of one task; any unexpected shape raises."""
    data = task.get("data")
    try:
        passage_id = UUID(data["item_id"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("no valid item_id in its data") from None
    done = [
        annotation
        for annotation in task.get("annotations") or []
        if not (isinstance(annotation, dict) and annotation.get("was_cancelled"))
    ]
    if not done:
        raise ValueError("not annotated")
    if len(done) > 1:
        raise ValueError(f"annotated {len(done)} times, once is expected")
    answers = {result["from_name"]: result["value"] for result in done[0].get("result", [])}
    chosen = set(answers.get("topics", {}).get("choices") or [])
    if not chosen:
        raise ValueError("no theme chosen (choose 'none of these themes' when none fits)")
    if NO_TOPIC in chosen:
        if len(chosen) > 1:
            raise ValueError("both themes and 'none of these themes'")
        return passage_id, ()
    unknown = sorted(chosen - set(slugs))
    if unknown:
        raise ValueError(f"unknown theme {', '.join(unknown)}")
    return passage_id, tuple(sorted(chosen))
