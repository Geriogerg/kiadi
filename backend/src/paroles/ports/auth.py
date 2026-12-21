# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the API asks of accounts (roadmap S19, ADR-0032): sign-up and sign-in by a link sent
by mail. ``paroles.application.accounts`` implements it."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from paroles.domain.accounts import LoginLink, UserSession
from paroles.domain.appeal import Appeal
from paroles.domain.entities import AppUser, Contribution
from paroles.domain.enums import LinkPurpose
from paroles.domain.ids import LoginLinkId, SessionId
from paroles.domain.moderation import ModerationAction
from paroles.domain.public_checks import PublicCheck
from paroles.ports.repositories import AuditEntry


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


@dataclass(frozen=True, slots=True)
class AccountView:
    """What the page of an account shows: the account, its address, the last CGU accepted."""

    user: AppUser
    email: str | None
    terms_version: str | None


@dataclass(frozen=True, slots=True)
class ExportedContribution:
    """A contribution of the account, as its export holds it (S24): what it proposed, as it
    was kept, where it stands, and the checks of its last decision as its contributor reads
    them."""

    contribution: Contribution
    checks: Sequence[PublicCheck]


@dataclass(frozen=True, slots=True)
class AccountExport:
    """All an account holds (RGPD art. 15 and 20). The API chooses what of each it writes:
    never a token, nor a hash."""

    user: AppUser
    email: str | None
    terms: Sequence[tuple[str, datetime]]
    sessions: Sequence[UserSession]
    links: Sequence[LoginLink]
    events: Sequence[AuditEntry]
    contributions: Sequence[ExportedContribution] = ()
    # S25c: the decisions taken on its contributions and the statements they published, oldest
    # first (the API writes their facts only if they were written for it, never who took them),
    # and the appeals it sent.
    decisions: Sequence[ModerationAction] = ()
    appeals: Sequence[Appeal] = ()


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

    async def account(self, user: AppUser) -> AccountView:
        """The account as its page shows it, its address read back."""
        ...

    async def set_public_profile(self, user: AppUser, *, public: bool) -> None:
        """Show or hide the account's public profile (S25): the page of its handle and its
        published contributions. Its contributions stay public, signed by its handle.

        Raises:
            NotAContributorError: If the account is not a person's (it has no profile).
            AccountGoneError: If it was deleted meanwhile.
        """
        ...

    async def accept_terms(self, user: AppUser, *, version: str) -> None:
        """Record that the account accepts the current CGU; once is enough.

        Raises:
            StaleTermsError: If ``version`` is not the current version of the CGU.
            AccountGoneError: If the account was deleted meanwhile.
            NotAContributorError: If the account is not a person's (S25).
        """
        ...

    async def export(self, user: AppUser) -> AccountExport:
        """All the account holds; recorded in the audit as the account's own action."""
        ...

    async def delete(self, user: AppUser, *, handle_typed: str) -> None:
        """Delete the account (an anonymization), once its handle was typed again.

        Raises:
            InvariantViolationError: If the handle typed is not the account's.
        """
        ...
