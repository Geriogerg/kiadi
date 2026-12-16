# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the API asks of accounts (roadmap S19, ADR-0032): sign-up and sign-in by a link sent
by mail. ``paroles.application.accounts`` implements it."""

from dataclasses import dataclass, field
from typing import Protocol

from paroles.domain.enums import LinkPurpose
from paroles.domain.ids import LoginLinkId


@dataclass(frozen=True, slots=True)
class PendingMail:
    """The mail of a link, to send after the answer (``AuthService.deliver``): the answer must
    not wait for it, nor tell by its time whether an address has an account. It holds the
    address as stored (encrypted) and the token: neither is ever printed."""

    link_id: LoginLinkId
    purpose: LinkPurpose
    address_encrypted: bytes = field(repr=False)
    token: str = field(repr=False)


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
