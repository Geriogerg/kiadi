# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where accounts, their links and their sessions are kept (roadmap S19, migration 0029).

Run as the application role, like the API.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from paroles.domain.accounts import (
    LoginLink,
    UserSession,
    anonymized,
    email_lookup_hash,
    new_anonymous_handle,
)
from paroles.domain.entities import AppUser
from paroles.domain.enums import LinkPurpose, UserKind
from paroles.domain.ids import LoginLinkId, SessionId, UserId, uuid7

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
KEY = "a-test-key-not-a-secret"
ADDRESS = "lectrice.fictive@example.org"
HASHED = email_lookup_hash(ADDRESS, key=KEY)
FINGERPRINT = "f" * 64


def human(handle: str = "lectrice") -> AppUser:
    return AppUser(id=UserId(uuid7()), kind=UserKind.HUMAN, handle=handle, created_at=NOW)


def sign_up_link(token_hash: str = "a" * 64, **overrides: Any) -> LoginLink:
    values: dict[str, Any] = {
        "id": LoginLinkId(uuid7()),
        "purpose": LinkPurpose.SIGN_UP,
        "token_hash": token_hash,
        "email_hash": HASHED,
        "email_encrypted": b"sealed address",
        "handle": "lectrice",
        "terms_version": "2026-12-16",
        "client_fingerprint_hash": FINGERPRINT,
        "created_at": NOW,
        "expires_at": NOW + timedelta(minutes=15),
    }
    return LoginLink(**(values | overrides))


def login_link(user: AppUser | None, token_hash: str | None, **overrides: Any) -> LoginLink:
    values: dict[str, Any] = {
        "id": LoginLinkId(uuid7()),
        "purpose": LinkPurpose.LOGIN,
        "token_hash": token_hash,
        "user_id": None if user is None else user.id,
        "email_hash": HASHED,
        "client_fingerprint_hash": FINGERPRINT,
        "created_at": NOW,
        "expires_at": NOW + timedelta(minutes=15),
    }
    return LoginLink(**(values | overrides))


def session_of(user: AppUser, token_hash: str = "5" * 64, **overrides: Any) -> UserSession:
    values: dict[str, Any] = {
        "id": SessionId(uuid7()),
        "user_id": user.id,
        "token_hash": token_hash,
        "created_at": NOW,
        "expires_at": NOW + timedelta(days=30),
    }
    return UserSession(**(values | overrides))


async def add_account(uow_factory: Any, user: AppUser, email_hash: str = HASHED) -> None:
    async with uow_factory() as uow:
        await uow.users.add_with_address(user, email_hash=email_hash, email_encrypted=b"sealed")
        await uow.commit()


async def test_an_account_is_found_by_its_address_hash_until_it_is_anonymized(
    uow_factory: Any,
) -> None:
    user = human()
    await add_account(uow_factory, user)

    async with uow_factory() as uow:
        assert await uow.users.get_by_email_hash(HASHED) == user
        assert await uow.users.address_of(user.id) == b"sealed"
        assert await uow.users.get_by_email_hash("0" * 64) is None
        gone = anonymized(user, handle=new_anonymous_handle(), now=NOW)
        await uow.users.anonymize(gone)
        await uow.commit()

    async with uow_factory() as uow:
        assert await uow.users.get_by_email_hash(HASHED) is None
        assert await uow.users.address_of(user.id) is None
        assert await uow.users.get(user.id) == gone
    # The address is free again: it may make a new account.
    await add_account(uow_factory, human("lectrice-encore"))


async def test_a_login_link_is_used_once_and_never_after_it_expires(uow_factory: Any) -> None:
    link = sign_up_link()
    late = sign_up_link(token_hash="b" * 64)
    async with uow_factory() as uow:
        await uow.login_links.add(link)
        await uow.login_links.add(late)
        await uow.commit()

    async with uow_factory() as uow:
        assert await uow.login_links.use(link.token_hash, now=NOW + timedelta(minutes=1)) == link
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.login_links.use(link.token_hash, now=NOW + timedelta(minutes=2)) is None
        assert await uow.login_links.use(late.token_hash, now=late.expires_at) is None
        assert await uow.login_links.use("c" * 64, now=NOW) is None
        # A used sign-up keeps neither the address nor the handle: the account holds them.
        (spent,) = [found for found in await uow.login_links.of_address(HASHED) if found.used_at]
        assert (spent.email_encrypted, spent.handle) == (None, None)


