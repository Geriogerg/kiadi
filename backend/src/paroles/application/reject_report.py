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
    moderator_account,
    open_report,
    refuse_named_notifiers,
)
from paroles.domain.enums import DecisionTarget, ModerationActionKind
from paroles.domain.ids import ModerationActionId, ReportId, uuid7
from paroles.domain.moderation import (
    ModerationAction,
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
    ) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._notifier = notifier
        self._clock = clock

    async def run(
        self, report_id: ReportId, *, facts: str, ground: str, moderator_handle: str
    ) -> ModerationAction:
        """Close the report as ``rejected``, with the reasons of the moderator; return the
        decision recorded.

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
            report = await open_report(uow, report_id)
            status = report_transition(report.status, ReportEvent.REJECT)
            refuse_named_notifiers((facts, ground), [report], self._cipher)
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
        if self._notifier is not None and report.reporter_email_encrypted is not None:
            await self._notifier.tell_notifier(report.id)
        return decided
