# SPDX-License-Identifier: AGPL-3.0-or-later
"""What changed between two versions of a statement (roadmap S13, ADR-0024).

A revision stores a full snapshot of the statement. The public history shows the difference
between two snapshots for the fields a reader sees: the words, the date, the verification level
and the language. Every other field (identifiers, offsets, visibility) is internal: a change to
one of them is reported as a technical change, without its value.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from difflib import SequenceMatcher
from enum import StrEnum
from typing import Any

from paroles.domain.dates import format_partial_date
from paroles.domain.enums import DatePrecision
from paroles.domain.ids import UserId

# Words and the spaces between them: joined again, the tokens give the text back unchanged.
_TOKEN = re.compile(r"\s+|\S+")

# Fields shown by name with their old and new values, in the order of the page.
_SHOWN = ("verification_level", "language")
# Compared on their own (the words, the date) or changed by every write (the number).
_HANDLED = frozenset({"text", "spoken_at", "spoken_at_precision", "current_revision", *_SHOWN})


@dataclass(frozen=True, slots=True)
class Revision:
    """One stored version of a versioned entity: its snapshot, who wrote it and why."""

    number: int
    data: Mapping[str, Any]
    author_id: UserId
    reason: str
    created_at: datetime


class DiffOp(StrEnum):
    EQUAL = "equal"
    INSERT = "insert"
    DELETE = "delete"


@dataclass(frozen=True, slots=True)
class DiffRun:
    """Consecutive words kept, added or removed."""

    op: DiffOp
    text: str


@dataclass(frozen=True, slots=True)
class FieldChange:
    field: str
    old: str | None
    new: str | None


@dataclass(frozen=True, slots=True)
class StatementChanges:
    """``text`` is None when the words did not change; ``technical`` tells that an internal
    field did."""

    text: tuple[DiffRun, ...] | None
    fields: tuple[FieldChange, ...]
    technical: bool


def word_diff(old: str, new: str) -> tuple[DiffRun, ...]:
    """The runs of words that turn ``old`` into ``new``.

    The runs without the insertions give ``old`` back, those without the deletions give ``new``.
    """
    before, after = _TOKEN.findall(old), _TOKEN.findall(new)
    runs: list[DiffRun] = []

    def add(op: DiffOp, tokens: list[str]) -> None:
        text = "".join(tokens)
        if not text:
            return
        if runs and runs[-1].op is op:
            text = runs.pop().text + text
        runs.append(DiffRun(op, text))

    matcher = SequenceMatcher(None, before, after, autojunk=False)
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag == "equal":
            add(DiffOp.EQUAL, before[old_start:old_end])
            continue
        add(DiffOp.DELETE, before[old_start:old_end])
        add(DiffOp.INSERT, after[new_start:new_end])
    return tuple(runs)


def statement_changes(old: Mapping[str, Any], new: Mapping[str, Any]) -> StatementChanges:
    """What a reader may know of the change from one stored snapshot of a statement to the next."""
    fields = []
    dates = _spoken_date(old), _spoken_date(new)
    if dates[0] != dates[1]:
        fields.append(FieldChange("spoken_date", *dates))
    fields.extend(
        FieldChange(name, old.get(name), new.get(name))
        for name in _SHOWN
        if old.get(name) != new.get(name)
    )
    return StatementChanges(
        text=None if old["text"] == new["text"] else word_diff(old["text"], new["text"]),
        fields=tuple(fields),
        technical=any(
            old.get(name) != new.get(name) for name in (old.keys() | new.keys()) - _HANDLED
        ),
    )


def _spoken_date(snapshot: Mapping[str, Any]) -> str | None:
    """The date of a snapshot with only its known parts, as ``Statement.spoken_display``."""
    spoken_at, precision = snapshot.get("spoken_at"), snapshot.get("spoken_at_precision")
    if spoken_at is None or precision is None:
        return None
    day = datetime.fromisoformat(spoken_at).astimezone(UTC).date()
    return format_partial_date(day, DatePrecision(precision))
