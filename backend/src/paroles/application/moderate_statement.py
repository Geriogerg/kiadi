# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator hides, restores or removes a statement (roadmap S15).

One transaction: the visibility of the statement changes (a revision, with a fixed public
reason), the decision is recorded with its facts and its ground, the notice it answers (if
any) is closed, and the audit log tells who decided. Every read of the site filters on the
visibility (search, pages, timelines, stored results), so the statement leaves them, or comes
back, at once: nothing is rebuilt.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from paroles.domain.entities import AppUser
from paroles.domain.enums import DecisionTarget, ModerationActionKind, UserKind
from paroles.domain.errors import ConflictError, ModerationRefusedError, NotFoundError
from paroles.domain.ids import ModerationActionId, ReportId, StatementId, uuid7
from paroles.domain.moderation import (
    PUBLIC_REASONS,
    ModerationAction,
    Report,
    ReportEvent,
    clean_reasons,
    report_transition,
    visibility_after,
)
from paroles.ports.repositories import ChangeContext, UnitOfWork

MODERATOR_ROLE = "moderator"
AUDIT_TARGET = "statement"


def is_moderator(user: AppUser) -> bool:
    """An administrator account with the role of moderator, not deleted."""
    return user.kind is UserKind.ADMIN and MODERATOR_ROLE in user.roles and user.deleted_at is None


def signs_as_moderation(user: AppUser) -> bool:
    """A moderator account, even deleted: what it changed is signed by the moderation, never by
    its handle, in a public history (ADR-0027)."""
    return user.kind is UserKind.ADMIN and MODERATOR_ROLE in user.roles


async def moderator_account(uow: UnitOfWork, handle: str) -> AppUser:
    """The account that moderates under ``handle``.

    Raises:
        ModerationRefusedError: Unless it is an administrator account with the role of
            moderator, not deleted.
    """
    user = await uow.users.get_by_handle(handle)
    if user is None or not is_moderator(user):
        raise ModerationRefusedError(f"{handle} is not a moderator account")
    return user


async def open_report(uow: UnitOfWork, report_id: ReportId) -> Report:
    """The report, locked until the transaction ends.

    Raises:
        NotFoundError: If there is no such report.
    """
    report = await uow.reports.lock(report_id)
    if report is None:
        raise NotFoundError(f"no report {report_id}")
    return report


class ModerateStatement:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def run(
        self,
        statement_id: StatementId,
        action: ModerationActionKind,
        *,
        facts: str,
        ground: str,
        moderator_handle: str,
        report_id: ReportId | None = None,
    ) -> ModerationAction:
        """Take ``action`` on the statement, as the moderator; return the decision recorded.

        With ``report_id``, the decision answers that notice, which becomes ``actioned``.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such statement, or no such report.
            InvalidTransition: If the action cannot be taken on the statement as it is, or if
                the report is already closed.
            ConflictError: If the report is about another statement.
        """
        facts, ground = clean_reasons(facts, ground)
        async with self._uow_factory() as uow:
            moderator = await moderator_account(uow, moderator_handle)
            statement = await uow.statements.lock(statement_id)
            if statement is None:
                raise NotFoundError(f"no statement {statement_id}")
            visibility = visibility_after(action, statement.visibility)
            if report_id is not None:
                report = await open_report(uow, report_id)
                if await uow.reports.target_statement(report) != statement.id:
                    raise ConflictError(f"the report {report_id} is about another statement")
                await uow.reports.set_status(
                    report.id,
                    report_transition(report.status, ReportEvent.ACTION),
                    decided_at=self._clock(),
                )
            decided = ModerationAction(
                id=ModerationActionId(uuid7()),
                target_type=DecisionTarget.STATEMENT,
                target_id=statement.id,
                action=action,
                facts_and_circumstances=facts,
                legal_or_policy_ground=ground,
                decided_by=moderator.id,
                report_id=report_id,
            )
            # The reason of the revision is public: fixed words, never the moderator's.
            await uow.statements.update(
                replace(statement, visibility=visibility),
                ChangeContext(author_id=moderator.id, reason=PUBLIC_REASONS[action]),
            )
            await uow.moderation_actions.add(decided)
            await uow.audit.record(
                f"moderation.{action.value}",
                actor_id=moderator.id,
                target_type=AUDIT_TARGET,
                target_id=statement.id,
                details={
                    "action_id": str(decided.id),
                    "report_id": None if report_id is None else str(report_id),
                },
            )
            await uow.commit()
        return decided
