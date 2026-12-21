# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles moderation …` end to end (roadmap S15): the queue and the decisions of a moderator.

The fictional sitting of ``tests/fixtures/an`` through the import, as the application role.
The moderator and the reporters are fictional (example.org), the reasons synthetic. The
commands run in a thread: they start their own event loop.
"""

import asyncio
import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from click.testing import Result
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.sources.an_syceron import SyceronAdapter
from paroles.application.handle_reply import HandleReply
from paroles.application.import_statements import ImportStatements
from paroles.application.send_report import SendReport
from paroles.cli import moderation
from paroles.cli.main import app as cli
from paroles.domain.entities import AppUser
from paroles.domain.enums import (
    DecisionTarget,
    ModerationActionKind,
    ReplyCapacity,
    ReportCategory,
    ReportStatus,
    ReportTargetType,
    UserKind,
)
from paroles.domain.ids import ModerationActionId, ReplyId, ReportId, UserId, uuid7
from paroles.domain.moderation import ModerationAction, Reply, Report
from paroles.settings import get_settings

from .conftest import AN_NOW, AN_PUBLISHERS, AN_SITTING, PII_KEY, an_account, load_an_sitting

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
MODERATOR = "moderatrice-exemple"
FACTS = "Faits temoins : le compte rendu attribue cette phrase a une autre personne."
GROUND = "Fondement temoin : principe 1 du projet, uniquement les mots de la personne."
REASONS = ("--facts", FACTS, "--ground", GROUND)
NAME = "Camille Exemple"
EMAIL = "camille.temoin@example.org"
KEY = Fernet.generate_key().decode("ascii")


async def invoke(*args: Any) -> Result:
    return await asyncio.to_thread(CliRunner().invoke, cli, [str(arg) for arg in args])


@pytest.fixture
async def sitting(
    commands_use_test_database: Any, session_factory: async_sessionmaker[AsyncSession]
) -> Any:
    """The fixture sitting and a moderator account; the commands use the same database."""
    statements = await load_an_sitting(session_factory)
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.users.add(
            AppUser(
                id=UserId(uuid7()),
                kind=UserKind.ADMIN,
                handle=MODERATOR,
                created_at=NOW,
                roles=("moderator",),
            )
        )
        await uow.commit()
    return statements


async def rows(session_factory: async_sessionmaker[AsyncSession], sql: str, **params: Any) -> Any:
    async with session_factory() as session:
        return list(await session.execute(text(sql), params))


async def decisions(session_factory: async_sessionmaker[AsyncSession]) -> Any:
    """What the decisions wrote: the visibility of every statement that is not public, the
    actions, the revisions after the first and the audit events of moderation."""
    hidden = await rows(
        session_factory, "SELECT id, visibility FROM statement WHERE visibility <> 'public'"
    )
    actions = await rows(session_factory, "SELECT * FROM moderation_action ORDER BY created_at")
    revisions = await rows(
        session_factory, "SELECT reason FROM revision WHERE revision > 1 ORDER BY created_at"
    )
    events = await rows(
        session_factory,
        "SELECT action FROM audit_event WHERE action LIKE 'moderation.%' ORDER BY created_at",
    )
    return (
        {row.id: row.visibility for row in hidden},
        actions,
        [row.reason for row in revisions],
        [row.action for row in events],
    )


def refused(result: Result) -> str:
    """The one line a refused command writes, on the error stream."""
    assert result.exit_code != 0, result.output
    assert result.stdout == ""
    [line] = result.stderr.splitlines()
    return line


# S15-B11
async def test_hide_is_one_command_and_refuses_to_run_without_reasons(
    sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement_id = sitting["9000006"]
    hide = ("moderation", "hide", statement_id, "--as", MODERATOR)

    without_facts = await invoke(*hide, "--ground", GROUND)
    without_ground = await invoke(*hide, "--facts", FACTS)
    blank = await invoke(*hide, "--facts", "  ", "--ground", GROUND)
    as_a_bot = await invoke("moderation", "hide", statement_id, "--as", "bot:an", *REASONS)
    as_nobody = await invoke("moderation", "hide", statement_id, "--as", "inconnue", *REASONS)
    of_nothing = await invoke("moderation", "hide", uuid4(), "--as", MODERATOR, *REASONS)

    assert "facts" in refused(without_facts)
    assert "ground" in refused(without_ground)
    assert "facts" in refused(blank)
    assert "bot:an is not a moderator account" in refused(as_a_bot)
    assert "inconnue is not a moderator account" in refused(as_nobody)
    assert "no statement" in refused(of_nothing)
    assert await decisions(session_factory) == ({}, [], [], [])  # nothing changed

    done = await invoke(*hide, *REASONS)

    assert done.exit_code == 0, done.output
    hidden, [action], reasons, events = await decisions(session_factory)
    assert hidden == {statement_id: "hidden_moderated"}
    assert (action.action, action.target_id) == ("hide", statement_id)
    assert (action.facts_and_circumstances, action.legal_or_policy_ground) == (FACTS, GROUND)
    assert (reasons, events) == (["moderation: hidden pending review"], ["moderation.hide"])
    assert str(action.id) in done.stdout
    assert str(statement_id) in done.stdout
    # The reasons are stored, not printed again.
    assert "temoin" not in done.output

    twice = await invoke(*hide, *REASONS)
    assert "hidden_moderated" in refused(twice)
    assert len((await decisions(session_factory))[1]) == 1


async def reported(
    session_factory: async_sessionmaker[AsyncSession],
    target_id: Any,
    category: ReportCategory = ReportCategory.NOT_A_QUOTE,
    **fields: Any,
) -> Report:
    """A notice about a statement (or what ``fields`` say), as the intake records it."""
    values: dict[str, Any] = {
        "id": ReportId(uuid7()),
        "target_type": ReportTargetType.STATEMENT,
        "target_id": target_id,
        "category": category,
        "explanation": "Explication temoin : cette phrase est attribuee a tort.",
    }
    report = Report(**(values | fields))
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.reports.add(report)
        await uow.commit()
    return report


async def test_a_decision_from_the_command_line_closes_the_report_it_answers(
    sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement_id, other = sitting["9000006"], sitting["9000012"]
    first = await reported(session_factory, statement_id)
    second = await reported(session_factory, statement_id)
    elsewhere = await reported(session_factory, other)
    who = ("--as", MODERATOR)

    hidden = await invoke("moderation", "hide", statement_id, *who, *REASONS, "--report", first.id)
    wrong = await invoke(
        "moderation", "restore", statement_id, *who, *REASONS, "--report", elsewhere.id
    )
    restored = await invoke("moderation", "restore", statement_id, *who, *REASONS)
    third = await reported(session_factory, statement_id)
    removed = await invoke(
        "moderation", "remove-legal", statement_id, *who, *REASONS, "--report", third.id
    )
    back = await invoke("moderation", "restore", statement_id, *who, *REASONS)
    bare = await invoke("moderation", "reject", elsewhere.id, *who, "--facts", FACTS)
    rejected = await invoke("moderation", "reject", elsewhere.id, *who, *REASONS)
    twice = await invoke("moderation", "reject", elsewhere.id, *who, *REASONS)

    for done in (hidden, restored, removed, rejected):
        assert done.exit_code == 0, done.output
        assert "temoin" not in done.output
    assert "every open report on it is closed" in hidden.stdout
    # A statement corrected while it was hidden comes back with passages that have neither a
    # vector nor a theme (both are computed for public passages only): restoring says what to run.
    for command in ("paroles index embed", "paroles topics assign"):
        assert command in restored.stdout
        assert command not in hidden.stdout + removed.stdout
    assert str(elsewhere.id) in rejected.stdout
    assert "another statement" in refused(wrong)
    assert "removed_legal" in refused(back)  # a legal removal is never restored
    assert "ground" in refused(bare)
    assert "rejected" in refused(twice)
    visibility, actions, reasons, events = await decisions(session_factory)
    assert visibility == {statement_id: "removed_legal"}
    assert [(action.action, action.report_id) for action in actions] == [
        ("hide", first.id),
        ("restore", None),
        ("remove_legal", third.id),
        ("reject_report", elsewhere.id),  # S25c: a rejection is a decision
    ]
    assert reasons == [
        "moderation: hidden pending review",
        "moderation: restored",
        "moderation: removed for a legal reason",
    ]
    assert events == [
        "moderation.hide",
        "moderation.restore",
        "moderation.remove_legal",
        "moderation.reject_report",
    ]
    # S25c (Q9): the hide closed both notices about the statement, with its decision.
    states = await rows(
        session_factory, "SELECT id, status, decided_at IS NOT NULL, decision_id FROM report"
    )
    hide_id, _, remove_id, reject_id = (action.id for action in actions)
    assert {tuple(row) for row in states} == {
        (first.id, "actioned", True, hide_id),
        (second.id, "actioned", True, hide_id),
        (third.id, "actioned", True, remove_id),
        (elsewhere.id, "rejected", True, reject_id),
    }
    assert f"decision {reject_id}" in rejected.stdout.casefold()


def listed(result: Result) -> list[str]:
    """The IDs of the reports a queue lists, in its order: each line starts with one."""
    assert result.exit_code == 0, result.output
    return [line.split()[0] for line in result.stdout.splitlines() if line[:1].isdigit()]


# S15-B12
async def test_the_queue_lists_open_reports_priority_categories_first(
    sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement_id = sitting["9000006"]
    # The priority categories are those of the legal
    # checklist (wrong attribution, out of context, private person, fake).
    received = {
        "other": await reported(
            session_factory,
            statement_id,
            ReportCategory.OTHER,
            reporter_name=NAME,
            reporter_email_encrypted=EMAIL.encode(),  # stands for the encrypted address
        ),
        "defamation": await reported(session_factory, statement_id, ReportCategory.DEFAMATION),
        "wrong": await reported(session_factory, statement_id, ReportCategory.WRONG_ATTRIBUTION),
        "fake": await reported(
            session_factory,
            statement_id,
            ReportCategory.FAKE_OR_DEEPFAKE,
            status=ReportStatus.ACKNOWLEDGED,
        ),
        "context": await reported(session_factory, statement_id, ReportCategory.OUT_OF_CONTEXT),
        "private": await reported(session_factory, statement_id, ReportCategory.PRIVATE_PERSON),
    }
    ids = {name: str(report.id) for name, report in received.items()}
    # Their ages in days, out of the order they were created in: "oldest first" is not the
    # order of the identifiers.
    ages = {"other": 1, "defamation": 5, "wrong": 2, "fake": 4, "context": 3, "private": 0}
    async with session_factory() as session, session.begin():
        for name, report in received.items():
            await session.execute(
                text(
                    "UPDATE report SET created_at = now() - make_interval(days => :age)"
                    " WHERE id = :id"
                ),
                {"age": ages[name], "id": report.id},
            )
    closed = await invoke("moderation", "reject", ids["private"], "--as", MODERATOR, *REASONS)
    assert closed.exit_code == 0, closed.output

    queue = await invoke("moderation", "queue")
    of_category = await invoke("moderation", "queue", "--category", "defamation")
    of_status = await invoke("moderation", "queue", "--status", "acknowledged")
    both = await invoke(
        "moderation", "queue", "--status", "acknowledged", "--category", "fake_or_deepfake"
    )
    decided = await invoke("moderation", "queue", "--status", "rejected")
    none = await invoke("moderation", "queue", "--category", "copyright")
    unknown = await invoke("moderation", "queue", "--category", "spam")

    # The open ones: priority categories first, then the others, oldest first in each.
    assert listed(queue) == [
        ids[name] for name in ("fake", "context", "wrong", "defamation", "other")
    ]
    assert listed(of_category) == [ids["defamation"]]
    assert listed(of_status) == [ids["fake"]]
    assert listed(both) == [ids["fake"]]
    assert listed(decided) == [ids["private"]]  # a closed report is listed only when asked
    assert listed(none) == []
    assert "No report" in none.stdout
    assert unknown.exit_code != 0
    line = next(line for line in queue.stdout.splitlines() if line.startswith(ids["wrong"]))
    for shown in ("received", "wrong_attribution", "priority", f"statement {statement_id}"):
        assert shown in line
    # What a reporter wrote, and who it is, is never listed.
    for result in (queue, of_category, of_status, decided):
        for written in ("camille", "exemple", "example.org", "temoin", "explication"):
            assert written not in result.output.casefold()


def use_key(monkeypatch: pytest.MonkeyPatch, key: str | None) -> None:
    """Give the commands that follow this key for the addresses (None: no key)."""
    if key is None:
        monkeypatch.delenv("PAROLES_PII_KEY", raising=False)
    else:
        monkeypatch.setenv("PAROLES_PII_KEY", key)
    get_settings.cache_clear()


async def identity_reads(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    found = await rows(
        session_factory,
        "SELECT e.target_id, u.handle, e.target_type, e.details FROM audit_event e"
        " JOIN app_user u ON u.id = e.actor_id WHERE e.action = 'report.identity_read'"
        " ORDER BY e.created_at",
    )
    return [tuple(row) for row in found]


async def statuses(session_factory: async_sessionmaker[AsyncSession]) -> dict[Any, str]:
    return {
        row.id: row.status for row in await rows(session_factory, "SELECT id, status FROM report")
    }


# S15-B13: the name, the address and the words of a reporter are read one report at a time,
# by a moderator, and every reading is recorded.
async def test_showing_a_report_reveals_the_reporter_and_is_audited(
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    statement_id = sitting["9000006"]
    [passage] = await rows(
        session_factory, "SELECT id FROM passage WHERE statement_id = :id LIMIT 1", id=statement_id
    )
    named = await reported(
        session_factory,
        statement_id,
        ReportCategory.DEFAMATION,
        reporter_name=NAME,
        reporter_email_encrypted=FernetCipher(KEY).encrypt(EMAIL),
        status=ReportStatus.ACKNOWLEDGED,
    )
    anonymous = await reported(session_factory, passage.id, target_type=ReportTargetType.PASSAGE)
    closed = await reported(session_factory, statement_id)
    use_key(commands_use_test_database, KEY)
    rejected = await invoke("moderation", "reject", closed.id, "--as", MODERATOR, *REASONS)
    assert rejected.exit_code == 0, rejected.output
    show = ("moderation", "show", named.id, "--as")

    # Refused: nothing of the report is printed, nothing is recorded, the report does not move.
    as_a_bot = await invoke(*show, "bot:an")
    of_nothing = await invoke("moderation", "show", uuid4(), "--as", MODERATOR)
    use_key(commands_use_test_database, None)
    without_key = await invoke(*show, MODERATOR)
    assert "bot:an is not a moderator account" in refused(as_a_bot)
    assert "no report" in refused(of_nothing)
    assert "PAROLES_PII_KEY" in refused(without_key)
    assert await identity_reads(session_factory) == []
    assert (await statuses(session_factory))[named.id] == "acknowledged"

    use_key(commands_use_test_database, KEY)
    shown = await invoke(*show, MODERATOR)
    unsigned = await invoke("moderation", "show", anonymous.id, "--as", MODERATOR)
    decided = await invoke("moderation", "show", closed.id, "--as", MODERATOR)

    assert shown.exit_code == 0, shown.output
    for printed in (
        str(named.id),
        "defamation",
        f"statement {statement_id}",
        # The name and the address each on their own line: a name cannot pass for an address.
        f"Name: {NAME}\n",
        f"Address: {EMAIL}\n",
        named.explanation,
        "in_review",
    ):
        assert printed in shown.stdout
    assert unsigned.exit_code == 0, unsigned.output
    assert f"passage {passage.id}" in unsigned.stdout
    assert "Name: not given\nAddress: not given\n" in unsigned.stdout
    assert f"Statement: {statement_id}" in unsigned.stdout  # the one to decide about
    assert anonymous.explanation in unsigned.stdout
    assert "example.org" not in unsigned.stdout
    assert decided.exit_code == 0, decided.output
    # Opening a report starts its review; a closed one stays closed.
    assert await statuses(session_factory) == {
        named.id: "in_review",
        anonymous.id: "in_review",
        closed.id: "rejected",
    }
    # Every reading is recorded, with who read: never with what was read.
    assert await identity_reads(session_factory) == [
        (report.id, MODERATOR, "report", {}) for report in (named, anonymous, closed)
    ]
    assert listed(await invoke("moderation", "queue", "--status", "in_review")) == [
        str(named.id),
        str(anonymous.id),
    ]

    # The key of the server changed since: the address is lost, the notice is not. A moderator
    # still reads what was written and by whom, and the reading is recorded all the same.
    use_key(commands_use_test_database, Fernet.generate_key().decode("ascii"))
    with_another_key = await invoke(*show, MODERATOR)
    assert with_another_key.exit_code == 0, with_another_key.output
    for printed in (
        f"Name: {NAME}\n",
        "Address: unreadable with the key of this server\n",
        named.explanation,
    ):
        assert printed in with_another_key.stdout
    assert "example.org" not in with_another_key.output
    assert (await identity_reads(session_factory))[-1] == (named.id, MODERATOR, "report", {})
    assert len(await identity_reads(session_factory)) == 4


# The use case is the one of S15-A10; this is its command, for the notices whose
# acknowledgment the mail server did not take.
async def test_acknowledge_pending_sends_what_was_not_sent(
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    commands_use_test_database: pytest.MonkeyPatch,
    recording_mailer: Any,
) -> None:
    mailer = recording_mailer()
    commands_use_test_database.setattr(moderation, "build_mailer", lambda _settings: mailer)
    commands_use_test_database.setenv("PAROLES_PUBLIC_SITE_URL", "https://paroles.example")
    statement_id = sitting["9000006"]
    address = FernetCipher(KEY).encrypt(EMAIL)
    pending = await reported(
        session_factory, statement_id, reporter_name=NAME, reporter_email_encrypted=address
    )
    anonymous = await reported(session_factory, statement_id)  # no address: nothing to send
    acknowledged = await reported(
        session_factory,
        statement_id,
        reporter_email_encrypted=address,
        status=ReportStatus.ACKNOWLEDGED,
    )
    command = ("moderation", "acknowledge-pending")

    use_key(commands_use_test_database, None)
    without_key = await invoke(*command)
    use_key(commands_use_test_database, KEY)
    mailer.failing = True
    down = await invoke(*command)

    assert "PAROLES_PII_KEY" in refused(without_key)
    assert "1 not taken by the mail server" in refused(down)  # to run again later
    assert mailer.sent == []
    assert (await statuses(session_factory))[pending.id] == "received"

    mailer.failing = False
    sent = await invoke(*command)
    again = await invoke(*command)

    assert sent.exit_code == 0, sent.output
    assert "1 acknowledgment sent" in sent.stdout
    [mail] = mailer.sent  # once, and only the one that was waiting
    assert mail.to == EMAIL
    assert str(pending.id) in mail.body
    assert f"https://paroles.example/parole/{statement_id}\n" in mail.body
    assert await statuses(session_factory) == {
        pending.id: "acknowledged",
        anonymous.id: "received",
        acknowledged.id: "acknowledged",
    }
    [event] = await rows(
        session_factory, "SELECT target_id FROM audit_event WHERE action = 'report.acknowledged'"
    )
    assert event.target_id == pending.id
    assert again.exit_code == 0, again.output
    assert "0 acknowledgments sent" in again.stdout

    # An address stored under another key is counted and left as it is.
    await reported(
        session_factory,
        statement_id,
        reporter_email_encrypted=FernetCipher(Fernet.generate_key().decode("ascii")).encrypt(EMAIL),
    )
    unreadable = await invoke(*command)
    assert "1 unreadable" in refused(unreadable)
    assert len(mailer.sent) == 1
    # No command prints an address.
    for result in (without_key, down, sent, again, unreadable):
        assert "example.org" not in result.output
        assert "camille" not in result.output.casefold()


# S25-a43: the command of the daily job that tells the decisions on contributions their author
# was not told (a mail server that was down); refused without the key of the addresses.
async def test_notify_pending_tells_the_decisions_not_told(
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    commands_use_test_database: pytest.MonkeyPatch,
    recording_mailer: Any,
) -> None:
    mailer = recording_mailer()
    commands_use_test_database.setattr(moderation, "build_mailer", lambda _settings: mailer)
    commands_use_test_database.setenv("PAROLES_PUBLIC_SITE_URL", "https://paroles.example")
    contributor = await an_account(session_factory, email=EMAIL, handle="camille-temoin")
    [moderator] = await rows(
        session_factory, "SELECT id FROM app_user WHERE handle = :h", h=MODERATOR
    )
    async with session_factory() as session:
        contribution = (
            await session.execute(
                text(
                    "INSERT INTO contribution (contributor_id, kind, payload, status, decided_at)"
                    " VALUES (:user, 'add_statement', '{}', 'rejected', now()) RETURNING id"
                ),
                {"user": contributor.id},
            )
        ).scalar_one()
        await session.commit()
    decision = ModerationAction(
        id=ModerationActionId(uuid7()),
        target_type=DecisionTarget.CONTRIBUTION,
        target_id=contribution,
        action=ModerationActionKind.REJECT,
        facts_and_circumstances=FACTS,
        legal_or_policy_ground=GROUND,
        decided_by=UserId(moderator.id),
        sent_to_author=True,
    )
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.moderation_actions.add(decision)
        await uow.commit()
    command = ("moderation", "notify-pending")

    use_key(commands_use_test_database, None)
    without_key = await invoke(*command)
    use_key(commands_use_test_database, PII_KEY)
    sent = await invoke(*command)
    again = await invoke(*command)

    assert "PAROLES_PII_KEY" in refused(without_key)
    assert sent.exit_code == 0, sent.output
    assert "1 decision told" in sent.stdout
    [mail] = mailer.sent
    assert (mail.to, mail.subject) == (EMAIL, f"Décision de modération (référence {decision.id})")
    assert again.exit_code == 0, again.output
    assert "0 decisions told" in again.stdout
    for result in (without_key, sent, again):
        assert "example.org" not in result.output


# Repair of S15-B (review): whether an acknowledgment left is told by its time, not by the
# status of the report, which follows its review. A notice a moderator opened or decided while
# the mail server was down is still owed its acknowledgment.
async def test_acknowledge_pending_reaches_a_report_already_opened_or_decided(
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    commands_use_test_database: pytest.MonkeyPatch,
    recording_mailer: Any,
) -> None:
    mailer = recording_mailer()
    commands_use_test_database.setattr(moderation, "build_mailer", lambda _settings: mailer)
    use_key(commands_use_test_database, KEY)
    statement_id = sitting["9000006"]
    sender = {"reporter_name": NAME, "reporter_email_encrypted": FernetCipher(KEY).encrypt(EMAIL)}
    # About another statement: the hide closes every notice about its own (S25c).
    opened = await reported(
        session_factory, sitting["9000012"], ReportCategory.DEFAMATION, **sender
    )
    decided = await reported(session_factory, statement_id, ReportCategory.DEFAMATION, **sender)
    who = ("--as", MODERATOR)
    shown = await invoke("moderation", "show", opened.id, *who)
    hidden = await invoke(
        "moderation", "hide", statement_id, *who, *REASONS, "--report", decided.id
    )
    assert (shown.exit_code, hidden.exit_code) == (0, 0), shown.output + hidden.output

    # S25c: the hide told the notifier of its decision at once.
    [told] = mailer.sent
    assert told.subject == f"Suite donnée à votre signalement (référence {decided.id})"
    mailer.sent.clear()

    sent = await invoke("moderation", "acknowledge-pending")
    again = await invoke("moderation", "acknowledge-pending")

    assert sent.exit_code == 0, sent.output
    assert "2 acknowledgments sent" in sent.stdout
    assert [mail.to for mail in mailer.sent] == [EMAIL, EMAIL]  # once each
    assert [
        str(report.id) in mail.body
        for report, mail in zip((opened, decided), mailer.sent, strict=True)
    ] == [True, True]
    # The acknowledgment is recorded with its time; the review of the report is not undone.
    states = await rows(
        session_factory, "SELECT id, status, acknowledged_at IS NOT NULL FROM report"
    )
    assert {tuple(row) for row in states} == {
        (opened.id, "in_review", True),
        (decided.id, "actioned", True),
    }
    events = await rows(
        session_factory, "SELECT target_id FROM audit_event WHERE action = 'report.acknowledged'"
    )
    assert {event.target_id for event in events} == {opened.id, decided.id}
    assert again.exit_code == 0, again.output
    assert "0 acknowledgments sent" in again.stdout


async def corrected_at_the_source(
    session_factory: async_sessionmaker[AsyncSession], record_id: str
) -> None:
    """Import the sitting again, with other words for one of its statements."""
    async with SqlUnitOfWork(session_factory) as uow:
        speakers = await uow.persons.by_actor_ref()
    entries = [
        entry.model_copy(update={"text": f"Correction temoin. {entry.text}"})
        if entry.provenance.source_record_id == record_id
        else entry
        for entry in SyceronAdapter(speakers, retrieved_at=AN_NOW).sitting(AN_SITTING.read_bytes())
    ]
    importer = ImportStatements(
        lambda: SqlUnitOfWork(session_factory),
        publishers=AN_PUBLISHERS,
        now=lambda: AN_NOW,
        engine_version="test",
    )
    outcome = await importer.run(list(enumerate(entries, start=1)), contributor_handle="bot:an")
    assert outcome.revised == 1


# Repair of S15-B (review): the link of every result card reports a passage, and a passage is
# replaced when its source corrects its words. The notice keeps the statement it was received
# about: the moderator still reads which one, and decides about it.
async def test_a_notice_about_a_passage_cut_again_since_still_names_its_statement(
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    commands_use_test_database: pytest.MonkeyPatch,
    recording_mailer: Any,
) -> None:
    statement_id, other = sitting["9000006"], sitting["9000012"]
    [passage] = await rows(
        session_factory,
        "SELECT id FROM passage WHERE statement_id = :id ORDER BY ordinal LIMIT 1",
        id=statement_id,
    )
    send = SendReport(
        lambda: SqlUnitOfWork(session_factory),
        FernetCipher(KEY),
        recording_mailer(),
        site_url="https://paroles.example",
        rate_limit=5,
        rate_window_s=3600,
    )
    receipt = await send.run(
        target_type=ReportTargetType.PASSAGE,
        target_id=passage.id,
        category=ReportCategory.WRONG_ATTRIBUTION,
        explanation="Explication temoin : cette phrase est attribuee a tort.",
        reporter_name=None,
        reporter_email=None,
        good_faith=True,
        fingerprint="empreinte-temoin",
    )
    await corrected_at_the_source(session_factory, "9000006")
    assert await rows(session_factory, "SELECT 1 FROM passage WHERE id = :id", id=passage.id) == []
    use_key(commands_use_test_database, KEY)
    who = ("--as", MODERATOR)

    shown = await invoke("moderation", "show", receipt.reference, *who)
    elsewhere = await invoke(
        "moderation", "hide", other, *who, *REASONS, "--report", receipt.reference
    )
    hidden = await invoke(
        "moderation", "hide", statement_id, *who, *REASONS, "--report", receipt.reference
    )

    assert shown.exit_code == 0, shown.output
    assert f"About: passage {passage.id}" in shown.stdout  # what the reader named
    assert f"Statement: {statement_id}" in shown.stdout  # the one to decide about
    assert "another statement" in refused(elsewhere)
    assert hidden.exit_code == 0, hidden.output
    visibility, [action], _, _ = await decisions(session_factory)
    assert visibility == {statement_id: "hidden_moderated"}
    assert str(action.report_id) == receipt.reference
    assert await statuses(session_factory) == {action.report_id: "actioned"}


REPLY = "Reponse temoin : cette phrase repondait a une autre question."


async def requested(
    session_factory: async_sessionmaker[AsyncSession],
    statement_id: Any,
    *,
    age: str = "0 hours",
    **fields: Any,
) -> Reply:
    """A request for a right of reply to a statement, as the intake records it, received
    ``age`` ago."""
    async with SqlUnitOfWork(session_factory) as uow:
        statement = await uow.statements.get(statement_id)
        assert statement is not None
        values: dict[str, Any] = {
            "id": ReplyId(uuid7()),
            "statement_id": statement.id,
            "person_id": statement.person_id,
            "requester_name": NAME,
            "requester_capacity": ReplyCapacity.PERSON,
            "requester_email_encrypted": FernetCipher(KEY).encrypt(EMAIL),
            "text": REPLY,
        }
        reply = Reply(**(values | fields))
        await uow.replies.add(reply)
        await uow.commit()
    async with session_factory() as session, session.begin():
        await session.execute(
            text(
                "UPDATE right_of_reply SET received_at = now() - CAST(:age AS interval)"
                " WHERE id = :id"
            ),
            {"age": age, "id": reply.id},
        )
    return reply


def reply_lines(result: Result) -> dict[str, str]:
    """The lines of the reply requests a queue lists, by the ID each starts with, in order."""
    assert result.exit_code == 0, result.output
    _, _, section = result.stdout.partition("Reply requests")
    return {line.split()[0]: line for line in section.splitlines()[1:] if line[:1].isdigit()}


# S15-C5: a reply is owed quickly once it is asked for. The queue lists the requests that
# wait, oldest first, and flags those received more than two days ago.
async def test_the_queue_flags_a_reply_waiting_for_more_than_two_days(
    sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement_id, other = sitting["9000006"], sitting["9000012"]
    empty = await invoke("moderation", "queue")
    assert "No reply request to examine." in empty.stdout
    assert reply_lines(empty) == {}

    recent = await requested(session_factory, statement_id, age="47 hours")
    late = await requested(session_factory, other, age="49 hours")
    oldest = await requested(session_factory, statement_id, age="6 days")
    checked = await requested(session_factory, statement_id, age="3 days")
    published = await requested(session_factory, statement_id, age="9 days")
    turned_down = await requested(session_factory, statement_id, age="8 days")
    handle = HandleReply(lambda: SqlUnitOfWork(session_factory))
    who = {"moderator_handle": MODERATOR}
    await handle.verify(checked.id, means="Verification temoin.", **who)
    await handle.verify(published.id, means="Verification temoin.", **who)
    await handle.publish(published.id, **who)
    await handle.refuse(turned_down.id, reason="Motif temoin.", **who)
    report = await reported(session_factory, statement_id, ReportCategory.WRONG_ATTRIBUTION)

    queue = await invoke("moderation", "queue")
    filtered = await invoke("moderation", "queue", "--category", "wrong_attribution")

    lines = reply_lines(queue)
    # The requests that wait, oldest first; a published or a refused one is closed.
    assert list(lines) == [str(reply.id) for reply in (oldest, checked, late, recent)]
    assert "Reply requests: 4" in queue.stdout
    # Flagged from two days after it was received, checked or not: it is still not answered.
    assert [" J+2 " in lines[str(reply.id)] for reply in (oldest, checked, late, recent)] == [
        True,
        True,
        True,
        False,
    ]
    assert "J+2" not in queue.stdout.partition("Reply requests")[0]  # never a report
    for reply, status in ((oldest, "received"), (checked, "verified"), (late, "received")):
        assert f" {status} " in lines[str(reply.id)]
    assert f"statement {other}" in lines[str(late.id)]
    assert f"statement {statement_id}" in lines[str(recent.id)]
    # The reports come first, as before.
    assert queue.stdout.index(str(report.id)) < queue.stdout.index("Reply requests")
    assert listed(filtered) == [str(report.id)]  # a filter asks for reports only
    assert "Reply requests" not in filtered.stdout
    # What was written, and by whom, is never listed.
    for written in ("camille", "exemple", "example.org", "temoin", "reponse"):
        assert written not in queue.output.casefold()


MEANS = "Verification temoin : rappel au secretariat du groupe, numero de l'annuaire officiel."
REFUSAL = "Motif temoin : la demande ne vient ni de la personne citee ni de son representant."


async def reply_states(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[Any, tuple[Any, ...]]:
    """What became of each request: its status, the means of the check of who asks, whether
    it holds a publication time, and the reason of its refusal."""
    found = await rows(
        session_factory,
        "SELECT id, status, identity_check, published_at, refusal_reason FROM right_of_reply",
    )
    return {
        row.id: (
            row.status,
            row.identity_check.get("means"),
            row.published_at is not None,
            row.refusal_reason,
        )
        for row in found
    }


async def reply_events(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    """What the moderators did to the requests, oldest first, with who did it."""
    found = await rows(
        session_factory,
        "SELECT e.action, e.target_id, u.handle, e.target_type FROM audit_event e"
        " JOIN app_user u ON u.id = e.actor_id WHERE e.action LIKE 'reply.%'"
        " ORDER BY e.created_at",
    )
    return [tuple(row) for row in found]


# S15-C5, the commands: a moderator reads one request with who sent it, records how who asks
# was checked, then publishes the reply; or refuses it with a reason. Each step is one
# command, and is recorded with who took it.
async def test_a_reply_is_verified_then_published_from_the_command_line(  # noqa: PLR0915 (one journey)
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    statement_id = sitting["9000006"]
    reply = await requested(session_factory, statement_id)
    unfounded = await requested(
        session_factory, statement_id, requester_capacity=ReplyCapacity.REPRESENTATIVE
    )
    untouched = {
        reply.id: ("received", None, False, None),
        unfounded.id: ("received", None, False, None),
    }
    who = ("--as", MODERATOR)
    command = ("moderation", "reply")
    use_key(commands_use_test_database, KEY)

    # Refused: one line, and nothing changes. Publishing needs the check of who asks, the
    # check its means, a refusal its reason, and each a moderator.
    unchecked = await invoke(*command, "publish", reply.id, *who)
    without_means = await invoke(*command, "verify", reply.id, *who)
    blank_means = await invoke(*command, "verify", reply.id, *who, "--means", "  ")
    as_a_bot = await invoke(*command, "verify", reply.id, "--as", "bot:an", "--means", MEANS)
    of_nothing = await invoke(*command, "verify", uuid4(), *who, "--means", MEANS)
    without_reason = await invoke(*command, "refuse", unfounded.id, *who)
    read_by_a_bot = await invoke(*command, "show", reply.id, "--as", "bot:an")
    read_of_nothing = await invoke(*command, "show", uuid4(), *who)
    use_key(commands_use_test_database, None)
    read_without_key = await invoke(*command, "show", reply.id, *who)

    assert "'publish' is not allowed in status 'received'" in refused(unchecked)
    assert "means" in refused(without_means)
    assert "means" in refused(blank_means)
    assert "bot:an is not a moderator account" in refused(as_a_bot)
    assert "no request for a right of reply" in refused(of_nothing)
    assert "reason" in refused(without_reason)
    assert "bot:an is not a moderator account" in refused(read_by_a_bot)
    assert "no request for a right of reply" in refused(read_of_nothing)
    assert "PAROLES_PII_KEY" in refused(read_without_key)
    assert await reply_states(session_factory) == untouched
    assert await reply_events(session_factory) == []

    # The decisions need no key: only reading who asks does.
    use_key(commands_use_test_database, None)
    verified = await invoke(*command, "verify", reply.id, *who, "--means", f" {MEANS} ")
    use_key(commands_use_test_database, KEY)
    shown = await invoke(*command, "show", reply.id, *who)
    use_key(commands_use_test_database, None)
    published = await invoke(*command, "publish", reply.id, *who)
    turned_down = await invoke(*command, "refuse", unfounded.id, *who, "--reason", REFUSAL)
    twice = await invoke(*command, "publish", reply.id, *who)
    too_late = await invoke(*command, "refuse", reply.id, *who, "--reason", REFUSAL)
    use_key(commands_use_test_database, KEY)
    closed = await invoke(*command, "show", unfounded.id, *who)

    for done, said in (
        (verified, f"Reply request {reply.id} is verified"),
        (published, f"Reply request {reply.id} is published"),
        (turned_down, f"Reply request {unfounded.id} is refused"),
    ):
        assert done.exit_code == 0, done.output
        assert said in done.stdout
        # A decision prints neither what was sent, nor who asks, nor the words of the moderator.
        for written in ("temoin", "camille", "exemple.", "example.org", "reponse"):
            assert written not in done.output.casefold()
    assert f"statement {statement_id}" in published.stdout  # where the reply is now shown
    assert "'publish' is not allowed in status 'published'" in refused(twice)
    assert "'refuse' is not allowed in status 'published'" in refused(too_late)

    # One request at a time, a moderator reads what was sent, by whom, and what was decided.
    assert shown.exit_code == 0, shown.output
    for printed in (
        f"Reply request {reply.id}",
        "Status: verified",
        f"Statement: {statement_id}",
        f"Name: {NAME}\n",
        f"Address: {EMAIL}\n",
        "Capacity: person\n",
        f"Identity check: {MEANS}",
        REPLY,
    ):
        assert printed in shown.stdout
    assert closed.exit_code == 0, closed.output
    for printed in ("Status: refused", "Capacity: representative", f"Refusal reason: {REFUSAL}"):
        assert printed in closed.stdout

    assert await reply_states(session_factory) == {
        reply.id: ("published", MEANS, True, None),
        unfounded.id: ("refused", None, False, REFUSAL),
    }
    async with SqlUnitOfWork(session_factory) as uow:
        [public] = await uow.replies.published_for(statement_id)
    assert (public.text, public.capacity) == (REPLY, ReplyCapacity.PERSON)
    # Every step is recorded with who took it, the readings too; reading moves nothing.
    assert await reply_events(session_factory) == [
        ("reply.verified", reply.id, MODERATOR, "right_of_reply"),
        ("reply.identity_read", reply.id, MODERATOR, "right_of_reply"),
        ("reply.published", reply.id, MODERATOR, "right_of_reply"),
        ("reply.refused", unfounded.id, MODERATOR, "right_of_reply"),
        ("reply.identity_read", unfounded.id, MODERATOR, "right_of_reply"),
    ]
    details = await rows(
        session_factory, "SELECT details FROM audit_event WHERE action LIKE 'reply.%'"
    )
    assert "temoin" not in str(details).casefold()
    assert "example.org" not in str(details)
    # A published or refused request left the queue.
    assert reply_lines(await invoke("moderation", "queue")) == {}

    # The key of the server changed since: the address is lost, the request is not.
    use_key(commands_use_test_database, Fernet.generate_key().decode("ascii"))
    with_another_key = await invoke(*command, "show", reply.id, *who)
    assert with_another_key.exit_code == 0, with_another_key.output
    for printed in (
        f"Name: {NAME}\n",
        "Address: unreadable with the key of this server\n",
        REPLY,
    ):
        assert printed in with_another_key.stdout
    assert "example.org" not in with_another_key.output
    assert (await reply_events(session_factory))[-1] == (
        "reply.identity_read",
        reply.id,
        MODERATOR,
        "right_of_reply",
    )


# S15, maintainer's decision of 2026-12-10: 3 years after its publication, the purge erases who
# sent a reply; the reply stays. Reading the request says so, rather than "not given".
async def test_showing_a_reply_whose_sender_was_erased_says_so(
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    reply = await requested(session_factory, sitting["9000006"])
    handle = HandleReply(lambda: SqlUnitOfWork(session_factory))
    await handle.verify(reply.id, means=MEANS, moderator_handle=MODERATOR)
    await handle.publish(reply.id, moderator_handle=MODERATOR)
    async with session_factory() as session, session.begin():
        await session.execute(
            text(
                "UPDATE right_of_reply SET decided_at = now() - interval '37 months' WHERE id = :id"
            ),
            {"id": reply.id},
        )
    use_key(commands_use_test_database, KEY)
    assert (await invoke("ops", "purge")).exit_code == 0

    shown = await invoke("moderation", "reply", "show", reply.id, "--as", MODERATOR)

    assert shown.exit_code == 0, shown.output
    erased = "erased 3 years after the publication"
    for line in (f"Name: {erased}", f"Address: {erased}", f"Identity check: {erased}"):
        assert line in shown.stdout.splitlines()
    assert "Published: " in shown.stdout
    assert REPLY in shown.stdout
    assert NAME not in shown.stdout
    assert "None" not in shown.stdout


def logged(result: Result) -> dict[str, Any]:
    """The one log line of a command, without its time and level."""
    [line] = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    return {name: line[name] for name in line.keys() - {"timestamp", "level"}}


# S17: a restore brings the database back to the time of its backup; the decisions taken since
# are redone from the logs of the server (docs/ops/restore.md). A line says which decision on
# what, never its reasons, nor who asked, nor who decided.
async def test_every_moderation_decision_leaves_a_line_in_the_logs(
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    statement_id, other = sitting["9000006"], sitting["9000012"]
    notice = await reported(session_factory, statement_id)
    elsewhere = await reported(session_factory, other)
    shown = await requested(session_factory, statement_id)
    unfounded = await requested(session_factory, statement_id)
    who = ("--as", MODERATOR)
    use_key(commands_use_test_database, KEY)

    done = [
        await invoke("moderation", "reply", "verify", shown.id, *who, "--means", MEANS),
        await invoke("moderation", "reply", "publish", shown.id, *who),
        await invoke("moderation", "reply", "refuse", unfounded.id, *who, "--reason", REFUSAL),
        await invoke("moderation", "hide", statement_id, *who, *REASONS, "--report", notice.id),
        await invoke("moderation", "restore", statement_id, *who, *REASONS),
        await invoke("moderation", "remove-legal", statement_id, *who, *REASONS),
        await invoke("moderation", "reject", elsewhere.id, *who, *REASONS),
    ]

    for result in done:
        assert result.exit_code == 0, result.output
    actions = [str(row.id) for row in (await decisions(session_factory))[1]]
    on_statement = {"event": "moderation_decided", "statement_id": str(statement_id)}
    assert [logged(result) for result in done] == [
        on_statement | {"action": "reply_verified", "reply_id": str(shown.id)},
        on_statement | {"action": "reply_published", "reply_id": str(shown.id)},
        on_statement | {"action": "reply_refused", "reply_id": str(unfounded.id)},
        on_statement | {"action": "hide", "decision_id": actions[0], "report_id": str(notice.id)},
        on_statement | {"action": "restore", "decision_id": actions[1], "report_id": None},
        on_statement | {"action": "remove_legal", "decision_id": actions[2], "report_id": None},
        {
            "event": "moderation_decided",
            "action": "reject",
            "report_id": str(elsewhere.id),
            "decision_id": actions[3],  # S25c: a rejection is a decision
        },
    ]
    for result in done:
        line = json.dumps(logged(result)).casefold()
        for written in ("temoin", MODERATOR, "camille", "example.org"):
            assert written not in line
