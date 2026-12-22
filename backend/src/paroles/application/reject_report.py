# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator rejects a notice: no action is taken on its content (roadmap S15).

A rejection is a decision like the others (S25c): recorded in ``moderation_action`` with its
facts and its ground (target: the report), the report closed with it, and only their ids in the
audit log. Its notifier, if they gave an address, is told once it is committed: the decision
and its ground, never its facts. Reasons that name the notifier are refused.
"""

from collections.abc import Callable
from datetime import UTC, datetime

from paroles.application.moderate_statement import (
    Tells,
    WorkLog,
    moderator_account,
    open_report,
    refuse_named_notifiers,
)
from paroles.application.review_contributions import current_moderator
from paroles.domain.entities import AppUser
from paroles.domain.enums import DecisionTarget, ModerationActionKind
from paroles.domain.ids import ModerationActionId, ReportId, uuid7
from paroles.domain.moderation import (
    ModerationAction,
    Report,
    ReportEvent,
    clean_reasons,
    report_transition,
)
from paroles.ports.crypto import PiiCipher
from paroles.ports.repositories import UnitOfWork

AUDIT_TARGET = "report"


class RejectReport:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        cipher: PiiCipher | None = None,
        notifier: Tells | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        log: WorkLog | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._notifier = notifier
        self._clock = clock
        self._log = log  # the site's (the command line writes its own line)

    async def run(
        self, report_id: ReportId, *, facts: str, ground: str, moderator_handle: str
    ) -> ModerationAction:
        """Close the report as ``rejected``, with the reasons of the moderator named by its
        handle (the command line); return the decision recorded.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ReasonsNameANotifierError: If they name the notifier or give their address.
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such report.
            InvalidTransition: If the report is already closed.
        """
        facts, ground = clean_reasons(facts, ground)
        async with self._uow_factory() as uow:
            moderator = await moderator_account(uow, moderator_handle)
            decided, report = await self._reject(uow, moderator, report_id, (facts, ground))
        await self._tell(report)
        return decided

    async def decide(
        self, moderator: AppUser, report_id: ReportId, *, facts: str, ground: str
    ) -> ModerationAction:
        """The same, by the signed-in moderator of the site (S25c), a moderator now.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            (and as ``run``)
        """
        facts, ground = clean_reasons(facts, ground)
        async with self._uow_factory() as uow:
            decider = await current_moderator(uow, moderator)
            decided, report = await self._reject(uow, decider, report_id, (facts, ground))
        if self._log is not None:  # by its IDs, as the command line's ``reject`` says it
            self._log(
                "moderation_decided",
                action="reject",
                report_id=str(report.id),
                decision_id=str(decided.id),
            )
        await self._tell(report)
        return decided

    async def _reject(
        self,
        uow: UnitOfWork,
        moderator: AppUser,
        report_id: ReportId,
        reasons: tuple[str, str],
    ) -> tuple[ModerationAction, Report]:
        report = await open_report(uow, report_id)
        status = report_transition(report.status, ReportEvent.REJECT)
        refuse_named_notifiers(reasons, [report], self._cipher)
        facts, ground = reasons
        decided = ModerationAction(
            id=ModerationActionId(uuid7()),
            target_type=DecisionTarget.REPORT,
            target_id=report.id,
            action=ModerationActionKind.REJECT_REPORT,
            facts_and_circumstances=facts,
            legal_or_policy_ground=ground,
            decided_by=moderator.id,
            report_id=report.id,
        )
        await uow.moderation_actions.add(decided)
        await uow.reports.close(
            [report.id], status, decision_id=decided.id, decided_at=self._clock()
        )
        await uow.audit.record(
            f"moderation.{decided.action.value}",
            actor_id=moderator.id,
            target_type=AUDIT_TARGET,
            target_id=report.id,
            details={"action_id": str(decided.id), "report_id": str(report.id)},
        )
        await uow.commit()
        return decided, report

    async def _tell(self, report: Report) -> None:
        """Once committed: the notifier told, if they gave an address."""
        if self._notifier is not None and report.reporter_email_encrypted is not None:
            await self._notifier.tell_notifier(report.id)
