# SPDX-License-Identifier: AGPL-3.0-or-later
"""POST /v1/reports end to end (roadmap S15): a reader reports a statement or a passage.

The fictional sitting of ``tests/fixtures/an`` through the import, as the application role; a
mailer that records what it is asked to send; a key generated here. The reporter is fictional
(example.org) and what is written is synthetic.
"""

import re
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
import structlog
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.acknowledge_reports import AcknowledgePending
from paroles.domain.enums import PersonStatus, ReportCategory, ReportTargetType, Visibility
from paroles.domain.ids import ReportId, uuid7
from paroles.domain.moderation import Report
from paroles.logging import configure_logging
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

from .conftest import PII_KEY as KEY
from .conftest import change_statement, intake_api, load_an_sitting, passages_of

pytestmark = pytest.mark.integration

# ASCII on purpose: the JSON logs escape accented letters, which would hide a leak.
EXPLANATION = "Explication temoin : cette phrase est attribuee a tort a cette personne."
NAME = "Camille Exemple"
EMAIL = "camille.temoin@example.org"

Client = Callable[..., Any]


@pytest.fixture
async def sitting(session_factory: async_sessionmaker[AsyncSession]) -> Any:
    """Import the fixture sitting; return the IDs of its statements by record ID."""
    return await load_an_sitting(session_factory)


@pytest.fixture
def mailer(recording_mailer: Any) -> Any:
    return recording_mailer()


@pytest.fixture
def api(migrated_url: str, app_url: str, mailer: Any) -> Client:
    """``api(**settings)`` opens a client of an app that takes notices."""
    return intake_api(migrated_url, app_url, mailer)


def report_body(statement_id: Any, **changes: Any) -> dict[str, Any]:
    """A notice of illegal content about a statement, with its sender."""
    body = {
        "target_type": "statement",
        "target_id": str(statement_id),
        "category": "defamation",
        "explanation": EXPLANATION,
        "reporter_name": NAME,
        "reporter_email": EMAIL,
        "good_faith": True,
    }
    return {name: value for name, value in (body | changes).items() if value is not None}


