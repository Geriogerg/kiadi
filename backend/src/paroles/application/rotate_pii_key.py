# SPDX-License-Identifier: AGPL-3.0-or-later
"""The change of the key that encrypts e-mail addresses (roadmap S16, follow-up of S15;
the addresses of accounts since S19).

The server is given a new key and keeps the former ones to read; this rewrites every address a
former key wrote under the new one, in one transaction. After it, the former keys can be
forgotten. An address no key of the server reads is left as it is and counted.
"""

from collections.abc import Callable
from dataclasses import dataclass

from paroles.domain.errors import PiiCipherError
from paroles.ports.crypto import PiiCipher
from paroles.ports.moderation import AddressStore
from paroles.ports.repositories import UnitOfWork

# The audit event of a rotation: counts only.
KEY_ROTATED = "pii_key_rotated"


@dataclass(frozen=True, slots=True)
class KeyRotation:
    """Addresses rewritten under the current key (or to rewrite, for a dry run), those under
    it already, and those no key of the server reads."""

    rewritten: int = 0
    current: int = 0
    unreadable: int = 0

    def __add__(self, other: "KeyRotation") -> "KeyRotation":
        return KeyRotation(
            self.rewritten + other.rewritten,
            self.current + other.current,
            self.unreadable + other.unreadable,
        )


class RotatePiiKey:
    def __init__(self, uow_factory: Callable[[], UnitOfWork], cipher: PiiCipher) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher

    async def run(self, *, dry_run: bool = False) -> KeyRotation:
        """Rewrite the addresses of the notices, of the requests for a right of reply, of the
        accounts and of the sign-ups waiting for their link. ``dry_run`` counts and changes
        nothing."""
        async with self._uow_factory() as uow:
            done = await self._rotate(uow.reports, write=not dry_run)
            done += await self._rotate(uow.replies, write=not dry_run)
            # The links before the accounts, each in the order of their ids: the order every
            # path of the accounts takes (ADR-0032), or a deletion meanwhile and this would
            # wait for each other.
            done += await self._rotate(uow.login_links, write=not dry_run)
            done += await self._rotate(uow.users, write=not dry_run)
            if dry_run or not done.rewritten:
                return done  # nothing was changed: nothing to record
            await uow.audit.record(
                KEY_ROTATED,
                details={
                    "rewritten": done.rewritten,
                    "current": done.current,
                    "unreadable": done.unreadable,
                },
            )
            await uow.commit()
        return done

    async def _rotate(self, store: AddressStore, *, write: bool) -> KeyRotation:
        rewritten = current = unreadable = 0
        # A dry run holds no row: a decision in progress is not made to wait for a count.
        for row_id, stored in await store.encrypted_addresses(lock=write):
            try:
                rotated = self._cipher.rotated(stored)
            except PiiCipherError:
                unreadable += 1
                continue
            if rotated is None:
                current += 1
                continue
            rewritten += 1
            if write:
                await store.set_encrypted_address(row_id, rotated)
        return KeyRotation(rewritten, current, unreadable)
