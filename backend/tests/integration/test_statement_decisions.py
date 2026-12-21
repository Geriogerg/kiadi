# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator's decision on a published statement (roadmap S25c, ADR-0036): one use case for
the site and the command line.

A decision on a community statement holds its contributor's account first and is written for
them; a hide or a legal removal closes every open report on the statement, each linked to the
decision; a report's rejection is a decision too; reasons that name who reported are refused.
As the application role; synthetic words of fictional persons, fictional accounts.
"""

import asyncio
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.conftest import RecordingMailer

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.repositories import SqlStatementRepository
from paroles.application.accounts import DeleteAccount
from paroles.application.appeal_desk import AppealDesk
from paroles.application.intake import Receipt
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.notices import french_day
from paroles.application.notify_decisions import DecisionNotifier, NotifyPending, Told
from paroles.application.reject_report import RejectReport
from paroles.application.send_report import SendReport
from paroles.cli import moderation
from paroles.domain.appeal import AppealAnswer, last_day
from paroles.domain.enums import (
    AppealStatus,
    ContributionStatus,
    ModerationActionKind,
    ReportCategory,
    ReportStatus,
    ReportTargetType,
)
from paroles.domain.errors import (
    AppealRefusal,
    AppealRefusedError,
    ConflictError,
    InvalidTransition,
    NotFoundError,
    ReasonsNameANotifierError,
)
from paroles.domain.ids import AppealId, ContributionId, ReportId, StatementId, uuid7
from paroles.domain.moderation import Report

from .conftest import LOCK_WAIT_S, PII_KEY, paused, waiting_for_the_account
from .test_appeals import ADDRESS, SITE_URL, WHY, contributions, refused, with_address
from .test_cli_moderation import invoke, use_key
from .test_review_contributions import Review, review
from .test_verify_contributions import KNOWN, SECOND_SAID, FakeFetcher, article, received

pytestmark = pytest.mark.integration

__all__ = ["review"]  # the fixture, used by name

FACTS = "Les mots publiés sont ceux d'un autre orateur de la séance fictive."
GROUND = "Règles de contribution, point 2 : les mots de la personne seulement."
NOTIFIER = "Dominique Exemple"
NOTIFIER_ADDRESS = "dominique@example.org"
CIPHER = FernetCipher(PII_KEY)


def moderate(review: Review, **named: Any) -> ModerateStatement:
    return ModerateStatement(review.site.uow, cipher=CIPHER, clock=review.site.clock, **named)


async def decide(
    review: Review,
    statement_id: StatementId,
    action: ModerationActionKind = ModerationActionKind.HIDE,
    **changes: Any,
) -> Any:
    options: dict[str, Any] = {
        "facts": FACTS,
        "ground": GROUND,
        "moderator_handle": review.moderator.handle,
    }
    uow_factory = changes.pop("uow_factory", None)
    service = (
        moderate(review)
        if uow_factory is None
        else ModerateStatement(uow_factory, cipher=CIPHER, clock=review.site.clock)
    )
    return await service.run(statement_id, action, **(options | changes))


async def reported(
    review: Review,
    statement_id: StatementId,
    *,
    name: str | None = None,
    address: str | None = None,
    passage: bool = False,
    status: ReportStatus = ReportStatus.RECEIVED,
) -> Report:
    """A notice about the statement, or one of its passages, as the intake records it (or, with
    ``status``, as a decision before S25c left it: closed, with no decision named)."""
    target = statement_id
    if passage:
        target = (
            await review.site.one(
                "SELECT id FROM passage WHERE statement_id = :id LIMIT 1", id=statement_id
            )
        ).id
    report = Report(
        id=ReportId(uuid7()),
        target_type=ReportTargetType.PASSAGE if passage else ReportTargetType.STATEMENT,
        target_id=target,
        statement_id=statement_id,
        category=ReportCategory.WRONG_ATTRIBUTION,
        explanation="Explication inventée : ces mots sont d'un autre orateur.",
        reporter_name=name,
        reporter_email_encrypted=None if address is None else CIPHER.encrypt(address),
        status=status,
    )
    async with review.site.uow() as uow:
        await uow.reports.add(report)
        await uow.commit()
    return report


async def reports(review: Review) -> dict[Any, tuple[Any, ...]]:
    """(status, decided_at, decision_id, decision_sent_at) of every report, by id."""
    found = await review.site.rows(
        "SELECT id, status, decided_at, decision_id, decision_sent_at FROM report"
    )
    return {row.id: tuple(row)[1:] for row in found}


async def decisions(review: Review) -> list[Any]:
    return await review.site.rows(
        "SELECT id, target_type, target_id, action, report_id, sent_to_author,"
        " facts_and_circumstances, legal_or_policy_ground, decided_by"
        " FROM moderation_action ORDER BY created_at, id"
    )


# S25c-c31: a decision on a community statement is a change of its contributor's contributions
# (ADR-0033 point 8): it holds the account first, then reads it again. Its facts are written
# for a living contributor (sent_to_author), never for a deleted one.
async def test_a_decision_on_a_community_statement_holds_its_contributor_and_is_written_for_them(
    review: Review,
) -> None:
    site = review.site
    statement_id = await review.published()

    hidden = await decide(review, statement_id)
    restored = await decide(review, statement_id, ModerationActionKind.RESTORE)

    assert [(row.id, row.action, row.sent_to_author) for row in await decisions(review)] == [
        (hidden.id, "hide", True),
        (restored.id, "restore", True),
    ]
    assert (hidden.sent_to_author, restored.sent_to_author) == (True, True)

    # A deletion of the account holds it: the decision waits for it, then finds it deleted.
    deleting_uow, reached, go = paused(site.session_factory)
    deletion = DeleteAccount(deleting_uow, secret="secret-des-tests", clock=site.clock)
    deleting = asyncio.create_task(deletion.run(site.account.id, by=site.account.id))
    await reached.wait()
    hiding = asyncio.create_task(decide(review, statement_id))
    await waiting_for_the_account(site.session_factory, 1)
    go.set()
    _, after = await asyncio.wait_for(asyncio.gather(deleting, hiding), timeout=30)

    assert after.sent_to_author is False
    assert (await decisions(review))[-1].sent_to_author is False


# S25c-c32 (Q9): a hide or a legal removal closes every open report on the statement, about the
# statement or one of its passages, each linked to the decision (written first); a closed one
# keeps its own. The report the moderator named must be among them.
async def test_hiding_a_statement_closes_every_open_report_on_it(review: Review) -> None:
    site = review.site
    statement_id = await review.published()
    named = await reported(review, statement_id, name=NOTIFIER, address=NOTIFIER_ADDRESS)
    on_passage = await reported(review, statement_id, passage=True)
    rejected = await reported(review, statement_id)
    refused = await RejectReport(site.uow, clock=site.clock).run(
        rejected.id, facts=FACTS, ground=GROUND, moderator_handle=review.moderator.handle
    )

    hidden = await decide(review, statement_id, report_id=named.id)

    states = await reports(review)
    assert states[named.id] == ("actioned", site.clock(), hidden.id, None)
    assert states[on_passage.id] == ("actioned", site.clock(), hidden.id, None)
    assert states[rejected.id][:3] == ("rejected", states[rejected.id][1], refused.id)
    [*_, last] = await decisions(review)
    assert (last.id, last.report_id) == (hidden.id, named.id)

    # A report received before S25c on a hidden statement (the intake now refuses one) is
    # closed by its legal removal.
    late = await reported(review, statement_id)
    site.clock.advance(minutes=5)
    removed = await decide(review, statement_id, ModerationActionKind.REMOVE_LEGAL)

    assert (await reports(review))[late.id] == ("actioned", site.clock(), removed.id, None)
    assert (await reports(review))[named.id][2] == hidden.id  # closed once, by the hide


# S25c-c33: a report closed without acting on its content is a decision like the others: its
# reasons with it in moderation_action, its ids only in the audit (no reasons there any more).
async def test_a_report_rejection_is_a_decision_with_ids_only_in_the_audit(
    review: Review,
) -> None:
    site = review.site
    statement_id = await review.published()
    report = await reported(review, statement_id, name=NOTIFIER, address=NOTIFIER_ADDRESS)

    decided = await RejectReport(site.uow, clock=site.clock).run(
        report.id,
        facts=f" {FACTS} ",
        ground=f"{GROUND}\n",
        moderator_handle=review.moderator.handle,
    )

    [row] = await decisions(review)
    assert tuple(row) == (
        decided.id,
        "report",
        report.id,
        "reject_report",
        report.id,
        False,
        FACTS,
        GROUND,
        review.moderator.id,
    )
    assert (await reports(review))[report.id] == ("rejected", site.clock(), decided.id, None)
    events = await site.rows(
        "SELECT action, actor_id, target_type, target_id, details FROM audit_event"
        " WHERE action LIKE 'moderation.%' OR action LIKE 'report.%' ORDER BY created_at, id"
    )
    assert [tuple(event) for event in events] == [
        (
            "moderation.reject_report",
            review.moderator.id,
            "report",
            report.id,
            {"action_id": str(decided.id), "report_id": str(report.id)},
        )
    ]
    assert (await site.one("SELECT visibility FROM statement WHERE id = :id", id=statement_id))[
        0
    ] == "public"


# S25c-c34 (D4): the facts go to the contributor and the ground to the notifiers: reasons that
# name a notifier of the reports the decision closes (as stored, three characters or more,
# whatever the case) or give their address are refused, in fixed words, and nothing is written.
async def test_reasons_naming_a_notifier_are_refused_and_nothing_is_written(
    review: Review, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    site = review.site
    statement_id = await review.published()
    first = await reported(review, statement_id, name=NOTIFIER, address=NOTIFIER_ADDRESS)
    await reported(review, statement_id, name="Al")  # too short to be looked for
    before = await reports(review)

    for reasons in (
        {"facts": f"Signalé par {NOTIFIER.upper()}, qui a raison."},
        {"ground": f"Voir le message de {NOTIFIER_ADDRESS.title()}."},
    ):
        with pytest.raises(ReasonsNameANotifierError) as named:
            await decide(review, statement_id, **reasons)
        assert "dominique" not in str(named.value).casefold()
        with pytest.raises(ReasonsNameANotifierError):
            await RejectReport(site.uow, cipher=CIPHER, clock=site.clock).run(
                first.id,
                **({"facts": FACTS, "ground": GROUND} | reasons),
                moderator_handle=review.moderator.handle,
            )

    use_key(commands_use_test_database, PII_KEY)
    for option, value in (("--facts", NOTIFIER.lower()), ("--ground", NOTIFIER_ADDRESS)):
        reasons = {"--facts": FACTS, "--ground": GROUND} | {option: f"Selon {value}."}
        command = await invoke(
            "moderation",
            "hide",
            statement_id,
            "--as",
            review.moderator.handle,
            *(item for pair in reasons.items() for item in pair),
        )
        assert command.exit_code == 1, command.output
        assert command.stderr.startswith("Refused: the reasons name who reported")
        assert "dominique" not in command.output.casefold()

    assert await decisions(review) == []
    assert await reports(review) == before
    assert (await site.one("SELECT visibility FROM statement WHERE id = :id", id=statement_id))[
        0
    ] == "public"
    # A name too short to be looked for is a word like the others ("légal" holds "al").
    hidden = await decide(review, statement_id, facts=f"{FACTS} Motif légal.")
    assert hidden.action is ModerationActionKind.HIDE


async def waiting_on_the_statement(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Return once a session waits for a lock while it reads a statement; fail after
    LOCK_WAIT_S. (Its long column list cuts the query's text before its FOR clause.)"""
    async with asyncio.timeout(LOCK_WAIT_S):
        while True:
            await asyncio.sleep(0.02)
            async with session_factory() as session:
                waiting = await session.scalar(
                    text(
                        "SELECT count(*) FROM pg_stat_activity"
                        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                        " AND query LIKE :query"
                    ),
                    {"query": "SELECT statement.id,%"},
                )
            if waiting:
                return


