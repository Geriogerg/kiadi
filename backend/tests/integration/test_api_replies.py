# SPDX-License-Identifier: AGPL-3.0-or-later
"""POST /v1/replies end to end (roadmap S15): the person a statement is attributed to, or
someone who acts for them, asks for a right of reply.

The fictional sitting of ``tests/fixtures/an`` through the import, as the application role; a
mailer that records what it is asked to send; a key generated for the run. Who asks is
fictional (example.org) and what is written is synthetic.
"""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.handle_reply import HandleReply
from paroles.application.moderate_statement import ModerateStatement
from paroles.domain.entities import AppUser
from paroles.domain.enums import ModerationActionKind, UserKind, Visibility
from paroles.domain.errors import (
    ConflictError,
    InvalidTransition,
    InvariantViolationError,
    ModerationRefusedError,
    NotFoundError,
)
from paroles.domain.ids import ReplyId, UserId, uuid7

from .conftest import PII_KEY as KEY
from .conftest import change_statement, intake_api, load_an_sitting, passages_of

pytestmark = pytest.mark.integration

# ASCII on purpose: the JSON logs escape accented letters, which would hide a leak.
REPLY = "Reponse temoin : cette phrase repondait a une autre question que celle du titre."
NAME = "Camille Exemple"
EMAIL = "camille.temoin@example.org"
MODERATOR = "moderatrice-exemple"
MEANS = "Verification temoin : rappel au secretariat du groupe, numero de l'annuaire officiel."
REASON = "Motif temoin : la demande ne vient ni de la personne citee ni de son representant."
NOW = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)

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
    """``api(**settings)`` opens a client of an app that takes requests for a right of reply."""
    return intake_api(migrated_url, app_url, mailer)


def reply_body(statement_id: Any, /, **changes: Any) -> dict[str, Any]:
    """A request for a right of reply to a statement, by someone who acts for the person."""
    body = {
        "statement_id": str(statement_id),
        "requester_name": NAME,
        "requester_capacity": "representative",
        "requester_email": EMAIL,
        "text": REPLY,
    }
    return {name: value for name, value in (body | changes).items() if value is not None}


async def rows(session_factory: async_sessionmaker[AsyncSession], sql: str, **params: Any) -> Any:
    async with session_factory() as session:
        return list(await session.execute(text(sql), params))


