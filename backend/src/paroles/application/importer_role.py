# SPDX-License-Identifier: AGPL-3.0-or-later
"""The importer's role (roadmap S37, ADR-0037).

The maintainer gives it to a person's account from the command line, and takes it back: an
account with it uploads files of entries on the site, each accepted or refused as a whole by a
moderator (ADR-0031, route B). An administrator never contributes, and a bot imports by the
command line: neither takes it. The audit names the role, never the handle (ADR-0032).
"""

from enum import StrEnum

from paroles.domain.accounts import IMPORTER_ROLE
from paroles.domain.entities import AppUser
from paroles.domain.enums import UserKind
from paroles.domain.errors import ConflictError, NotFoundError
from paroles.ports.repositories import UnitOfWork


class RoleChange(StrEnum):
    GRANTED = "granted"
    REVOKED = "revoked"
    UNCHANGED = "unchanged"


async def grant_importer(uow: UnitOfWork, handle: str) -> RoleChange:
    """Give the importer's role to the person's account ``handle``; nothing if it has it.

    Raises:
        NotFoundError: If no account has this handle.
        ConflictError: If it is not a person's account, or was deleted.
    """
    return await _change(uow, handle, grant=True)


async def revoke_importer(uow: UnitOfWork, handle: str) -> RoleChange:
    """Take the importer's role back from ``handle``; nothing if it does not have it. Its
    batches stay as they are.

    Raises:
        NotFoundError: If no account has this handle.
        ConflictError: If it is not a person's account, or was deleted.
    """
    return await _change(uow, handle, grant=False)


async def _change(uow: UnitOfWork, handle: str, *, grant: bool) -> RoleChange:
    async with uow:
        found = await uow.users.get_by_handle(handle)
        # Locked: a deletion of the account and this change are made one after the other.
        account = _checked(None if found is None else await uow.users.lock(found.id))
        if (IMPORTER_ROLE in account.roles) == grant:
            return RoleChange.UNCHANGED
        roles = (
            (*account.roles, IMPORTER_ROLE)
            if grant
            else tuple(role for role in account.roles if role != IMPORTER_ROLE)
        )
        await uow.users.set_roles(account.id, roles)
        await uow.audit.record(
            "account.role_granted" if grant else "account.role_revoked",
            target_type="app_user",
            target_id=account.id,
            details={"role": IMPORTER_ROLE},
        )
        await uow.commit()
    return RoleChange.GRANTED if grant else RoleChange.REVOKED


def _checked(account: AppUser | None) -> AppUser:
    # The messages never hold the handle (ADR-0032): the command prints what it was given.
    if account is None:
        raise NotFoundError("no account has this handle")
    if account.kind is not UserKind.HUMAN:
        raise ConflictError("only a person's account takes the importer's role")
    if account.deleted_at is not None:
        raise ConflictError("this account was deleted")
    return account