def intake(review: Review, uow_factory: Any = None) -> Any:
    """A reader's notice about the statement, as the site's form sends it (no address)."""
    service = SendReport(
        uow_factory or review.site.uow,
        CIPHER,
        RecordingMailer(),
        site_url="https://paroles.example",
        rate_limit=100,
        rate_window_s=3600,
        clock=review.site.clock,
    )

    async def send(statement_id: StatementId) -> Receipt:
        return await service.run(
            target_type=ReportTargetType.STATEMENT,
            target_id=statement_id,
            category=ReportCategory.WRONG_ATTRIBUTION,
            explanation="Explication inventée : ces mots sont d'un autre orateur de la séance.",
            reporter_name=None,
            reporter_email=None,
            good_faith=True,
            fingerprint="empreinte-de-test",
        )

    return send


# S25c-c35 (Q9): the intake holds the statement it records a notice about (FOR KEY SHARE, public
# only), so a hide never leaves an open notice behind: a notice sent while a hide is decided
# waits for it, then finds nothing public; a hide decided while a notice is recorded waits for
# it, then closes it.
async def test_a_statement_hidden_while_it_is_reported_is_not_reported(review: Review) -> None:
    site = review.site
    statement_id = await review.published()

    hiding_uow, reached, go = paused(site.session_factory)
    hiding = asyncio.create_task(decide(review, statement_id, uow_factory=hiding_uow))
    await reached.wait()
    sending = asyncio.create_task(intake(review)(statement_id))
    await waiting_on_the_statement(site.session_factory)
    go.set()
    _, refused = await asyncio.wait_for(
        asyncio.gather(hiding, sending, return_exceptions=True), timeout=30
    )

    assert isinstance(refused, NotFoundError), refused
    assert await reports(review) == {}

    await decide(review, statement_id, ModerationActionKind.RESTORE)
    sending_uow, reached, go = paused(site.session_factory)
    sending = asyncio.create_task(intake(review, sending_uow)(statement_id))
    await reached.wait()
    hiding = asyncio.create_task(decide(review, statement_id))
    await waiting_on_the_statement(site.session_factory)
    go.set()
    receipt, hidden = await asyncio.wait_for(asyncio.gather(sending, hiding), timeout=30)

    [(report_id, state)] = (await reports(review)).items()
    assert str(report_id) == receipt.reference
    assert state[0::2] == ("actioned", hidden.id)


