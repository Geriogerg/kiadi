# SPDX-License-Identifier: AGPL-3.0-or-later
"""Acknowledge notices: tell their sender that the notice was received (roadmap S15).

A report is ``received`` until the mail server took its acknowledgment; then it is
``acknowledged``, with the time, in a transaction of its own. A notice without an address is
never acknowledged. A message that could not be sent leaves the report as it is:
``AcknowledgePending`` sends it later, even if a moderator opened or decided the report in
between. The time (``acknowledged_at``) tells whether the acknowledgment left; the status then
follows the review.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from paroles.application.notices import acknowledgment
from paroles.domain.errors import MailError, PiiCipherError
from paroles.domain.ids import StatementId
from paroles.domain.moderation import Report
from paroles.ports.crypto import PiiCipher
from paroles.ports.mail import Mailer
from paroles.ports.repositories import UnitOfWork

AUDIT_TARGET = "report"


class ReportAcknowledger:
    """Sends the acknowledgment of one report and marks it."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        mailer: Mailer,
        *,
        site_url: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._mailer = mailer
        self._site_url = site_url
        self._clock = clock

    async def send(
        self,
        report: Report,
        email: str,
        *,
        statement_id: StatementId | None,
        received_at: datetime,
    ) -> bool:
        """Whether the acknowledgment left for ``email``; the report is then marked.

        ``statement_id`` is the statement the message links to (None: no link). A mail server
        that refuses or cannot be reached is not an error here: the report stays as it is.
        """
        mail = acknowledgment(
            email,
            reference=str(report.id),
            category=report.category,
            statement_id=statement_id,
            received_at=received_at,
            site_url=self._site_url,
        )
        try:
            await self._mailer.send(mail)
        except MailError:
            return False
        async with self._uow_factory() as uow:
            if await uow.reports.mark_acknowledged(report.id, at=self._clock()):
                await uow.audit.record(
                    "report.acknowledged", target_type=AUDIT_TARGET, target_id=report.id
                )
            await uow.commit()
        return True


@dataclass(frozen=True, slots=True)
class PendingOutcome:
    """How many acknowledgments left, how many the mail server did not take, and how many
    notices hold an address the key of this server cannot read (left as they are)."""

    sent: int
    failed: int
    unreadable: int = 0


class AcknowledgePending:
    """Sends the acknowledgment of every report that holds an address and did not get one,
    oldest first: those a mail server that was down did not take."""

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
        self._acknowledger = ReportAcknowledger(uow_factory, mailer, site_url=site_url, clock=clock)
        self._clock = clock

    async def run(self) -> PendingOutcome:
        """Send what was not sent.

        A stored address the key of this server cannot read is counted and skipped: the
        notices received after it are still acknowledged.
        """
        async with self._uow_factory() as uow:
            pending = [
                (report, await uow.reports.target_statement(report))
                for report in await uow.reports.pending_acknowledgment()
            ]
        sent = failed = unreadable = 0
        for report, statement_id in pending:
            if report.reporter_email_encrypted is None:
                continue
            try:
                email = self._cipher.decrypt(report.reporter_email_encrypted)
            except PiiCipherError:
                unreadable += 1
                continue
            received_at = report.created_at or self._clock()
            if await self._acknowledger.send(
                report, email, statement_id=statement_id, received_at=received_at
            ):
                sent += 1
            else:
                failed += 1
        return PendingOutcome(sent=sent, failed=failed, unreadable=unreadable)
