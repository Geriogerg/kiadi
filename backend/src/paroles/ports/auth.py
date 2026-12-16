# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the API asks of accounts (roadmap S19, ADR-0032): sign-up and sign-in by a link sent
by mail. ``paroles.application.accounts`` implements it."""

from dataclasses import dataclass, field
from typing import Protocol

from paroles.domain.entities import AppUser
from paroles.domain.enums import LinkPurpose
from paroles.domain.ids import LoginLinkId, SessionId


@dataclass(frozen=True, slots=True)
class PendingMail:
    """The mail of a link, to send after the answer (``AuthService.deliver``): the answer must
    not wait for it, nor tell by its time whether an address has an account. It holds the
    address as stored (encrypted) and the token: neither is ever printed."""

    link_id: LoginLinkId
    purpose: LinkPurpose
    address_encrypted: bytes = field(repr=False)
    token: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class OpenedSession:
    """A session just opened: the token its cookie holds (only its hash is stored) and its
    account."""

    token: str = field(repr=False)
    user: AppUser


@dataclass(frozen=True, slots=True)
class SignedIn:
    """The account of a session, and the session."""

    user: AppUser
    session_id: SessionId


class AuthService(Protocol):
    @property
    def link_ttl_s(self) -> int:
        """How long a link sent by mail stays valid, in seconds."""
        ...

    async def request_sign_up(
        self, *, email: str, handle: str, terms_version: str, fingerprint: str
    ) -> PendingMail | None:
        """Keep a sign-up until its link is opened, and say what mail to send: the link that
        creates the account, or a sign-in link to the owner if the address has an account.

        ``fingerprint`` is the keyed hash of the client's address: the limits count by it.

        Raises:
            InvariantViolationError: If the address or the handle breaks a rule. The message
                never holds them.
            StaleTermsError: If ``terms_version`` is not the current version of the CGU.
            HandleTakenError: If an account has the handle.
            RateLimitedError: If the client or the address asked for too many links.
        """
        ...

    async def request_login_link(self, *, email: str, fingerprint: str) -> PendingMail | None:
        """Keep the request, and say what mail to send: a sign-in link to the address the
        account stored; None for an address without an account.

        Raises:
            InvariantViolationError: If the address breaks a rule.
            RateLimitedError: If the client or the address asked for too many links.
        """
        ...

    async def deliver(self, mail: PendingMail) -> None:
        """Send the mail of a link. A failure is logged by the link, never by the address."""
        ...

    async def open_session(self, token: str) -> OpenedSession:
        """Use the link of ``token`` and open a session for its account; a sign-up link
        creates the account first, with the address and the CGU it kept.

        Raises:
            LinkUnusableError: If the link is unknown, used or expired, names an account that
                is gone, or (a sign-up) its address got an account since.
            HandleTakenError: If a sign-up's handle was taken since.
        """
        ...

    async def signed_in(self, session_token: str) -> SignedIn | None:
        """The account of the session of this token, if it is neither revoked nor expired and
        the account is not deleted."""
        ...

    async def close_session(self, session_token: str) -> None:
        """Revoke the session of this token, if it is active."""
        ...
