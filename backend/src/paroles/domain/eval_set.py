# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of the evaluation set (roadmap S08, docs/07-evaluation.md §7.1).

- ``hypotheses.jsonl``: the claims to test, one per line (:class:`Hypothesis`).
- ``items.jsonl``: the pool of candidate passages, one (hypothesis, passage) per line, with a
  snapshot of what the annotator saw and every annotation of it (:class:`JudgedItem`). Which
  system proposed a passage is kept apart (:class:`PoolOrigin`, ``origins.jsonl``): annotators
  never see it.
- ``dev.jsonl`` and ``test.jsonl``: the judged items of each split; ``test.jsonl`` is locked.
- ``qrels.jsonl``: graded relevance for the retrieval evaluation (:class:`Qrel`).

Annotators are named by a pseudonym only (``ann1``, ``ann2``…): the repository is public.
``adjudication`` is the reserved annotator whose label settles a disagreement.
"""

import json
from collections import Counter
from collections.abc import Iterable, Iterator
from enum import IntEnum, StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from paroles.domain.enums import SourceKind
from paroles.domain.errors import DomainError

ADJUDICATOR = "adjudication"

Qid = Annotated[str, StringConstraints(pattern=r"^Q[1-9]\d*$")]
HypothesisId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
ItemId = Annotated[str, StringConstraints(pattern=r"^i-[0-9a-f]{12}$")]
# A pseudonym, never a name or an e-mail: ``ann`` and a number, or the adjudicator.
Annotator = Annotated[str, StringConstraints(pattern=rf"^(ann[1-9]\d{{0,2}}|{ADJUDICATOR})$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class EvalSetError(DomainError):
    """A file of the evaluation set is malformed; the message names every bad line."""


class Phrasing(StrEnum):
    AFFIRMATIVE = "affirmative"
    NEGATIVE = "negative"
    MODAL = "modal"


class Relevance(IntEnum):
    """2: about the subject of the hypothesis; 1: related but peripheral; 0: off the subject."""

    OFF_SUBJECT = 0
    PERIPHERAL = 1
    DIRECT = 2


class Stance(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    NUANCED = "nuanced"
    OFF_TOPIC = "off_topic"


class Flag(StrEnum):
    REPORTED_SPEECH = "reported_speech"
    IRONY_SUSPECTED = "irony_suspected"
    CONDITIONAL = "conditional"
    QUESTION = "question"
    NEGATION_SCOPE = "negation_scope"
    NEEDS_CONTEXT = "needs_context"


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Hypothesis(_Record):
    """A claim about one person, as a user would write it."""

    id: HypothesisId
    person_qid: Qid
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    sensitive: bool
    expected_in_corpus: bool
    phrasing: Phrasing
    note: str | None = None


class Label(_Record):
    """A relevance grade and, for a relevant passage only, a stance and flags."""

    relevance: Relevance
    stance: Stance | None = None
    flags: tuple[Flag, ...] = ()

    @field_validator("flags")
    @classmethod
    def _sorted_flags(cls, flags: tuple[Flag, ...]) -> tuple[Flag, ...]:
        return tuple(sorted(set(flags)))

    @model_validator(mode="after")
    def _stance_only_if_relevant(self) -> Self:
        if self.relevance is Relevance.OFF_SUBJECT:
            if self.stance is not None:
                raise ValueError("an off-subject passage has no stance")
            if self.flags:
                raise ValueError("an off-subject passage has no flag")
        elif self.stance is None:
            raise ValueError("a stance is required when the passage is relevant")
        return self


class Annotation(Label):
    """One annotator's label of one item."""

    annotator: Annotator
    annotated_at: AwareDatetime
    note: str | None = None


class PoolItem(_Record):
    """A candidate passage for a hypothesis, with a snapshot of what the annotator sees.

    The snapshot keeps the statement, the span and the segmenter version: if the statement is
    cut again, the passage ID changes but the item can still be found in the new passages.
    """

    item_id: ItemId
    hypothesis_id: HypothesisId
    person_qid: Qid
    passage_id: UUID
    statement_id: UUID
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    segmenter_version: Text
    text: Text
    context_before: tuple[str, ...] = ()
    context_after: tuple[str, ...] = ()
    source_url: Text
    source_kind: SourceKind
    spoken: str | None = None  # as the source states it: 2025, 2025-03 or 2025-03-04


class JudgedItem(PoolItem):
    """A pool item, the labels of its annotators and, once settled, its gold label."""

    annotations: tuple[Annotation, ...] = ()
    gold: Label | None = None


class PoolOrigin(_Record):
    """Which systems proposed a pooled passage, and at which rank. Never shown to annotators."""

    item_id: ItemId
    ranks: dict[str, int]


class Qrel(_Record):
    hypothesis_id: HypothesisId
    passage_id: UUID
    relevance: Relevance


def check_unique_ids(hypotheses: Iterable[Hypothesis]) -> None:
    """Refuse two hypotheses with one ID: items would be judged against the wrong text.

    Raises:
        EvalSetError: Naming every ID given more than once.
    """
    counts = Counter(hypothesis.id for hypothesis in hypotheses)
    twice = sorted(hypothesis_id for hypothesis_id, count in counts.items() if count > 1)
    if twice:
        raise EvalSetError(f"hypothesis IDs given more than once: {', '.join(twice)}")


def dump_jsonl(records: Iterable[BaseModel]) -> Iterator[str]:
    """One compact JSON line per record, UTF-8 characters kept as they are."""
    for record in records:
        payload = record.model_dump(mode="json", exclude_none=True)
        yield json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"


def parse_jsonl[M: BaseModel](lines: Iterable[str], model: type[M], *, source: str) -> list[M]:
    """Every record of a JSON Lines file; blank lines are skipped.

    Raises:
        EvalSetError: Naming each malformed line as ``source:line: reason``.
    """
    records: list[M] = []
    errors: list[str] = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            records.append(model.model_validate(json.loads(line)))
        except json.JSONDecodeError as exc:
            errors.append(f"{source}:{number}: not JSON ({exc.msg})")
        except ValidationError as exc:
            reasons = "; ".join(
                f"{'.'.join(str(part) for part in error['loc']) or 'line'}: {error['msg']}"
                for error in exc.errors()
            )
            errors.append(f"{source}:{number}: {reasons}")
    if errors:
        raise EvalSetError("\n".join(errors))
    return records
