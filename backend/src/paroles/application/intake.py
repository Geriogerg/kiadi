# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the forms of the site share (roadmap S15): a notice and a request for a right of reply
are both recorded for a client counted by the keyed hash of its address, and answered with a
receipt."""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from paroles.domain.errors import RateLimitedError
from paroles.ports.moderation import ClientLog


@dataclass(frozen=True, slots=True)
class Receipt:
    """What the sender of a form gets back: the reference of what was recorded, and whether
    its acknowledgment left for the address given."""

    reference: str
    acknowledged: bool


class ClientLimit:
    """At most ``limit`` in ``window_s`` seconds for one client, each form counted apart."""

    def __init__(self, limit: int, window_s: int) -> None:
        self._limit = limit
        self._window = timedelta(seconds=window_s)

    def since(self, now: datetime) -> datetime:
        """Where the window that ends ``now`` starts."""
        return now - self._window

    def check(self, count: int, oldest: datetime | None, *, now: datetime) -> None:
        """Refuse one more if ``count`` already sent in the window reach the limit.

        Raises:
            RateLimitedError: With the time until the oldest of the window leaves it.
        """
        if count < self._limit:
            return
        free_at = (oldest or now) + self._window  # the oldest of the window leaves it first
        raise RateLimitedError(_wait_s(free_at - now, self._window))

    async def reached(self, log: ClientLog, fingerprint: str, *, now: datetime) -> bool:
        """Whether the client already sent ``limit`` in the window, counted under its lock (held
        until the transaction of ``log`` ends): for a limit the answer must not show."""
        await log.lock_client(fingerprint)
        count, _ = await log.recent(fingerprint, since=self.since(now))
        return count >= self._limit

    async def enforce(self, log: ClientLog, fingerprint: str, *, now: datetime) -> None:
        """Count what the client already sent, under its lock: two at once cannot both pass
        the limit. The lock is held until the transaction of ``log`` ends.

        Raises:
            RateLimitedError: If the client already sent ``limit`` in the window.
        """
        await log.lock_client(fingerprint)
        count, oldest = await log.recent(fingerprint, since=self.since(now))
        self.check(count, oldest, now=now)


def _wait_s(left: timedelta, window: timedelta) -> int:
    """The seconds to wait, at least one and never more than the window: the rows are stamped by
    the database's clock, which may run a moment ahead of the application's."""
    return max(1, min(math.ceil(left.total_seconds()), math.ceil(window.total_seconds())))
