# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reference data every installation needs."""

from collections.abc import Callable
from datetime import datetime
from enum import StrEnum

from paroles.domain.entities import AppUser
from paroles.domain.enums import UserKind
from paroles.domain.errors import ConflictError
from paroles.domain.ids import UserId, uuid7
from paroles.ports.repositories import UnitOfWork

# Bulk imports are contributions made by these accounts (same pipeline as people).
REGISTRY_BOT_HANDLE = "bot:registry"
BOT_HANDLES = ("bot:vie-publique", "bot:an", "bot:podcast", REGISTRY_BOT_HANDLE)


class BotChange(StrEnum):
    CREATED = "created"
    UNCHANGED = "unchanged"


async def add_bot(uow: UnitOfWork, handle: str, now: Callable[[], datetime]) -> BotChange:
    """Create the import bot ``handle`` (``bot:<source>``) of a new source, if it is missing.

    Route A of ADR-0031 (S37b): an adapter proposed by a pull request is run by the maintainer,
    who imports its entries under its own bot. A handle without the ``bot:`` prefix, or not
    a-z, 0-9, '_' and '-' after it, is refused. Safe to run again.
    """
    try:
        return await _add_bot_once(uow, handle, now)
    except ConflictError:  # another process created it in the meantime
        return await _add_bot_once(uow, handle, now)


async def _add_bot_once(uow: UnitOfWork, handle: str, now: Callable[[], datetime]) -> BotChange:
    bot = AppUser(id=UserId(uuid7()), kind=UserKind.BOT, handle=handle, created_at=now())
    async with uow:
        existing = await uow.users.get_by_handle(handle)
        if existing is not None:
            return BotChange.UNCHANGED  # the prefix is a bot's alone: it is one
        await _create(uow, bot, origin="admin")
        await uow.commit()
    return BotChange.CREATED


async def _create(uow: UnitOfWork, bot: AppUser, *, origin: str) -> None:
    await uow.users.add(bot)
    await uow.audit.record(
        "app_user.created",
        target_type="app_user",
        target_id=bot.id,
        details={"handle": bot.handle, "kind": UserKind.BOT.value, "origin": origin},
    )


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
            await _create(uow, bot, origin="seed")
            created.append(handle)
        await uow.commit()
    return created
