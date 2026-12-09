# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record a reader's notice about a statement or a passage, and acknowledge it (roadmap S15).

The notice is recorded first, in its own transaction; its acknowledgment is sent after, to the
address the sender gave, and the report is marked once the mail server took the message.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from paroles.application.acknowledge_reports import AUDIT_TARGET, ReportAcknowledger
from paroles.domain.enums import ReportCategory, ReportTargetType
from paroles.domain.errors import NotFoundError, RateLimitedError
from paroles.domain.ids import PassageId, ReportId, StatementId, uuid7
from paroles.domain.moderation import Report, clean_notice
from paroles.ports.crypto import PiiCipher
from paroles.ports.mail import Mailer
from paroles.ports.repositories import UnitOfWork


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
        rate_limit: int,
        rate_window_s: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._acknowledger = ReportAcknowledger(uow_factory, mailer, site_url=site_url, clock=clock)
        self._rate_limit = rate_limit
        self._rate_window = timedelta(seconds=rate_window_s)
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
        fingerprint: str,
    ) -> ReportReceipt:
        """Record the notice; send its acknowledgment if an address was given.

        A mail server that does not take the message is not an error: the notice is recorded,
        and the receipt says that no acknowledgment left.

        ``fingerprint`` is the keyed hash of the client's address: the limit counts by it.

        Raises:
            InvariantViolationError: If the notice breaks a rule (explanation, identity, good
                faith). The message never holds what was sent.
            RateLimitedError: If the client already sent ``rate_limit`` notices in the window.
            NotFoundError: If the target is not content a reader can see: unknown, hidden, of
                a person who is not shown, or a passage of such a statement.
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
        report = Report(
            id=ReportId(uuid7()),
            target_type=target_type,
            target_id=target_id,
            category=notice.category,
            explanation=notice.explanation,
            reporter_name=notice.reporter_name,
            reporter_email_encrypted=None if email is None else self._cipher.encrypt(email),
            client_fingerprint_hash=fingerprint,
        )
        async with self._uow_factory() as uow:
            # Counted under the client's lock: two notices at once cannot both pass the limit.
            await uow.reports.lock_client(fingerprint)
            await self._refuse_over_limit(uow, fingerprint, now=received_at)
            statement_id = await _public_statement(uow, target_type, target_id)
            if statement_id is None:
                raise NotFoundError(f"no public {target_type.value} {target_id}")
            # Kept with the notice: a passage is replaced when its source corrects its words.
            report = replace(report, statement_id=statement_id)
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
        sent = await self._acknowledger.send(
            report, email, statement_id=statement_id, received_at=received_at
        )
        return ReportReceipt(reference=str(report.id), acknowledged=sent)

    async def _refuse_over_limit(self, uow: UnitOfWork, fingerprint: str, *, now: datetime) -> None:
        count, oldest = await uow.reports.recent(fingerprint, since=now - self._rate_window)
        if count < self._rate_limit:
            return
        # The oldest notice of the window leaves it first.
        free_at = (oldest or now) + self._rate_window
        raise RateLimitedError(max(1, math.ceil((free_at - now).total_seconds())))


async def _public_statement(
    uow: UnitOfWork, target_type: ReportTargetType, target_id: UUID
) -> StatementId | None:
    """The statement a notice is about (or that holds the passage it is about), if a reader
    can see it: public, of an active person."""
    if target_type is ReportTargetType.PASSAGE:
        passage = (await uow.passages.get_many([PassageId(target_id)])).get(PassageId(target_id))
        if passage is None:
            return None
        statement_id = passage.statement_id
    else:
        statement_id = StatementId(target_id)
    statement = await uow.statements.get_public(statement_id)
    return None if statement is None else statement.id