async def reports(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        return list(await session.execute(text("SELECT * FROM report ORDER BY created_at")))


async def audit(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    """The audit events of reports, oldest first."""
    async with session_factory() as session:
        found = await session.execute(
            text(
                "SELECT action, actor_id, target_type, target_id, details FROM audit_event"
                " WHERE action LIKE 'report.%' ORDER BY created_at"
            )
        )
        return list(found)


# S15-A7
async def test_a_report_creates_the_report_its_acknowledgment_and_an_audit_entry(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    statement_id = sitting["9000006"]
    async with api() as client:
        response = await client.post(
            "/v1/reports",
            json=report_body(
                statement_id, explanation=f"  {EXPLANATION}\n", reporter_email=f" {EMAIL} "
            ),
        )

    assert response.status_code == 201, response.text
    assert response.headers["x-robots-tag"] == "noindex"
    receipt = response.json()
    assert set(receipt) == {"reference", "acknowledged"}
    assert receipt["acknowledged"] is True

    [report] = await reports(session_factory)
    assert str(report.id) == receipt["reference"]
    assert (report.target_type, report.target_id) == ("statement", statement_id)
    assert (report.category, report.explanation) == ("defamation", EXPLANATION)
    assert (report.reporter_name, report.good_faith_declared) == (NAME, True)
    assert report.status == "acknowledged"
    # Not compared with created_at: one is dated by the server, the other by the database.
    assert report.acknowledged_at is not None
    assert report.decided_at is None
    # The address is stored encrypted: not readable as text, read back with the key only.
    stored = bytes(report.reporter_email_encrypted)
    assert b"camille" not in stored
    assert b"example.org" not in stored
    assert FernetCipher(KEY).decrypt(stored) == EMAIL

    [mail] = mailer.sent
    assert mail.to == EMAIL
    assert receipt["reference"] in mail.body

    received, acknowledged = await audit(session_factory)
    assert (received.action, acknowledged.action) == ("report.received", "report.acknowledged")
    for event in (received, acknowledged):
        assert (event.actor_id, event.target_type, event.target_id) == (None, "report", report.id)
    # Category and target only: nothing the reporter wrote, nothing about the reporter.
    assert received.details == {
        "category": "defamation",
        "target_type": "statement",
        "target_id": str(statement_id),
    }
    assert acknowledged.details == {}


# Without the key, an address could not be stored encrypted: the server takes no notice at all.
async def test_reports_are_refused_on_a_server_without_its_key(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api(pii_key=None) as client:
        named = await client.post("/v1/reports", json=report_body(sitting["9000006"]))
        anonymous = await client.post(
            "/v1/reports",
            json=report_body(
                sitting["9000006"], category="other", reporter_name=None, reporter_email=None
            ),
        )

    for response in (named, anonymous):
        assert response.status_code == 503, response.text
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["detail"] == "Reports are not available on this server."
    assert await reports(session_factory) == []
    assert mailer.sent == []


# S15-A8: the form must not be a way to make the site write to someone: the message says that
# a notice was received, about what, and where to follow up, in the site's own words only.
async def test_the_acknowledgment_holds_nothing_the_reporter_wrote(
    api: Client, sitting: Any, mailer: Any
) -> None:
    statement_id = sitting["9000006"]
    async with api(public_site_url="https://paroles.example/") as client:
        response = await client.post(
            "/v1/reports", json=report_body(statement_id, category="out_of_context")
        )

    assert response.status_code == 201, response.text
    [mail] = mailer.sent
    assert mail.to == EMAIL
    assert response.json()["reference"] in mail.body
    assert "Propos sorti de son contexte" in mail.body  # the category, in the site's words
    assert f"https://paroles.example/parole/{statement_id}\n" in mail.body
    assert "https://paroles.example/contact-dsa\n" in mail.body
    assert re.search(r"reçu le \d{1,2}(er)? [a-zéû]+ 20\d\d", mail.body)
    message = f"{mail.subject}\n{mail.body}".casefold()
    for written in (EXPLANATION, "explication temoin", NAME, "camille", "exemple", "example.org"):
        assert written.casefold() not in message


# S15-A9
async def test_a_report_without_email_is_recorded_without_acknowledgment(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    anonymous = report_body(
        sitting["9000006"], category="not_a_quote", reporter_name=None, reporter_email=None
    )
    async with api() as client:
        bare = await client.post("/v1/reports", json=anonymous)
        blank = await client.post("/v1/reports", json=anonymous | {"reporter_email": "  "})

    for response in (bare, blank):
        assert response.status_code == 201, response.text
        assert response.json()["acknowledged"] is False
    assert mailer.sent == []
    stored = await reports(session_factory)
    assert [str(report.id) for report in stored] == [
        bare.json()["reference"],
        blank.json()["reference"],
    ]
    for report in stored:
        assert (report.status, report.acknowledged_at) == ("received", None)
        assert (report.reporter_name, report.reporter_email_encrypted) == (None, None)
    assert [event.action for event in await audit(session_factory)] == ["report.received"] * 2


# S15-A10: the notice is recorded before anything is sent, so a mail server that is down loses
# nothing; `paroles moderation acknowledge-pending` (this use case) sends what was not sent.
async def test_a_failed_acknowledgment_keeps_the_report_and_can_be_sent_again(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    capsys: pytest.CaptureFixture[str],
) -> None:
    other_email = "sacha.temoin@example.org"
    anonymous = {"category": "other", "reporter_name": None, "reporter_email": None}
    mailer.failing = True
    configure_logging("INFO")
    async with api() as client:
        capsys.readouterr()
        first = await client.post("/v1/reports", json=report_body(sitting["9000006"]))
        unnamed = await client.post(
            "/v1/reports", json=report_body(sitting["9000006"], **anonymous)
        )
        last = await client.post(
            "/v1/reports", json=report_body(sitting["9000012"], reporter_email=other_email)
        )
    logged = capsys.readouterr().out

    for response in (first, unnamed, last):
        assert response.status_code == 201, response.text
        assert response.json()["acknowledged"] is False
    assert [report.status for report in await reports(session_factory)] == ["received"] * 3
    assert [event.action for event in await audit(session_factory)] == ["report.received"] * 3
    # The failure is logged with the reference of the notice, never with the address.
    assert logged.count("report_acknowledgment_failed") == 2
    assert first.json()["reference"] in logged
    assert unnamed.json()["reference"] not in logged  # nothing was to be sent
    assert "temoin@example.org" not in logged
    assert "camille" not in logged.casefold()

    pending = AcknowledgePending(
        lambda: SqlUnitOfWork(session_factory),
        FernetCipher(KEY),
        mailer,
        site_url="https://paroles.example",
    )
    still_down = await pending.run()
    assert (still_down.sent, still_down.failed) == (0, 2)
    assert [report.status for report in await reports(session_factory)] == ["received"] * 3

    # The notice sent last was in fact received five weeks ago: "oldest first" is the order of
    # the dates of receipt, not that of the identifiers.
    async with session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE report SET created_at = '2026-11-02 08:05+00' WHERE id = :id"),
            {"id": last.json()["reference"]},
        )
    mailer.failing = False
    outcome = await pending.run()

    assert (outcome.sent, outcome.failed) == (2, 0)
    assert [mail.to for mail in mailer.sent] == [other_email, EMAIL]  # oldest first
    assert first.json()["reference"] in mailer.sent[1].body
    assert f"https://paroles.example/parole/{sitting['9000012']}\n" in mailer.sent[0].body
    # A late acknowledgment is dated by the day the notice was received, not the day it leaves.
    assert "reçu le 2 novembre 2026 à 8 h 05 (UTC)" in mailer.sent[0].body
    assert "novembre" not in mailer.sent[1].body
    stored = {str(report.id): report for report in await reports(session_factory)}
    sent_first, without_address, sent_last = (
        stored[response.json()["reference"]] for response in (first, unnamed, last)
    )
    assert [report.status for report in (sent_first, without_address, sent_last)] == [
        "acknowledged",
        "received",
        "acknowledged",
    ]
    assert sent_first.acknowledged_at is not None
    assert sent_last.acknowledged_at is not None
    assert without_address.acknowledged_at is None
    acknowledged = [
        event.target_id
        for event in await audit(session_factory)
        if event.action == "report.acknowledged"
    ]
    assert acknowledged == [sent_last.id, sent_first.id]
    # Nothing is sent twice.
    again = await pending.run()
    assert (again.sent, again.failed) == (0, 0)
    assert len(mailer.sent) == 2


# S15 review: without a mailer given, the app builds the one of its settings. In development
# that is the console backend: nothing leaves the machine, the log says so with the subject
# only, and the notice is recorded as acknowledged.
async def test_the_app_takes_a_notice_with_the_mail_backend_of_its_settings(
    migrated_url: str,
    app_url: str,
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    async with intake_api(migrated_url, app_url, None)() as client:
        capsys.readouterr()
        response = await client.post("/v1/reports", json=report_body(sitting["9000006"]))
    logged = capsys.readouterr().out

    assert response.status_code == 201, response.text
    assert response.json()["acknowledged"] is True
    assert [report.status for report in await reports(session_factory)] == ["acknowledged"]
    assert "mail_not_sent" in logged
    for written in (EMAIL, "camille", "explication temoin"):
        assert written not in logged.casefold()


# S15-A11: a notice is about what a reader can see. Anything else answers as if it did not
# exist: the form tells nothing about hidden content.
async def test_a_report_names_public_content_only(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    public, hidden, removed, of_rejected = (
        sitting[record] for record in ("9000006", "9000012", "9000017", "9000013")
    )
    [public_passage, *_] = await passages_of(session_factory, public)
    [hidden_passage, *_] = await passages_of(session_factory, hidden)
    await change_statement(session_factory, hidden, visibility=Visibility.HIDDEN_MODERATED)
    await change_statement(session_factory, removed, visibility=Visibility.REMOVED_LEGAL)
    async with SqlUnitOfWork(session_factory) as uow:
        denis = await uow.persons.get_by_wikidata_qid("Q100000003")
        registry = await uow.users.get_by_handle("bot:registry")
        assert denis is not None
        assert registry is not None
        await uow.persons.update(
            replace(denis, status=PersonStatus.REJECTED),
            ChangeContext(author_id=registry.id, reason="test"),
        )
        await uow.commit()
    missing = [
        ("statement", uuid7()),  # unknown
        ("passage", uuid7()),
        ("statement", hidden),
        ("passage", hidden_passage),  # a passage of a hidden statement
        ("statement", removed),
        ("statement", of_rejected),  # of a person who is not shown
        ("statement", public_passage),  # a passage is not a statement
        ("passage", public),
    ]

    async with api(public_site_url="https://paroles.example") as client:
        refused = [
            await client.post("/v1/reports", json=report_body(target_id, target_type=target_type))
            for target_type, target_id in missing
        ]
        of_passage = await client.post(
            "/v1/reports", json=report_body(public_passage, target_type="passage")
        )

    for response in refused:
        assert response.status_code == 404, response.text
        assert response.headers["content-type"] == "application/problem+json"
        # One answer for all: nothing tells a hidden statement from one that never existed.
        assert response.json()["detail"] == "No such public statement or passage."
    assert of_passage.status_code == 201, of_passage.text
    [report] = await reports(session_factory)  # nothing was recorded for the others
    assert (report.target_type, report.target_id) == ("passage", public_passage)
    assert [event.action for event in await audit(session_factory)] == [
        "report.received",
        "report.acknowledged",
    ]
    # The acknowledgment of a passage leads to the page of its statement.
    [mail] = mailer.sent
    assert f"https://paroles.example/parole/{public}\n" in mail.body
    assert str(public_passage) not in mail.body


async def test_a_late_acknowledgment_of_a_passage_leads_to_its_statement_even_cut_again_since(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    kept, cut_again = sitting["9000006"], sitting["9000012"]
    [kept_passage, *_] = await passages_of(session_factory, kept)
    [lost_passage, *_] = await passages_of(session_factory, cut_again)
    mailer.failing = True
    async with api() as client:
        for passage in (kept_passage, lost_passage, lost_passage):
            response = await client.post(
                "/v1/reports", json=report_body(passage, target_type="passage")
            )
            assert response.status_code == 201, response.text
    *_, before = await reports(session_factory)
    # Hidden since, and cut again since (a new cut replaces the passages of a statement).
    await change_statement(session_factory, kept, visibility=Visibility.HIDDEN_MODERATED)
    async with session_factory() as session, session.begin():
        await session.execute(text("DELETE FROM passage WHERE id = :id"), {"id": lost_passage})
        # As a notice recorded before its statement was kept with it (migration 0024).
        await session.execute(
            text("UPDATE report SET statement_id = NULL WHERE id = :id"), {"id": before.id}
        )
    mailer.failing = False

    outcome = await AcknowledgePending(
        lambda: SqlUnitOfWork(session_factory),
        FernetCipher(KEY),
        mailer,
        site_url="https://paroles.example",
    ).run()

    assert (outcome.sent, outcome.failed) == (3, 0)
    first, second, third = mailer.sent
    assert f"https://paroles.example/parole/{kept}\n" in first.body
    # The notice kept its statement: the passage it named is gone, the link is not.
    assert f"https://paroles.example/parole/{cut_again}\n" in second.body
    assert "/parole/" not in third.body  # its statement is not known: no link
    assert "https://paroles.example/contact-dsa\n" in third.body


async def test_an_address_this_server_cannot_read_does_not_hold_back_the_later_acknowledgments(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    other_email = "sacha.temoin@example.org"
    mailer.failing = True
    # The oldest notice was stored under a key this server no longer has.
    async with api(pii_key=Fernet.generate_key().decode("ascii")) as client:
        unreadable = await client.post("/v1/reports", json=report_body(sitting["9000006"]))
    async with api() as client:
        readable = await client.post(
            "/v1/reports", json=report_body(sitting["9000012"], reporter_email=other_email)
        )
    assert (unreadable.status_code, readable.status_code) == (201, 201)
    mailer.failing = False

    outcome = await AcknowledgePending(
        lambda: SqlUnitOfWork(session_factory),
        FernetCipher(KEY),
        mailer,
        site_url="https://paroles.example",
    ).run()

    assert (outcome.sent, outcome.failed, outcome.unreadable) == (1, 0, 1)
    assert [mail.to for mail in mailer.sent] == [other_email]
    assert [report.status for report in await reports(session_factory)] == [
        "received",  # kept as it is: the right key can still read it
        "acknowledged",
    ]


REFUSED = {
    "explanation too short": {"explanation": "Temoin court."},
    "explanation over the raw bound": {"explanation": "Temoin long. " * 2000},
    "explanation over the bound once read": {"explanation": "Temoin long. " * 500},
    "hidden character": {"explanation": EXPLANATION + "\u200b"},
    "explanation that is not text": {"explanation": [EXPLANATION]},
    "no explanation": {"explanation": None},
    "illegal content without a name": {"reporter_name": None},
    "illegal content without an address": {"reporter_email": None},
    "malformed address": {"reporter_email": "camille.temoin@example"},
    "address over its bound": {"reporter_email": "c" * 250 + "@example.org"},
    "name over its bound": {"reporter_name": "Camille Exemple " * 20},
    "without good faith": {"good_faith": False},
    "good faith that is not a boolean": {"good_faith": "oui"},
    "unknown category": {"category": "spam"},
    "unknown kind of target": {"target_type": "person"},
    "target that is not an ID": {"target_id": EMAIL},
    "unknown field": {"comment": EXPLANATION},
    "unknown field named by what the sender wrote": {EMAIL: True, "Exemple temoin": 1},
}


# S15-A12
@pytest.mark.parametrize("change", REFUSED.values(), ids=list(REFUSED))
async def test_a_refused_report_never_echoes_what_was_sent(
    api: Client,
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    capsys: pytest.CaptureFixture[str],
    change: dict[str, Any],
) -> None:
    # The app sets the level of its settings: everything it would ever log is read here.
    async with api(log_level="DEBUG") as client:
        capsys.readouterr()
        response = await client.post("/v1/reports", json=report_body(sitting["9000006"], **change))
    logged = capsys.readouterr().out

    assert response.status_code == 422, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["x-robots-tag"] == "noindex"
    assert response.json()["detail"]  # the rule that refused it is said
    assert "/v1/reports" in logged
    for place in (response.text, logged):
        for written in ("temoin", "camille", "exemple", "example"):
            assert written not in place.casefold(), place[:2000]
    assert await reports(session_factory) == []  # nothing recorded, so nothing acknowledged


# As tests/integration/test_log_privacy.py, through the application's own engine: a write the
# database refuses is logged without the row, which holds what the reporter wrote.
async def test_a_failing_insert_of_a_report_logs_nothing_the_reporter_wrote(
    app_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = create_engine(Settings(database_url=app_url, app_database_url=app_url))
    configure_logging("INFO")
    report = Report(
        id=ReportId(uuid7()),
        target_type=ReportTargetType.STATEMENT,
        target_id=uuid7(),
        category=ReportCategory.OTHER,
        explanation="   ",  # refused by the database (never built this way by the domain)
        reporter_name=NAME,
        reporter_email_encrypted=EMAIL.encode(),
        client_fingerprint_hash="f0" * 32,
    )
    capsys.readouterr()

    try:
        async with SqlUnitOfWork(create_session_factory(engine)) as uow:
            await uow.reports.add(report)
    except Exception:
        structlog.get_logger("test").exception("request_failed")
    finally:
        await engine.dispose()

    logged = capsys.readouterr().out
    assert "ck_report_explanation_not_empty" in logged
    for written in (NAME, "Camille", EMAIL, "f0f0"):
        assert written not in logged


# S15-A13
async def test_reports_are_limited_per_client_address(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    body = report_body(sitting["9000006"])
    async with api() as client:  # five per hour by default
        taken = [await client.post("/v1/reports", json=body) for _ in range(5)]
        # The first of the five was sent half an hour ago: it leaves the window first.
        async with session_factory() as session, session.begin():
            await session.execute(
                text(
                    "UPDATE report SET created_at = created_at - interval '30 minutes' "
                    "WHERE id = (SELECT min(id::text)::uuid FROM report)"
                )
            )
        sixth = await client.post("/v1/reports", json=body)
        refused_anyway = await client.post("/v1/reports", json=body | {"good_faith": False})
    async with api(client_address="203.0.113.7") as elsewhere:
        other = await elsewhere.post("/v1/reports", json=body)

    assert [response.status_code for response in taken] == [201] * 5
    assert sixth.status_code == 429, sixth.text
    assert sixth.headers["content-type"] == "application/problem+json"
    wait = int(sixth.headers["retry-after"])
    # Until the oldest of the five leaves the window, not a whole window from now. The bounds
    # are wide: the notices are dated by the database, the request by the server.
    assert 1700 <= wait <= 1810
    assert sixth.json()["retry_after_s"] == wait
    assert refused_anyway.status_code == 422  # what is wrong with a notice is still said
    assert other.status_code == 201, other.text  # the limit is each client's own

    stored = await reports(session_factory)
    assert len(stored) == 6  # the sixth of the first client was not recorded
    # All that is kept of the address is its keyed hash.
    fingerprints = [report.client_fingerprint_hash for report in stored]
    assert len(set(fingerprints[:5])) == 1
    assert fingerprints[5] != fingerprints[0]
    assert all(re.fullmatch(r"[0-9a-f]{64}", fingerprint) for fingerprint in fingerprints)
    assert all("127.0.0.1" not in str(tuple(report)) for report in stored)
    assert all("203.0.113.7" not in str(tuple(report)) for report in stored)

    # Once the oldest notices left the window, the client may send again.
    async with session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE report SET created_at = created_at - interval '61 minutes'")
        )
    async with api() as client:
        later = await client.post("/v1/reports", json=body)
    assert later.status_code == 201, later.text