async def test_two_requests_with_the_same_link_open_it_once(uow_factory: Any) -> None:
    link = sign_up_link()
    async with uow_factory() as uow:
        await uow.login_links.add(link)
        await uow.commit()

    first, second = uow_factory(), uow_factory()
    async with first, second:
        assert await first.login_links.use(link.token_hash, now=NOW) == link
        # The second waits for the first to end, then finds the link used.
        waiting = asyncio.create_task(second.login_links.use(link.token_hash, now=NOW))
        await asyncio.sleep(0.2)
        assert not waiting.done()
        await first.commit()
        assert await asyncio.wait_for(waiting, timeout=5) is None


async def test_a_session_counts_until_it_expires_is_revoked_or_its_account_is_deleted(
    uow_factory: Any,
) -> None:
    user, other = human(), human("lecteur")
    await add_account(uow_factory, user)
    await add_account(uow_factory, other, email_hash="1" * 64)
    kept = session_of(user)
    revoked = session_of(user, token_hash="7" * 64)
    of_other = session_of(other, token_hash="9" * 64)
    async with uow_factory() as uow:
        for session in (kept, revoked, of_other):
            await uow.sessions.add(session)
        await uow.sessions.revoke(revoked.id, at=NOW)
        await uow.commit()

    async with uow_factory() as uow:
        assert await uow.sessions.active(kept.token_hash, now=NOW) == (kept, user)
        assert await uow.sessions.active(kept.token_hash, now=kept.expires_at) is None
        assert await uow.sessions.active(revoked.token_hash, now=NOW) is None
        assert await uow.sessions.active("8" * 64, now=NOW) is None
        await uow.users.anonymize(anonymized(other, handle=new_anonymous_handle(), now=NOW))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.sessions.active(of_other.token_hash, now=NOW) is None


async def test_link_requests_are_counted_per_client_and_per_address(uow_factory: Any) -> None:
    user = human()
    await add_account(uow_factory, user)
    async with uow_factory() as uow:
        await uow.login_links.add(sign_up_link(created_at=NOW - timedelta(hours=2)))
        await uow.login_links.add(login_link(user, "d" * 64))
        # A request for an address without an account: no link, but it counts the same.
        await uow.login_links.add(login_link(None, None, email_hash="2" * 64))
        await uow.commit()

    async with uow_factory() as uow:
        await uow.link_clients.lock_client(FINGERPRINT)
        await uow.link_addresses.lock_client(HASHED)
        assert await uow.link_clients.recent(FINGERPRINT, since=NOW - timedelta(hours=1)) == (
            2,
            NOW,
        )
        assert await uow.link_addresses.recent(HASHED, since=NOW - timedelta(days=1)) == (
            2,
            NOW - timedelta(hours=2),
        )
        assert await uow.link_addresses.recent("2" * 64, since=NOW) == (1, NOW)


async def test_erasing_an_account_deletes_its_links_and_its_sessions(uow_factory: Any) -> None:
    user, other = human(), human("lecteur")
    await add_account(uow_factory, user)
    await add_account(uow_factory, other, email_hash="1" * 64)
    theirs = login_link(other, "e" * 64, email_hash="1" * 64)
    async with uow_factory() as uow:
        await uow.login_links.add(login_link(user, "d" * 64))
        await uow.login_links.add(sign_up_link())  # a sign-up again with the same address
        await uow.login_links.add(theirs)
        await uow.sessions.add(session_of(user))
        await uow.sessions.add(session_of(other, token_hash="9" * 64))
        await uow.commit()

    async with uow_factory() as uow:
        await uow.login_links.erase(user_id=user.id, email_hash=HASHED)
        await uow.sessions.erase(user.id)
        await uow.commit()

    async with uow_factory() as uow:
        assert await uow.login_links.of_address(HASHED) == []
        assert await uow.login_links.of_address("1" * 64) == [theirs]
        assert await uow.sessions.of_user(user.id) == []
        assert len(await uow.sessions.of_user(other.id)) == 1


async def test_the_terms_an_account_accepted_are_kept_once_per_version(uow_factory: Any) -> None:
    user = human()
    await add_account(uow_factory, user)

    async with uow_factory() as uow:
        await uow.terms.accept(user.id, "2026-12-16", at=NOW)
        await uow.terms.accept(user.id, "2026-12-16", at=NOW + timedelta(days=1))
        await uow.commit()

    async with uow_factory() as uow:
        assert await uow.terms.of_user(user.id) == [("2026-12-16", NOW)]