def notifier(review: Review, mailer: RecordingMailer) -> DecisionNotifier:
    return DecisionNotifier(
        review.site.uow, CIPHER, mailer, site_url=SITE_URL, clock=review.site.clock
    )


async def notified_at(review: Review, decision_id: Any) -> Any:
    return (
        await review.site.one(
            "SELECT notified_at FROM moderation_action WHERE id = :id", id=decision_id
        )
    ).notified_at


# S25c-c38 (AC1, Q8): a decision on a community statement is mailed to its contributor once it
# is committed, from the site's use case and from the command line alike; a mail server that
# does not take it leaves it to notify-pending, which lists only the decisions of a living
# contributor with an address. A refusal appealed before it was told is told without the appeal.
async def test_a_statement_decision_is_mailed_to_its_contributor_at_once_from_the_site_and_the_command_line(  # noqa: E501
    review: Review, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    site = review.site
    await with_address(review)
    mailer = RecordingMailer()
    statement_id = await review.published()

    hidden = await moderate(review, notifier=notifier(review, mailer)).decide(
        review.moderator, statement_id, ModerationActionKind.HIDE, facts=FACTS, ground=GROUND
    )

    [told] = mailer.sent
    created = (
        await site.one("SELECT created_at FROM moderation_action WHERE id = :id", id=hidden.id)
    ).created_at
    assert told.to == ADDRESS
    assert "est masqué" in told.body
    assert "Elle est prise à l'initiative de la modération." in told.body
    assert f"jusqu'au {french_day(last_day(created))} inclus" in told.body
    assert FACTS in told.body
    assert await notified_at(review, hidden.id) is not None

    use_key(commands_use_test_database, PII_KEY)
    commands_use_test_database.setattr(moderation, "build_mailer", lambda _settings: mailer)
    restored = await invoke(
        "moderation",
        "restore",
        statement_id,
        "--as",
        review.moderator.handle,
        "--facts",
        FACTS,
        "--ground",
        GROUND,
    )
    assert restored.exit_code == 0, restored.output
    assert "de nouveau public" in mailer.sent[-1].body
    assert len(mailer.sent) == 2

    # Not taken by the mail server: listed, then sent by notify-pending, once.
    down = RecordingMailer(failing=True)
    again = await moderate(review, notifier=notifier(review, down)).decide(
        review.moderator, statement_id, ModerationActionKind.HIDE, facts=FACTS, ground=GROUND
    )
    async with site.uow() as uow:
        assert await uow.moderation_actions.pending_notification() == [again.id]
    outcome = await NotifyPending(site.uow, notifier(review, mailer)).run()
    assert (outcome.sent, outcome.failed) == (1, 0)
    assert "est masqué" in mailer.sent[-1].body
    async with site.uow() as uow:
        assert await uow.moderation_actions.pending_notification() == []

    # A refusal of another contribution, untold, then appealed: told without the appeal line.
    contribution_id, decision_id = await refused(review, notifier=notifier(review, down))
    await contributions(review).appeal(
        site.account, contribution_id, decision_id=decision_id, explanation=WHY
    )
    await NotifyPending(site.uow, notifier(review, mailer)).run()
    assert "n'est pas publiée" in mailer.sent[-1].body
    assert "jusqu'au" not in mailer.sent[-1].body

    # A deleted account is never told: its decisions are no longer listed.
    last = await moderate(review, notifier=notifier(review, down)).decide(
        review.moderator, statement_id, ModerationActionKind.RESTORE, facts=FACTS, ground=GROUND
    )
    await DeleteAccount(site.uow, secret="secret-des-tests", clock=site.clock).run(
        site.account.id, by=site.account.id
    )
    async with site.uow() as uow:
        assert last.id not in await uow.moderation_actions.pending_notification()


# S25c-c39 (AC1, D5): each notifier who gave an address is told the decision that closed their
# report, once, after it is committed; a mail server that does not take it leaves it to
# notify-pending. A report without an address, or closed before S25c, is never told.
async def test_each_notifier_with_an_address_is_told_once_and_notify_pending_resends(
    review: Review,
) -> None:
    site = review.site
    statement_id = await review.published()
    with_an_address = await reported(review, statement_id, name=NOTIFIER, address=NOTIFIER_ADDRESS)
    without = await reported(review, statement_id)
    before_s25c = await reported(
        review, statement_id, address=NOTIFIER_ADDRESS, status=ReportStatus.ACTIONED
    )
    down, mailer = RecordingMailer(failing=True), RecordingMailer()

    hidden = await moderate(review, notifier=notifier(review, down)).decide(
        review.moderator, statement_id, ModerationActionKind.HIDE, facts=FACTS, ground=GROUND
    )

    async with site.uow() as uow:
        assert await uow.reports.pending_decision_mail() == [with_an_address.id]
    outcome = await NotifyPending(site.uow, notifier(review, mailer)).run()
    assert outcome.sent == 1  # the contributor has no address: the notifier only
    [told] = mailer.sent
    assert told.to == NOTIFIER_ADDRESS
    assert told.subject == f"Suite donnée à votre signalement (référence {with_an_address.id})"
    assert "Le contenu signalé est masqué" in told.body
    assert GROUND in told.body
    assert FACTS not in told.body
    states = await reports(review)
    assert states[with_an_address.id][3] is not None
    assert states[without.id][2:] == (hidden.id, None)
    assert states[before_s25c.id][2:] == (None, None)
    assert await notifier(review, mailer).tell_notifier(with_an_address.id) is Told.NOT_TOLD
    assert await notifier(review, mailer).tell_notifier(before_s25c.id) is Told.NOT_TOLD
    events = await site.rows(
        "SELECT target_type, target_id, details FROM audit_event"
        " WHERE action = 'report.decision_sent'"
    )
    assert [tuple(event) for event in events] == [
        ("report", with_an_address.id, {"action_id": str(hidden.id)})
    ]

    # A rejection is told at once; the content is hidden: no link to it.
    late = await reported(review, statement_id, address=NOTIFIER_ADDRESS)
    rejected = await RejectReport(
        site.uow, cipher=CIPHER, notifier=notifier(review, mailer), clock=site.clock
    ).run(late.id, facts=FACTS, ground=GROUND, moderator_handle=review.moderator.handle)
    assert "Aucune mesure n'est prise sur le contenu signalé." in mailer.sent[-1].body
    assert "/parole/" not in mailer.sent[-1].body
    assert (await reports(review))[late.id][2] == rejected.id
    assert len(mailer.sent) == 2
    async with site.uow() as uow:
        assert await uow.reports.pending_decision_mail() == []


# --- Appeals of a hidden statement (S25c, G5) -------------------------------------------------


def desk(review: Review, mailer: RecordingMailer | None = None) -> AppealDesk:
    teller = None if mailer is None else notifier(review, mailer)
    return AppealDesk(review.site.uow, moderate(review, notifier=teller), clock=review.site.clock)


async def contribution_of(review: Review, statement_id: StatementId) -> ContributionId:
    row = await review.site.one(
        "SELECT contribution_id FROM statement WHERE id = :id", id=statement_id
    )
    return ContributionId(row.contribution_id)


async def appealed_hide(review: Review, mailer: RecordingMailer) -> tuple[Any, ...]:
    """A published statement, reported by a notifier with an address, hidden by a moderator on
    that report, then appealed by its contributor from the page of the contribution."""
    statement_id = await review.published()
    contribution_id = await contribution_of(review, statement_id)
    report = await reported(review, statement_id, name=NOTIFIER, address=NOTIFIER_ADDRESS)
    hidden = await moderate(review, notifier=notifier(review, mailer)).decide(
        review.moderator,
        statement_id,
        ModerationActionKind.HIDE,
        facts=FACTS,
        ground=GROUND,
        report_id=report.id,
    )
    review.site.clock.advance(hours=1)
    view = await contributions(review).appeal(
        review.site.account, contribution_id, decision_id=hidden.id, explanation=WHY
    )
    assert view.appeal is not None
    return statement_id, contribution_id, report, hidden, view


async def appeal_row(review: Review, contribution_id: ContributionId) -> Any:
    return await review.site.one(
        "SELECT id, decision_id, status, decided_at, outcome_id FROM appeal"
        " WHERE contribution_id = :id",
        id=contribution_id,
    )


# S25c-c40 (AC2): the contributor of a hidden statement appeals the hide from the page of their
# contribution: the page shows the hide (no link to the hidden statement) and the appeal; the
# statement stays hidden, the contribution published. The appeal waits on the moderators' desk;
# a restore reverses it: the statement is public again, the contributor told it answers their
# appeal, and the notifier told again, the report now answered by the restore.
async def test_an_appeal_of_a_hidden_statement_is_listed_and_restoring_it_reverses_it_and_tells_both_sides(  # noqa: E501
    review: Review,
) -> None:
    site = review.site
    await with_address(review)
    mailer = RecordingMailer()
    statement_id, contribution_id, report, hidden, view = await appealed_hide(review, mailer)

    assert view.contribution.status is ContributionStatus.PUBLISHED
    assert view.statement_id is None  # hidden: no link
    assert view.decision is not None
    assert (view.decision.id, view.decision.action) == (hidden.id, ModerationActionKind.HIDE)
    assert view.decision.appealable_until is None  # appealed once
    assert view.appeal is not None
    assert (view.appeal.status, view.appeal.decision_id) == (AppealStatus.OPEN, hidden.id)
    visibility = await site.one("SELECT visibility FROM statement WHERE id = :id", id=statement_id)
    assert visibility[0] == "hidden_moderated"

    page = await desk(review).page(review.moderator)
    [item] = page.items
    assert (item.appeal.id, item.statement.id, item.contested.id) == (
        view.appeal.id,
        statement_id,
        hidden.id,
    )
    read = await desk(review).read(review.moderator, view.appeal.id)
    assert read.appeal.explanation == WHY
    assert [decision.id for decision in read.decisions] == [hidden.id]
    mailer.sent.clear()

    restored = await desk(review, mailer).decide(
        review.moderator, view.appeal.id, AppealAnswer.REVERSE, facts=FACTS, ground=GROUND
    )

    assert restored.action is ModerationActionKind.RESTORE
    visibility = await site.one("SELECT visibility FROM statement WHERE id = :id", id=statement_id)
    assert visibility[0] == "public"
    row = await appeal_row(review, contribution_id)
    assert (row.status, row.outcome_id) == ("reversed", restored.id)
    assert row.decided_at is not None
    # The report the hide answered is answered by the restore now; its notifier told again.
    state = (await reports(review))[report.id]
    assert state[2] == restored.id
    assert state[3] is not None  # told again
    to_contributor, to_notifier = mailer.sent
    assert to_contributor.to == ADDRESS
    assert "de nouveau public" in to_contributor.body
    assert "Elle répond à votre recours." in to_contributor.body
    assert to_notifier.to == NOTIFIER_ADDRESS
    assert "Après un nouvel examen" in to_notifier.body
    after = await contributions(review).get(site.account, contribution_id)
    assert after.statement_id == statement_id
    assert after.decision is not None
    assert (after.decision.id, after.decision.final) == (restored.id, True)
    assert (await desk(review).page(review.moderator)).items == ()


# S25c-c41: upholding a hide changes nothing visible (no revision); it answers the appeal, which
# is final: the contributor cannot appeal again. An uphold needs the open appeal.
async def test_upholding_a_hide_changes_nothing_visible_and_is_final(review: Review) -> None:
    site = review.site
    mailer = RecordingMailer()
    statement_id, contribution_id, _, _, view = await appealed_hide(review, mailer)
    revisions = await site.rows(
        "SELECT revision FROM revision WHERE entity_type = 'statement' AND entity_id = :id",
        id=statement_id,
    )

    upheld = await desk(review).decide(
        review.moderator, view.appeal.id, AppealAnswer.UPHOLD, facts=FACTS, ground=GROUND
    )

    assert upheld.action is ModerationActionKind.UPHOLD
    visibility = await site.one("SELECT visibility FROM statement WHERE id = :id", id=statement_id)
    assert visibility[0] == "hidden_moderated"
    assert (
        await site.rows(
            "SELECT revision FROM revision WHERE entity_type = 'statement' AND entity_id = :id",
            id=statement_id,
        )
        == revisions
    )
    row = await appeal_row(review, contribution_id)
    assert (row.status, row.outcome_id) == ("upheld", upheld.id)
    after = await contributions(review).get(site.account, contribution_id)
    assert after.decision is not None
    assert (after.decision.id, after.decision.final) == (upheld.id, True)
    with pytest.raises(AppealRefusedError) as again:
        await contributions(review).appeal(
            site.account, contribution_id, decision_id=upheld.id, explanation=WHY
        )
    assert again.value.code is AppealRefusal.FINAL
    # Answered: neither a second answer nor an uphold without an open appeal is taken.
    with pytest.raises(ConflictError):
        await desk(review).decide(
            review.moderator, view.appeal.id, AppealAnswer.REVERSE, facts=FACTS, ground=GROUND
        )
    with pytest.raises(ConflictError):
        await decide(review, statement_id, ModerationActionKind.UPHOLD)
    assert len(await decisions(review)) == 2


# S25c-c42 (Q12): a legal removal is not appealed on the site; taken while a hide is appealed,
# it answers that appeal: upheld, for good.
async def test_a_legal_removal_is_not_appealed_on_the_site_and_closes_an_open_appeal_on_a_hide(
    review: Review,
) -> None:
    site = review.site
    mailer = RecordingMailer()
    statement_id, contribution_id, *_ = await appealed_hide(review, mailer)

    removed = await decide(review, statement_id, ModerationActionKind.REMOVE_LEGAL)

    row = await appeal_row(review, contribution_id)
    assert (row.status, row.outcome_id) == ("upheld", removed.id)
    after = await contributions(review).get(site.account, contribution_id)
    assert after.decision is not None
    assert after.decision.action is ModerationActionKind.REMOVE_LEGAL
    assert after.decision.appealable_until is None
    with pytest.raises(AppealRefusedError) as refused_:
        await contributions(review).appeal(
            site.account, contribution_id, decision_id=removed.id, explanation=WHY
        )
    assert refused_.value.code is AppealRefusal.FINAL
    # A legal removal of a public statement, appealed by nobody, is not appealable either.
    review.fetcher = FakeFetcher({KNOWN: received(KNOWN, article(also=SECOND_SAID))})
    other = await review.published(SECOND_SAID)
    gone = await decide(review, other, ModerationActionKind.REMOVE_LEGAL)
    with pytest.raises(AppealRefusedError) as not_appealable:
        await contributions(review).appeal(
            site.account,
            await contribution_of(review, other),
            decision_id=gone.id,
            explanation=WHY,
        )
    assert not_appealable.value.code is AppealRefusal.NOT_APPEALABLE
    with pytest.raises(InvalidTransition):  # nothing lifts a legal removal
        await decide(review, statement_id, ModerationActionKind.RESTORE)


# S25c-c43: a restore from the command line is the same decision: it answers the open appeal.
async def test_a_restore_from_the_command_line_closes_the_open_appeal(
    review: Review, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    mailer = RecordingMailer()
    statement_id, contribution_id, _, _, _ = await appealed_hide(review, mailer)
    use_key(commands_use_test_database, None)

    restored = await invoke(
        "moderation",
        "restore",
        statement_id,
        "--as",
        review.moderator.handle,
        "--facts",
        FACTS,
        "--ground",
        GROUND,
    )

    assert restored.exit_code == 0, restored.output
    row = await appeal_row(review, contribution_id)
    assert (row.status, row.outcome_id) == ("reversed", (await decisions(review))[-1].id)
    assert AppealId(row.id) is not None


# --- Review of S25c-1 ------------------------------------------------------------------------


# Schema review of S25c-1: a notice holds its statement FOR KEY SHARE: two notices on the same
# statement at once never wait for each other (a decision's FOR UPDATE still waits for both,
# c35).
async def test_two_notices_hold_the_same_statement_at_once(review: Review) -> None:
    statement_id = await review.published()

    async with review.site.session_factory() as first, review.site.session_factory() as second:
        assert await SqlStatementRepository(first).hold_public(statement_id) is not None
        await second.execute(text("SET LOCAL lock_timeout = '1s'"))
        assert await SqlStatementRepository(second).hold_public(statement_id) is not None


async def waiting_on_a_report(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Return once a session waits for a lock while it reads reports; fail after LOCK_WAIT_S."""
    async with asyncio.timeout(LOCK_WAIT_S):
        while True:
            await asyncio.sleep(0.02)
            async with session_factory() as session:
                waiting = await session.scalar(
                    text(
                        "SELECT count(*) FROM pg_stat_activity"
                        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                        " AND query LIKE :query"
                    ),
                    {"query": "SELECT report.id,%"},
                )
            if waiting:
                return


# Schema review of S25c-1: a restore on appeal locks the open reports it answers and those the
# hide closed in ONE batch, by id, as the purge locks old notices: it never holds a later
# report while it waits for an earlier one (the purge holding the earlier, waiting for the later,
# would be a deadlock).
async def test_a_restore_on_appeal_locks_its_reports_in_one_batch_by_id(review: Review) -> None:
    site = review.site
    statement_id, _, closed_by_the_hide, _, _ = await appealed_hide(review, RecordingMailer())
    later = await reported(review, statement_id)  # open, on the hidden statement (as before S25c)
    assert later.id > closed_by_the_hide.id

    async with site.session_factory() as purge:
        await purge.execute(
            text("SELECT id FROM report WHERE id = :id FOR UPDATE"), {"id": closed_by_the_hide.id}
        )
        restoring = asyncio.create_task(
            moderate(review).decide(
                review.moderator,
                statement_id,
                ModerationActionKind.RESTORE,
                facts=FACTS,
                ground=GROUND,
                report_id=later.id,
            )
        )
        await waiting_on_a_report(site.session_factory)
        async with site.session_factory() as probe:
            free = await probe.scalar(
                text("SELECT id FROM report WHERE id = :id FOR UPDATE NOWAIT"), {"id": later.id}
            )
            await probe.rollback()
        await purge.rollback()
    restored = await restoring

    assert free == later.id  # not held while the restore waited for the earlier report
    state = await reports(review)
    assert state[later.id][2] == state[closed_by_the_hide.id][2] == restored.id


# Schema review of S25c-1: the hide keeps the link to the reports it closed: its audit event
# lists them (IDs only), and its mail, told late after a restore answered them again, still
# says it followed a notice.
async def test_a_hide_keeps_the_reports_it_closed_after_a_restore_answers_them_again(
    review: Review,
) -> None:
    site = review.site
    await with_address(review)
    down = RecordingMailer(failing=True)
    statement_id, _, report, hidden, view = await appealed_hide(review, down)
    assert view.appeal is not None
    # The hide closed one report: the one it answered.
    assert [row.id for row in await site.rows("SELECT id FROM report")] == [report.id]

    mailer = RecordingMailer()
    await desk(review, mailer).decide(
        review.moderator, view.appeal.id, AppealAnswer.REVERSE, facts=FACTS, ground=GROUND
    )
    [event] = await site.rows(
        "SELECT details FROM audit_event WHERE action = 'moderation.hide' AND target_id = :id",
        id=statement_id,
    )
    assert event.details == {
        "action_id": str(hidden.id),
        "report_id": str(report.id),
        "report_ids": [str(report.id)],
    }
    await NotifyPending(site.uow, notifier(review, mailer)).run()
    [late] = [mail for mail in mailer.sent if "est masqué" in mail.body]
    assert "Elle fait suite à un signalement." in late.body


# Review of S25c-1: the facts of every decision on a community statement go to its contributor.
# A decision that closes no report (a restore outside an appeal, an uphold, a legal removal of
# a hidden statement) is checked against the notifiers of every report about the statement all
# the same, whatever became of those reports; nothing is written.
async def test_a_decision_closing_no_report_still_may_not_name_a_notifier_of_the_statement(
    review: Review,
) -> None:
    site = review.site
    statement_id = await review.published()
    contribution_id = await contribution_of(review, statement_id)
    report = await reported(review, statement_id, name=NOTIFIER, address=NOTIFIER_ADDRESS)
    hidden = await decide(review, statement_id, report_id=report.id)
    naming = f"Après l'explication de {NOTIFIER}, les mots sont bien les siens."

    with pytest.raises(ReasonsNameANotifierError):
        await decide(review, statement_id, ModerationActionKind.RESTORE, facts=naming)
    site.clock.advance(hours=1)
    view = await contributions(review).appeal(
        site.account, contribution_id, decision_id=hidden.id, explanation=WHY
    )
    assert view.appeal is not None
    with pytest.raises(ReasonsNameANotifierError):
        await desk(review).decide(
            review.moderator,
            view.appeal.id,
            AppealAnswer.UPHOLD,
            facts=f"Signalé par {NOTIFIER_ADDRESS}.",
            ground=GROUND,
        )
    with pytest.raises(ReasonsNameANotifierError):
        await decide(review, statement_id, ModerationActionKind.REMOVE_LEGAL, facts=naming)

    assert [row.id for row in await decisions(review)] == [hidden.id]
    assert (await appeal_row(review, contribution_id)).status == AppealStatus.OPEN.value
    assert (await site.one("SELECT visibility FROM statement WHERE id = :id", id=statement_id))[
        0
    ] == "hidden_moderated"


# Review of S25c-1: the page of a contribution shows the appeal about the decision in force,
# the one it contests or the one that answered it, never an older one next to a newer decision.
async def test_the_contribution_shows_only_the_appeal_of_the_decision_in_force(
    review: Review,
) -> None:
    site = review.site
    statement_id = await review.published()
    contribution_id = await contribution_of(review, statement_id)
    hidden = await decide(review, statement_id)
    site.clock.advance(hours=1)
    appealed = await contributions(review).appeal(
        site.account, contribution_id, decision_id=hidden.id, explanation=WHY
    )
    assert appealed.appeal is not None
    restored = await desk(review).decide(
        review.moderator, appealed.appeal.id, AppealAnswer.REVERSE, facts=FACTS, ground=GROUND
    )

    answered = await contributions(review).get(site.account, contribution_id)
    assert answered.decision is not None
    assert answered.decision.id == restored.id
    assert answered.appeal is not None
    assert (answered.appeal.id, answered.appeal.status) == (
        appealed.appeal.id,
        AppealStatus.REVERSED,
    )

    hidden_again = await decide(review, statement_id)
    view = await contributions(review).get(site.account, contribution_id)
    assert view.decision is not None
    assert (view.decision.id, view.appeal) == (hidden_again.id, None)
