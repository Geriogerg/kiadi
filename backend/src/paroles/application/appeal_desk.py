# SPDX-License-Identifier: AGPL-3.0-or-later
"""The moderators' desk of appeals of hidden statements (roadmap S25c, ADR-0036).

The contributor of a hidden statement appeals the hide from the page of their contribution,
which stays published; the appeal waits here. A moderator reads it with the decisions taken on
the statement and answers it: a restore reverses the hide, an uphold keeps it. The answer is a
decision on the statement (``ModerateStatement``), final. The appeal of a refused contribution
or person reopens it instead: it waits in their own queue.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from paroles.application.review_contributions import QUEUE_PAGE, current_moderator
from paroles.domain.appeal import ANSWERED_BY, Appeal, AppealAnswer
from paroles.domain.entities import AppUser, Person, Statement
from paroles.domain.enums import DecisionTarget, ModerationActionKind
from paroles.domain.errors import NotFoundError
from paroles.domain.ids import AppealId, StatementId
from paroles.domain.moderation import DeskCursor, ModerationAction
from paroles.ports.repositories import UnitOfWork


@dataclass(frozen=True, slots=True)
class StatementAppeal:
    """An open appeal of a hidden statement, as the desk lists it: the appeal, the statement
    (whatever its visibility) and the decision contested."""

    appeal: Appeal
    statement: Statement
    person: Person | None  # who the statement is of (None if no person holds it any more)
    contested: ModerationAction


@dataclass(frozen=True, slots=True)
class StatementAppeals:
    """A page of the desk, oldest first; where the next one starts."""

    items: tuple[StatementAppeal, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class AppealFile:
    """An appeal of a decision on a statement as a moderator reads it: what its contributor
    wrote, the statement, and every decision taken on it, oldest first."""

    appeal: Appeal
    statement: Statement
    person: Person | None
    decisions: tuple[ModerationAction, ...]


class Decides(Protocol):
    """Who takes a decision on a statement (``ModerateStatement``)."""

    async def decide(
        self,
        moderator: AppUser,
        statement_id: StatementId,
        action: ModerationActionKind,
        *,
        facts: str,
        ground: str,
        appeal_id: AppealId | None = None,
    ) -> ModerationAction: ...


class AppealDesk:
    """The appeals of hidden statements, as the moderators read and answer them (S25c). The
    appeal of a refused contribution or person reopens it: it waits in their own queue."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        moderate: Decides,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._moderate = moderate
        self._clock = clock

    async def page(
        self, moderator: AppUser, *, cursor: str | None = None, limit: int = QUEUE_PAGE
    ) -> StatementAppeals:
        """The open appeals of hidden statements, oldest first, from ``cursor``.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            InvalidCursorError: If ``cursor`` is not one this server wrote.
        """
        after = None if cursor is None else DeskCursor.decode(cursor)
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            found = await uow.appeals.open_on_statements(after=after, limit=limit + 1)
            shown = found[:limit]
            items = []
            for appeal in shown:
                contested, statement = await _on_statement(uow, appeal)
                person = await uow.persons.get(statement.person_id)
                items.append(StatementAppeal(appeal, statement, person, contested))
        last = shown[-1] if len(found) > limit else None
        return StatementAppeals(
            items=tuple(items),
            next_cursor=None if last is None else _cursor(last).encode(),
        )

    async def read(self, moderator: AppUser, appeal_id: AppealId) -> AppealFile:
        """The appeal of a decision on a statement, open or closed, with the decisions taken on
        the statement.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such appeal of a decision on a statement.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            appeal = await _statement_appeal(uow, appeal_id)
            _, statement = await _on_statement(uow, appeal)
            person = await uow.persons.get(statement.person_id)
            decisions = await uow.moderation_actions.on_target(
                DecisionTarget.STATEMENT, statement.id
            )
        return AppealFile(appeal, statement, person, tuple(decisions))

    async def decide(
        self,
        moderator: AppUser,
        appeal_id: AppealId,
        answer: AppealAnswer,
        *,
        facts: str,
        ground: str,
    ) -> ModerationAction:
        """Answer the open appeal: a restore of the statement reverses the hide, an uphold keeps
        it. Final; its contributor and the notifiers of the reports a restore answers are told.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ReasonsNameANotifierError: If they name a notifier of a report a restore answers.
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such appeal of a decision on a statement.
            ConflictError: If the appeal is no longer open.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            appeal = await _statement_appeal(uow, appeal_id)
            contested, _ = await _on_statement(uow, appeal)
        return await self._moderate.decide(
            moderator,
            StatementId(contested.target_id),
            ANSWERED_BY[answer],
            facts=facts,
            ground=ground,
            appeal_id=appeal.id,
        )


async def _statement_appeal(uow: UnitOfWork, appeal_id: AppealId) -> Appeal:
    appeal = await uow.appeals.get(appeal_id)
    if appeal is None:
        raise NotFoundError(f"no appeal {appeal_id}")
    contested = await uow.moderation_actions.get(appeal.decision_id)
    if contested is None or contested.target_type is not DecisionTarget.STATEMENT:
        raise NotFoundError(f"no appeal {appeal_id} of a decision on a statement")
    return appeal


async def _on_statement(uow: UnitOfWork, appeal: Appeal) -> tuple[ModerationAction, Statement]:
    """The decision on a statement the appeal contests, and the statement."""
    contested = await uow.moderation_actions.get(appeal.decision_id)
    if contested is None:  # a decision is never deleted
        raise NotFoundError(f"no decision {appeal.decision_id}")
    statement = await uow.statements.get(StatementId(contested.target_id))
    if statement is None:  # a statement is never deleted
        raise NotFoundError(f"no statement {contested.target_id}")
    return contested, statement


def _cursor(appeal: Appeal) -> DeskCursor:
    if appeal.created_at is None:  # read from the database: set
        raise LookupError("an appeal without its time")
    return DeskCursor(0, appeal.created_at, appeal.id)
