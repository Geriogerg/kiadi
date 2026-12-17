# SPDX-License-Identifier: AGPL-3.0-or-later
"""The account of a moderator (roadmap S15).

Accounts come with S19. Until then the maintainer adds a moderator from the command line: an
administrator account with the role of moderator, the only kind that takes a decision.
"""

from collections.abc import Callable
from datetime import datetime

from paroles.application.moderate_statement import MODERATOR_ROLE, is_moderator
from paroles.domain.accounts import retired_handle_fingerprint
from paroles.domain.entities import AppUser
from paroles.domain.enums import UserKind
from paroles.domain.errors import ConflictError
from paroles.domain.ids import UserId, uuid7
from paroles.ports.repositories import UnitOfWork


async def add_moderator(
    uow: UnitOfWork, handle: str, now: Callable[[], datetime], *, secret: str
) -> bool:
    """Create the moderator account ``handle``; False if it already exists as one. ``secret``
    is the accounts' secret, the key of retired handles is drawn from (ADR-0034, 10).

    Raises:
        InvariantViolationError: If ``handle`` is not a handle an administrator may have.
        ConflictError: If the handle is taken by an account that is not a moderator, or was
            a deleted account's.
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
            return False
        if await uow.retired_handles.is_retired(retired_handle_fingerprint(handle, secret=secret)):
            raise ConflictError(f"{handle} was the handle of a deleted account")
        await uow.users.add(wanted)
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
    return True
