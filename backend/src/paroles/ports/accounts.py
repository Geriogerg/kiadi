# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the links sent by mail, the sessions and the accepted CGU of accounts are kept
(roadmap S19, ADR-0032)."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from paroles.domain.accounts import LoginLink, UserSession
from paroles.domain.entities import AppUser
from paroles.domain.ids import LoginLinkId, SessionId, UserId
from paroles.ports.moderation import AddressStore


class LoginLinkRepository(AddressStore, Protocol):
    """The links asked for. A sign-up holds its encrypted address until it is opened: the
    change of the key rewrites it (``AddressStore``)."""

    async def add(self, link: LoginLink) -> None: ...

    async def use(self, token_hash: str, *, now: datetime) -> LoginLink | None:
        """The link of this token as it was, if it was neither used nor expired at ``now``; it
        is used from then on, and a sign-up forgets its address and its handle. Two requests
        with the same token open it once: the second waits for the first, then finds it used."""
        ...

    async def of_address(self, email_hash: str) -> Sequence[LoginLink]:
        """The links asked for this address, oldest first."""
        ...

    async def of_user(self, user_id: UserId) -> Sequence[LoginLink]:
        """The links of this account, oldest first."""
        ...

    async def exists(self, link_id: LoginLinkId) -> bool:
        """Whether this link is still stored (a deletion of its account erases it)."""
        ...

    async def erase(self, *, user_id: UserId, email_hash: str | None) -> None:
        """Delete the links of an account and those asked for its address, if it has one (its
        deletion)."""
        ...


class SessionRepository(Protocol):
    async def add(self, session: UserSession) -> None: ...

    async def active(self, token_hash: str, *, now: datetime) -> tuple[UserSession, AppUser] | None:
        """The session of this token and its account, if it is neither revoked nor expired at
        ``now`` and its account is not deleted."""
        ...

    async def revoke(self, session_id: SessionId, *, at: datetime) -> None: ...

    async def of_user(self, user_id: UserId) -> Sequence[UserSession]:
        """The sessions of this account, oldest first."""
        ...

    async def erase(self, user_id: UserId) -> None:
        """Delete the sessions of an account (its deletion)."""
        ...


class RetiredHandleRepository(Protocol):
    """The handles of deleted accounts, as keyed fingerprints (S21, ADR-0034 point 10)."""

    async def retire(self, fingerprint: str) -> None:
        """Keep this fingerprint for good; once is enough."""
        ...

    async def is_retired(self, fingerprint: str) -> bool:
        """Whether a deleted account had the handle of this fingerprint."""
        ...


class TermsRepository(Protocol):
    async def accept(self, user_id: UserId, version: str, *, at: datetime) -> None:
        """Record that the account accepted this version of the CGU; once per version."""
        ...

    async def of_user(self, user_id: UserId) -> Sequence[tuple[str, datetime]]:
        """The versions of the CGU this account accepted, with when, oldest first."""
        ...
