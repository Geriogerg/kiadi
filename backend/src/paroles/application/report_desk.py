# SPDX-License-Identifier: AGPL-3.0-or-later
"""The moderators' desk of reports (roadmap S25c, ADR-0036).

The open reports wait here, the priority categories first, then the oldest. A list shows what
is reported and why in one word, never who sent it, their address nor what they wrote: a
moderator reads one report at a time, and each reading is recorded in the audit log, as
``moderation show`` records it.
"""

from collections.abc import Callable
from dataclasses import dataclass

from paroles.application.moderate_statement import ModerateStatement
from paroles.application.reject_report import RejectReport
from paroles.application.review_contributions import QUEUE_PAGE, current_moderator
from paroles.application.review_reports import ReportRead, read_report
from paroles.domain.entities import AppUser, Person, Statement
from paroles.domain.enums import DecisionTarget, ModerationActionKind, ReportTargetType
from paroles.domain.errors import ConflictError, NotFoundError
from paroles.domain.ids import ReportId
from paroles.domain.moderation import (
    OPEN_STATUSES,
    PRIORITY_CATEGORIES,
    DeskCursor,
    ModerationAction,
    Report,
    ReportMeasure,
)
from paroles.ports.crypto import PiiCipher
from paroles.ports.repositories import UnitOfWork


@dataclass(frozen=True, slots=True)
class ReportItem:
    """An open report as the desk lists it, with the statement it is about (None if it is not
    known: a notice recorded before its statement was kept, about a passage cut again since)
    and who the statement is of."""

    report: Report
    statement: Statement | None
    person: Person | None


@dataclass(frozen=True, slots=True)
class ReportPage:
    """A page of the desk; where the next one starts."""

    items: tuple[ReportItem, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class ReportFile:
    """A report as a moderator reads it: what its sender wrote and who they are, the
    statement (and the passage named, if any), the decisions taken on the statement, oldest
    first, and the other open reports about it."""

    read: ReportRead
    statement: Statement | None
    passage_text: str | None
    person: Person | None
    decisions: tuple[ModerationAction, ...]
    others: tuple[Report, ...]


class ReportDesk:
    """The reports, as the moderators read and decide them on the site (S25c)."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        cipher: PiiCipher,
        moderate: ModerateStatement,
        reject: RejectReport,
    ) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._moderate = moderate
        self._reject = reject

    async def page(
        self, moderator: AppUser, *, cursor: str | None = None, limit: int = QUEUE_PAGE
    ) -> ReportPage:
        """The open reports, priority categories first, then oldest first, from ``cursor``.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            InvalidCursorError: If ``cursor`` is not one this server wrote.
        """
        after = None if cursor is None else DeskCursor.decode(cursor)
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            found = await uow.reports.open_page(after=after, limit=limit + 1)
            shown = found[:limit]
            items = tuple([await _item(uow, report) for report in shown])
        last = shown[-1] if len(found) > limit else None
        return ReportPage(items, None if last is None else _cursor(last).encode())

    async def read(self, moderator: AppUser, report_id: ReportId) -> ReportFile:
        """The report with the identity of its sender, open or closed; recorded in the audit
        log. Received or acknowledged, it is now in review.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such report.
        """
        async with self._uow_factory() as uow:
            reader = await current_moderator(uow, moderator)
            read = await read_report(uow, reader, report_id, self._cipher)
            report, statement_id = read.report, read.statement_id
            statement = None if statement_id is None else await uow.statements.get(statement_id)
            person, passage_text = None, None
            decisions: tuple[ModerationAction, ...] = ()
            others: tuple[Report, ...] = ()
            if statement is not None:
                person = await uow.persons.get(statement.person_id)
                decisions = tuple(
                    await uow.moderation_actions.on_target(DecisionTarget.STATEMENT, statement.id)
                )
                others = tuple(
                    each
                    for each in await uow.reports.about_statement(statement.id)
                    if each.id != report.id and each.status in OPEN_STATUSES
                )
                if report.target_type is ReportTargetType.PASSAGE:
                    passage_text = next(
                        (
                            passage.text
                            for passage in await uow.passages.list_for_statement(statement.id)
                            if passage.id == report.target_id
                        ),
                        None,
                    )
            await uow.commit()
        return ReportFile(read, statement, passage_text, person, decisions, others)

    async def decide(
        self,
        moderator: AppUser,
        report_id: ReportId,
        measure: ReportMeasure,
        *,
        facts: str,
        ground: str,
    ) -> ModerationAction:
        """Answer the open report with a measure on its statement: a hide or a legal removal,
        which closes every open report about it (``ModerateStatement``). The contributor and
        each notifier who left an address are told.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ReasonsNameANotifierError: If they name a notifier of the statement.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such report, or its statement is not known.
            ConflictError: If the report is closed.
            InvalidTransition: If the statement can no longer be decided so.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            report = await uow.reports.get(report_id)
            if report is None:
                raise NotFoundError(f"no report {report_id}")
            if report.status not in OPEN_STATUSES:
                raise ConflictError(f"the report {report_id} is closed")
            statement_id = await uow.reports.target_statement(report)
        if statement_id is None:
            raise NotFoundError(f"no statement known for the report {report_id}")
        return await self._moderate.decide(
            moderator,
            statement_id,
            ModerationActionKind(measure.value),
            facts=facts,
            ground=ground,
            report_id=report_id,
        )

    async def reject(
        self, moderator: AppUser, report_id: ReportId, *, facts: str, ground: str
    ) -> ModerationAction:
        """Reject the open report: no measure on its statement (``RejectReport``). Its
        notifier, if they left an address, is told; the contributor is not.

        Raises:
            InvariantViolationError: If the facts or the ground are blank or too long.
            ReasonsNameANotifierError: If they name the notifier or give their address.
            ModerationRefusedError: If the account is not a moderator now.
            NotFoundError: If there is no such report.
            InvalidTransition: If the report is closed.
        """
        return await self._reject.decide(moderator, report_id, facts=facts, ground=ground)


async def _item(uow: UnitOfWork, report: Report) -> ReportItem:
    statement_id = await uow.reports.target_statement(report)
    statement = None if statement_id is None else await uow.statements.get(statement_id)
    person = None if statement is None else await uow.persons.get(statement.person_id)
    return ReportItem(report, statement, person)


def _cursor(report: Report) -> DeskCursor:
    if report.created_at is None:  # read from the database: set
        raise LookupError("a report without its time")
    return DeskCursor(priority_rank(report), report.created_at, report.id)


def priority_rank(report: Report) -> int:
    """0 for a report of a priority category, else 1: the desk's order."""
    return 0 if report.category in PRIORITY_CATEGORIES else 1
