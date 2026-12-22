# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tell a contributor the decision a moderator took on their contribution, words or a person
proposed (roadmap S25, AC1), or on the statement it published; tell a notifier the decision on
their report (S25c).

The mail leaves once the decision is committed, to the address of the account, then the
decision is marked as told (``notified_at``). The transaction that tells it holds its row from
the reading to the mark: a second teller (the daily job while the first mail is on its way)
skips it, and the mail leaves once. A decision whose facts
were not written for its author (S15's), an account that is a bot's, deleted or without an
address, is never told. A mail server that does not take the mail, or an address the key of
this server cannot read, leaves the decision to tell: ``NotifyPending`` (the daily job) sends it
again. The log says which decision, never the address. A notifier is told the same way, once
(``decision_sent_at``), if they gave an address.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum

from paroles.application.acknowledge_reports import PendingOutcome
from paroles.application.appeals import Standing, standing
from paroles.application.notices import decision_mail, report_decision_mail
from paroles.application.worker_loop import WorkLog
from paroles.domain.entities import Contribution, Statement
from paroles.domain.enums import ContributionKind, ContributionStatus, DecisionTarget, UserKind
from paroles.domain.errors import InvariantViolationError, MailError, PiiCipherError
from paroles.domain.ids import ContributionId, ModerationActionId, ReportId, StatementId
from paroles.domain.moderation import ModerationAction
from paroles.ports.crypto import PiiCipher
from paroles.ports.mail import Mail, Mailer
from paroles.ports.repositories import UnitOfWork

AUDIT_TARGET = "moderation_action"
REPORT_AUDIT_TARGET = "report"


class Told(StrEnum):
    SENT = "sent"
    NOT_TOLD = "not_told"  # nothing to tell, or no one to tell it to
    FAILED = "failed"  # the mail server did not take it
    UNREADABLE = "unreadable"  # an address this server's key cannot read


def _silent(event: str, /, **fields: str | int) -> None:
    """A log that says nothing."""


class DecisionNotifier:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        cipher: PiiCipher,
        mailer: Mailer,
        *,
        site_url: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        log: WorkLog = _silent,
    ) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._mailer = mailer
        self._site_url = site_url
        self._clock = clock
        self._log = log

    async def notify(self, action_id: ModerationActionId) -> Told:
        """Mail the decision to the author of its contribution, then mark it as told.

        The decision is held from the reading to the mark (a mail server answers within its
        timeout, ``PAROLES_MAIL_TIMEOUT_S``); a mail that fails leaves it untold."""
        async with self._uow_factory() as uow:
            if not await uow.moderation_actions.hold_untold(action_id):
                return Told.NOT_TOLD  # told, or being told by someone else
            mail = await self._mail(uow, action_id)
            if mail is None:
                return Told.NOT_TOLD
            if isinstance(mail, Told):
                self._log("decision_not_told", decision=str(action_id))
                return mail
            try:
                await self._mailer.send(mail)
            except MailError:
                self._log("decision_not_told", decision=str(action_id))
                return Told.FAILED
            await uow.moderation_actions.mark_notified(action_id, at=self._clock())
            await uow.audit.record(
                "moderation.notified", target_type=AUDIT_TARGET, target_id=action_id
            )
            await uow.commit()
        return Told.SENT

    async def tell_notifier(self, report_id: ReportId) -> Told:
        """Mail the decision that closed the report to its notifier, then mark it as told
        (S25c). Held from the reading to the mark, as a decision is."""
        async with self._uow_factory() as uow:
            report = await uow.reports.hold_untold_decision(report_id)
            if report is None or report.decision_id is None:
                return Told.NOT_TOLD  # told, being told, or closed before S25c
            encrypted = report.reporter_email_encrypted
            decision = await uow.moderation_actions.get(report.decision_id)
            if encrypted is None or decision is None:
                return Told.NOT_TOLD
            public = report.statement_id is not None and (
                await uow.statements.get_public(report.statement_id) is not None
            )
            try:
                address = self._cipher.decrypt(encrypted)
            except PiiCipherError:
                self._log("report_decision_not_told", report=str(report.id))
                return Told.UNREADABLE
            try:
                mail = report_decision_mail(
                    address,
                    report=report,
                    decision=decision,
                    statement_public=public,
                    site_url=self._site_url,
                )
                await self._mailer.send(mail)
            except InvariantViolationError:  # a decision without words for a notifier
                self._log("report_decision_not_told", report=str(report.id))
                return Told.NOT_TOLD
            except MailError:
                self._log("report_decision_not_told", report=str(report.id))
                return Told.FAILED
            await uow.reports.mark_decision_sent(report.id, at=self._clock())
            await uow.audit.record(
                "report.decision_sent",
                target_type=REPORT_AUDIT_TARGET,
                target_id=report.id,
                details={"action_id": str(decision.id)},
            )
            await uow.commit()
        return Told.SENT

    async def _mail(self, uow: UnitOfWork, action_id: ModerationActionId) -> Mail | Told | None:
        """The mail to send; None when there is nothing to tell or no one to tell it to."""
        decision = await uow.moderation_actions.get(action_id)
        if decision is None or not decision.sent_to_author or decision.notified_at is not None:
            return None
        if decision.target_type is DecisionTarget.STATEMENT:
            return await self._statement_mail(uow, decision)
        if decision.target_type is DecisionTarget.CONTRIBUTION:
            return await self._contribution_mail(uow, decision)
        return None

    async def _contribution_mail(
        self, uow: UnitOfWork, decision: ModerationAction
    ) -> Mail | Told | None:
        """The mail to the contributor of the contribution a decision is about."""
        contribution = await uow.contributions.get(ContributionId(decision.target_id))
        # A decision names what it is about: the contribution is always there.
        encrypted = None if contribution is None else await _address(uow, contribution)
        if contribution is None or encrypted is None:
            return None
        proposed_person = contribution.kind is ContributionKind.ADD_PERSON
        published = contribution.status is ContributionStatus.PUBLISHED
        written = (
            await uow.statements.written_by([contribution.id])
            if published and not proposed_person
            else {}
        )
        person = (
            await uow.persons.written_by([contribution.id]) if published and proposed_person else {}
        )
        stands = await self._standing(uow, decision)
        try:
            address = self._cipher.decrypt(encrypted)
        except PiiCipherError:
            return Told.UNREADABLE
        return decision_mail(
            address,
            decision=decision,
            statement_id=written.get(contribution.id),
            site_url=self._site_url,
            proposed_person=proposed_person,
            person_id=person.get(contribution.id),
            appealable_until=stands.appealable_until,
            answers_an_appeal=stands.final,
            batch=contribution.kind is ContributionKind.IMPORT_BATCH,
        )

    async def _statement_mail(
        self, uow: UnitOfWork, decision: ModerationAction
    ) -> Mail | Told | None:
        """The mail to the contributor of the statement a decision is about (S25c)."""
        statement = await uow.statements.get(StatementId(decision.target_id))
        encrypted = None if statement is None else await _address(uow, statement)
        if statement is None or encrypted is None:
            return None
        stands = await self._standing(uow, decision)
        # The report it named stays named; the others it closed may since be answered by a
        # restore on appeal (D4), its audit event keeps them.
        reported = decision.report_id is not None or bool(await uow.reports.closed_by(decision.id))
        try:
            address = self._cipher.decrypt(encrypted)
        except PiiCipherError:
            return Told.UNREADABLE
        try:
            return decision_mail(
                address,
                decision=decision,
                statement_id=statement.id,
                site_url=self._site_url,
                appealable_until=stands.appealable_until,
                answers_an_appeal=stands.final,
                contribution_id=statement.contribution_id,
                reported=reported,
            )
        except InvariantViolationError:  # a decision without words for its author
            return None

    async def _standing(self, uow: UnitOfWork, decision: ModerationAction) -> Standing:
        """Computed now, not when it was decided: a decision appealed, replaced or past its
        window since is no longer offered to appeal (S25c)."""
        in_force = await uow.moderation_actions.on_target(decision.target_type, decision.target_id)
        return await standing(uow, decision, in_force=in_force[-1], now=self._clock())


async def _address(uow: UnitOfWork, of: Contribution | Statement) -> bytes | None:
    """The encrypted address of who contributed it, when that account is a living person's
    with an address: the one a decision on it is told to."""
    if of.contributor_id is None:
        return None
    account = await uow.users.get(of.contributor_id)
    if account is None or account.kind is not UserKind.HUMAN or account.deleted_at:
        return None
    return await uow.users.address_of(account.id)


class NotifyPending:
    """Tells the decisions not told yet, oldest first: those a mail server that was down did
    not take; then the notifiers not told yet (S25c)."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], notifier: DecisionNotifier) -> None:
        self._uow_factory = uow_factory
        self._notifier = notifier

    async def run(self) -> PendingOutcome:
        async with self._uow_factory() as uow:
            pending = await uow.moderation_actions.pending_notification()
            notifiers = await uow.reports.pending_decision_mail()
        counts = dict.fromkeys(Told, 0)
        for action_id in pending:
            counts[await self._notifier.notify(action_id)] += 1
        for report_id in notifiers:
            counts[await self._notifier.tell_notifier(report_id)] += 1
        return PendingOutcome(
            sent=counts[Told.SENT], failed=counts[Told.FAILED], unreadable=counts[Told.UNREADABLE]
        )
