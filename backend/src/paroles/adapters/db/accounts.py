# SPDX-License-Identifier: AGPL-3.0-or-later
"""The links sent by mail, the sessions and the CGU accepted by accounts (roadmap S19,
migration 0029)."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from paroles.adapters.db import mappers
from paroles.adapters.db.models import (
    AppUserRow,
    LoginLinkRow,
    RetiredHandleRow,
    TermsAcceptanceRow,
    UserSessionRow,
)
from paroles.adapters.db.moderation import _SqlClientLog
from paroles.domain.accounts import LoginLink, UserSession
from paroles.domain.entities import AppUser
from paroles.domain.ids import LoginLinkId, SessionId, UserId


def _link(row: LoginLinkRow) -> LoginLink:
    return LoginLink(
        id=LoginLinkId(row.id),
        purpose=row.purpose,
        token_hash=row.token_hash,
        user_id=None if row.user_id is None else UserId(row.user_id),
        email_hash=row.email_hash,
        email_encrypted=None if row.email_encrypted is None else bytes(row.email_encrypted),
        handle=row.handle,
        terms_version=row.terms_version,
        client_fingerprint_hash=row.client_fingerprint_hash,
        created_at=row.created_at,
        expires_at=row.expires_at,
        used_at=row.used_at,
    )


def _session(row: UserSessionRow) -> UserSession:
    return UserSession(
        id=SessionId(row.id),
        user_id=UserId(row.user_id),
        token_hash=row.token_hash,
        created_at=row.created_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
    )


class SqlLoginLinkRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        # The change of the key reads and rewrites the addresses of waiting sign-ups as it
        # does those of the forms.
        self._addresses = SqlLinkClientLog(session)

    async def encrypted_addresses(self, *, lock: bool) -> Sequence[tuple[UUID, bytes]]:
        return await self._addresses.encrypted_addresses(lock=lock)

    async def set_encrypted_address(self, row_id: UUID, stored: bytes) -> None:
        await self._addresses.set_encrypted_address(row_id, stored)

    async def add(self, link: LoginLink) -> None:
        self._session.add(
            LoginLinkRow(
                id=link.id,
                purpose=link.purpose,
                token_hash=link.token_hash,
                user_id=link.user_id,
                email_hash=link.email_hash,
                email_encrypted=link.email_encrypted,
                handle=link.handle,
                terms_version=link.terms_version,
                client_fingerprint_hash=link.client_fingerprint_hash,
                created_at=link.created_at,
                expires_at=link.expires_at,
                used_at=link.used_at,
            )
        )
        await self._session.flush()

    async def use(self, token_hash: str, *, now: datetime) -> LoginLink | None:
        # The row stays locked until the transaction ends: a second request with the same
        # token waits, then reads the row again and finds it used (READ COMMITTED).
        row = await self._session.scalar(
            select(LoginLinkRow)
            .where(
                LoginLinkRow.token_hash == token_hash,
                LoginLinkRow.used_at.is_(None),
                LoginLinkRow.expires_at > now,
            )
            .with_for_update()
        )
        if row is None:
            return None
        link = _link(row)
        await self._session.execute(
            update(LoginLinkRow)
            .where(LoginLinkRow.id == row.id)
            .values(used_at=now, email_encrypted=None, handle=None)
        )
        await self._session.flush()
        return link

    async def of_address(self, email_hash: str) -> Sequence[LoginLink]:
        rows = await self._session.scalars(
            select(LoginLinkRow)
            .where(LoginLinkRow.email_hash == email_hash)
            .order_by(LoginLinkRow.created_at, LoginLinkRow.id)
            .execution_options(populate_existing=True)
        )
        return [_link(row) for row in rows]

    async def of_user(self, user_id: UserId) -> Sequence[LoginLink]:
        rows = await self._session.scalars(
            select(LoginLinkRow)
            .where(LoginLinkRow.user_id == user_id)
            .order_by(LoginLinkRow.created_at, LoginLinkRow.id)
        )
        return [_link(row) for row in rows]

    async def exists(self, link_id: LoginLinkId) -> bool:
        found = await self._session.scalar(
            select(LoginLinkRow.id).where(LoginLinkRow.id == link_id)
        )
        return found is not None

    async def erase(self, *, user_id: UserId, email_hash: str | None) -> None:
        mine = LoginLinkRow.user_id == user_id
        named = mine if email_hash is None else or_(mine, LoginLinkRow.email_hash == email_hash)
        # Locked in the order of their ids first, as every statement that locks several links
        # (a key rotation, the purge): a DELETE alone takes them in the order of the table.
        found = await self._session.execute(
            select(LoginLinkRow.id).where(named).order_by(LoginLinkRow.id).with_for_update()
        )
        ids = list(found.scalars())
        if ids:
            await self._session.execute(delete(LoginLinkRow).where(LoginLinkRow.id.in_(ids)))


class SqlLinkClientLog(_SqlClientLog):
    """The links a client asked for, counted by its keyed hash."""

    _client = (LoginLinkRow.client_fingerprint_hash, LoginLinkRow.created_at)
    _lock_seed = 3
    _address = (LoginLinkRow.id, LoginLinkRow.email_encrypted)


class SqlLinkAddressLog(_SqlClientLog):
    """The links asked for an address, counted by the keyed hash of the address."""

    _client = (LoginLinkRow.email_hash, LoginLinkRow.created_at)
    _lock_seed = 4
    _address = (LoginLinkRow.id, LoginLinkRow.email_encrypted)


class SqlSessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, session: UserSession) -> None:
        self._session.add(
            UserSessionRow(
                id=session.id,
                user_id=session.user_id,
                token_hash=session.token_hash,
                created_at=session.created_at,
                expires_at=session.expires_at,
                revoked_at=session.revoked_at,
            )
        )
        await self._session.flush()

    async def active(self, token_hash: str, *, now: datetime) -> tuple[UserSession, AppUser] | None:
        found = (
            await self._session.execute(
                select(UserSessionRow, AppUserRow)
                .join(AppUserRow, AppUserRow.id == UserSessionRow.user_id)
                .where(
                    UserSessionRow.token_hash == token_hash,
                    UserSessionRow.revoked_at.is_(None),
                    UserSessionRow.expires_at > now,
                    AppUserRow.deleted_at.is_(None),
                )
                .execution_options(populate_existing=True)
            )
        ).one_or_none()
        if found is None:
            return None
        session, user = found
        return _session(session), mappers.app_user_to_domain(user)

    async def revoke(self, session_id: SessionId, *, at: datetime) -> None:
        await self._session.execute(
            update(UserSessionRow)
            .where(UserSessionRow.id == session_id, UserSessionRow.revoked_at.is_(None))
            .values(revoked_at=at)
        )

    async def of_user(self, user_id: UserId) -> Sequence[UserSession]:
        rows = await self._session.scalars(
            select(UserSessionRow)
            .where(UserSessionRow.user_id == user_id)
            .order_by(UserSessionRow.created_at, UserSessionRow.id)
        )
        return [_session(row) for row in rows]

    async def erase(self, user_id: UserId) -> None:
        # Locked in the order of their ids first, as the purge does (migration 0032).
        found = await self._session.execute(
            select(UserSessionRow.id)
            .where(UserSessionRow.user_id == user_id)
            .order_by(UserSessionRow.id)
            .with_for_update()
        )
        ids = list(found.scalars())
        if ids:
            await self._session.execute(delete(UserSessionRow).where(UserSessionRow.id.in_(ids)))


class SqlRetiredHandleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def retire(self, fingerprint: str) -> None:
        await self._session.execute(
            insert(RetiredHandleRow).values(fingerprint=fingerprint).on_conflict_do_nothing()
        )

    async def is_retired(self, fingerprint: str) -> bool:
        found = await self._session.scalar(
            select(RetiredHandleRow.fingerprint).where(RetiredHandleRow.fingerprint == fingerprint)
        )
        return found is not None


class SqlTermsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def accept(self, user_id: UserId, version: str, *, at: datetime) -> None:
        await self._session.execute(
            insert(TermsAcceptanceRow)
            .values(user_id=user_id, version=version, accepted_at=at)
            .on_conflict_do_nothing(index_elements=["user_id", "version"])
        )

    async def of_user(self, user_id: UserId) -> Sequence[tuple[str, datetime]]:
        rows = await self._session.execute(
            select(TermsAcceptanceRow.version, TermsAcceptanceRow.accepted_at)
            .where(TermsAcceptanceRow.user_id == user_id)
            .order_by(TermsAcceptanceRow.accepted_at, TermsAcceptanceRow.id)
        )
        return [(version, accepted_at) for version, accepted_at in rows]
