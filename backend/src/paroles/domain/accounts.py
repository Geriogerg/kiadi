# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rules of a contributor's account (roadmap S19, ADR-0032).

An account is found by a keyed hash of its address, never by the address: the address itself
is stored encrypted, and a sign-in link only ever goes to the address stored. Account addresses
are plain ASCII, so that two different mailboxes never fold into one lookup form (``straße.de``
and ``strasse.de`` are two domains; the Kelvin sign casefolds to ``k``).
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass, replace
from datetime import datetime

from paroles.domain.entities import AppUser
from paroles.domain.enums import LinkPurpose, UserKind
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import LoginLinkId, SessionId, UserId
from paroles.domain.moderation import clean_email

# The version of the CGU a sign-up accepts, and an account accepts before it contributes (S24):
# docs/legal/pages/cgu.md prints the same date ("Version du 23 décembre 2026"), and a test keeps
# them equal.
TERMS_VERSION = "2026-12-23"
# What a deleted account's handle becomes: the prefix, then 12 hexadecimal digits drawn at
# random (48 bits). The handle rule allows 31 characters: a whole identifier would not fit.
ANONYMOUS_HANDLE_PREFIX = "deleted-user-"
_ANONYMOUS_RANDOM_BYTES = 6
_HANDLE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,30}$")
# Words a person may not take: they would read as the site speaking.
RESERVED_HANDLES = frozenset({"admin", "moderation", "paroles"})
# The role an administrator gives a person who uploads files of entries on the site (S37,
# ADR-0031, ADR-0037): `paroles admin add-importer`.
IMPORTER_ROLE = "importer"
_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


def account_email(email: str) -> str:
    """The address of an account as stored (encrypted): trimmed, as typed.

    Raises:
        InvariantViolationError: If it is not an address, or not plain ASCII. The message
            never holds it.
    """
    cleaned = clean_email(email)
    if cleaned is None:
        raise InvariantViolationError("The e-mail address is not valid.")
    if not cleaned.isascii():
        raise InvariantViolationError("An account address must be written in plain ASCII.")
    return cleaned


def lookup_form(email: str) -> str:
    """The form an address is found by: the account address with its letters A to Z lowered.

    Only ASCII letters change, and the address is ASCII: no two mailboxes share this form
    but for the case of their letters.
    """
    return account_email(email).lower()


def email_lookup_hash(email: str, *, key: str) -> str:
    """The keyed hash (HMAC-SHA256, hexadecimal) an account is found by: never the address."""
    return hmac.new(
        key.encode("utf-8"), lookup_form(email).encode("ascii"), hashlib.sha256
    ).hexdigest()


# The context of the key retired handles are kept under (ADR-0034, point 10): derived from the
# accounts' secret, never the key addresses are found by. A new secret must keep the former
# ones for this check, or a retired handle could be taken again.
_RETIRED_HANDLE_CONTEXT = b"paroles/retired-handle/v1"


def retired_handle_fingerprint(handle: str, *, secret: str) -> str:
    """What is kept of a deleted account's handle (HMAC-SHA256, hexadecimal): enough to refuse
    it to anyone else, never enough to read it back."""
    key = hmac.new(secret.encode("utf-8"), _RETIRED_HANDLE_CONTEXT, hashlib.sha256).digest()
    return hmac.new(key, handle.strip().lower().encode("utf-8"), hashlib.sha256).hexdigest()


def new_handle(handle: str) -> str:
    """The handle a person chooses at sign-up, trimmed and lowered.

    Raises:
        InvariantViolationError: If it breaks the handle rule, takes the prefix of deleted
            accounts or a reserved word. The message never holds it.
    """
    chosen = handle.strip().lower()
    if not _HANDLE.fullmatch(chosen):
        raise InvariantViolationError(
            "The handle must hold 2 to 31 characters among a-z, 0-9, '_' and '-', "
            "and start with a letter or a digit."
        )
    if chosen.startswith(ANONYMOUS_HANDLE_PREFIX) or chosen in RESERVED_HANDLES:
        raise InvariantViolationError("This handle is reserved.")
    return chosen


