# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tell a contributor the decision a moderator took on their contribution, words or a person
proposed (roadmap S25, AC1).

The mail leaves once the decision is committed, to the address of the account, then the
decision is marked as told (``notified_at``). The transaction that tells it holds its row from
the reading to the mark: a second teller (the daily job while the first mail is on its way)
skips it, and the mail leaves once. A decision whose facts
were not written for its author (S15's), an account that is a bot's, deleted or without an
address, is never told. A mail server that does not take the mail, or an address the key of
this server cannot read, leaves the decision to tell: ``NotifyPending`` (the daily job) sends it
again. The log says which decision, never the address.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum

from paroles.application.acknowledge_reports import PendingOutcome
from paroles.application.appeals import standing
from paroles.application.notices import decision_mail
from paroles.application.verify_contributions import WorkLog
from paroles.domain.enums import ContributionKind, ContributionStatus, DecisionTarget, UserKind
from paroles.domain.errors import MailError, PiiCipherError
from paroles.domain.ids import ContributionId, ModerationActionId
from paroles.ports.crypto import PiiCipher
from paroles.ports.mail import Mail, Mailer
from paroles.ports.repositories import UnitOfWork

AUDIT_TARGET = "moderation_action"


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

    async def _mail(self, uow: UnitOfWork, action_id: ModerationActionId) -> Mail | Told | None:
        """The mail to send; None when there is nothing to tell or no one to tell it to."""
        decision = await uow.moderation_actions.get(action_id)
        if (
            decision is None
            or decision.target_type is not DecisionTarget.CONTRIBUTION
            or not decision.sent_to_author
            or decision.notified_at is not None
        ):
            return None
        contribution = await uow.contributions.get(ContributionId(decision.target_id))
        if contribution is None:  # a decision names what it is about: never
            return None
        account = await uow.users.get(contribution.contributor_id)
        if account is None or account.kind is not UserKind.HUMAN or account.deleted_at:
            return None
        encrypted = await uow.users.address_of(account.id)
        if encrypted is None:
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
        # Computed now, not when it was decided: a decision appealed, replaced or past its
        # window since is no longer offered to appeal (S25c).
        in_force = await uow.moderation_actions.on_target(decision.target_type, decision.target_id)
        stands = await standing(uow, decision, in_force=in_force[-1], now=self._clock())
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
        )


class NotifyPending:
    """Tells the decisions not told yet, oldest first: those a mail server that was down did
    not take."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], notifier: DecisionNotifier) -> None:
        self._uow_factory = uow_factory
        self._notifier = notifier

    async def run(self) -> PendingOutcome:
        async with self._uow_factory() as uow:
            pending = await uow.moderation_actions.pending_notification()
        counts = dict.fromkeys(Told, 0)
        for action_id in pending:
            counts[await self._notifier.notify(action_id)] += 1
        return PendingOutcome(
            sent=counts[Told.SENT], failed=counts[Told.FAILED], unreadable=counts[Told.UNREADABLE]
        )
