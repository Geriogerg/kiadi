# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reference data every installation needs."""

from collections.abc import Callable
from datetime import datetime

from paroles.domain.entities import AppUser
from paroles.domain.enums import UserKind
from paroles.domain.errors import ConflictError
from paroles.domain.ids import UserId, uuid7
from paroles.ports.repositories import UnitOfWork

# Bulk imports are contributions made by these accounts (same pipeline as people).
REGISTRY_BOT_HANDLE = "bot:registry"
BOT_HANDLES = ("bot:vie-publique", "bot:an", "bot:podcast", REGISTRY_BOT_HANDLE)


async def seed_bot_users(uow: UnitOfWork, now: Callable[[], datetime]) -> list[str]:
    """Create the import bots that do not exist yet; return the handles created.

    Safe to run any number of times, including by two processes at once: the one that loses
    the race starts again and finds the accounts already there.
    """
    try:
        return await _seed_once(uow, now)
    except ConflictError:
        return await _seed_once(uow, now)


async def _seed_once(uow: UnitOfWork, now: Callable[[], datetime]) -> list[str]:
    created: list[str] = []
    async with uow:
        for handle in BOT_HANDLES:
            if await uow.users.get_by_handle(handle) is not None:
                continue
            bot = AppUser(id=UserId(uuid7()), kind=UserKind.BOT, handle=handle, created_at=now())
            await uow.users.add(bot)
            await uow.audit.record(
                "app_user.created",
                target_type="app_user",
                target_id=bot.id,
                details={"handle": handle, "kind": UserKind.BOT.value, "origin": "seed"},
            )
            created.append(handle)
        await uow.commit()
    return created