def new_anonymous_handle() -> str:
    """A handle for a deleted account: the prefix and 12 hexadecimal digits drawn at random."""
    return ANONYMOUS_HANDLE_PREFIX + secrets.token_hex(_ANONYMOUS_RANDOM_BYTES)


def anonymized(user: AppUser, *, handle: str, now: datetime) -> AppUser:
    """The account once deleted: a new handle, no public profile, the time of the deletion.

    Its kind and its roles stay: the past edits of a moderator stay signed "la modération"
    (ADR-0027, decision 3), and a deleted account is refused everywhere by ``deleted_at``.

    Raises:
        InvariantViolationError: If the account is already deleted.
    """
    if user.deleted_at is not None:
        raise InvariantViolationError("The account is already deleted.")
    return replace(user, handle=handle, public_profile=False, deleted_at=now)


def _require(condition: object, message: str) -> None:
    if not condition:
        raise InvariantViolationError(message)


def _require_aware(value: datetime | None, name: str) -> None:
    _require(value is None or value.utcoffset() is not None, f"{name} must be timezone-aware")


@dataclass(frozen=True, slots=True, kw_only=True)
class LoginLink:
    """A request for a link sent by mail, as stored: only the hash of its token, never the token.

    A sign-up carries the account to create (its encrypted address, its handle, the CGU it
    accepted) until it is used; then the account holds them, and the link forgets the address
    and the handle. A login names its account; a request for an address without an account is
    stored without a link (``user_id`` and ``token_hash`` empty), so that it counts in the limits
    the same way (ADR-0032).
    """

    id: LoginLinkId
    purpose: LinkPurpose
    email_hash: str
    created_at: datetime
    expires_at: datetime
    token_hash: str | None = None
    user_id: UserId | None = None
    email_encrypted: bytes | None = None
    handle: str | None = None
    terms_version: str | None = None
    client_fingerprint_hash: str | None = None
    used_at: datetime | None = None

    def __post_init__(self) -> None:
        _require(_SHA256_HEX.fullmatch(self.email_hash), "email_hash must be a SHA-256 digest")
        _require(
            self.token_hash is None or _SHA256_HEX.fullmatch(self.token_hash),
            "token_hash must be a SHA-256 digest",
        )
        for name in ("created_at", "expires_at", "used_at"):
            _require_aware(getattr(self, name), name)
        _require(self.expires_at > self.created_at, "a link expires after it is made")
        if self.purpose is LinkPurpose.SIGN_UP:
            _require(
                self.user_id is None and self.token_hash is not None and self.terms_version,
                "a sign-up carries a token and the CGU it accepts, and no account yet",
            )
            _require(
                self.used_at is not None
                or (self.email_encrypted is not None and self.handle is not None),
                "an unused sign-up carries the address and the handle of its account",
            )
        else:
            _require(
                (self.user_id is None) == (self.token_hash is None),
                "a login link names its account; a request without an account has no link",
            )
            _require(
                self.email_encrypted is None and self.handle is None and self.terms_version is None,
                "a login link carries no address, no handle and no CGU",
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class UserSession:
    """A signed-in browser: only the hash of the token its cookie holds is stored."""

    id: SessionId
    user_id: UserId
    token_hash: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None

    def __post_init__(self) -> None:
        _require(_SHA256_HEX.fullmatch(self.token_hash), "token_hash must be a SHA-256 digest")
        for name in ("created_at", "expires_at", "revoked_at"):
            _require_aware(getattr(self, name), name)
        _require(self.expires_at > self.created_at, "a session ends after it starts")


def is_importer(account: AppUser) -> bool:
    """Whether ``account`` may upload a batch of entries: a person's, not deleted, with the
    importer role. An administrator never contributes, nor does a bot (S37)."""
    return (
        account.kind is UserKind.HUMAN
        and account.deleted_at is None
        and IMPORTER_ROLE in account.roles
    )
