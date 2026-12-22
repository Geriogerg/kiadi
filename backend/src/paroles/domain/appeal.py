# SPDX-License-Identifier: AGPL-3.0-or-later
"""Appeals of a moderator's decision (roadmap S25c, ADR-0036). Pure functions, no I/O.

A contributor may contest, once, a decision a person took on what they brought: the refusal
of a contribution (or of a proposed person), or the hiding of their statement. The appeal is
sent from the contribution's page within six months of the decision, against the decision the
page shows; a moderator answers it, and that answer is final. An automatic refusal is not
appealed (its words may be sent again), nor is a legal removal on the site (⚠️ lawyer: its
mail gives the outside redress).

What a contributor writes in an appeal is read by the moderators only: an error names the rule
that refused it, never the text.
"""

import calendar
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from enum import Enum, StrEnum

from paroles.domain.enums import AppealStatus, DecisionTarget, ModerationActionKind
from paroles.domain.errors import AppealRefusal, InvalidTransition, InvariantViolationError
from paroles.domain.hypothesis import has_hidden_characters
from paroles.domain.ids import AppealId, ContributionId, ModerationActionId, UserId
from paroles.domain.moderation import (
    APPEAL_WINDOW_MONTHS,
    ModerationAction,
    has_console_controls,
    unix_line_breaks,
)

# What a contributor writes to contest a decision, in characters once trimmed.
EXPLANATION_MAX_CHARS = 2000

# The decisions a contributor may contest: a person's refusal of their contribution, the hiding
# of their statement, or the withdrawal of their whole batch (S37) (Q12: a legal removal is not
# appealed on the site).
APPEALABLE: frozenset[tuple[DecisionTarget, ModerationActionKind]] = frozenset(
    {
        (DecisionTarget.CONTRIBUTION, ModerationActionKind.REJECT),
        (DecisionTarget.CONTRIBUTION, ModerationActionKind.HIDE),
        (DecisionTarget.STATEMENT, ModerationActionKind.HIDE),
    }
)

# How an answer closes an appeal: the decision contested is lifted, or kept.
_REVERSED_BY = frozenset({ModerationActionKind.APPROVE, ModerationActionKind.RESTORE})
_UPHELD_BY = frozenset(
    {ModerationActionKind.REJECT, ModerationActionKind.UPHOLD, ModerationActionKind.REMOVE_LEGAL}
)


def clean_explanation(text: str) -> str:
    """What a contributor wrote to contest a decision, as stored: its line breaks made line
    feeds, trimmed.

    Raises:
        InvariantViolationError: If it is blank, too long or holds a character nobody sees.
            The message never holds the text.
    """
    text = unix_line_breaks(text)
    if has_hidden_characters(text) or has_console_controls(text):
        raise InvariantViolationError("The appeal holds invisible or unassigned characters.")
    trimmed = text.strip()
    if not trimmed:
        raise InvariantViolationError("An appeal needs its explanation.")
    if len(trimmed) > EXPLANATION_MAX_CHARS:
        raise InvariantViolationError(
            f"An appeal must hold at most {EXPLANATION_MAX_CHARS} characters."
        )
    return trimmed


def last_day(decided_at: datetime) -> date:
    """The last day a decision taken at ``decided_at`` may be appealed: the UTC day six months
    later (the last day of a shorter month when it has no such day).

    Raises:
        InvariantViolationError: If ``decided_at`` has no time zone.
    """
    if decided_at.tzinfo is None:
        raise InvariantViolationError("The time of a decision needs its time zone.")
    day = decided_at.astimezone(UTC).date()
    months = day.month - 1 + APPEAL_WINDOW_MONTHS
    year, month = day.year + months // 12, months % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def appeal_deadline(decided_at: datetime) -> datetime:
    """When the window to appeal a decision taken at ``decided_at`` closes: the end of its last
    day, at midnight UTC (never earlier than the end of that day in Paris)."""
    return datetime.combine(last_day(decided_at) + timedelta(days=1), time(), tzinfo=UTC)


def appealable(
    decision: ModerationAction,
    *,
    shown: ModerationActionId,
    now: datetime,
    appealed: bool,
    answers_an_appeal: bool,
) -> AppealRefusal | None:
    """Why ``decision``, the one in force on a contributor's content, cannot be appealed at
    ``now``, or ``None`` if it can. ``shown`` is the decision the contributor's page showed;
    ``appealed`` says an appeal of it was already sent; ``answers_an_appeal`` that it is itself
    the answer to one.

    Raises:
        InvariantViolationError: If the decision has no time (it is read from the database).
    """
    if decision.created_at is None:
        raise InvariantViolationError("An appeal is weighed against a recorded decision.")
    if decision.id != shown:
        return AppealRefusal.CHANGED
    if answers_an_appeal:
        return AppealRefusal.FINAL
    if (decision.target_type, decision.action) not in APPEALABLE:
        return AppealRefusal.NOT_APPEALABLE
    if appealed:
        return AppealRefusal.ALREADY_APPEALED
    if now >= appeal_deadline(decision.created_at):
        return AppealRefusal.TOO_LATE
    return None


class AppealAnswer(StrEnum):
    """How a moderator answers an appeal of a hidden statement on the desk (S25c): a restore
    reverses the hide, an uphold keeps it."""

    REVERSE = "reverse"
    UPHOLD = "uphold"


# The decision each answer takes on the statement.
ANSWERED_BY: dict[AppealAnswer, ModerationActionKind] = {
    AppealAnswer.REVERSE: ModerationActionKind.RESTORE,
    AppealAnswer.UPHOLD: ModerationActionKind.UPHOLD,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class Appeal:
    """An appeal as recorded: the decision it contests, the contribution that decision was
    about (or the one that wrote the statement), who sent it and why, and its answer.

    It is open until a moderator answers it (``reversed`` or ``upheld``, with the answer in
    ``outcome_id``), or its account is deleted first (``withdrawn``). Then it never moves.
    """

    id: AppealId
    decision_id: ModerationActionId
    contribution_id: ContributionId
    appellant_id: UserId
    explanation: str
    status: AppealStatus = AppealStatus.OPEN
    created_at: datetime | None = None  # set by the database
    decided_at: datetime | None = None
    outcome_id: ModerationActionId | None = None

    def close(self, answer: ModerationAction, *, at: datetime) -> "Appeal":
        """The appeal answered by ``answer`` at ``at``: reversed by an approval or a restore,
        upheld by a refusal, an uphold or a legal removal.

        Raises:
            InvalidTransition: If it is no longer open.
            InvariantViolationError: If ``answer`` answers no appeal, or is the decision it
                contests.
        """
        self._require_open(answer.action)
        if answer.id == self.decision_id:
            raise InvariantViolationError("An appeal is answered by another decision.")
        if answer.action in _REVERSED_BY:
            status = AppealStatus.REVERSED
        elif answer.action in _UPHELD_BY:
            status = AppealStatus.UPHELD
        else:
            raise InvariantViolationError(f"A {answer.action.value} answers no appeal.")
        return replace(self, status=status, decided_at=at, outcome_id=answer.id)

    def withdraw(self, *, at: datetime) -> "Appeal":
        """The appeal closed without an answer: its account was deleted first.

        Raises:
            InvalidTransition: If it is no longer open.
        """
        self._require_open(AppealStatus.WITHDRAWN)
        return replace(self, status=AppealStatus.WITHDRAWN, decided_at=at)

    def _require_open(self, event: Enum) -> None:
        if self.status is not AppealStatus.OPEN:
            raise InvalidTransition(self.status, event)
