# SPDX-License-Identifier: AGPL-3.0-or-later
"""POST /v1/replies end to end (roadmap S15): the person a statement is attributed to, or
someone who acts for them, asks for a right of reply.

The fictional sitting of ``tests/fixtures/an`` through the import, as the application role; a
mailer that records what it is asked to send; a key generated for the run. Who asks is
fictional (example.org) and what is written is synthetic.
"""

import re
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.crypto import FernetCipher
from paroles.domain.enums import Visibility
from paroles.domain.ids import uuid7

from .conftest import PII_KEY as KEY
from .conftest import change_statement, intake_api, load_an_sitting, passages_of

pytestmark = pytest.mark.integration

# ASCII on purpose: the JSON logs escape accented letters, which would hide a leak.
REPLY = "Reponse temoin : cette phrase repondait a une autre question que celle du titre."
NAME = "Camille Exemple"
EMAIL = "camille.temoin@example.org"
WRITTEN = ("temoin", "camille", "exemple", "example")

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
    assert 3590 <= wait <= 3600  # until the oldest of the two leaves the window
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
