# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator hides, restores or removes a statement (roadmap S15), from the site or the
command line: one use case (S25c, ADR-0036).

One transaction: the visibility of the statement changes (a revision, with a fixed public
reason), the decision is recorded with its facts and its ground, the reports it answers are
closed with it, and the audit log tells who decided. Every read of the site filters on the
visibility (search, pages, timelines, stored results), so the statement leaves them, or comes
back, at once: nothing is rebuilt.

A decision on a community statement is a change of its contributor's contributions (ADR-0033
point 8): it holds the account first, and its facts are written for a living contributor, who
is told once it is committed; a hide or a legal removal closes every open report on the
statement, and each notifier who gave an address is told.

An open appeal of a hide is answered by the next decision on the statement (S25c): a restore
reverses it, and the notifiers of the reports the hide closed are told again; an uphold, which
changes nothing visible and needs that appeal, or a legal removal upholds it. Locks, in this
order: the account, the open appeal, the statement, its reports by id. Writes: the decision
first (the reports and the appeal point to it).
"""

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol

from paroles.application.appeals import close_appeal
from paroles.domain.appeal import Appeal
from paroles.domain.entities import AppUser, Statement
from paroles.domain.enums import (
    ContributionStatus,
    DataLayer,
    DecisionTarget,
    ModerationActionKind,
    ReportStatus,
    UserKind,
)
from paroles.domain.errors import (
    BatchWithdrawnError,
    ConflictError,
    ModerationRefusedError,
    NotFoundError,
    PiiCipherError,
    ReasonsNameANotifierError,
)
from paroles.domain.ids import (
    AppealId,
    ContributionId,
    ModerationActionId,
    ReportId,
    StatementId,
    uuid7,
)
from paroles.domain.moderation import (
    OPEN_STATUSES,
    PUBLIC_REASONS,
    ModerationAction,
    Report,
    ReportEvent,
    clean_reasons,
    names_a_notifier,
    report_transition,
    visibility_after,
)
from paroles.ports.crypto import PiiCipher
from paroles.ports.repositories import ChangeContext, UnitOfWork

MODERATOR_ROLE = "moderator"
AUDIT_TARGET = "statement"

# The decisions that close every open report on their statement (Q9): the content is no longer
# public, which is what each of them asked.
CLOSE_EVERY_REPORT = frozenset({ModerationActionKind.HIDE, ModerationActionKind.REMOVE_LEGAL})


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


async def hold_author(uow: UnitOfWork, statement: Statement) -> AppUser | None:
    """The contributor of a community statement, held first (ADR-0033 point 8) and read as
    committed now: the one a decision on it is written for. None for a curated statement, or an
    account that is no living person's (a bot's, a deleted one)."""
    if statement.layer is not DataLayer.COMMUNITY or statement.contributor_id is None:
        return None
    account = await uow.users.hold(statement.contributor_id)
    if account is None or account.kind is not UserKind.HUMAN or account.deleted_at is not None:
        return None
    return account


async def withdrawn_batch_of(uow: UnitOfWork, statement: Statement) -> ContributionId | None:
    """The batch that published the statement, if a moderator withdrew it (S37): read as
    committed now, its importer held first (``hold_author``), as every decision on a batch
    holds it."""
    child = await uow.contributions.get(statement.contribution_id)
    if child is None or child.batch_id is None:
        return None
    batch = await uow.contributions.get(child.batch_id)
    if batch is None or batch.status is not ContributionStatus.HIDDEN_MODERATED:
        return None
    return batch.id


def refuse_named_notifiers(
    reasons: tuple[str, str], reports: Sequence[Report], cipher: PiiCipher | None
) -> None:
    """Refuse reasons that name a notifier of ``reports`` or give their address (S25c).

    Raises:
        ReasonsNameANotifierError: In fixed words.
    """
    addresses: list[str] = []
    if cipher is not None:
        for report in reports:
            if report.reporter_email_encrypted is None:
                continue
            try:
                addresses.append(cipher.decrypt(report.reporter_email_encrypted))
            except PiiCipherError:
                continue  # an address this server's key cannot read: nobody may be told of it
    names = [report.reporter_name for report in reports]
    if names_a_notifier(reasons, names=names, addresses=addresses):
        raise ReasonsNameANotifierError


async def _named_elsewhere(uow: UnitOfWork, statement: Statement, report_id: ReportId) -> Report:
    """The report a decision names, when it is not among the open reports of the statement:
    read without a lock, it is refused. (An open report about the statement is always among
    them: a notice waits for the statement's lock before it is recorded.)

    Raises:
        NotFoundError: If there is no such report.
        ConflictError: If it is about another statement.
        InvalidTransition: If it is closed.
    """
    report = await uow.reports.get(report_id)
    if report is None:
        raise NotFoundError(f"no report {report_id}")
    if await uow.reports.target_statement(report) != statement.id:
        raise ConflictError(f"the report {report_id} is about another statement")
    report_transition(report.status, ReportEvent.ACTION)  # a closed one never moves
    return await open_report(uow, report_id)  # never reached as things are; locked if it were


def _silent(event: str, /, **fields: str | int) -> None:
    """A log that says nothing."""


class WorkLog(Protocol):
    """Where a decision is said: an event and its IDs."""

    def __call__(self, event: str, /, **fields: str | int) -> None: ...


class Tells(Protocol):
    """Who tells a decision once it is committed: its contributor, and each notifier."""

    async def notify(self, action_id: ModerationActionId) -> object: ...

    async def tell_notifier(self, report_id: ReportId) -> object: ...


class ModerateStatement:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        cipher: PiiCipher | None = None,
        notifier: Tells | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        log: WorkLog = _silent,
    ) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._notifier = notifier
        self._clock = clock
        # The site's decisions leave their line by their IDs (the command line writes its own):
        # after a restore, the decisions taken since the backup are redone from them.
        self._log = log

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
        """Take ``action`` on the statement, as the moderator named by its handle (the command
        line); see ``decide``."""
        facts, ground = clean_reasons(facts, ground)
        async with self._uow_factory() as uow:
            moderator = await moderator_account(uow, moderator_handle)
            decided, closed = await self._decide(
                uow, moderator, statement_id, action, (facts, ground), report_id=report_id
            )
            await uow.commit()
        await self._tell(decided, closed)
        return decided

    async def decide(
        self,
        moderator: AppUser,
        statement_id: StatementId,
        action: ModerationActionKind,
        *,
        facts: str,
        ground: str,
        report_id: ReportId | None = None,
        appeal_id: AppealId | None = None,
    ) -> ModerationAction:
        """Take ``action`` on the statement, as ``moderator``; return the decision recorded.

        With ``report_id``, the decision answers that notice, which becomes ``actioned``; a hide
        or a legal removal closes every open report on the statement as well. With
        ``appeal_id``, it answers that appeal, which must be the open one of the statement.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ReasonsNameANotifierError: If they name a notifier of a report they close.
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such statement, or no such report.
            InvalidTransition: If the action cannot be taken on the statement as it is, or if
                the report is already closed.
            ConflictError: If the report is about another statement, if the appeal is not the
                open one of the statement, or if an uphold finds no open appeal.
            BatchWithdrawnError: If a restore is asked for a statement of a withdrawn batch.
        """
        facts, ground = clean_reasons(facts, ground)
        if not is_moderator(moderator):
            raise ModerationRefusedError(f"{moderator.handle} is not a moderator account")
        async with self._uow_factory() as uow:
            decided, closed = await self._decide(
                uow,
                moderator,
                statement_id,
                action,
                (facts, ground),
                report_id=report_id,
                appeal_id=appeal_id,
            )
            await uow.commit()
        await self._tell(decided, closed)
        return decided

    async def _decide(
        self,
        uow: UnitOfWork,
        moderator: AppUser,
        statement_id: StatementId,
        action: ModerationActionKind,
        reasons: tuple[str, str],
        *,
        report_id: ReportId | None,
        appeal_id: AppealId | None = None,
    ) -> tuple[ModerationAction, list[Report]]:
        found = await uow.statements.get(statement_id)
        if found is None:
            raise NotFoundError(f"no statement {statement_id}")
        author = await hold_author(uow, found)
        # Only the restore of its batch brings a withdrawn batch back, never one line alone.
        withdrawn = (
            await withdrawn_batch_of(uow, found) if action is ModerationActionKind.RESTORE else None
        )
        if withdrawn is not None:
            raise BatchWithdrawnError(
                f"the batch of the statement {statement_id} is withdrawn", batch_id=withdrawn
            )
        appeal = await uow.appeals.lock_open(found.contribution_id)
        if appeal_id is not None and (appeal is None or appeal.id != appeal_id):
            raise ConflictError(f"the appeal {appeal_id} is not the open one of the statement")
        if action is ModerationActionKind.UPHOLD and appeal is None:
            raise ConflictError(f"no open appeal on the statement {statement_id} to uphold")
        statement = await uow.statements.lock(statement_id)
        if statement is None:  # a statement is never deleted
            raise NotFoundError(f"no statement {statement_id}")
        # An uphold keeps the statement as it is (S25c): nothing visible changes.
        visibility = (
            statement.visibility
            if action is ModerationActionKind.UPHOLD
            else visibility_after(action, statement.visibility)
        )
        closing = await self._closing(uow, statement, action, report_id, appeal)
        # The facts go to the contributor, the ground to the notifiers: neither names anyone who
        # reported the statement, whatever this decision closes (an uphold closes nothing). No
        # report is recorded on it while it is held.
        refuse_named_notifiers(
            reasons, await uow.reports.about_statement(statement.id), self._cipher
        )
        facts, ground = reasons
        decided = ModerationAction(
            id=ModerationActionId(uuid7()),
            target_type=DecisionTarget.STATEMENT,
            target_id=statement.id,
            action=action,
            facts_and_circumstances=facts,
            legal_or_policy_ground=ground,
            decided_by=moderator.id,
            report_id=report_id,
            sent_to_author=author is not None,
        )
        await uow.moderation_actions.add(decided)
        now = self._clock()
        await uow.reports.close(
            [report.id for report in closing],
            ReportStatus.ACTIONED,
            decision_id=decided.id,
            decided_at=now,
        )
        if visibility is not statement.visibility:
            # The reason of the revision is public: fixed words, never the moderator's.
            await uow.statements.update(
                replace(statement, visibility=visibility),
                ChangeContext(author_id=moderator.id, reason=PUBLIC_REASONS[action]),
            )
        await close_appeal(uow, appeal, decided, at=now)
        await uow.audit.record(
            f"moderation.{action.value}",
            actor_id=moderator.id,
            target_type=AUDIT_TARGET,
            target_id=statement.id,
            details={
                "action_id": str(decided.id),
                "report_id": None if report_id is None else str(report_id),
                # The link from the decision to every report it closed, kept when a restore on
                # appeal answers them again (D4); IDs only.
                "report_ids": sorted(str(report.id) for report in closing),
            },
        )
        return decided, closing

    @staticmethod
    async def _closing(
        uow: UnitOfWork,
        statement: Statement,
        action: ModerationActionKind,
        report_id: ReportId | None,
        appeal: Appeal | None,
    ) -> list[Report]:
        """The reports the decision closes: every open one for a hide or a legal removal, else
        the one it answers; and, for a restore on appeal, those the hide closed, answered and
        told again (D4). All locked in ONE batch by id, as the purge locks old notices: never a
        later report held while an earlier one is waited for."""
        every = action in CLOSE_EVERY_REPORT
        retold = (
            appeal.decision_id
            if appeal is not None and action is ModerationActionKind.RESTORE
            else None
        )
        locked = await uow.reports.lock_for_decision(
            statement.id, open_ones=every or report_id is not None, closed_by=retold
        )
        open_reports = [report for report in locked if report.status in OPEN_STATUSES]
        closing = list(open_reports) if every else []
        if report_id is not None:
            named = next((report for report in open_reports if report.id == report_id), None)
            if named is None:
                named = await _named_elsewhere(uow, statement, report_id)
            if named not in closing:
                closing.append(named)
        closing += [report for report in locked if report.status not in OPEN_STATUSES]
        return closing

    async def _tell(self, decided: ModerationAction, closed: Sequence[Report]) -> None:
        """Once committed: the decision in the log (by its IDs), the contributor told, then
        each notifier who gave an address. A mail that does not leave is sent again by the
        daily job; it changes nothing decided."""
        self._log(
            "moderation_decided",
            action=decided.action.value,
            statement_id=str(decided.target_id),
            **({} if decided.report_id is None else {"report_id": str(decided.report_id)}),
            decision_id=str(decided.id),
        )
        if self._notifier is None:
            return
        await self._notifier.notify(decided.id)
        for report in closed:
            if report.reporter_email_encrypted is not None:
                await self._notifier.tell_notifier(report.id)
