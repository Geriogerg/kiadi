# SPDX-License-Identifier: AGPL-3.0-or-later
"""The account routes end to end (roadmap S19, ADR-0032): sign-up and sign-in by a link sent by
mail, the session cookie, the account, its export and its deletion.

As the application role, with a mailer that records what it is asked to send and keys made
here. Every address is fictional (example.org) and every handle is made up.
"""

import asyncio
import hashlib
import json
import re
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
import structlog
from cryptography.fernet import Fernet
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.retention import purge_expired
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.api.app import create_app
from paroles.application.accounts import Accounts, DeleteAccount
from paroles.application.add_moderator import ModeratorChange, add_moderator, seal_address
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.rotate_pii_key import RotatePiiKey
from paroles.cli.main import app as cli
from paroles.domain.accounts import TERMS_VERSION, email_lookup_hash, retired_handle_fingerprint
from paroles.domain.enums import ModerationActionKind
from paroles.domain.errors import ConflictError, HandleTakenError
from paroles.domain.ids import PassageId, uuid7
from paroles.logging import configure_logging
from paroles.settings import Settings

from .conftest import (
    AUTH_SECRET,
    COOKIE,
    EMAIL,
    HANDLE,
    PII_KEY,
    SITE,
    Api,
    account_api,
    an_account,
    link_for,
    load_an_sitting,
    paused,
    settings_of,
    sign_up,
    signed_up,
    token_of,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def mailer(recording_mailer: Any) -> Any:
    return recording_mailer()


@pytest.fixture
def api(migrated_url: str, app_url: str, mailer: Any) -> Api:
    """``api(**settings)`` opens a client of an app with accounts (``account_api``)."""
    return account_api(migrated_url, app_url, mailer)


def sha256(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


async def links(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        return list(await session.execute(text("SELECT * FROM login_link ORDER BY created_at")))


async def humans(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        found = await session.execute(text("SELECT * FROM app_user WHERE kind = 'human'"))
        return list(found)


# --- Asking for a link (C7) ---


# S19-T21, T28: the account is made only when the link is opened; until then the sign-up waits
# in its link, with the address encrypted. The mail holds the link and nothing that was typed.
async def test_a_sign_up_mails_a_link_and_creates_no_account_yet(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        answer = await client.post(
            "/v1/auth/sign-up", json=sign_up(email=f" {EMAIL} ", handle="Camille-Temoin")
        )

    assert answer.status_code == 202, answer.text
    assert answer.json() == {"valid_for_s": 900}
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["x-robots-tag"] == "noindex"
    [mail] = mailer.sent
    assert mail.to == EMAIL
    token = token_of(mail)
    assert mail.console_link == f"{SITE}/connexion/lien#{token}"
    assert "camille-temoin" not in mail.body.lower()  # nothing the sender typed but the address
    assert await humans(session_factory) == []
    [link] = await links(session_factory)
    assert (link.purpose, link.user_id, link.used_at) == ("sign_up", None, None)
    assert link.token_hash == sha256(token)  # the token itself is never stored
    assert link.email_hash == email_lookup_hash(EMAIL, key=AUTH_SECRET)
    assert (link.handle, link.terms_version) == (HANDLE, TERMS_VERSION)
    assert b"camille" not in bytes(link.email_encrypted)
    assert FernetCipher(PII_KEY).decrypt(bytes(link.email_encrypted)) == EMAIL
    assert (link.expires_at - link.created_at).total_seconds() == 900


# S19-T23: whoever types a known address gets nothing but what its owner gets: a sign-in link,
# sent to the address as the account stored it, never as it was typed.
async def test_a_sign_up_for_a_known_address_mails_a_login_link_to_its_owner(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    owner = await an_account(session_factory, email="Camille.Temoin@example.org")

    async with api() as client:
        answer = await client.post("/v1/auth/sign-up", json=sign_up(handle="autre-pseudo"))

    assert answer.status_code == 202, answer.text
    [mail] = mailer.sent
    assert mail.to == "Camille.Temoin@example.org"
    token = token_of(mail)
    [link] = await links(session_factory)
    assert (link.purpose, link.user_id, link.token_hash) == ("login", owner.id, sha256(token))
    assert (link.email_encrypted, link.handle, link.terms_version) == (None, None, None)
    assert [user.handle for user in await humans(session_factory)] == [HANDLE]


async def test_a_login_link_goes_to_the_stored_address(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    owner = await an_account(session_factory, email="Camille.Temoin@example.org")

    async with api() as client:
        answer = await client.post("/v1/auth/login-link", json={"email": f"  {EMAIL.upper()}"})

    assert answer.status_code == 202, answer.text
    assert answer.json() == {"valid_for_s": 900}
    [mail] = mailer.sent
    assert mail.to == "Camille.Temoin@example.org"
    [link] = await links(session_factory)
    assert (link.purpose, link.user_id, link.token_hash) == (
        "login",
        owner.id,
        sha256(token_of(mail)),
    )


# S25-a17: a moderator signs in on the site as anyone does, by a link sent to its address; the
# sign-in of a moderator account is in the audit, by its id only. A person's is not.
async def test_a_moderator_signs_in_by_a_link_and_the_audit_keeps_it(
    api: Api,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    uow_factory: Callable[[], SqlUnitOfWork],
) -> None:
    address = "moderatrice@example.org"
    sealed = seal_address(address, cipher=FernetCipher(PII_KEY), key=AUTH_SECRET)
    now = lambda: datetime.now(UTC)  # noqa: E731
    change = await add_moderator(
        uow_factory(), "modo-exemple", now=now, secret=AUTH_SECRET, address=sealed
    )
    [moderator] = await table(session_factory, "SELECT id FROM app_user")

    async with api() as moderating, api() as person:
        token = await link_for(moderating, mailer, "/v1/auth/login-link", {"email": address})
        opened = await moderating.post("/v1/auth/session", json={"token": token})
        await signed_up(person, mailer)

    assert change is ModeratorChange.CREATED
    assert opened.status_code == 200, opened.text
    assert mailer.sent[0].to == address
    events = await table(
        session_factory,
        "SELECT action, actor_id, target_type, target_id, details FROM audit_event"
        " WHERE action = 'app_user.signed_in'",
    )
    assert [tuple(event) for event in events] == [
        ("app_user.signed_in", moderator.id, "app_user", moderator.id, {})
    ]


# S19-T24: an address without an account gets nothing, and the request is still kept (without a
# link) so that it counts in the limits as any other.
async def test_a_login_request_for_an_unknown_address_sends_nothing(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        answer = await client.post("/v1/auth/login-link", json={"email": EMAIL})

    assert answer.status_code == 202, answer.text
    assert mailer.sent == []
    [link] = await links(session_factory)
    assert (link.purpose, link.user_id, link.token_hash) == ("login", None, None)
    assert link.email_hash == email_lookup_hash(EMAIL, key=AUTH_SECRET)


# ADR-0032 (CVE-2019-19844 class): an address that only looks like an account's never reaches
# it, nor gets a link of its own: account addresses are plain ASCII.
@pytest.mark.parametrize(
    "look_alike",
    [
        "camille.temoin@ex" + chr(0x0430) + "mple.org",  # a Cyrillic a
        "camille.temoin@example.or" + chr(0x0261),  # a Latin script g
        chr(0x212A) + "amille.temoin@example.org",  # the Kelvin sign, which casefolds to k
    ],
)
async def test_a_look_alike_address_receives_nothing(
    api: Api,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    look_alike: str,
) -> None:
    await an_account(session_factory)

    async with api() as client:
        login = await client.post("/v1/auth/login-link", json={"email": look_alike})
        signup = await client.post("/v1/auth/sign-up", json=sign_up(email=look_alike))

    assert (login.status_code, signup.status_code) == (422, 422)
    assert look_alike not in login.text + signup.text
    assert mailer.sent == []
    assert await links(session_factory) == []


# S19-T25: refused before the address is looked for, so the same for every address. The answer
# names the field, never what was sent.
@pytest.mark.parametrize(
    ("changes", "refusal"),
    [
        ({"handle": "Camille-Temoin"}, ("handle", "taken")),
        ({"terms_version": "2026-01-01"}, ("terms_version", "stale")),
    ],
    ids=["taken handle", "old CGU"],
)
async def test_a_taken_handle_or_old_terms_are_refused(
    api: Api,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    changes: dict[str, str],
    refusal: tuple[str, str],
) -> None:
    field, reason = refusal
    await an_account(session_factory, email="quelquun@example.org")

    async with api() as client:
        answer = await client.post("/v1/auth/sign-up", json=sign_up(**changes))

    assert answer.status_code == 409, answer.text
    assert answer.json()["errors"] == [{"loc": ["body", field], "msg": reason, "type": reason}]
    assert mailer.sent == []
    assert await links(session_factory) == []


def comparable(answer: httpx.Response) -> tuple[int, Any, dict[str, str]]:
    """An answer without what differs between any two requests: its request id."""
    body = answer.json()
    if isinstance(body, dict):
        body.pop("request_id", None)
    headers = {name: value for name, value in answer.headers.items() if name != "x-request-id"}
    return answer.status_code, body, headers


# S19-T22: nothing in an answer tells whether an address has an account.
@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/v1/auth/sign-up", sign_up(handle="nouveau-pseudo")),
        ("/v1/auth/sign-up", sign_up(handle="deja-pris")),
        ("/v1/auth/sign-up", sign_up(handle="nouveau-pseudo", terms_version="2026-01-01")),
        ("/v1/auth/login-link", {"email": EMAIL}),
    ],
    ids=["sign-up", "sign-up with a taken handle", "sign-up with old CGU", "login link"],
)
async def test_sign_up_and_login_requests_answer_the_same_for_known_and_unknown_addresses(
    api: Api,
    session_factory: async_sessionmaker[AsyncSession],
    path: str,
    body: dict[str, Any],
) -> None:
    await an_account(session_factory, email="quelquun@example.org", handle="deja-pris")
    unknown = body
    known = body | {"email": "quelquun@example.org"}

    async with api() as client:
        for_unknown = await client.post(path, json=unknown)
        for_known = await client.post(path, json=known)

    assert comparable(for_unknown) == comparable(for_known)


# S19-T27: a client asks for 10 links an hour; an address gets 3 an hour and 6 a day, wherever
# the requests come from.
async def test_link_requests_are_limited_per_client(api: Api) -> None:
    async with api(link_client_limit=2) as client:
        answers = [
            await client.post("/v1/auth/login-link", json={"email": f"n{number}@example.org"})
            for number in range(3)
        ]

    assert [answer.status_code for answer in answers] == [202, 202, 429]
    refused = answers[-1]
    assert 0 < int(refused.headers["retry-after"]) <= 3600
    assert refused.json()["retry_after_s"] == int(refused.headers["retry-after"])


@pytest.mark.parametrize(
    "limits",
    [
        {"link_address_hourly_limit": 2},
        {"link_address_hourly_limit": 10, "link_address_daily_limit": 2},
    ],
    ids=["hourly", "daily"],
)
async def test_link_requests_are_limited_per_address_without_saying_so(
    api: Api,
    session_factory: async_sessionmaker[AsyncSession],
    mailer: Any,
    limits: dict[str, int],
) -> None:
    # Review of S19: a 429 for an address would tell anyone that links were asked for it
    # lately, and when (its owner signs in). Over its limit, a request is answered as any
    # other; nothing leaves, and what is stored names no address (its client still counts
    # it). Only a client's own count gets a 429.
    await an_account(session_factory)
    # From three clients, and for the address written in three ways: one address.
    answers = []
    for number, written in enumerate([EMAIL, EMAIL.upper(), f" {EMAIL.upper()} "]):
        async with api(client_address=f"192.0.2.{number + 1}", **limits) as client:
            answers.append(await client.post("/v1/auth/login-link", json={"email": written}))

    assert [answer.status_code for answer in answers] == [202, 202, 202]
    assert comparable(answers[2]) == comparable(answers[0])
    assert len(mailer.sent) == 2
    address = email_lookup_hash(EMAIL, key=AUTH_SECRET)
    rows = await table(session_factory, "SELECT * FROM login_link ORDER BY created_at")
    assert [row.email_hash == address for row in rows] == [True, True, False]
    dropped = rows[-1]
    assert (dropped.token_hash, dropped.user_id, dropped.email_encrypted) == (None, None, None)


# Review (S19): a request dropped over its address's limit still counts for its client: else a
# client could ask without end, and a 429 on a fresh address would tell whether the request
# before it was dropped (that links were asked for that address lately).
async def test_a_request_dropped_over_its_address_limit_still_counts_for_its_client(
    api: Api, mailer: Any
) -> None:
    async with api(link_client_limit=3, link_address_hourly_limit=1) as client:
        answers = [
            await client.post("/v1/auth/login-link", json={"email": email})
            for email in (EMAIL, EMAIL, "frais@example.org", "frais-encore@example.org")
        ]

    assert [answer.status_code for answer in answers] == [202, 202, 202, 429]


# S19-T29: the mail leaves after the answer, so the answer cannot say it failed; the log says
# so, by the link only.
async def test_a_mail_that_does_not_leave_is_logged_without_the_address(
    migrated_url: str,
    app_url: str,
    recording_mailer: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("DEBUG")
    failing = recording_mailer(failing=True)
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=migrated_url,
        app_database_url=app_url,
        pii_key=PII_KEY,
        auth_secret=AUTH_SECRET,
        api_cors_origins=[SITE],
        public_site_url=SITE,
    )
    app = create_app(settings, mailer=failing)
    capsys.readouterr()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers={"Origin": SITE}
    ) as client:
        answer = await client.post("/v1/auth/sign-up", json=sign_up())
    await app.state.engine.dispose()

    assert answer.status_code == 202
    logged = capsys.readouterr().out
    assert "sign_in_mail_failed" in logged
    assert "camille" not in logged
    assert "example.org" not in logged


async def test_without_their_keys_the_link_routes_answer_503(api: Api, mailer: Any) -> None:
    for missing in ("pii_key", "auth_secret"):
        async with api(**{missing: None}) as client:
            answers = [
                await client.post("/v1/auth/sign-up", json=sign_up()),
                await client.post("/v1/auth/login-link", json={"email": EMAIL}),
            ]

        assert [answer.status_code for answer in answers] == [503, 503], missing
    assert mailer.sent == []


# --- Opening a link: the session (C8) ---


async def table(session_factory: async_sessionmaker[AsyncSession], query: str) -> list[Any]:
    async with session_factory() as session:
        return list(await session.execute(text(query)))


# S19-T30: the account is born when its link is opened, with the address the sign-up kept
# (encrypted), the CGU it accepted, and an audit event that names no one.
async def test_opening_a_sign_up_link_creates_the_account(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        token = await link_for(client, mailer, "/v1/auth/sign-up", sign_up())
        opened = await client.post("/v1/auth/session", json={"token": token})

    assert opened.status_code == 200, opened.text
    assert opened.json() == {"account": {"handle": HANDLE, "roles": []}}
    assert opened.headers["cache-control"] == "no-store"
    [user] = await humans(session_factory)
    assert (user.handle, user.deleted_at) == (HANDLE, None)
    assert user.email_hash == email_lookup_hash(EMAIL, key=AUTH_SECRET)
    assert FernetCipher(PII_KEY).decrypt(bytes(user.email_encrypted)) == EMAIL
    [accepted] = await table(session_factory, "SELECT * FROM terms_acceptance")
    assert (accepted.user_id, accepted.version) == (user.id, TERMS_VERSION)
    [created] = await table(
        session_factory,
        "SELECT * FROM audit_event WHERE action = 'app_user.created'",
    )
    assert (created.actor_id, created.target_type, created.target_id) == (
        user.id,
        "app_user",
        user.id,
    )
    assert created.details == {"kind": "human", "origin": "sign-up"}  # never the handle
    # The link forgot what the account now holds.
    [link] = await links(session_factory)
    assert link.used_at is not None
    assert (link.email_encrypted, link.handle) == (None, None)


# S19-T31: the cookie holds an opaque token, only its hash is stored, and no script reads it.
async def test_opening_a_link_sets_an_httponly_lax_session_cookie(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        opened = await signed_up(client, mailer)

    cookie = opened.headers["set-cookie"]
    value = cookie.split(";")[0].removeprefix(f"{COOKIE}=")
    attributes = {part.strip().lower() for part in cookie.split(";")[1:]}
    assert attributes == {"httponly", "max-age=2592000", "path=/", "samesite=lax"}
    [session] = await table(session_factory, "SELECT * FROM user_session")
    assert session.token_hash == sha256(value)
    assert (session.expires_at - session.created_at).total_seconds() == 2592000


async def test_behind_https_the_session_cookie_is_secure_and_bound_to_the_host(
    api: Api, mailer: Any
) -> None:
    site = "https://paroles.example"
    async with api(public_site_url=site, api_cors_origins=[site]) as client:
        client.headers["Origin"] = site
        token = await link_for(client, mailer, "/v1/auth/sign-up", sign_up())
        opened = await client.post("/v1/auth/session", json={"token": token})

    assert opened.status_code == 200, opened.text
    name, *attributes = opened.headers["set-cookie"].split(";")
    assert name.startswith("__Host-paroles_session=")
    assert {part.strip().lower() for part in attributes} == {
        "httponly",
        "max-age=2592000",
        "path=/",
        "samesite=lax",
        "secure",
    }


# Review (S19): behind https, signing out and deleting the account clear the cookie as it was set:
# a browser refuses a __Host- cookie without Secure, and would keep the session's.
async def test_behind_https_signing_out_and_deleting_clear_the_host_bound_cookie(
    api: Api, mailer: Any
) -> None:
    site = "https://paroles.example"
    host_cookie = "__Host-paroles_session"
    leaving = (
        ("/v1/auth/logout", None),
        ("/v1/account/deletion", {"handle": "autre-pseudo"}),
    )
    async with api(public_site_url=site, api_cors_origins=[site]) as client:
        client.headers["Origin"] = site
        answers = []
        for (path, body), (email, handle) in zip(
            leaving, ((EMAIL, HANDLE), ("autre@example.org", "autre-pseudo")), strict=True
        ):
            token = await link_for(client, mailer, "/v1/auth/sign-up", sign_up(email, handle))
            opened = await client.post("/v1/auth/session", json={"token": token})
            # Sent by hand: the client keeps a Secure cookie for https only.
            cookie = opened.headers["set-cookie"].split(";")[0]
            answers.append(await client.post(path, json=body, headers={"Cookie": cookie}))

    for answer in answers:
        assert answer.status_code == 204, answer.text
        name, *attributes = answer.headers["set-cookie"].split(";")
        assert name == f'{host_cookie}=""'
        assert {part.strip().lower() for part in attributes} >= {
            "httponly",
            "max-age=0",
            "path=/",
            "samesite=lax",
            "secure",
        }


async def test_opening_a_login_link_signs_the_account_in(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await an_account(session_factory)

    async with api() as client:
        token = await link_for(client, mailer, "/v1/auth/login-link", {"email": EMAIL})
        opened = await client.post("/v1/auth/session", json={"token": token})
        session = await client.get("/v1/auth/session")

    assert opened.status_code == 200, opened.text
    assert session.json() == {"account": {"handle": HANDLE, "roles": []}}


# S19-T32: a link is used once, and not after its 15 minutes; an unknown one is refused alike.
async def test_a_link_opens_once_and_not_after_it_expires(
    api: Api,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    owner_engine: Engine,
) -> None:
    await an_account(session_factory)
    async with api() as client:
        token = await link_for(client, mailer, "/v1/auth/login-link", {"email": EMAIL})
        late = await link_for(client, mailer, "/v1/auth/login-link", {"email": EMAIL})
        # An hour ago (as the owner: the application role never changes a link's dates).
        with owner_engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE login_link SET created_at = created_at - interval '1 hour',"
                    " expires_at = expires_at - interval '1 hour' WHERE token_hash = :hashed"
                ),
                {"hashed": sha256(late)},
            )

        first = await client.post("/v1/auth/session", json={"token": token})
        again = await client.post("/v1/auth/session", json={"token": token})
        expired = await client.post("/v1/auth/session", json={"token": late})
        unknown = await client.post("/v1/auth/session", json={"token": "x" * 43})

    assert first.status_code == 200
    for refused in (again, expired, unknown):
        assert refused.status_code == 410, refused.text
        assert refused.json()["detail"] == "This link is unknown, used or expired."
        assert "set-cookie" not in refused.headers
    assert len(await table(session_factory, "SELECT * FROM user_session")) == 1


async def test_two_requests_with_one_link_open_one_session(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        token = await link_for(client, mailer, "/v1/auth/sign-up", sign_up())
    async with api() as first, api() as second:
        answers = await asyncio.gather(
            first.post("/v1/auth/session", json={"token": token}),
            second.post("/v1/auth/session", json={"token": token}),
        )

    assert sorted(answer.status_code for answer in answers) == [200, 410]
    assert len(await humans(session_factory)) == 1
    assert len(await table(session_factory, "SELECT * FROM user_session")) == 1


# S19-T33: two people chose the same handle; the first to open the link has it.
async def test_a_sign_up_link_whose_handle_was_taken_meanwhile_is_refused(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        mine = await link_for(client, mailer, "/v1/auth/sign-up", sign_up())
        theirs = await link_for(
            client, mailer, "/v1/auth/sign-up", sign_up(email="dominique@example.org")
        )
        first = await client.post("/v1/auth/session", json={"token": theirs})
        second = await client.post("/v1/auth/session", json={"token": mine})

    assert first.status_code == 200
    assert second.status_code == 409, second.text
    assert second.json()["errors"] == [{"loc": ["body", "handle"], "msg": "taken", "type": "taken"}]
    assert len(await humans(session_factory)) == 1


# An address signed up twice: the first link opened makes the account; the second is refused
# (never a second account, never a 500), and a sign-in link is a request away.
async def test_a_sign_up_link_whose_address_got_an_account_meanwhile_is_refused(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        first = await link_for(client, mailer, "/v1/auth/sign-up", sign_up())
        second = await link_for(client, mailer, "/v1/auth/sign-up", sign_up(handle="autre-pseudo"))
        opened = await client.post("/v1/auth/session", json={"token": first})
        refused = await client.post("/v1/auth/session", json={"token": second})

    assert (opened.status_code, refused.status_code) == (200, 410)
    assert [user.handle for user in await humans(session_factory)] == [HANDLE]


# S19-T34: the header of every page asks who is signed in; nobody is not an error.
async def test_the_session_route_names_the_account_or_nobody(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        nobody = await client.get("/v1/auth/session")
        await signed_up(client, mailer)
        somebody = await client.get("/v1/auth/session")
        client.cookies.set(COOKIE, "x" * 43)
        stranger = await client.get("/v1/auth/session")

    assert nobody.status_code == 200
    assert nobody.json() == {"account": None}
    assert nobody.headers["cache-control"] == "no-store"
    assert somebody.json() == {"account": {"handle": HANDLE, "roles": []}}
    assert stranger.json() == {"account": None}
    # A cookie the server does not know is cleared.
    assert stranger.headers["set-cookie"].startswith(f'{COOKIE}=""; ')
    assert "max-age=0" in stranger.headers["set-cookie"].lower()


async def test_an_expired_session_names_nobody(api: Api, mailer: Any, owner_engine: Engine) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        with owner_engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE user_session SET created_at = created_at - interval '31 days',"
                    " expires_at = expires_at - interval '31 days'"
                )
            )
        answer = await client.get("/v1/auth/session")

    assert answer.json() == {"account": None}


# S19-T35: signing out ends the session on the server, not only in the browser.
async def test_logout_revokes_the_session_and_clears_the_cookie(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        opened = await signed_up(client, mailer)
        kept = opened.headers["set-cookie"].split(";")[0].removeprefix(f"{COOKIE}=")
        closed = await client.post("/v1/auth/logout")
        client.cookies.set(COOKIE, kept)  # a copy of the cookie kept elsewhere
        after = await client.get("/v1/auth/session")

    assert closed.status_code == 204
    cleared = closed.headers["set-cookie"]
    name, *attributes = cleared.split(";")
    assert name == f'{COOKIE}=""'
    # Cleared with the attributes it was set with: else a browser keeps it.
    assert {part.strip().lower() for part in attributes} >= {
        "httponly",
        "max-age=0",
        "path=/",
        "samesite=lax",
    }
    assert after.json() == {"account": None}
    [session] = await table(session_factory, "SELECT * FROM user_session")
    assert session.revoked_at is not None


async def test_logout_without_a_session_still_clears_the_cookie(api: Api) -> None:
    async with api() as client:
        closed = await client.post("/v1/auth/logout")

    assert closed.status_code == 204
    assert "max-age=0" in closed.headers["set-cookie"].lower()


# --- The account, its export and its deletion (C9) ---


# S19-T41: the account page shows what the account holds, its address included (to the account
# only: the session route never says it).
async def test_the_account_shows_its_handle_address_roles_and_terms(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        answer = await client.get("/v1/account")

    assert answer.status_code == 200, answer.text
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["x-robots-tag"] == "noindex"
    account = answer.json()
    [user] = await humans(session_factory)
    assert account == {
        "handle": HANDLE,
        "email": EMAIL,
        "created_at": user.created_at.isoformat().replace("+00:00", "Z"),
        "roles": [],
        "terms_version": TERMS_VERSION,
        "public_profile": True,  # S25: shown until the contributor hides it
    }


# S19-T42: the export (RGPD art. 15 and 20) is a JSON file with all the account holds; it is
# recorded, as the account's own action.
async def test_the_export_is_a_json_attachment_of_all_the_account_holds(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        answer = await client.post("/v1/account/export")

    assert answer.status_code == 200, answer.text
    assert answer.headers["content-type"] == "application/json"
    assert answer.headers["content-disposition"] == 'attachment; filename="compte-paroles.json"'
    assert answer.headers["cache-control"] == "no-store"
    exported = answer.json()
    [user] = await humans(session_factory)
    assert exported["format"] == "paroles.account-export/1"
    assert exported["account"] | {"created_at": None} == {
        "id": str(user.id),
        "handle": HANDLE,
        "email": EMAIL,
        "kind": "human",
        "roles": [],
        "public_profile": True,
        "created_at": None,
    }
    assert [terms["version"] for terms in exported["terms"]] == [TERMS_VERSION]
    [session] = exported["sessions"]
    assert set(session) == {"created_at", "expires_at", "revoked_at"}  # never a token
    [link] = exported["links"]
    assert (link["purpose"], set(link)) == (
        "sign_up",
        {"purpose", "created_at", "expires_at", "used_at"},
    )
    assert [event["action"] for event in exported["audit"]] == [
        "app_user.created",
        "app_user.exported",
    ]
    for value in ("token", "hash", "fingerprint"):
        assert value not in answer.text
    [recorded] = await table(
        session_factory, "SELECT * FROM audit_event WHERE action = 'app_user.exported'"
    )
    assert (recorded.actor_id, recorded.target_id, recorded.details) == (user.id, user.id, {})


# S19-T44: deletion is an anonymization: the account stays (its contributions and their history
# point to it) under a random handle, without its address, its sessions or its links.
async def test_deleting_an_account_anonymizes_it_and_ends_its_sessions(
    api: Api,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("DEBUG")
    async with api() as client:
        await signed_up(client, mailer)
        await link_for(client, mailer, "/v1/auth/login-link", {"email": EMAIL})  # not opened
        capsys.readouterr()
        deleted = await client.post("/v1/account/deletion", json={"handle": f" {HANDLE.upper()} "})
        after = await client.get("/v1/account")
        logged = capsys.readouterr().out
        # The address is free again.
        again = await link_for(client, mailer, "/v1/auth/sign-up", sign_up(handle="nouveau-depart"))

    assert deleted.status_code == 204, deleted.text
    assert "max-age=0" in deleted.headers["set-cookie"].lower()
    assert after.status_code == 401
    [user] = await table(session_factory, "SELECT * FROM app_user WHERE kind = 'human'")
    assert re.fullmatch(r"deleted-user-[0-9a-f]{12}", user.handle)
    assert (user.email_hash, user.email_encrypted, user.public_profile) == (None, None, False)
    assert user.deleted_at is not None
    assert await table(session_factory, "SELECT * FROM user_session") == []
    [left] = await links(session_factory)  # only the sign-up asked after the deletion
    assert left.token_hash == sha256(again)
    # The CGU accepted stay: the proof of the licence the account gave its contributions.
    assert len(await table(session_factory, "SELECT * FROM terms_acceptance")) == 1
    [event] = await table(
        session_factory, "SELECT * FROM audit_event WHERE action = 'app_user.deleted'"
    )
    assert (event.actor_id, event.target_id, event.details) == (user.id, user.id, {})
    # A line to replay the deletion after a backup is restored: the account's id, nothing more.
    assert "account_deleted" in logged
    assert str(user.id) in logged
    assert HANDLE not in logged
    assert "camille" not in logged


async def test_deletion_needs_the_handle_typed_again(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        refused = await client.post("/v1/account/deletion", json={"handle": "autre-pseudo"})
        still = await client.get("/v1/account")

    assert refused.status_code == 422, refused.text
    assert "autre-pseudo" not in refused.text
    assert still.status_code == 200
    [user] = await humans(session_factory)
    assert user.deleted_at is None


async def profile_links(
    client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    statement_id: Any,
) -> tuple[Any, ...]:
    """Whether the statement's page, its person's timeline and a search card of it lead to the
    profile of who brought it."""
    page = (await client.get(f"/v1/statements/{statement_id}")).json()
    timeline = (await client.get(f"/v1/persons/{page['person']['id']}/timeline")).json()
    [item] = [each for each in timeline["items"] if each["statement_id"] == str(statement_id)]
    async with SqlUnitOfWork(session_factory) as uow:
        cards = await uow.passages.cards([PassageId(UUID(page["passages"][0]["id"]))])
    [card] = cards.values()
    return (
        page["contributor_profile"],
        item["contributor_profile"],
        card.contributor_profile,
        card.contributor,
    )


# Review of S25b: a statement names who brought it, always; the handle leads to a profile only
# when the site shows one (a person's account, public, or deleted). Hidden: no profile to show,
# so nothing leads to a page that answers 404. An import bot has none.
async def test_a_statement_says_whether_its_contributors_profile_is_shown(
    api: Api,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    owner_engine: Engine,
) -> None:
    statements = await load_an_sitting(session_factory)
    statement_id = statements["9000006"]
    imported = next(each for record, each in statements.items() if record != "9000006")
    async with api() as client:
        await signed_up(client, mailer)
        [user] = await humans(session_factory)
        with owner_engine.begin() as connection:
            connection.execute(
                text("UPDATE statement SET contributor_id = :user WHERE id = :id"),
                {"user": user.id, "id": statement_id},
            )
        public = await profile_links(client, session_factory, statement_id)
        bot = await profile_links(client, session_factory, imported)
        await client.post("/v1/account/profile", json={"public_profile": False})
        hidden = await profile_links(client, session_factory, statement_id)
        await client.post("/v1/account/deletion", json={"handle": HANDLE})
        deleted = await profile_links(client, session_factory, statement_id)

    assert public == (True, True, True, HANDLE)
    assert bot == (False, False, False, "bot:an")
    assert hidden == (False, False, False, HANDLE)
    assert deleted[:3] == (True, True, True)


# A link asked for before the deletion opens nothing after it.
async def test_a_link_asked_for_before_the_deletion_is_refused(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        token = await link_for(client, mailer, "/v1/auth/login-link", {"email": EMAIL})
        await client.post("/v1/account/deletion", json={"handle": HANDLE})
        opened = await client.post("/v1/auth/session", json={"token": token})

    assert opened.status_code == 410
    assert await table(session_factory, "SELECT * FROM user_session") == []


# S19-T45 (acceptance): what the account contributed stays, under its new handle.
async def test_after_deletion_a_contribution_shows_the_anonymous_handle(
    api: Api,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    owner_engine: Engine,
) -> None:
    statement_id = (await load_an_sitting(session_factory))["9000006"]
    async with api() as client:
        await signed_up(client, mailer)
        [user] = await humans(session_factory)
        # As if the account had contributed it (community contributions come with S24).
        with owner_engine.begin() as connection:
            connection.execute(
                text("UPDATE statement SET contributor_id = :user WHERE id = :id"),
                {"user": user.id, "id": statement_id},
            )
        before = (await client.get(f"/v1/statements/{statement_id}")).json()
        await client.post("/v1/account/deletion", json={"handle": HANDLE})
        after = (await client.get(f"/v1/statements/{statement_id}")).json()

    assert (before["contributor"], before["contributor_kind"]) == (HANDLE, "human")
    assert re.fullmatch(r"deleted-user-[0-9a-f]{12}", after["contributor"])
    assert after["contributor_kind"] == "human"
    assert after["text"] == before["text"]


# --- Deletion by an operator (a request received by mail; the replay after a restore) ---


async def delete_account(*arguments: str) -> tuple[int, str]:
    done = await asyncio.to_thread(CliRunner().invoke, cli, ["admin", "delete-account", *arguments])
    said = [line for line in done.output.splitlines(keepends=True) if not line.startswith("{")]
    return done.exit_code, "".join(said)


async def test_an_operator_deletes_an_account_from_the_command_line(
    session_factory: async_sessionmaker[AsyncSession],
    uow_factory: Callable[[], SqlUnitOfWork],
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    owner = await an_account(session_factory)
    assert (
        await add_moderator(
            uow_factory(), "modo-exemple", now=lambda: datetime.now(UTC), secret=AUTH_SECRET
        )
    ) is ModeratorChange.CREATED

    by_handle = await delete_account(HANDLE, "--as", "modo-exemple")
    again = await delete_account(str(owner.id), "--as", "modo-exemple")

    assert by_handle[0] == 0, by_handle[1]
    assert str(owner.id) in by_handle[1]
    assert HANDLE not in by_handle[1]  # what the terminal keeps: the id only
    [user] = await humans(session_factory)
    assert user.deleted_at is not None
    [operator] = await table(
        session_factory, "SELECT id FROM app_user WHERE handle = 'modo-exemple'"
    )
    [event] = await table(
        session_factory, "SELECT * FROM audit_event WHERE action = 'app_user.deleted'"
    )
    assert (event.actor_id, event.target_id) == (operator.id, owner.id)
    [row] = await table(session_factory, "SELECT fingerprint FROM retired_handle")
    assert row.fingerprint == retired(HANDLE)  # retired by the command too (S21)
    # Deleting a deleted account changes nothing and says so (the replay is safe to run twice).
    assert again[0] == 0, again[1]
    assert "already deleted" in again[1]
    assert (
        len(
            await table(
                session_factory, "SELECT * FROM audit_event WHERE action = 'app_user.deleted'"
            )
        )
        == 1
    )


# After a restore, deletions are replayed from their log line (docs/ops/restore.md): the command
# writes it as JSON, as the API does, even as the first thing its process runs.
async def test_the_command_line_deletion_leaves_the_line_a_restore_replays(
    session_factory: async_sessionmaker[AsyncSession],
    uow_factory: Callable[[], SqlUnitOfWork],
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    owner = await an_account(session_factory)
    assert (
        await add_moderator(
            uow_factory(), "modo-exemple", now=lambda: datetime.now(UTC), secret=AUTH_SECRET
        )
    ) is ModeratorChange.CREATED
    configured = structlog.get_config()
    structlog.reset_defaults()  # a fresh process: nothing has set up the logs yet
    try:
        done = await asyncio.to_thread(
            CliRunner().invoke, cli, ["admin", "delete-account", HANDLE, "--as", "modo-exemple"]
        )
    finally:
        structlog.configure(**configured)

    assert done.exit_code == 0, done.output
    lines = [json.loads(line) for line in done.output.splitlines() if line.startswith("{")]
    assert [(line["event"], line["account"]) for line in lines if "account" in line] == [
        ("account_deleted", str(owner.id))
    ]


# A handle is stored trimmed and in lower case (domain/accounts.py): the operator may type it
# as the request quoted it.
async def test_the_operator_names_an_account_as_its_owner_typed_it(
    session_factory: async_sessionmaker[AsyncSession],
    uow_factory: Callable[[], SqlUnitOfWork],
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    await an_account(session_factory)
    assert (
        await add_moderator(
            uow_factory(), "modo-exemple", now=lambda: datetime.now(UTC), secret=AUTH_SECRET
        )
    ) is ModeratorChange.CREATED

    done = await delete_account(" Camille-Temoin ", "--as", " Modo-Exemple")

    assert done[0] == 0, done[1]
    [user] = await humans(session_factory)
    assert user.deleted_at is not None


async def test_only_a_moderator_deletes_an_account_from_the_command_line(
    session_factory: async_sessionmaker[AsyncSession],
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    await an_account(session_factory)
    await an_account(session_factory, email="autre@example.org", handle="autre-pseudo")

    refused = await delete_account(HANDLE, "--as", "autre-pseudo")
    unknown = await delete_account("personne", "--as", "autre-pseudo")

    assert refused[0] == 1
    assert unknown[0] == 1
    assert all(user.deleted_at is None for user in await humans(session_factory))


# S19-T46: the decisions of a deleted moderator stay signed by the moderation, never by a handle.
async def test_a_deleted_moderator_still_signs_as_the_moderation(
    api: Api,
    session_factory: async_sessionmaker[AsyncSession],
    uow_factory: Callable[[], SqlUnitOfWork],
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    statement_id = (await load_an_sitting(session_factory))["9000006"]
    now = lambda: datetime.now(UTC)  # noqa: E731
    for handle in ("modo-exemple", "modo-autre"):
        assert (
            await add_moderator(uow_factory(), handle, now=now, secret=AUTH_SECRET)
        ) is ModeratorChange.CREATED
    moderate = ModerateStatement(uow_factory)
    for action in (ModerationActionKind.HIDE, ModerationActionKind.RESTORE):
        await moderate.run(
            statement_id,
            action,
            facts="Des faits constatés.",
            ground="La règle appliquée.",
            moderator_handle="modo-exemple",
        )

    code, said = await delete_account("modo-exemple", "--as", "modo-autre")
    async with api() as client:
        history = await client.get(f"/v1/statements/{statement_id}/revisions")

    assert code == 0, said
    restored, hidden, _created = history.json()["revisions"]
    for version in (restored, hidden):
        assert version["author"] == {"handle": None, "kind": "moderation"}
    [deleted] = await table(session_factory, "SELECT * FROM app_user WHERE deleted_at IS NOT NULL")
    assert (deleted.kind, deleted.roles) == ("admin", ["moderator"])


# --- What holds for every route of a session (C10; S20: the contributions) ---

# A proposed statement, valid but for its person: what is refused before it is read.
CONTRIBUTION = {
    "kind": "add_statement",
    "version": 1,
    "person_id": "00000000-0000-7000-8000-000000000000",
    "text": "Ces mots sont inventés pour le test.",
    "language": "fr",
    "source": {"url": "https://www.journal-exemple.fr/article", "kind": "press_article"},
}
# An appeal of a decision (S25c): its id is any, the route refuses before reading it.
APPEAL = {"decision_id": CONTRIBUTION["person_id"], "explanation": "Relisez la page."}
# Every route that changes something, with a valid body.
UNSAFE = [
    ("/v1/auth/sign-up", sign_up()),
    ("/v1/auth/login-link", {"email": EMAIL}),
    ("/v1/auth/session", {"token": "x" * 43}),
    ("/v1/auth/logout", None),
    ("/v1/account/export", None),
    ("/v1/account/profile", {"public_profile": False}),
    ("/v1/account/deletion", {"handle": HANDLE}),
    ("/v1/contributions", CONTRIBUTION),
    (f"/v1/contributions/{CONTRIBUTION['person_id']}/withdrawal", None),
    (f"/v1/contributions/{CONTRIBUTION['person_id']}/appeal", APPEAL),
]


# S19-T37 (CSRF): a page of another site, or a request without an Origin, changes nothing, even
# with the cookie of a session.
@pytest.mark.parametrize("request_", UNSAFE, ids=[path for path, _ in UNSAFE])
@pytest.mark.parametrize("origin", ["http://elsewhere.example", "null", None])
async def test_unsafe_account_routes_refuse_another_origin_or_none(
    api: Api,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    request_: tuple[str, Any],
    origin: str | None,
) -> None:
    path, body = request_
    async with api() as client:
        await signed_up(client, mailer)
        sent = len(mailer.sent)
        if origin is None:
            del client.headers["Origin"]
        else:
            client.headers["Origin"] = origin
        refused = await client.post(path, json=body)
        client.headers["Origin"] = SITE
        still = await client.get("/v1/account")

    assert refused.status_code == 403, refused.text
    assert "set-cookie" not in refused.headers
    assert still.status_code == 200  # still signed in, nothing deleted
    assert len(mailer.sent) == sent
    assert len(await links(session_factory)) == 1


# S19-T38
@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/v1/account", None),
        ("POST", "/v1/account/export", None),
        ("POST", "/v1/account/profile", {"public_profile": False}),
        ("POST", "/v1/account/deletion", {"handle": HANDLE}),
        ("POST", "/v1/contributions", CONTRIBUTION),
        ("GET", "/v1/contributions", None),
        ("GET", f"/v1/contributions/{CONTRIBUTION['person_id']}", None),
        ("POST", f"/v1/contributions/{CONTRIBUTION['person_id']}/withdrawal", None),
        ("POST", f"/v1/contributions/{CONTRIBUTION['person_id']}/appeal", APPEAL),
    ],
)
async def test_account_routes_without_a_session_answer_401(
    api: Api, method: str, path: str, body: Any
) -> None:
    async with api() as client:
        anonymous = await client.request(method, path, json=body)
        client.cookies.set(COOKIE, "x" * 43)
        unknown = await client.request(method, path, json=body)

    for answer in (anonymous, unknown):
        assert answer.status_code == 401, answer.text
        assert answer.headers["content-type"] == "application/problem+json"


# S19-T39: an answer about an account is kept by no cache and indexed by no engine.
async def test_account_answers_are_never_stored_nor_indexed(api: Api, mailer: Any) -> None:
    async with api() as client:
        answers = [
            await client.get("/v1/auth/session"),
            await client.post("/v1/auth/login-link", json={"email": "autre@example.org"}),
        ]
        token = await link_for(client, mailer, "/v1/auth/sign-up", sign_up())
        answers += [
            await client.post("/v1/auth/session", json={"token": token}),
            await client.get("/v1/account"),
            await client.post("/v1/account/export"),
            await client.post("/v1/auth/logout"),
        ]
        await signed_up(client, mailer, email="autre-encore@example.org", handle="autre-pseudo")
        answers.append(await client.post("/v1/account/deletion", json={"handle": "autre-pseudo"}))

    assert [answer.status_code for answer in answers] == [200, 202, 200, 200, 200, 204, 204]
    for answer in answers:
        assert answer.headers["cache-control"] == "no-store", answer.request.url
        assert answer.headers["x-robots-tag"] == "noindex", answer.request.url


# Review (S19): a refusal about an account is no more stored than an answer: it may say that a
# session ended or that a handle was not the account's.
async def test_account_errors_are_never_stored_nor_indexed(api: Api, mailer: Any) -> None:
    async with api() as client:
        answers = [
            await client.get("/v1/account"),
            await client.post("/v1/auth/session", json={"token": "x" * 43}),
            await client.post("/v1/auth/login-link", json={"email": "pas-une-adresse"}),
        ]
        await signed_up(client, mailer)
        answers.append(await client.post("/v1/account/deletion", json={"handle": "un-autre"}))
        client.headers["Origin"] = "https://ailleurs.example"
        answers.append(await client.post("/v1/auth/logout"))
    async with api(auth_secret=None) as client:
        answers.append(await client.get("/v1/auth/session"))

    assert [answer.status_code for answer in answers] == [401, 410, 422, 422, 403, 503]
    for answer in answers:
        assert answer.headers["cache-control"] == "no-store", answer.request.url
        assert answer.headers["x-robots-tag"] == "noindex", answer.request.url


# Review (S19): the mail of a link leaves once the answer is sent, whole: how long the answer
# takes says nothing about whether the address has an account. Driven at the ASGI level, where
# the last byte of the answer can be seen before the app returns.
async def test_the_mail_of_a_link_leaves_after_the_answer(
    migrated_url: str, app_url: str, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    events: list[str] = []

    class OrderedMailer:
        async def send(self, mail: Any) -> None:
            events.append("mail")

    await an_account(session_factory, email="deja@example.org", handle="deja-inscrit")
    app = create_app(settings_of(migrated_url, app_url), mailer=OrderedMailer())

    async def post(path: str, body: dict[str, Any]) -> None:
        content = json.dumps(body).encode()
        answered = asyncio.Event()
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [
                (b"host", b"test"),
                (b"origin", SITE.encode()),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(content)).encode()),
            ],
            "client": ("127.0.0.1", 50000),
            "server": ("test", 80),
        }
        requested = False

        async def receive() -> dict[str, Any]:
            nonlocal requested
            if not requested:
                requested = True
                return {"type": "http.request", "body": content, "more_body": False}
            await answered.wait()  # as a client that stays until the answer is whole
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                events.append(f"status {message['status']}")
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                events.append("answer")
                answered.set()

        await asyncio.wait_for(app(scope, receive, send), timeout=10)

    try:
        await post("/v1/auth/sign-up", sign_up())
        await post("/v1/auth/login-link", {"email": "deja@example.org"})
    finally:
        await app.state.engine.dispose()

    assert events == ["status 202", "answer", "mail"] * 2


# S19-T40
async def test_account_routes_answer_503_without_their_keys(api: Api) -> None:
    for missing in ("pii_key", "auth_secret"):
        async with api(**{missing: None}) as client:
            answers = [
                await client.get("/v1/auth/session"),
                await client.get("/v1/account"),
                await client.get("/v1/contributions"),
                await client.get(f"/v1/contributions/{CONTRIBUTION['person_id']}"),
                *[await client.post(path, json=body) for path, body in UNSAFE],
            ]

        assert {answer.status_code for answer in answers} == {503}, missing


def witnesses(*values: str) -> list[str]:
    """What must never be found, lowered (a search ignores case)."""
    return [value.lower() for value in values]


async def whole_flow(client: httpx.AsyncClient, mailer: Any) -> list[str]:
    """Sign up, sign in again, look at the account, export it, sign out, then fail a few
    requests: every way the address, a token or the handle could leak. Returns the tokens."""
    opened = await signed_up(client, mailer)
    cookie = opened.headers["set-cookie"].split(";")[0].removeprefix(f"{COOKIE}=")
    token = await link_for(client, mailer, "/v1/auth/login-link", {"email": EMAIL})
    await client.post("/v1/auth/session", json={"token": token})
    await client.get("/v1/account")
    await client.post("/v1/account/export")
    await client.post("/v1/auth/session", json={"token": token})  # 410: used
    await client.post("/v1/auth/sign-up", json=sign_up(email="Camille.Temoin@example.org"))
    await client.post("/v1/account/deletion", json={"handle": "pas-le-bon"})  # 422
    await client.post("/v1/auth/logout")
    return [token_of(mail) for mail in mailer.sent] + [cookie]


# S19-T47 (acceptance: no address in clear in the database): every text, JSON and binary column
# of every table, read as the owner.
async def test_no_address_nor_token_is_stored_in_clear(
    api: Api, mailer: Any, owner_engine: Engine
) -> None:
    async with api() as client:
        tokens = await whole_flow(client, mailer)

    found = []
    with owner_engine.connect() as connection:
        columns = connection.execute(
            text(
                "SELECT table_name, column_name, data_type FROM information_schema.columns"
                " WHERE table_schema = 'public' AND data_type IN"
                " ('text', 'character varying', 'jsonb', 'json', 'bytea', 'ARRAY')"
            )
        ).all()
        assert len(columns) > 50  # the scan reads the whole schema
        for table_name, column, data_type in columns:
            for witness in witnesses("camille.temoin", "example.org", *tokens):
                if data_type == "bytea":
                    where = f"position(convert_to(:witness, 'UTF8') in \"{column}\") > 0"
                else:
                    where = f"lower(\"{column}\"::text) LIKE '%' || :witness || '%'"
                count = connection.execute(
                    text(f'SELECT count(*) FROM "{table_name}" WHERE {where}'),  # noqa: S608 (catalog names)
                    {"witness": witness},
                ).scalar_one()
                if count:
                    found.append((table_name, column, witness[:12]))

    assert found == []


# S19-T48: nothing that names the person or opens their account reaches a log line, an answer or
# the audit (which is never erased).
async def test_no_address_token_handle_or_hash_reaches_the_logs_answers_or_audit(
    api: Api,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    capsys: pytest.CaptureFixture[str],
) -> None:
    capsys.readouterr()
    answers: list[httpx.Response] = []

    async def keep(response: httpx.Response) -> None:
        await response.aread()
        answers.append(response)

    # The app sets its own level: DEBUG, so that every line it could write is read.
    async with api(log_level="DEBUG") as client:
        client.event_hooks["response"] = [keep]
        tokens = await whole_flow(client, mailer)
        structlog.get_logger("probe").debug("probe_line")
    logged = capsys.readouterr()

    [link] = (await links(session_factory))[:1]
    secret = witnesses(
        EMAIL,
        "camille.temoin",
        HANDLE,
        link.email_hash,
        link.client_fingerprint_hash,
        *tokens,
    )
    events = await table(
        session_factory, "SELECT action, details::text AS details FROM audit_event"
    )
    where = {
        "log": (logged.out + logged.err).lower(),
        "audit": " ".join(f"{event.action} {event.details}" for event in events).lower(),
        "errors": " ".join(answer.text for answer in answers if answer.status_code >= 400).lower(),
    }
    leaks = [
        (place, value[:12]) for place, said in where.items() for value in secret if value in said
    ]
    assert leaks == []
    assert any(answer.status_code >= 400 for answer in answers)  # refusals were read too
    assert "probe_line" in where["log"]  # a debug line would have been read


# --- A deletion while a link is asked for or opened (review of S19) ---


def accounts_on(uow_factory: Callable[[], SqlUnitOfWork], mailer: Any) -> Accounts:
    return Accounts(
        uow_factory,
        FernetCipher(PII_KEY),
        mailer,
        lookup_key=AUTH_SECRET,
        site_url="http://localhost:3000",
        link_ttl_s=900,
        session_ttl_s=3600,
        client_limit=100,
        client_window_s=3600,
        address_hourly_limit=100,
        address_daily_limit=100,
    )


# The deletion holds the address: a link asked for meanwhile finds no account once it may go on.
async def test_a_link_asked_for_during_a_deletion_does_not_outlive_it(
    session_factory: async_sessionmaker[AsyncSession], mailer: Any
) -> None:
    owner = await an_account(session_factory)
    deleting_uow, reached, go = paused(session_factory)
    deleting = asyncio.create_task(
        DeleteAccount(deleting_uow, secret=AUTH_SECRET).run(owner.id, by=owner.id)
    )
    await reached.wait()  # the deletion is written, not committed

    asking = asyncio.create_task(
        accounts_on(lambda: SqlUnitOfWork(session_factory), mailer).request_login_link(
            email=EMAIL, fingerprint="client-a"
        )
    )
    await asyncio.sleep(0.3)  # the request reaches what the deletion holds
    go.set()

    assert (await deleting).done
    assert await asking is None  # nothing to mail: the address has no account any more
    links = await table(session_factory, "SELECT user_id FROM login_link")
    assert [link.user_id for link in links] == [None]


# A link being opened and a deletion of its account take their locks in one order: the
# deletion waits for the opening, then ends the session it made (no deadlock, no 500).
async def test_a_deletion_while_a_link_opens_waits_for_it_then_ends_its_session(
    session_factory: async_sessionmaker[AsyncSession], mailer: Any
) -> None:
    owner = await an_account(session_factory)
    pending = await accounts_on(lambda: SqlUnitOfWork(session_factory), mailer).request_login_link(
        email=EMAIL, fingerprint="client-a"
    )
    assert pending is not None
    opening_uow, reached, go = paused(session_factory, after_use=True)
    opening = asyncio.create_task(accounts_on(opening_uow, mailer).open_session(pending.token))
    await reached.wait()  # the link is locked, its session not written yet

    deleting = asyncio.create_task(
        DeleteAccount(lambda: SqlUnitOfWork(session_factory), secret=AUTH_SECRET).run(
            owner.id, by=owner.id
        )
    )
    await asyncio.sleep(0.3)  # the deletion takes what it can before it waits
    go.set()

    opened, deleted = await asyncio.wait_for(asyncio.gather(opening, deleting), timeout=30)
    assert opened.user.id == owner.id
    assert deleted.done
    assert await table(session_factory, "SELECT * FROM user_session") == []


# Two deletions of one account at once (a double click, an operator and the owner): one does
# it, the other has nothing to do, and the audit says it once.
async def test_two_deletions_at_once_delete_the_account_once(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    owner = await an_account(session_factory)
    first_uow, reached, go = paused(session_factory)
    first = asyncio.create_task(
        DeleteAccount(first_uow, secret=AUTH_SECRET).run(owner.id, by=owner.id)
    )
    await reached.wait()

    second = asyncio.create_task(
        DeleteAccount(lambda: SqlUnitOfWork(session_factory), secret=AUTH_SECRET).run(
            owner.id, by=owner.id
        )
    )
    await asyncio.sleep(0.3)
    go.set()

    assert sorted([(await first).done, (await second).done]) == [False, True]
    events = await table(
        session_factory, "SELECT * FROM audit_event WHERE action = 'app_user.deleted'"
    )
    assert len(events) == 1


# A mail leaves after the answer: if its link was erased meanwhile (the account was deleted),
# it does not leave to the address its owner asked to erase.
async def test_the_mail_of_a_link_erased_before_it_leaves_is_not_sent(
    session_factory: async_sessionmaker[AsyncSession], mailer: Any
) -> None:
    owner = await an_account(session_factory)
    accounts = accounts_on(lambda: SqlUnitOfWork(session_factory), mailer)
    pending = await accounts.request_login_link(email=EMAIL, fingerprint="client-a")
    assert pending is not None
    await DeleteAccount(lambda: SqlUnitOfWork(session_factory), secret=AUTH_SECRET).run(
        owner.id, by=owner.id
    )

    await accounts.deliver(pending)

    assert mailer.sent == []


class PausedRotation(SqlUnitOfWork):
    """The unit of work of a key rotation, stopped as it is about to lock the addresses of
    ``store`` until the test lets it go on."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        store: str,
        reached: asyncio.Event,
        go: asyncio.Event,
    ) -> None:
        super().__init__(session_factory)
        self._store, self._reached, self._go = store, reached, go

    async def __aenter__(self) -> "PausedRotation":
        await super().__aenter__()
        repository = getattr(self, self._store)
        lock = repository.encrypted_addresses

        async def locking(*arguments: Any, **named: Any) -> Any:
            self._reached.set()
            await self._go.wait()
            return await lock(*arguments, **named)

        repository.encrypted_addresses = locking  # the pause point
        return self


# Review (S19): a key rotation takes the links before the accounts, as a deletion does, so the
# two never wait for each other. The address still has a sign-up waiting (a second click on
# the button): its row holds the encrypted address, and both lock it.
@pytest.mark.parametrize("store", ["login_links", "users"])
async def test_a_deletion_during_a_key_rotation_waits_for_it(
    session_factory: async_sessionmaker[AsyncSession], mailer: Any, store: str
) -> None:
    accounts = accounts_on(lambda: SqlUnitOfWork(session_factory), mailer)
    first, second = [
        await accounts.request_sign_up(
            email=EMAIL, handle=HANDLE, terms_version=TERMS_VERSION, fingerprint="client-a"
        )
        for _ in range(2)
    ]
    assert first is not None
    assert second is not None
    opened = await accounts.open_session(first.token)
    waiting = "SELECT id FROM login_link WHERE email_encrypted IS NOT NULL"
    assert len(await table(session_factory, waiting)) == 1

    reached, go = asyncio.Event(), asyncio.Event()
    rotation = RotatePiiKey(
        lambda: PausedRotation(session_factory, store=store, reached=reached, go=go),
        FernetCipher(Fernet.generate_key().decode(), old_keys=[PII_KEY]),
    )
    rotating = asyncio.create_task(rotation.run())
    await reached.wait()  # the rotation is about to lock the addresses of the store
    deleting = asyncio.create_task(
        DeleteAccount(lambda: SqlUnitOfWork(session_factory), secret=AUTH_SECRET).run(
            opened.user.id, by=opened.user.id
        )
    )
    await asyncio.sleep(0.3)  # the deletion takes what it can before it waits
    go.set()

    _, deleted = await asyncio.wait_for(asyncio.gather(rotating, deleting), timeout=30)
    assert deleted.done
    assert await table(session_factory, waiting) == []


async def waiting_sign_ups_stored_backwards(
    session_factory: async_sessionmaker[AsyncSession], *, days_ago: int = 0
) -> list[Any]:
    """Two sign-ups waiting for their link, for the address of EMAIL, written to the table in
    the reverse order of their ids: a statement that reads the table in its own order meets
    them the other way round. Asked for ``days_ago``. Returns their ids, in order."""
    ids = sorted([uuid7(), uuid7()])
    async with session_factory() as session:
        for found in reversed(ids):
            await session.execute(
                text(
                    "INSERT INTO login_link (id, purpose, token_hash, email_hash, email_encrypted,"
                    " handle, terms_version, created_at, expires_at) VALUES (:id, 'sign_up',"
                    " :token, :hashed, :stored, :handle, :terms, now() - :ago,"
                    " now() - :ago + interval '15 minutes')"
                ),
                {
                    "ago": timedelta(days=days_ago),
                    "id": found,
                    "token": secrets.token_hex(32),
                    "hashed": email_lookup_hash(EMAIL, key=AUTH_SECRET),
                    "stored": FernetCipher(PII_KEY).encrypt(EMAIL),
                    "handle": HANDLE,
                    "terms": TERMS_VERSION,
                },
            )
        await session.commit()
    return ids


# Review (S19): every statement that locks several links takes them in the order of their ids.
# A deletion took them in the order of the table, a key rotation in the order of their ids:
# with two sign-ups waiting for the address, stored the other way round, each held one link and
# waited for the other. Here a third transaction holds the first link, so the rotation waits on
# it before the deletion comes.
async def test_a_deletion_and_a_key_rotation_take_the_links_in_one_order(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    owner = await an_account(session_factory)
    first, _ = await waiting_sign_ups_stored_backwards(session_factory)
    rotation = RotatePiiKey(
        lambda: SqlUnitOfWork(session_factory),
        FernetCipher(Fernet.generate_key().decode(), old_keys=[PII_KEY]),
    )
    async with session_factory() as holder:
        await holder.execute(
            text("SELECT id FROM login_link WHERE id = :id FOR UPDATE"), {"id": first}
        )
        rotating = asyncio.create_task(rotation.run())
        await asyncio.sleep(0.3)  # the rotation waits for the first link
        deleting = asyncio.create_task(
            DeleteAccount(lambda: SqlUnitOfWork(session_factory), secret=AUTH_SECRET).run(
                owner.id, by=owner.id
            )
        )
        await asyncio.sleep(0.3)  # the deletion takes what it can before it waits
        await holder.rollback()

    _, deleted = await asyncio.wait_for(asyncio.gather(rotating, deleting), timeout=30)
    assert deleted.done
    assert await table(session_factory, "SELECT id FROM login_link") == []


# Review (S19): the purge deletes the expired links in the order of their ids too. Taken in the
# order of the table, two expired sign-ups stored the other way round deadlocked it with a key
# rotation or a deletion waiting on the first of them.
@pytest.mark.parametrize("other", ["rotation", "deletion"])
async def test_the_purge_takes_the_links_in_the_order_of_their_ids(
    session_factory: async_sessionmaker[AsyncSession], other: str
) -> None:
    owner = await an_account(session_factory)
    first, _ = await waiting_sign_ups_stored_backwards(session_factory, days_ago=2)
    waiting = (
        RotatePiiKey(
            lambda: SqlUnitOfWork(session_factory),
            FernetCipher(Fernet.generate_key().decode(), old_keys=[PII_KEY]),
        ).run()
        if other == "rotation"
        else DeleteAccount(lambda: SqlUnitOfWork(session_factory), secret=AUTH_SECRET).run(
            owner.id, by=owner.id
        )
    )

    async def purging() -> Any:
        async with session_factory() as session:
            counts = await purge_expired(session)
            await session.commit()
        return counts

    async with session_factory() as holder:
        await holder.execute(
            text("SELECT id FROM login_link WHERE id = :id FOR UPDATE"), {"id": first}
        )
        before = asyncio.create_task(waiting)
        await asyncio.sleep(0.3)  # the rotation or the deletion waits for the first link
        purge_task = asyncio.create_task(purging())
        await asyncio.sleep(0.3)  # the purge takes what it can before it waits
        await holder.rollback()

    await asyncio.wait_for(asyncio.gather(before, purge_task), timeout=30)
    assert await table(session_factory, "SELECT id FROM login_link") == []


class IndexedUnitOfWork(SqlUnitOfWork):
    """A unit of work whose statements read through the indexes, as on a large table (the
    planner reads a small one from end to end)."""

    async def __aenter__(self) -> "IndexedUnitOfWork":
        await super().__aenter__()
        assert self._session is not None
        await self._session.execute(text("SET LOCAL enable_seqscan = off"))
        return self


# Review (S19): the purge and a deletion delete several sessions of one account in the order of
# their ids. In the order of the table they could meet them the other way round: a sign-out
# rewrites a session's row after the others, where the purge reads it, while an index still
# leads to its first place.
async def test_the_purge_and_a_deletion_take_the_sessions_in_one_order(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    owner = await an_account(session_factory)
    async with session_factory() as session:
        for token in ("a", "b"):
            await session.execute(
                text(
                    "INSERT INTO user_session (user_id, token_hash, created_at, expires_at)"
                    " VALUES (:user, :token, now() - interval '3 days',"
                    " now() - interval '2 days')"
                ),
                {"user": owner.id, "token": token * 64},
            )
        await session.commit()
    first, second = [
        row.id for row in await table(session_factory, "SELECT id FROM user_session ORDER BY id")
    ]
    async with (
        session_factory() as session
    ):  # signed out: its row is written again, after the other
        await session.execute(
            text("UPDATE user_session SET revoked_at = now() - interval '2 days' WHERE id = :id"),
            {"id": first},
        )
        await session.commit()

    async def purging() -> Any:
        async with session_factory() as session:
            counts = await purge_expired(session)
            await session.commit()
        return counts

    async with session_factory() as holder:
        await holder.execute(
            text("SELECT id FROM user_session WHERE id = :id FOR UPDATE"), {"id": second}
        )
        purge_task = asyncio.create_task(purging())
        await asyncio.sleep(0.3)  # the purge waits on the second session
        deleting = asyncio.create_task(
            DeleteAccount(lambda: IndexedUnitOfWork(session_factory), secret=AUTH_SECRET).run(
                owner.id, by=owner.id
            )
        )
        await asyncio.sleep(0.3)  # the deletion takes what it can before it waits
        await holder.rollback()

    _, deleted = await asyncio.wait_for(asyncio.gather(purge_task, deleting), timeout=30)
    assert deleted.done
    assert await table(session_factory, "SELECT id FROM user_session") == []


# --- Retired handles (S21, ADR-0034 point 10): a deleted account's handle is never given again ---


def retired(handle: str) -> str:
    return retired_handle_fingerprint(handle, secret=AUTH_SECRET)


async def test_a_deleted_accounts_handle_is_never_given_again(
    api: Api,
    mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
    uow_factory: Callable[[], SqlUnitOfWork],
) -> None:
    async with api() as client:
        # Two sign-ups for one handle, both asked for before either link is opened.
        first = await link_for(client, mailer, "/v1/auth/sign-up", sign_up())
        second = await link_for(
            client, mailer, "/v1/auth/sign-up", sign_up(email="dominique@example.org")
        )
        opened = await client.post("/v1/auth/session", json={"token": first})
        deleted = await client.post("/v1/account/deletion", json={"handle": HANDLE})
        late = await client.post("/v1/auth/session", json={"token": second})
        asked = await client.post(
            "/v1/auth/sign-up", json=sign_up(email="claude@example.org", handle=HANDLE.upper())
        )

    assert (opened.status_code, deleted.status_code) == (200, 204)
    taken = [{"loc": ["body", "handle"], "msg": "taken", "type": "taken"}]
    assert (late.status_code, late.json()["errors"]) == (409, taken)
    assert (asked.status_code, asked.json()["errors"]) == (409, taken)
    [user] = await humans(session_factory)  # the deleted one only
    assert user.deleted_at is not None
    with pytest.raises(ConflictError):
        await add_moderator(
            uow_factory(), HANDLE, now=lambda: datetime.now(UTC), secret=AUTH_SECRET
        )
    # Kept as a fingerprint only: the handle itself is nowhere.
    [row] = await table(session_factory, "SELECT fingerprint FROM retired_handle")
    assert row.fingerprint == retired(HANDLE)


# A deletion that commits while a sign-up link for the same handle opens: the opening inserts the
# account first and checks the retired handles after, so one of them always sees the other.
async def test_the_handle_is_refused_even_if_the_deletion_commits_between_the_checks(
    session_factory: async_sessionmaker[AsyncSession], mailer: Any
) -> None:
    accounts = accounts_on(lambda: SqlUnitOfWork(session_factory), mailer)
    pending = await accounts.request_sign_up(
        email="dominique@example.org", handle=HANDLE, terms_version=TERMS_VERSION, fingerprint="b"
    )
    assert pending is not None
    owner = await an_account(session_factory)
    opening_uow, reached, go = paused(session_factory, after_use=True)
    opening = asyncio.create_task(accounts_on(opening_uow, mailer).open_session(pending.token))
    await reached.wait()  # the link is taken; the account is not written yet

    deleted = await DeleteAccount(lambda: SqlUnitOfWork(session_factory), secret=AUTH_SECRET).run(
        owner.id, by=owner.id
    )
    go.set()

    assert deleted.done
    with pytest.raises(HandleTakenError):
        await asyncio.wait_for(opening, timeout=30)
    assert [user.handle for user in await humans(session_factory)] != [HANDLE]
    assert len(await humans(session_factory)) == 1


async def test_delete_account_refuses_to_run_without_the_auth_secret(
    session_factory: async_sessionmaker[AsyncSession],
    uow_factory: Callable[[], SqlUnitOfWork],
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    commands_use_test_database.delenv("PAROLES_AUTH_SECRET", raising=False)
    await an_account(session_factory)
    assert (
        await add_moderator(
            uow_factory(), "modo-exemple", now=lambda: datetime.now(UTC), secret=AUTH_SECRET
        )
    ) is ModeratorChange.CREATED

    refused = await delete_account(HANDLE, "--as", "modo-exemple")
    moderator = await asyncio.to_thread(
        CliRunner().invoke, cli, ["admin", "add-moderator", "autre-modo"]
    )

    assert refused[0] == 1
    assert "PAROLES_AUTH_SECRET" in refused[1]
    assert moderator.exit_code == 1
    assert "PAROLES_AUTH_SECRET" in moderator.output
    [user] = await humans(session_factory)
    assert user.deleted_at is None
    assert await table(session_factory, "SELECT * FROM retired_handle") == []


# S19-T47 extended: once the account is deleted, its handle is nowhere in clear.
async def test_a_deleted_accounts_handle_is_stored_nowhere_in_clear(
    api: Api, mailer: Any, owner_engine: Engine
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        await client.post("/v1/account/deletion", json={"handle": HANDLE})

    found = []
    with owner_engine.connect() as connection:
        columns = connection.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns"
                " WHERE table_schema = 'public' AND data_type IN"
                " ('text', 'character varying', 'jsonb', 'json', 'ARRAY')"
            )
        ).all()
        for table_name, column in columns:
            count = connection.execute(
                text(
                    f'SELECT count(*) FROM "{table_name}"'  # noqa: S608 (catalog names)
                    f" WHERE lower(\"{column}\"::text) LIKE '%' || :witness || '%'"
                ),
                {"witness": HANDLE},
            ).scalar_one()
            if count:
                found.append((table_name, column))
        retired_rows = connection.execute(text("SELECT fingerprint FROM retired_handle")).all()

    assert found == []
    assert [row.fingerprint for row in retired_rows] == [retired(HANDLE)]


# --- The CGU that open contributions (S24) -------------------------------------------------------

OLDER_TERMS = "2026-12-16"  # the CGU of S19, before contributions opened


# S24-A2: an account accepts the CGU of today once they changed; the version it accepted before
# stays, as the proof of what it agreed to then. Only the current version is accepted, from the
# site, by the account of the session.
async def test_an_account_accepts_the_current_terms(
    api: Api,
    mailer: Any,
    monkeypatch: pytest.MonkeyPatch,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    terms = "/v1/account/terms"
    async with api() as client:
        with monkeypatch.context() as patched:
            patched.setattr("paroles.application.accounts.TERMS_VERSION", OLDER_TERMS)
            await signed_up(client, mailer, terms_version=OLDER_TERMS)
        before = (await client.get("/v1/account")).json()["terms_version"]
        stale = await client.post(terms, json={"terms_version": OLDER_TERMS})
        del client.headers["Origin"]
        no_origin = await client.post(terms, json={"terms_version": TERMS_VERSION})
        client.headers["Origin"] = SITE
        accepted = await client.post(terms, json={"terms_version": TERMS_VERSION})
        again = await client.post(terms, json={"terms_version": TERMS_VERSION})
        after = (await client.get("/v1/account")).json()["terms_version"]
        await client.post("/v1/auth/logout")
        signed_out = await client.post(terms, json={"terms_version": TERMS_VERSION})

    assert before == OLDER_TERMS
    assert stale.status_code == 409, stale.text
    assert stale.json()["errors"] == [
        {"loc": ["body", "terms_version"], "msg": "stale", "type": "stale"}
    ]
    assert no_origin.status_code == 403, no_origin.text
    assert (accepted.status_code, again.status_code) == (204, 204), accepted.text
    assert accepted.headers["cache-control"] == "no-store"
    assert after == TERMS_VERSION
    assert signed_out.status_code == 401, signed_out.text
    [user] = await humans(session_factory)
    async with session_factory() as session:
        versions = (
            (
                await session.execute(
                    text(
                        "SELECT version FROM terms_acceptance"
                        " WHERE user_id = :id ORDER BY accepted_at"
                    ),
                    {"id": user.id},
                )
            )
            .scalars()
            .all()
        )
    assert versions == [OLDER_TERMS, TERMS_VERSION]


# S25-b12: a contributor hides their public profile (its page then answers as an unknown handle
# does) and shows it again; the change is audited by its value only. A moderator's account has
# no profile to show.
async def test_a_contributor_hides_and_shows_their_public_profile(
    api: Api, mailer: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        before = await client.get("/v1/account")
        shown = await client.get(f"/v1/users/{HANDLE}")
        hidden = await client.post("/v1/account/profile", json={"public_profile": False})
        after = await client.get("/v1/account")
        gone = await client.get(f"/v1/users/{HANDLE}")
        back = await client.post("/v1/account/profile", json={"public_profile": True})
        again = await client.get(f"/v1/users/{HANDLE}")
        malformed = await client.post("/v1/account/profile", json={"public_profile": "non"})

    assert (before.json()["public_profile"], shown.status_code) == (True, 200)
    assert hidden.status_code == 204, hidden.text
    assert hidden.headers["cache-control"] == "no-store"
    assert (after.json()["public_profile"], gone.status_code) == (False, 404)
    assert (back.status_code, again.status_code) == (204, 200)
    assert malformed.status_code == 422
    async with session_factory() as session:
        events = (
            await session.execute(
                text(
                    "SELECT action, details FROM audit_event"
                    " WHERE action = 'app_user.profile_changed' ORDER BY created_at, id"
                )
            )
        ).all()
    assert [tuple(event) for event in events] == [
        ("app_user.profile_changed", {"public_profile": False}),
        ("app_user.profile_changed", {"public_profile": True}),
    ]
