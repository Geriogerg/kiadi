# SPDX-License-Identifier: AGPL-3.0-or-later
"""The account routes end to end (roadmap S19, ADR-0032): sign-up and sign-in by a link sent by
mail, the session cookie, the account, its export and its deletion.

As the application role, with a mailer that records what it is asked to send and keys made
here. Every address is fictional (example.org) and every handle is made up.
"""

import hashlib
import re
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.api.app import create_app
from paroles.domain.accounts import TERMS_VERSION, email_lookup_hash
from paroles.domain.entities import AppUser
from paroles.domain.enums import UserKind
from paroles.domain.ids import UserId, uuid7
from paroles.logging import configure_logging
from paroles.settings import Settings

from .conftest import PII_KEY

pytestmark = pytest.mark.integration

SITE = "http://localhost:3000"
AUTH_SECRET = "not-a-real-account-key"
EMAIL = "camille.temoin@example.org"
HANDLE = "camille-temoin"
LINK = re.compile(re.escape(SITE) + r"/connexion/lien#([A-Za-z0-9_-]{43})")

Api = Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]


@pytest.fixture
def mailer(recording_mailer: Any) -> Any:
    return recording_mailer()


@pytest.fixture
def api(migrated_url: str, app_url: str, mailer: Any) -> Api:
    """``api(**settings)`` opens a client of an app with accounts. It sends the Origin of the
    site, as the browser does on the site's own requests; ``client_address`` is where the
    requests come from."""

    @asynccontextmanager
    async def open_api(
        client_address: str = "127.0.0.1", **overrides: Any
    ) -> AsyncIterator[httpx.AsyncClient]:
        options: dict[str, Any] = {
            "env": "test",
            "database_url": migrated_url,
            "app_database_url": app_url,
            "fingerprint_salt": "not-a-real-salt",
            "pii_key": PII_KEY,
            "auth_secret": AUTH_SECRET,
            "api_cors_origins": [SITE],
            "public_site_url": SITE,
        }
        settings = Settings(_env_file=None, **(options | overrides))
        app = create_app(settings, mailer=mailer)
        transport = httpx.ASGITransport(app=app, client=(client_address, 50000))
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers={"Origin": SITE}
        ) as client:
            yield client
        await app.state.engine.dispose()

    return open_api


def sign_up(email: str = EMAIL, handle: str = HANDLE, **changes: Any) -> dict[str, Any]:
    return {"email": email, "handle": handle, "terms_version": TERMS_VERSION} | changes


def token_of(mail: Any) -> str:
    """The token of the link a mail carries."""
    found = LINK.search(mail.body)
    assert found is not None, "the mail carries no sign-in link"
    return found.group(1)


def sha256(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


async def links(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        return list(await session.execute(text("SELECT * FROM login_link ORDER BY created_at")))


async def humans(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        found = await session.execute(text("SELECT * FROM app_user WHERE kind = 'human'"))
        return list(found)


async def an_account(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    email: str = EMAIL,
    handle: str = HANDLE,
) -> AppUser:
    """An account made as the opening of its sign-up link makes it."""
    user = AppUser(
        id=UserId(uuid7()), kind=UserKind.HUMAN, handle=handle, created_at=datetime.now(UTC)
    )
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.users.add_with_address(
            user,
            email_hash=email_lookup_hash(email, key=AUTH_SECRET),
            email_encrypted=FernetCipher(PII_KEY).encrypt(email),
        )
        await uow.commit()
    return user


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
    ("limits", "window_s"),
    [
        ({"link_address_hourly_limit": 2}, 3600),
        ({"link_address_hourly_limit": 10, "link_address_daily_limit": 2}, 24 * 3600),
    ],
    ids=["hourly", "daily"],
)
async def test_link_requests_are_limited_per_address(
    api: Api, limits: dict[str, int], window_s: int
) -> None:
    # From three clients, and for the address written in two ways: one address.
    requests = [
        ("/v1/auth/login-link", {"email": EMAIL}),
        ("/v1/auth/sign-up", sign_up(email=EMAIL.upper())),
        ("/v1/auth/login-link", {"email": f" {EMAIL.upper()} "}),
    ]
    answers = []
    for number, (path, body) in enumerate(requests):
        async with api(client_address=f"192.0.2.{number + 1}", **limits) as client:
            answers.append(await client.post(path, json=body))

    assert [answer.status_code for answer in answers] == [202, 202, 429]
    assert window_s - 60 < int(answers[-1].headers["retry-after"]) <= window_s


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
