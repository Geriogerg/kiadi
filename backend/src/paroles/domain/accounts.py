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
from dataclasses import replace
from datetime import datetime

from paroles.domain.entities import AppUser
from paroles.domain.errors import InvariantViolationError
from paroles.domain.moderation import clean_email

# The version of the CGU a sign-up accepts: docs/legal/pages/cgu.md prints the same date
# ("Version du 16 décembre 2026"), and a test keeps them equal.
TERMS_VERSION = "2026-12-16"
# What a deleted account's handle becomes: the prefix, then 12 hexadecimal digits drawn at
# random (48 bits). The handle rule allows 31 characters: a whole identifier would not fit.
ANONYMOUS_HANDLE_PREFIX = "deleted-user-"
_ANONYMOUS_RANDOM_BYTES = 6
_HANDLE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,30}$")
# Words a person may not take: they would read as the site speaking.
RESERVED_HANDLES = frozenset({"admin", "moderation", "paroles"})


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
