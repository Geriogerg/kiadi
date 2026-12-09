# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record a reader's notice about a statement or a passage, and acknowledge it (roadmap S15).

The notice is recorded first, in its own transaction; its acknowledgment is sent after, to the
address the sender gave, and the report is marked once the mail server took the message.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from paroles.application.notices import acknowledgment
from paroles.domain.enums import ReportCategory, ReportTargetType
from paroles.domain.ids import ReportId, StatementId, uuid7
from paroles.domain.moderation import Report, clean_notice
from paroles.ports.crypto import PiiCipher
from paroles.ports.mail import Mailer
from paroles.ports.repositories import UnitOfWork

AUDIT_TARGET = "report"


@dataclass(frozen=True, slots=True)
class ReportReceipt:
    """What the sender of a notice gets back: its reference, and whether its acknowledgment
    left for the address given."""

    reference: str
    acknowledged: bool


class SendReport:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        cipher: PiiCipher,
        mailer: Mailer,
        *,
        site_url: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._mailer = mailer
        self._site_url = site_url
        self._clock = clock

    async def run(
        self,
        *,
        target_type: ReportTargetType,
        target_id: UUID,
        category: ReportCategory,
        explanation: str,
        reporter_name: str | None,
        reporter_email: str | None,
        good_faith: bool,
    ) -> ReportReceipt:
        """Record the notice; send its acknowledgment if an address was given.

        Raises:
            InvariantViolationError: If the notice breaks a rule (explanation, identity, good
                faith). The message never holds what was sent.
        """
        notice = clean_notice(
            category=category,
            explanation=explanation,
            reporter_name=reporter_name,
            reporter_email=reporter_email,
            good_faith=good_faith,
        )
        email = notice.reporter_email
        received_at = self._clock()
        statement_id = StatementId(target_id)
        report = Report(
            id=ReportId(uuid7()),
            target_type=target_type,
            target_id=target_id,
            category=notice.category,
            explanation=notice.explanation,
            reporter_name=notice.reporter_name,
            reporter_email_encrypted=None if email is None else self._cipher.encrypt(email),
        )
        async with self._uow_factory() as uow:
            await uow.reports.add(report)
            # Category and target only: nothing the sender wrote, nothing about the sender.
            await uow.audit.record(
                "report.received",
                target_type=AUDIT_TARGET,
                target_id=report.id,
                details={
                    "category": report.category.value,
                    "target_type": report.target_type.value,
                    "target_id": str(report.target_id),
                },
            )
            await uow.commit()
        if email is None:
            return ReportReceipt(reference=str(report.id), acknowledged=False)
        await self._mailer.send(
            acknowledgment(
                email,
                reference=str(report.id),
                category=report.category,
                statement_id=statement_id,
                received_at=received_at,
                site_url=self._site_url,
            )
        )
        async with self._uow_factory() as uow:
            if await uow.reports.mark_acknowledged(report.id, at=self._clock()):
                await uow.audit.record(
                    "report.acknowledged", target_type=AUDIT_TARGET, target_id=report.id
                )
            await uow.commit()
        return ReportReceipt(reference=str(report.id), acknowledged=True)
