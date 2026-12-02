# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seeding against an in-memory unit of work (the database path is an integration test)."""

from datetime import UTC, datetime
from typing import Any, Self

from paroles.application.seed import BOT_HANDLES, seed_bot_users
from paroles.domain.entities import AppUser
from paroles.domain.errors import ConflictError

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class FakeUsers:
    def __init__(self, store: dict[str, AppUser], fail_once: list[bool]) -> None:
        self._store = store
        self._fail_once = fail_once
        self.pending: dict[str, AppUser] = {}

    async def get_by_handle(self, handle: str) -> AppUser | None:
        return self._store.get(handle) or self.pending.get(handle)

    async def add(self, user: AppUser) -> AppUser:
        if self._fail_once and self._fail_once.pop():
            # Another process created the accounts between our check and our insert.
            self._store.update(dict.fromkeys(BOT_HANDLES, user))
            raise ConflictError("the write violates constraint uq_app_user_handle")
        self.pending[user.handle] = user
        return user


class FakeAudit:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def record(self, action: str, **fields: Any) -> None:
        self.events.append((action, fields))


class FakeUnitOfWork:
    def __init__(self, *, conflict_on_first_insert: bool = False) -> None:
        self.store: dict[str, AppUser] = {}
        self.committed_events: list[tuple[str, dict[str, Any]]] = []
        self._fail_once = [True] if conflict_on_first_insert else []

    async def __aenter__(self) -> Self:
        self.users = FakeUsers(self.store, self._fail_once)
        self.audit = FakeAudit()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        return None

    async def commit(self) -> None:
        self.store.update(self.users.pending)
        self.committed_events.extend(self.audit.events)


async def test_seed_creates_the_bots_once() -> None:
    uow = FakeUnitOfWork()

    first = await seed_bot_users(uow, now=lambda: NOW)  # type: ignore[arg-type]
    second = await seed_bot_users(uow, now=lambda: NOW)  # type: ignore[arg-type]

    assert first == list(BOT_HANDLES)
    assert second == []
    assert sorted(uow.store) == sorted(BOT_HANDLES)
    assert all(user.handle.startswith("bot:") for user in uow.store.values())
    assert [action for action, _ in uow.committed_events] == ["app_user.created"] * len(BOT_HANDLES)


async def test_seed_losing_a_race_starts_again_and_creates_nothing_twice() -> None:
    uow = FakeUnitOfWork(conflict_on_first_insert=True)

    created = await seed_bot_users(uow, now=lambda: NOW)  # type: ignore[arg-type]

    assert created == []
    assert sorted(uow.store) == sorted(BOT_HANDLES)
    assert uow.committed_events == []
