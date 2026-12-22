# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a moderator reads of the notices (roadmap S15)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from paroles.application.acknowledge_reports import AUDIT_TARGET
from paroles.application.moderate_statement import moderator_account, open_report
from paroles.domain.entities import AppUser
from paroles.domain.enums import ReportCategory, ReportStatus
from paroles.domain.errors import PiiCipherError
from paroles.domain.ids import ReportId, StatementId
from paroles.domain.moderation import REPORT_TRANSITIONS, Report, ReportEvent
from paroles.ports.crypto import PiiCipher
from paroles.ports.repositories import UnitOfWork


class ReportQueue:
    """The notices to examine. What their senders wrote and who they are is for the reader
    of one notice, not for a list: the caller shows neither."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def run(
        self, *, status: ReportStatus | None = None, category: ReportCategory | None = None
    ) -> Sequence[Report]:
        """The open reports (or those in ``status``), of ``category`` if given: priority
        categories first, then oldest first."""
        async with self._uow_factory() as uow:
            return await uow.reports.queue(status=status, category=category)


@dataclass(frozen=True, slots=True)
class ReportRead:
    """A report as its moderator reads it: with the address of its sender in clear, and the
    statement to decide about (None if it is not known: a notice recorded before its
    statement was kept, about a passage cut again since)."""

    report: Report
    reporter_email: str | None
    statement_id: StatementId | None
    # An address is stored and the key of this server does not read it (the key changed):
    # the rest of the notice is read all the same.
    email_unreadable: bool = False


class ReadReport:
    """Opens one report for a moderator: what was written, and by whom. Every reading is
    recorded in the audit log, with who read and never what was read."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], cipher: PiiCipher) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher

    async def run(self, report_id: ReportId, *, moderator_handle: str) -> ReportRead:
        """The report with the identity of its sender. A report that was only received or
        acknowledged is now in review; a closed one stays closed.

        Raises:
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such report.
        """
        async with self._uow_factory() as uow:
            moderator = await moderator_account(uow, moderator_handle)
            read = await read_report(uow, moderator, report_id, self._cipher)
            await uow.commit()
        return read


async def read_report(
    uow: UnitOfWork, moderator: AppUser, report_id: ReportId, cipher: PiiCipher
) -> ReportRead:
    """The report with the identity of its sender, read by ``moderator`` in ``uow`` (the
    caller commits): received or acknowledged, it is now in review; the reading is recorded in
    the audit log, with who read and never what was read.

    Raises:
        NotFoundError: If there is no such report.
    """
    report = await open_report(uow, report_id)
    email, unreadable = stored_address(cipher, report.reporter_email_encrypted)
    in_review = REPORT_TRANSITIONS.get((report.status, ReportEvent.REVIEW))
    if in_review is not None:
        await uow.reports.set_status(report.id, in_review)
        report = replace(report, status=in_review)
    await uow.audit.record(
        "report.identity_read",
        actor_id=moderator.id,
        target_type=AUDIT_TARGET,
        target_id=report.id,
    )
    statement_id = await uow.reports.target_statement(report)
    return ReportRead(
        report=report,
        reporter_email=email,
        statement_id=statement_id,
        email_unreadable=unreadable,
    )


def stored_address(cipher: PiiCipher, encrypted: bytes | None) -> tuple[str | None, bool]:
    """The stored address in clear, and whether one is stored that the key cannot read."""
    if encrypted is None:
        return None, False
    try:
        return cipher.decrypt(encrypted), False
    except PiiCipherError:
        return None, True
