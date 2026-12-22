# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles moderation …`: the queue of notices and the decisions of a moderator (roadmap S15).

Notices are also read and decided on the site since S25c (``/moderation/signalements``); both
go through the same use cases. Requests for a right of reply are handled here only. The
commands run as the application role. A decision always carries its reasons (``--facts`` and
``--ground``) and the account that takes it (``--as``). A request for a right of reply is read,
verified, then published or refused with ``paroles moderation reply …``; its text, the name and
the address of who asks are printed by ``reply show`` only. A refused command exits with one line
on the error stream and changes nothing. A list never prints what the sender of a notice or of
a request for a right of reply wrote, nor who it is.
"""

import asyncio
from collections.abc import Callable, Coroutine, Sequence
from typing import Annotated, Any
from uuid import UUID

import structlog
import typer

from paroles.adapters.crypto import settings_cipher
from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.mail.build import build_mailer
from paroles.application.acknowledge_reports import AcknowledgePending, PendingOutcome
from paroles.application.handle_reply import HandleReply
from paroles.application.moderate_statement import CLOSE_EVERY_REPORT, ModerateStatement
from paroles.application.notify_decisions import DecisionNotifier, NotifyPending
from paroles.application.reject_report import RejectReport
from paroles.application.review_replies import ReadReply, ReplyQueue, ReplyRead, WaitingReply
from paroles.application.review_reports import ReadReport, ReportQueue, ReportRead
from paroles.domain.enums import ModerationActionKind, ReportCategory, ReportStatus
from paroles.domain.errors import ConfigurationError, DomainError
from paroles.domain.ids import ReplyId, ReportId, StatementId
from paroles.domain.moderation import PRIORITY_CATEGORIES, Reply, Report
from paroles.logging import configure_logging
from paroles.ports.crypto import PiiCipher
from paroles.ports.repositories import UnitOfWork
from paroles.settings import get_settings

moderation_app = typer.Typer(no_args_is_help=True, help="Notices and moderation decisions (S15).")
reply_app = typer.Typer(
    no_args_is_help=True, help="Requests for a right of reply: read, verify, publish, refuse."
)
moderation_app.add_typer(reply_app, name="reply")

UowFactory = Callable[[], UnitOfWork]
StatementArg = Annotated[UUID, typer.Argument(help="ID of the statement.")]
ModeratorOpt = Annotated[str, typer.Option("--as", help="Moderator account that decides.")]
FactsOpt = Annotated[
    str,
    typer.Option(
        "--facts",
        help=(
            "What was found: the facts and circumstances (required). Sent to the contributor:"
            " do not name who reported."
        ),
    ),
]
GroundOpt = Annotated[
    str,
    typer.Option(
        "--ground",
        help=(
            "The rule or the law the decision rests on (required). Sent to the contributor and"
            " to whoever reported."
        ),
    ),
]
ReportOpt = Annotated[
    UUID | None,
    typer.Option("--report", help="The notice this decision answers: it is closed with it."),
]
ReplyArg = Annotated[UUID, typer.Argument(help="ID of the request for a right of reply.")]
# In the queue, a request for a right of reply received more than two days ago.
LATE_FLAG = "J+2"
# What `reply show` prints of who sent a reply once the purge erased it.
SENDER_ERASED = "erased 3 years after the publication"


logger = structlog.get_logger(__name__)


@moderation_app.callback()
def main() -> None:
    """Notices and moderation decisions (S15)."""
    configure_logging(get_settings().log_level)


def _log_decision(action: str, **targets: str | None) -> None:
    """One line in the logs of the server for each decision: after a restore, the decisions
    taken since the backup are redone from them (docs/ops/restore.md). What was decided on
    what, never the reasons, who asked or who decided."""
    logger.info("moderation_decided", action=action, **targets)


def _run[T](work: Callable[[UowFactory], Coroutine[Any, Any, T]]) -> T:
    """Run ``work`` on the application role's engine; a refusal ends the command with one line
    on the error stream."""

    async def with_engine() -> T:
        engine = create_engine(get_settings())
        try:
            session_factory = create_session_factory(engine)
            return await work(lambda: SqlUnitOfWork(session_factory))
        finally:
            await engine.dispose()

    try:
        return asyncio.run(with_engine())
    except DomainError as exc:
        typer.echo(f"Refused: {exc}", err=True)
        raise typer.Exit(code=1) from None


def _queue_line(report: Report) -> str:
    """One report of the queue: nothing its sender wrote, nothing about the sender."""
    received = "" if report.created_at is None else f"{report.created_at:%Y-%m-%d %H:%M}"
    priority = "priority" if report.category in PRIORITY_CATEGORIES else "-"
    return (
        f"{report.id}  {received}  {report.status.value:<12}  {priority:<8}  "
        f"{report.category.value}  {report.target_type.value} {report.target_id}"
    )


def _reply_line(waiting: WaitingReply) -> str:
    """One request of the queue: nothing that was sent, nothing about who asks."""
    reply = waiting.reply
    received = "" if reply.received_at is None else f"{reply.received_at:%Y-%m-%d %H:%M}"
    flag = LATE_FLAG if waiting.late else "-"
    return (
        f"{reply.id}  {received}  {reply.status.value:<12}  {flag:<{len(LATE_FLAG)}}  "
        f"statement {reply.statement_id}"
    )


@moderation_app.command()
def queue(
    *,
    status: Annotated[
        ReportStatus | None,
        typer.Option("--status", help="Only the reports in this status (default: the open ones)."),
    ] = None,
    category: Annotated[
        ReportCategory | None, typer.Option("--category", help="Only this category.")
    ] = None,
) -> None:
    """List the reports to examine: priority categories first, then oldest first. Then,
    unless a filter asks for reports only, the requests for a right of reply that wait, oldest
    first: J+2 flags one received more than two days ago."""
    reports_only = status is not None or category is not None

    async def read(uow_factory: UowFactory) -> tuple[Sequence[Report], Sequence[WaitingReply]]:
        reports = await ReportQueue(uow_factory).run(status=status, category=category)
        return reports, [] if reports_only else await ReplyQueue(uow_factory).run()

    reports, replies = _run(read)
    if reports:
        typer.echo(f"Reports: {len(reports)} (priority categories first, then oldest first)")
        for report in reports:
            typer.echo(_queue_line(report))
    else:
        typer.echo("No report to examine.")
    if reports_only:
        return
    if not replies:
        typer.echo("No reply request to examine.")
        return
    typer.echo(
        f"Reply requests: {len(replies)} "
        f"(oldest first; {LATE_FLAG}: received more than two days ago)"
    )
    for waiting in replies:
        typer.echo(_reply_line(waiting))


def _cipher() -> PiiCipher:
    """The cipher of the addresses.

    Raises:
        ConfigurationError: Without the key, or with one that is not a key.
    """
    cipher = settings_cipher(get_settings())
    if cipher is None:
        raise ConfigurationError(
            "PAROLES_PII_KEY is not set: the address of a sender cannot be read without it"
        )
    return cipher


def _address_line(address: str | None, *, unreadable: bool) -> str:
    """What `show` prints for an address: a key that changed loses the address, not the rest."""
    if unreadable:
        return "unreadable with the key of this server"
    return address or "not given"


def _print_report(read: ReportRead) -> None:
    report = read.report
    received = "" if report.created_at is None else f"{report.created_at:%Y-%m-%d %H:%M %Z}"
    typer.echo(f"Report {report.id}")
    typer.echo(f"Received: {received}")
    typer.echo(f"Status: {report.status.value}")
    typer.echo(f"Category: {report.category.value}")
    typer.echo(f"About: {report.target_type.value} {report.target_id}")
    typer.echo(f"Statement: {read.statement_id or 'no longer known'}")
    # Each on its own line: a name written as an address cannot pass for one.
    typer.echo(f"Name: {report.reporter_name or 'not given'}")
    typer.echo(f"Address: {_address_line(read.reporter_email, unreadable=read.email_unreadable)}")
    typer.echo("Explanation:")
    typer.echo(report.explanation)


@moderation_app.command()
def show(
    report_id: Annotated[UUID, typer.Argument(help="ID of the notice.")],
    *,
    moderator: ModeratorOpt,
) -> None:
    """Print one notice with what its sender wrote, their name and their address. The reading
    is recorded in the audit log, and the notice is now in review."""

    async def read(uow_factory: UowFactory) -> ReportRead:
        return await ReadReport(uow_factory, _cipher()).run(
            ReportId(report_id), moderator_handle=moderator
        )

    _print_report(_run(read))


def _teller(uow_factory: UowFactory) -> tuple[PiiCipher | None, DecisionNotifier | None]:
    """With the key of the addresses: the cipher that reads the notifiers' addresses (the
    reasons may not give them) and who tells a decision once it is committed (S25c). Without
    it, nobody is told now: notify-pending tells them once the key is set."""
    settings = get_settings()
    cipher = settings_cipher(settings)
    if cipher is None:
        return None, None
    notifier = DecisionNotifier(
        uow_factory, cipher, build_mailer(settings), site_url=settings.public_site_url, log=_log
    )
    return cipher, notifier


def _moderate(uow_factory: UowFactory) -> ModerateStatement:
    cipher, notifier = _teller(uow_factory)
    return ModerateStatement(uow_factory, cipher=cipher, notifier=notifier)


def _decide(
    action: ModerationActionKind,
    statement_id: UUID,
    *,
    moderator: str,
    facts: str,
    ground: str,
    report: UUID | None,
) -> None:
    decided = _run(
        lambda uow_factory: _moderate(uow_factory).run(
            StatementId(statement_id),
            action,
            facts=facts,
            ground=ground,
            moderator_handle=moderator,
            report_id=None if report is None else ReportId(report),
        )
    )
    _log_decision(
        action.value,
        statement_id=str(statement_id),
        report_id=None if report is None else str(report),
        decision_id=str(decided.id),
    )
    closed = "" if report is None else f"; report {report} is closed (actioned)"
    if action in CLOSE_EVERY_REPORT:  # S25c: every open report on the statement
        closed = "; every open report on it is closed (actioned)"
    typer.echo(
        f"Decision {decided.id} recorded: {action.value} on statement {statement_id}{closed}"
    )
    if action is ModerationActionKind.RESTORE:
        # Vectors and themes are computed for public passages only.
        typer.echo(
            "If the statement was corrected while it was hidden, its passages have no vector and "
            "no theme yet: run `paroles index embed`, then `paroles topics assign`."
        )


@moderation_app.command()
def hide(
    statement_id: StatementArg,
    *,
    moderator: ModeratorOpt,
    facts: FactsOpt = "",
    ground: GroundOpt = "",
    report: ReportOpt = None,
) -> None:
    """Hide a statement while it is examined: it leaves the search and its page at once."""
    _decide(
        ModerationActionKind.HIDE,
        statement_id,
        moderator=moderator,
        facts=facts,
        ground=ground,
        report=report,
    )


@moderation_app.command()
def restore(
    statement_id: StatementArg,
    *,
    moderator: ModeratorOpt,
    facts: FactsOpt = "",
    ground: GroundOpt = "",
    report: ReportOpt = None,
) -> None:
    """Make a hidden statement public again. A legal removal is never restored."""
    _decide(
        ModerationActionKind.RESTORE,
        statement_id,
        moderator=moderator,
        facts=facts,
        ground=ground,
        report=report,
    )


@moderation_app.command("remove-legal")
def remove_legal(
    statement_id: StatementArg,
    *,
    moderator: ModeratorOpt,
    facts: FactsOpt = "",
    ground: GroundOpt = "",
    report: ReportOpt = None,
) -> None:
    """Remove a statement for a legal reason: for good, and no import touches it again."""
    _decide(
        ModerationActionKind.REMOVE_LEGAL,
        statement_id,
        moderator=moderator,
        facts=facts,
        ground=ground,
        report=report,
    )


@moderation_app.command()
def reject(
    report_id: Annotated[UUID, typer.Argument(help="ID of the notice.")],
    *,
    moderator: ModeratorOpt,
    facts: FactsOpt = "",
    ground: GroundOpt = "",
) -> None:
    """Close a notice without acting on its content, with the reasons of the rejection."""

    def rejecting(uow_factory: UowFactory) -> RejectReport:
        cipher, notifier = _teller(uow_factory)
        return RejectReport(uow_factory, cipher=cipher, notifier=notifier)

    decided = _run(
        lambda uow_factory: rejecting(uow_factory).run(
            ReportId(report_id), facts=facts, ground=ground, moderator_handle=moderator
        )
    )
    # "reject": the command that redoes it after a restore (docs/ops/restore.md).
    _log_decision("reject", report_id=str(report_id), decision_id=str(decided.id))
    typer.echo(f"Decision {decided.id} recorded: report {report_id} is closed (rejected)")


@moderation_app.command("acknowledge-pending")
def acknowledge_pending() -> None:
    """Send the acknowledgments that did not leave: those of the notices that hold an address,
    oldest first, opened and decided ones included. Run it again after a mail server was down."""
    settings = get_settings()

    async def send(uow_factory: UowFactory) -> PendingOutcome:
        pending = AcknowledgePending(
            uow_factory, _cipher(), build_mailer(settings), site_url=settings.public_site_url
        )
        return await pending.run()

    outcome = _run(send)
    plural = "" if outcome.sent == 1 else "s"
    summary = f"{outcome.sent} acknowledgment{plural} sent"
    if outcome.failed or outcome.unreadable:
        typer.echo(
            f"{summary}, {outcome.failed} not taken by the mail server, "
            f"{outcome.unreadable} unreadable with the key of this server",
            err=True,
        )
        raise typer.Exit(code=1)
    typer.echo(summary)


def _log(event: str, /, **fields: str | int) -> None:
    logger.info(event, **fields)


@moderation_app.command("notify-pending")
def notify_pending() -> None:
    """Tell the contributors the decisions on their contributions they were not told (S25),
    and the notifiers the decisions on their reports (S25c): those a mail server that was down
    did not take, oldest first. Run by the daily job."""
    settings = get_settings()

    async def send(uow_factory: UowFactory) -> PendingOutcome:
        notifier = DecisionNotifier(
            uow_factory,
            _cipher(),
            build_mailer(settings),
            site_url=settings.public_site_url,
            log=_log,
        )
        return await NotifyPending(uow_factory, notifier).run()

    outcome = _run(send)
    plural = "" if outcome.sent == 1 else "s"
    summary = f"{outcome.sent} decision{plural} told"
    if outcome.failed or outcome.unreadable:
        typer.echo(
            f"{summary}, {outcome.failed} not taken by the mail server, "
            f"{outcome.unreadable} unreadable with the key of this server",
            err=True,
        )
        raise typer.Exit(code=1)
    typer.echo(summary)


def _requester_lines(read: ReplyRead) -> tuple[list[str], list[str]]:
    """Who sent the request, and how they were checked. Once the purge erased them (a reply
    published more than 3 years ago), both say it did."""
    reply, check = read.reply, read.reply.identity_check
    if reply.requester_name is None:
        return [f"Name: {SENDER_ERASED}", f"Address: {SENDER_ERASED}"], [
            f"Identity check: {SENDER_ERASED}"
        ]
    address = _address_line(read.requester_email, unreadable=read.email_unreadable)
    who = [f"Name: {reply.requester_name}", f"Address: {address}"]
    if check is None:
        return who, ["Identity check: not done"]
    checked = f"Checked: {check.verified_at:%Y-%m-%d %H:%M %Z} by account {check.verified_by}"
    return who, [f"Identity check: {check.means}", checked]


def _print_reply(read: ReplyRead) -> None:
    reply = read.reply
    received = "" if reply.received_at is None else f"{reply.received_at:%Y-%m-%d %H:%M %Z}"
    who, checked = _requester_lines(read)
    typer.echo(f"Reply request {reply.id}")
    typer.echo(f"Received: {received}")
    typer.echo(f"Status: {reply.status.value}")
    typer.echo(f"Statement: {reply.statement_id}")
    typer.echo(f"Person: {reply.person_id}")
    for line in [*who, f"Capacity: {reply.requester_capacity.value}", *checked]:
        typer.echo(line)
    if reply.published_at is not None:
        typer.echo(f"Published: {reply.published_at:%Y-%m-%d %H:%M %Z}")
    if reply.refusal_reason is not None:
        typer.echo(f"Refusal reason: {reply.refusal_reason}")
    typer.echo("Text:")
    typer.echo(reply.text)


@reply_app.command("show")
def reply_show(reply_id: ReplyArg, *, moderator: ModeratorOpt) -> None:
    """Print one request with its text, the name and the address of who asks, and what was
    decided. The reading is recorded in the audit log."""

    async def read(uow_factory: UowFactory) -> ReplyRead:
        return await ReadReply(uow_factory, _cipher()).run(
            ReplyId(reply_id), moderator_handle=moderator
        )

    _print_reply(_run(read))


def _decided(reply: Reply, where: str = "") -> None:
    """Tell what became of a request: nothing that was sent, nothing the moderator wrote."""
    _log_decision(
        f"reply_{reply.status.value}", reply_id=str(reply.id), statement_id=str(reply.statement_id)
    )
    typer.echo(f"Reply request {reply.id} is {reply.status.value}{where}")


@reply_app.command("verify")
def reply_verify(
    reply_id: ReplyArg,
    *,
    moderator: ModeratorOpt,
    means: Annotated[
        str,
        typer.Option("--means", help="How who asks was checked (required); kept, never public."),
    ] = "",
) -> None:
    """Record that who asks was checked, and how: a reply is published only after."""
    _decided(
        _run(
            lambda uow_factory: HandleReply(uow_factory).verify(
                ReplyId(reply_id), means=means, moderator_handle=moderator
            )
        )
    )


@reply_app.command("publish")
def reply_publish(reply_id: ReplyArg, *, moderator: ModeratorOpt) -> None:
    """Publish a verified reply: it is shown next to its statement from now on."""
    reply = _run(
        lambda uow_factory: HandleReply(uow_factory).publish(
            ReplyId(reply_id), moderator_handle=moderator
        )
    )
    _decided(reply, f": shown next to statement {reply.statement_id}")


@reply_app.command("refuse")
def reply_refuse(
    reply_id: ReplyArg,
    *,
    moderator: ModeratorOpt,
    reason: Annotated[
        str,
        typer.Option("--reason", help="Why the reply is refused (required); kept, never public."),
    ] = "",
) -> None:
    """Refuse a reply, with the reason: it is never shown."""
    _decided(
        _run(
            lambda uow_factory: HandleReply(uow_factory).refuse(
                ReplyId(reply_id), reason=reason, moderator_handle=moderator
            )
        )
    )