async def replies(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    return list(await rows(session_factory, "SELECT * FROM right_of_reply ORDER BY received_at"))


async def audit(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    """The audit events of replies, oldest first."""
    return list(
        await rows(
            session_factory,
            "SELECT action, actor_id, target_type, target_id, details FROM audit_event"
            " WHERE action LIKE 'reply.%' ORDER BY created_at",
        )
    )


# S15-C3
async def test_a_reply_request_is_recorded_for_the_person_of_the_statement(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    statement_id = sitting["9000006"]
    [statement] = await rows(
        session_factory, "SELECT person_id FROM statement WHERE id = :id", id=statement_id
    )

    async with api(public_site_url="https://paroles.example/") as client:
        response = await client.post(
            "/v1/replies",
            json=reply_body(statement_id, text=f"  {REPLY}\n", requester_email=f" {EMAIL} "),
        )

    assert response.status_code == 201, response.text
    assert response.headers["x-robots-tag"] == "noindex"
    receipt = response.json()
    assert set(receipt) == {"reference", "acknowledged"}
    assert receipt["acknowledged"] is True

    # Recorded for the person the statement is attributed to, as received: nothing is shown.
    [reply] = await replies(session_factory)
    assert str(reply.id) == receipt["reference"]
    assert (reply.target_type, reply.target_id) == ("statement", statement_id)
    assert reply.person_id == statement.person_id
    assert (reply.requester_name, reply.requester_capacity) == (NAME, "representative")
    assert reply.text == REPLY
    assert (reply.status, reply.identity_check) == ("received", {})
    assert (reply.published_at, reply.refusal_reason) == (None, None)
    # The address is stored encrypted: not readable as text, read back with the key only.
    stored = bytes(reply.requester_email_encrypted)
    assert b"camille" not in stored
    assert b"example.org" not in stored
    assert FernetCipher(KEY).decrypt(stored) == EMAIL
    # All that is kept of the network address is its keyed hash.
    assert re.fullmatch(r"[0-9a-f]{64}", reply.client_fingerprint_hash)
    assert "127.0.0.1" not in str(tuple(reply))

    # The statement only: nothing that was written, nothing about who asks.
    [received] = await audit(session_factory)
    assert (received.action, received.actor_id) == ("reply.received", None)
    assert (received.target_type, received.target_id) == ("right_of_reply", reply.id)
    assert received.details == {"statement_id": str(statement_id)}

    # The acknowledgment says that a request was received, about what, and where to follow
    # up, in the site's own words only: the form is not a way to make the site write to someone.
    [mail] = mailer.sent
    assert mail.to == EMAIL
    assert "droit de réponse" in mail.subject
    assert receipt["reference"] in mail.subject
    assert receipt["reference"] in mail.body
    assert f"https://paroles.example/parole/{statement_id}\n" in mail.body
    assert "https://paroles.example/contact-dsa\n" in mail.body
    assert re.search(r"reçue le \d{1,2}(er)? [a-zéû]+ 20\d\d", mail.body)
    message = f"{mail.subject}\n{mail.body}".casefold()
    for written in (REPLY, "reponse temoin", NAME, "camille", "exemple", "example.org"):
        assert written.casefold() not in message


# S15-C3, a statement nobody sees: a reply answers what a reader can see. Anything else
# answers as if it did not exist: the form tells nothing about hidden content.
async def test_a_reply_request_names_a_public_statement_only(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    public, hidden, removed = (sitting[record] for record in ("9000006", "9000012", "9000017"))
    [passage, *_] = await passages_of(session_factory, public)
    await change_statement(session_factory, hidden, visibility=Visibility.HIDDEN_MODERATED)
    await change_statement(session_factory, removed, visibility=Visibility.REMOVED_LEGAL)

    async with api() as client:
        missing = [
            await client.post("/v1/replies", json=reply_body(target))
            for target in (uuid7(), hidden, removed, passage)  # a passage is not a statement
        ]

    for response in missing:
        assert response.status_code == 404, response.text
        assert response.headers["content-type"] == "application/problem+json"
        # One answer for all: nothing tells a hidden statement from one that never existed.
        assert response.json()["detail"] == "No such public statement."
    assert await replies(session_factory) == []
    assert await audit(session_factory) == []
    assert mailer.sent == []


REFUSED = {
    "no text": {"text": None},
    "blank text": {"text": "  \n "},
    "text over the bound": {"text": "Temoin long. " * 500},
    "text over the raw bound": {"text": "Temoin long. " * 10000},
    "hidden character": {"text": REPLY + "\u200b"},
    "text that is not text": {"text": [REPLY]},
    "no name": {"requester_name": None},
    "blank name": {"requester_name": "  "},
    "name over its bound": {"requester_name": "Camille Exemple " * 20},
    "no address": {"requester_email": None},
    "blank address": {"requester_email": " "},
    "malformed address": {"requester_email": "camille.temoin@example"},
    "address read as several": {"requester_email": "root,camille.temoin@example.org"},
    "no capacity": {"requester_capacity": None},
    "unknown capacity": {"requester_capacity": "temoin"},
    "statement that is not an ID": {"statement_id": EMAIL},
    "unknown field": {"comment": REPLY},
    "unknown field named by what was written": {EMAIL: True, "Exemple temoin": 1},
}


# S15-C3, the refusals: 422 for each rule, and nothing sent comes back or is logged.
@pytest.mark.parametrize("change", REFUSED.values(), ids=list(REFUSED))
async def test_a_refused_reply_request_never_echoes_what_was_sent(
    api: Client,
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    capsys: pytest.CaptureFixture[str],
    change: dict[str, Any],
) -> None:
    # The app sets the level of its settings: everything it would ever log is read here.
    async with api(log_level="DEBUG") as client:
        capsys.readouterr()
        response = await client.post("/v1/replies", json=reply_body(sitting["9000006"], **change))
    logged = capsys.readouterr().out

    assert response.status_code == 422, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["x-robots-tag"] == "noindex"
    assert response.json()["detail"]  # the rule that refused it is said
    assert "/v1/replies" in logged
    for place in (response.text, logged):
        for written in ("temoin", "camille", "exemple", "example"):
            assert written not in place.casefold(), place[:2000]
    assert await replies(session_factory) == []  # nothing recorded, so nothing acknowledged


# The longest reply is the server's (``reply_max_chars``): the legal bound is to be confirmed.
async def test_the_longest_reply_is_the_one_the_server_allows(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    longest = REPLY[:39]
    assert longest == longest.strip()
    async with api(reply_max_chars=39) as client:
        taken = await client.post(
            "/v1/replies", json=reply_body(sitting["9000006"], text=f" {longest}\n")
        )
        longer = await client.post(
            "/v1/replies", json=reply_body(sitting["9000006"], text=REPLY[:41])
        )

    assert taken.status_code == 201, taken.text
    assert longer.status_code == 422, longer.text
    assert "39 characters" in longer.json()["detail"]
    assert [reply.text for reply in await replies(session_factory)] == [longest]


# S15-C3, past the limit: the limit of the notices, counted apart from them.
async def test_reply_requests_are_limited_per_client_address_apart_from_its_notices(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    body = reply_body(sitting["9000006"])
    notice = {
        "target_type": "statement",
        "target_id": str(sitting["9000006"]),
        "category": "other",
        "explanation": "Explication temoin : cette phrase est attribuee a tort.",
        "good_faith": True,
    }
    async with api(report_rate_limit=2) as client:
        taken = [await client.post("/v1/replies", json=body) for _ in range(2)]
        # The first of the two was sent half an hour ago: it leaves the window first.
        async with session_factory() as session, session.begin():
            await session.execute(
                text(
                    "UPDATE right_of_reply SET received_at = received_at - interval '30 minutes' "
                    "WHERE id = (SELECT min(id::text)::uuid FROM right_of_reply)"
                )
            )
        third = await client.post("/v1/replies", json=body)
        refused_anyway = await client.post("/v1/replies", json=body | {"text": " "})
        notices = [await client.post("/v1/reports", json=notice) for _ in range(2)]
        third_notice = await client.post("/v1/reports", json=notice)
    async with api(client_address="203.0.113.7", report_rate_limit=2) as elsewhere:
        other = await elsewhere.post("/v1/replies", json=body)

    assert [response.status_code for response in taken] == [201, 201]
    assert third.status_code == 429, third.text
    assert third.headers["content-type"] == "application/problem+json"
    wait = int(third.headers["retry-after"])
    # Until the oldest of the two leaves the window, not a whole window from now. The bounds
    # are wide: the requests are dated by the database, the request by the server.
    assert 1700 <= wait <= 1810
    assert third.json()["retry_after_s"] == wait
    assert refused_anyway.status_code == 422  # what is wrong with a request is still said
    # A client's notices are counted on their own: the requests took none of their limit.
    assert [response.status_code for response in notices] == [201, 201]
    assert third_notice.status_code == 429
    assert other.status_code == 201, other.text  # the limit is each client's own

    stored = await replies(session_factory)
    assert len(stored) == 3  # the third of the first client was not recorded
    fingerprints = [reply.client_fingerprint_hash for reply in stored]
    assert fingerprints[0] == fingerprints[1] != fingerprints[2]
    assert all("203.0.113.7" not in str(tuple(reply)) for reply in stored)

    # Once the oldest requests left the window, the client may ask again.
    async with session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE right_of_reply SET received_at = received_at - interval '61 minutes'")
        )
    async with api(report_rate_limit=2) as client:
        later = await client.post("/v1/replies", json=body)
    assert later.status_code == 201, later.text


# S15-C3, a server without its key: an address could not be stored encrypted, so the server
# takes no request at all.
async def test_reply_requests_are_refused_on_a_server_without_its_key(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api(pii_key=None) as client:
        response = await client.post("/v1/replies", json=reply_body(sitting["9000006"]))

    assert response.status_code == 503, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["detail"] == "Replies are not available on this server."
    assert await replies(session_factory) == []
    assert mailer.sent == []


# S15-C3, a mail server that is down: the request is recorded before anything is sent, so
# nothing is lost. The receipt says that no acknowledgment left; a moderator reads the address.
async def test_a_failed_acknowledgment_keeps_the_reply_request(
    api: Client,
    sitting: Any,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    capsys: pytest.CaptureFixture[str],
) -> None:
    mailer.failing = True
    async with api(log_level="DEBUG") as client:
        capsys.readouterr()
        response = await client.post("/v1/replies", json=reply_body(sitting["9000006"]))
    logged = capsys.readouterr().out

    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["acknowledged"] is False
    assert mailer.sent == []
    [reply] = await replies(session_factory)
    assert (str(reply.id), reply.status) == (receipt["reference"], "received")
    assert FernetCipher(KEY).decrypt(bytes(reply.requester_email_encrypted)) == EMAIL
    assert [event.action for event in await audit(session_factory)] == ["reply.received"]
    # The failure is logged with the reference of the request: never with the address, the
    # name or the text.
    assert logged.count("reply_acknowledgment_failed") == 1
    assert receipt["reference"] in logged
    for written in ("temoin", "camille", "exemple", "example.org"):
        assert written not in logged.casefold()


async def moderator(session_factory: async_sessionmaker[AsyncSession]) -> AppUser:
    """A moderator account, as ``paroles admin add-moderator`` creates it."""
    account = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.ADMIN,
        handle=MODERATOR,
        created_at=NOW,
        roles=("moderator",),
    )
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.users.add(account)
        await uow.commit()
    return account


async def state(session_factory: async_sessionmaker[AsyncSession]) -> dict[UUID, tuple[Any, ...]]:
    """What became of each request: its status, the check of who asks, its publication time
    and the reason of its refusal."""
    return {
        reply.id: (reply.status, reply.identity_check, reply.published_at, reply.refusal_reason)
        for reply in await replies(session_factory)
    }


# S15-C4: a reply is shown once a moderator checked who asks, then published it; and it is
# shown as a reply, next to the statement: never as words of the sitting.
async def test_a_published_reply_is_shown_next_to_its_statement(  # noqa: PLR0915 (one journey)
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement_id, other = sitting["9000006"], sitting["9000012"]
    account = await moderator(session_factory)
    counted = "SELECT (SELECT count(*) FROM statement), (SELECT count(*) FROM passage)"
    [before] = await rows(session_factory, counted)
    second_text = "Seconde reponse temoin, envoyee par la personne elle-meme."
    clock = iter(NOW + timedelta(minutes=minute) for minute in range(10))
    handle = HandleReply(lambda: SqlUnitOfWork(session_factory), clock=lambda: next(clock))
    who = {"moderator_handle": MODERATOR}

    async with api() as client:
        sent = [
            await client.post("/v1/replies", json=reply_body(target, **change))
            for target, change in (
                (statement_id, {"text": second_text, "requester_capacity": "person"}),
                (statement_id, {}),
                (statement_id, {"text": "Reponse temoin a refuser."}),
                (statement_id, {"text": "Reponse temoin jamais examinee."}),
                (other, {"text": "Reponse temoin a une autre prise de parole."}),
            )
        ]
        assert [response.status_code for response in sent] == [201] * 5
        # The request published first was sent second: the order shown is that of the
        # publications, not that of the requests.
        second, first, refused, waiting, elsewhere = (
            ReplyId(UUID(response.json()["reference"])) for response in sent
        )

        async def shown(statement: Any = statement_id) -> Any:
            page = await client.get(f"/v1/statements/{statement}")
            assert page.status_code == 200, page.text
            return page.json()["replies"]

        assert await shown() == []  # a request alone shows nothing

        # Publishing needs the check of who asks.
        with pytest.raises(InvalidTransition):
            await handle.publish(first, **who)
        with pytest.raises(InvariantViolationError, match="means") as blank:
            await handle.verify(first, means="  ", **who)
        assert "temoin" not in str(blank.value)
        with pytest.raises(ModerationRefusedError, match="bot:an is not a moderator account"):
            await handle.verify(first, means=MEANS, moderator_handle="bot:an")
        with pytest.raises(NotFoundError, match="no request for a right of reply"):
            await handle.verify(ReplyId(uuid7()), means=MEANS, **who)
        assert await state(session_factory) == dict.fromkeys(
            (first, second, refused, waiting, elsewhere), ("received", {}, None, None)
        )

        await handle.verify(first, means=f"  {MEANS}\n", **who)  # NOW
        check = {
            "means": MEANS,
            "verified_by": str(account.id),
            "verified_at": NOW.isoformat(),
        }
        assert (await state(session_factory))[first] == ("verified", check, None, None)
        assert await shown() == []  # checked, not published yet

        await handle.publish(first, **who)  # NOW + 1 min
        published_at = NOW + timedelta(minutes=1)
        assert (await state(session_factory))[first] == ("published", check, published_at, None)
        # What a reader gets: the text, when it was published, and in which capacity it was
        # sent. Neither the name nor the address of who asked.
        assert await shown() == [
            {"text": REPLY, "published_at": "2026-12-09T09:01:00Z", "capacity": "representative"}
        ]

        with pytest.raises(InvariantViolationError, match="reason") as bare:
            await handle.refuse(refused, reason=" ", **who)
        assert "temoin" not in str(bare.value)
        await handle.refuse(refused, reason=f" {REASON} ", **who)  # NOW + 2 min
        assert (await state(session_factory))[refused] == ("refused", {}, None, REASON)
        await handle.verify(second, means=MEANS, **who)  # NOW + 3 min
        await handle.publish(second, **who)  # NOW + 4 min
        await handle.verify(elsewhere, means=MEANS, **who)  # NOW + 5 min
        await handle.refuse(elsewhere, reason=REASON, **who)  # a verified one may be refused

        # A published or refused reply never moves.
        for closed in (first, refused):
            with pytest.raises(InvalidTransition):
                await handle.publish(closed, **who)
            with pytest.raises(InvalidTransition):
                await handle.refuse(closed, reason=REASON, **who)
            with pytest.raises(InvalidTransition):
                await handle.verify(closed, means=MEANS, **who)

        # The published ones, oldest first; a received, a verified or a refused one never.
        assert [(reply["text"], reply["capacity"]) for reply in await shown()] == [
            (REPLY, "representative"),
            (second_text, "person"),
        ]
        assert all(set(reply) == {"text", "published_at", "capacity"} for reply in await shown())
        assert await shown(other) == []
        page = await client.get(f"/v1/statements/{statement_id}")
        for private in ("camille", "example.org", "refuser", "jamais examinee", "secretariat"):
            assert private not in page.text.casefold()
        # A reply is never a statement nor a passage: the statement is as it was.
        assert page.json()["text"].count("temoin") == 0
        assert all("temoin" not in passage["text"] for passage in page.json()["passages"])

    assert await rows(session_factory, counted) == [before]  # nothing to search or to classify
    assert [status for status, *_ in (await state(session_factory)).values()] == [
        "published",
        "published",
        "refused",
        "received",
        "refused",
    ]
    # Each decision is recorded with who took it; the words of the moderator stay with the
    # request (the means, the reason), never in the audit log.
    events = [event for event in await audit(session_factory) if event.action != "reply.received"]
    assert [(event.action, event.target_id) for event in events] == [
        ("reply.verified", first),
        ("reply.published", first),
        ("reply.refused", refused),
        ("reply.verified", second),
        ("reply.published", second),
        ("reply.verified", elsewhere),
        ("reply.refused", elsewhere),
    ]
    for event in events:
        assert (event.actor_id, event.target_type) == (account.id, "right_of_reply")
        assert "temoin" not in str(event.details).casefold()


# S15 review: a reply is published next to a statement a reader can see. Once the statement is
# hidden, or removed for a legal reason, publishing would say "shown" of a reply nobody can
# read (and for a removed statement, for good: a published reply never moves).
async def test_a_reply_is_published_only_next_to_a_public_statement(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    hidden_then_restored, removed = sitting["9000006"], sitting["9000012"]
    await moderator(session_factory)

    def uow_factory() -> SqlUnitOfWork:
        return SqlUnitOfWork(session_factory)

    handle, moderate = HandleReply(uow_factory), ModerateStatement(uow_factory)
    who = {"moderator_handle": MODERATOR}
    reasons = {"facts": "Faits temoins.", "ground": "Fondement temoin."} | who
    async with api() as client:
        sent = [
            await client.post("/v1/replies", json=reply_body(statement))
            for statement in (hidden_then_restored, removed)
        ]
    first, second = (ReplyId(UUID(response.json()["reference"])) for response in sent)
    for reply_id in (first, second):
        await handle.verify(reply_id, means=MEANS, **who)
    await moderate.run(hidden_then_restored, ModerationActionKind.HIDE, **reasons)
    await moderate.run(removed, ModerationActionKind.REMOVE_LEGAL, **reasons)
    before = await audit(session_factory)

    with pytest.raises(ConflictError, match="hidden_moderated"):
        await handle.publish(first, **who)
    with pytest.raises(ConflictError, match="removed_legal"):
        await handle.publish(second, **who)

    # Nothing moved, nothing was recorded.
    assert [reply.status for reply in await replies(session_factory)] == ["verified"] * 2
    assert await audit(session_factory) == before
    # Refusing stays possible; and once the statement is back, its reply is published.
    await handle.refuse(second, reason=REASON, **who)
    await moderate.run(hidden_then_restored, ModerationActionKind.RESTORE, **reasons)
    published = await handle.publish(first, **who)
    assert published.status == "published"


# S15, maintainer's decision of 2026-12-10: a closed request is kept 3 years after its decision.
# The purge counts from the time of the decision, published or refused; an open request has none.
async def test_a_published_or_refused_request_keeps_the_time_it_was_decided(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await moderator(session_factory)
    handle = HandleReply(lambda: SqlUnitOfWork(session_factory), clock=lambda: NOW)
    who = {"moderator_handle": MODERATOR}
    async with api() as client:
        sent = [
            await client.post("/v1/replies", json=reply_body(sitting["9000006"])) for _ in range(3)
        ]
    published, refused, waiting = (ReplyId(UUID(answer.json()["reference"])) for answer in sent)
    for reply_id in (published, waiting):
        await handle.verify(reply_id, means=MEANS, **who)

    assert (await handle.publish(published, **who)).decided_at == NOW
    assert (await handle.refuse(refused, reason=REASON, **who)).decided_at == NOW

    stored = await rows(session_factory, "SELECT id, decided_at FROM right_of_reply")
    assert {row.id: row.decided_at for row in stored} == {
        published: NOW,
        refused: NOW,
        waiting: None,
    }
