# SPDX-License-Identifier: AGPL-3.0-or-later
"""The same words already there (roadmap S21, ADR-0034 point 7). Pure, no I/O.

The duplicate check of a contribution reads the statements of its source (the one at its
submitted or final address, whatever its external id) and the statements of its person that
moderation hid or removed, on any source. Words are compared as the text check compares them
(``quote_match.bare_words``: typography, case and accents left out).

- The quote's words within a **public** statement of the person on the source: already there,
  refused (``already_present``).
- Otherwise, the quote related to a statement waits for a moderator (``overlap``), with an
  internal reason: a public statement of the person on the source that the quote holds and adds
  words to, or shares four words in a row with (``extends_public``); a statement of another
  person on the source (``other_person``); a statement of the person on the source that is not
  public (``held_entry``); a statement of the person hidden by moderation or removed for a legal
  reason, on any source (``moderated_overlap``, ``removed_legal_overlap``).
- The same words from another source are allowed (docs/11-format-entree.md §11.5).

A quote is related to a statement when they share at least four words in a row, or when the
whole quote is within the statement (a quote of fewer words, a whole quotation, too). A
statement of the person found whole within the quote counts at any length: a public one the
quote extends, and one that moderation hid or removed, or that waits, which more words around
it never publish again. The reasons and the statements stay in the check's details: a
contributor is only told that the contribution waits for a review (point 12).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum

from paroles.domain.entities import Statement
from paroles.domain.enums import CheckResult, Visibility
from paroles.domain.ids import PersonId, StatementId
from paroles.domain.quote_match import MIN_WORDS, bare_words

ALREADY_PRESENT = "already_present"
OVERLAP = "overlap"
NO_DUPLICATE = "no_duplicate"


class Overlap(StrEnum):
    """Why a quote related to a statement already there waits for a moderator; in the order
    the reasons are given, the gravest first."""

    REMOVED_LEGAL_OVERLAP = "removed_legal_overlap"
    MODERATED_OVERLAP = "moderated_overlap"
    OTHER_PERSON = "other_person"
    EXTENDS_PUBLIC = "extends_public"
    HELD_ENTRY = "held_entry"


_ORDER = {reason: rank for rank, reason in enumerate(Overlap)}
# A statement of the person that is not public, by why it is not.
_NOT_PUBLIC = {
    Visibility.HIDDEN_PENDING: Overlap.HELD_ENTRY,
    Visibility.HIDDEN_MODERATED: Overlap.MODERATED_OVERLAP,
    Visibility.REMOVED_LEGAL: Overlap.REMOVED_LEGAL_OVERLAP,
}
_MODERATED = frozenset({Visibility.HIDDEN_MODERATED, Visibility.REMOVED_LEGAL})


@dataclass(frozen=True, slots=True)
class DuplicateVerdict:
    """The result of the duplicate check, its fixed code, and what it rests on: the internal
    reasons, in their order, and the statements, ordered by id."""

    result: CheckResult
    code: str
    reasons: tuple[Overlap, ...] = ()
    statements: tuple[StatementId, ...] = ()


class _Words:
    """The words of a quote, ready to be looked for."""

    def __init__(self, text: str) -> None:
        self.words = bare_words(text)
        self.runs = frozenset(_runs(self.words))

    def within(self, other: Sequence[str]) -> bool:
        """Whether these words are, in a row, among ``other``."""
        return _contains(other, self.words)

    def related(self, other: Sequence[str]) -> bool:
        """Whether the whole quote is within ``other``, or they share MIN_WORDS words in a row."""
        return self.within(other) or not self.runs.isdisjoint(_runs(other))

    def touches(self, other: Sequence[str]) -> bool:
        """Whether the quote is related to ``other`` or holds all of it, whatever its length:
        how a statement of the person is compared."""
        return self.related(other) or _contains(self.words, other)


def _runs(words: Sequence[str]) -> Iterable[tuple[str, ...]]:
    return (tuple(words[i : i + MIN_WORDS]) for i in range(len(words) - MIN_WORDS + 1))


def _contains(haystack: Sequence[str], needle: Sequence[str]) -> bool:
    if not needle:
        return False
    # Words hold no space: a run of words is a run of the joined text, word for word.
    return f" {' '.join(needle)} " in f" {' '.join(haystack)} "


def _reason(quote: _Words, statement: Statement, person_id: PersonId) -> Overlap | None:
    """Why the quote waits because of a statement of its source; None: no reason."""
    words = bare_words(statement.text)
    if statement.person_id != person_id:
        return Overlap.OTHER_PERSON if quote.related(words) else None
    if not quote.touches(words):
        return None
    if statement.visibility is Visibility.PUBLIC:
        return Overlap.EXTENDS_PUBLIC
    return _NOT_PUBLIC[statement.visibility]


def find_duplicates(
    quote: str,
    *,
    person_id: PersonId,
    on_the_source: Iterable[Statement],
    moderated: Iterable[Statement],
) -> DuplicateVerdict:
    """The duplicate check of ``quote``, said by ``person_id``, against the statements of its
    source (whatever their person and visibility) and the statements of the person hidden or
    removed by moderation (any source)."""
    words = _Words(quote)
    present: set[StatementId] = set()
    found: dict[StatementId, Overlap] = {}
    reasons: set[Overlap] = set()
    for statement in on_the_source:
        mine = statement.person_id == person_id
        if (
            mine
            and statement.visibility is Visibility.PUBLIC
            and words.within(bare_words(statement.text))
        ):
            present.add(statement.id)
        elif (reason := _reason(words, statement, person_id)) is not None:
            found[statement.id] = reason
            reasons.add(reason)
    for statement in moderated:
        if statement.person_id != person_id or statement.visibility not in _MODERATED:
            continue
        if words.touches(bare_words(statement.text)):
            found[statement.id] = _NOT_PUBLIC[statement.visibility]
            reasons.add(_NOT_PUBLIC[statement.visibility])
    if present:
        return DuplicateVerdict(CheckResult.FAIL, ALREADY_PRESENT, (), _ordered(present))
    if found:
        return DuplicateVerdict(
            CheckResult.NEEDS_REVIEW,
            OVERLAP,
            tuple(sorted(reasons, key=_ORDER.__getitem__)),
            _ordered(found),
        )
    return DuplicateVerdict(CheckResult.PASS, NO_DUPLICATE)


def _ordered(ids: Iterable[StatementId]) -> tuple[StatementId, ...]:
    return tuple(sorted(set(ids), key=str))
