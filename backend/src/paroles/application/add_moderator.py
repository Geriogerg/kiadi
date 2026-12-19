# SPDX-License-Identifier: AGPL-3.0-or-later
"""The account of a moderator (roadmap S15, S25).

The maintainer adds a moderator from the command line: an administrator account with the role
of moderator, the only kind that takes a decision. Since S25 it has the address it signs in
with on the site, stored as a sign-up stores one (ADR-0032): encrypted, found by its keyed hash.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from paroles.application.moderate_statement import MODERATOR_ROLE, is_moderator
from paroles.domain.accounts import account_email, email_lookup_hash, retired_handle_fingerprint
from paroles.domain.entities import AppUser
from paroles.domain.enums import UserKind
from paroles.domain.errors import ConflictError
from paroles.domain.ids import UserId, uuid7
from paroles.ports.crypto import PiiCipher
from paroles.ports.repositories import UnitOfWork


@dataclass(frozen=True, slots=True)
class SealedAddress:
    """An address as an account stores it: the keyed hash it is found by, and the address
    encrypted. Never the address itself."""

    email_hash: str
    email_encrypted: bytes


def seal_address(email: str, *, cipher: PiiCipher, key: str) -> SealedAddress:
    """``email`` as an account stores it, ``key`` being the accounts' secret.

    Raises:
        InvariantViolationError: If it is not an address. The message never holds it.
    """
    address = account_email(email)
    return SealedAddress(email_lookup_hash(address, key=key), cipher.encrypt(address))


class ModeratorChange(StrEnum):
    CREATED = "created"
    ADDRESS_SET = "address_set"  # a moderator made without an address (S15) can now sign in
    UNCHANGED = "unchanged"


async def add_moderator(
    uow: UnitOfWork,
    handle: str,
    now: Callable[[], datetime],
    *,
    secret: str,
    address: SealedAddress | None = None,
) -> ModeratorChange:
    """Create the moderator account ``handle``, with the ``address`` it signs in with; give it
    the address if it was made without one; else change nothing. ``secret`` is the accounts'
    secret, the key of retired handles is drawn from (ADR-0034, 10).

    Raises:
        InvariantViolationError: If ``handle`` is not a handle an administrator may have.
        ConflictError: If the handle is taken by an account that is not a moderator, or was
            a deleted account's; if the address is another account's, or the moderator signs
            in with another one. The message never holds the address.
    """
    wanted = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.ADMIN,
        handle=handle,
        created_at=now(),
        roles=(MODERATOR_ROLE,),
    )
    async with uow:
        existing = await uow.users.get_by_handle(handle)
        if existing is not None:
            if not is_moderator(existing):
                raise ConflictError(f"{handle} already exists and is not a moderator account")
            return await _give_address(uow, existing, address)
        if await uow.retired_handles.is_retired(retired_handle_fingerprint(handle, secret=secret)):
            raise ConflictError(f"{handle} was the handle of a deleted account")
        if address is None:
            await uow.users.add(wanted)
        else:
            await _check_free(uow, address)
            await uow.users.add_with_address(
                wanted, email_hash=address.email_hash, email_encrypted=address.email_encrypted
            )
        await uow.audit.record(
            "app_user.created",
            target_type="app_user",
            target_id=wanted.id,
            # Never the handle (ADR-0032): the account's id names it, and a deletion forgets it.
            details={
                "kind": UserKind.ADMIN.value,
                "roles": [MODERATOR_ROLE],
                "origin": "add-moderator",
            },
        )
        await uow.commit()
    return ModeratorChange.CREATED


async def _give_address(
    uow: UnitOfWork, moderator: AppUser, address: SealedAddress | None
) -> ModeratorChange:
    if address is None:
        return ModeratorChange.UNCHANGED
    current = await uow.users.email_hash_of(moderator.id)
    if current == address.email_hash:
        return ModeratorChange.UNCHANGED
    if current is not None:
        raise ConflictError(f"{moderator.handle} already signs in with another address")
    await _check_free(uow, address)
    await uow.users.set_address(
        moderator.id, email_hash=address.email_hash, email_encrypted=address.email_encrypted
    )
    await uow.audit.record(
        "app_user.address_set",
        target_type="app_user",
        target_id=moderator.id,
        details={"origin": "add-moderator"},  # never the address
    )
    await uow.commit()
    return ModeratorChange.ADDRESS_SET


async def _check_free(uow: UnitOfWork, address: SealedAddress) -> None:
    if await uow.users.get_by_email_hash(address.email_hash) is not None:
        raise ConflictError("This address is another account's.")
