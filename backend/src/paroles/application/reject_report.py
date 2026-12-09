# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator rejects a notice: no action is taken on its content (roadmap S15).

A rejection is a decision too: it needs its facts and its ground. No ``moderation_action`` is
recorded (nothing was done to the statement): the reasons go to the audit log, the one place
where the words of a moderator are written there.
"""

from collections.abc import Callable
from datetime import UTC, datetime

from paroles.application.acknowledge_reports import AUDIT_TARGET
from paroles.application.moderate_statement import moderator_account, open_report
from paroles.domain.ids import ReportId
from paroles.domain.moderation import ReportEvent, clean_reasons, report_transition
from paroles.ports.repositories import UnitOfWork


class RejectReport:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def run(
        self, report_id: ReportId, *, facts: str, ground: str, moderator_handle: str
    ) -> None:
        """Close the report as ``rejected``, with the reasons of the moderator.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such report.
            InvalidTransition: If the report is already closed.
        """
        facts, ground = clean_reasons(facts, ground)
        async with self._uow_factory() as uow:
            moderator = await moderator_account(uow, moderator_handle)
            report = await open_report(uow, report_id)
            await uow.reports.set_status(
                report.id,
                report_transition(report.status, ReportEvent.REJECT),
                decided_at=self._clock(),
            )
            await uow.audit.record(
                "report.rejected",
                actor_id=moderator.id,
                target_type=AUDIT_TARGET,
                target_id=report.id,
                details={"facts_and_circumstances": facts, "legal_or_policy_ground": ground},
            )
            await uow.commit()
