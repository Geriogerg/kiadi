# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a moderator reads of the requests for a right of reply (roadmap S15)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from paroles.domain.moderation import Reply, reply_is_late
from paroles.ports.repositories import UnitOfWork


@dataclass(frozen=True, slots=True)
class WaitingReply:
    """A request to examine, and whether it waits for more than two days."""

    reply: Reply
    late: bool


class ReplyQueue:
    """The requests for a right of reply to examine. What was sent and who asks is for the
    reader of one request, not for a list: the caller shows neither."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def run(self) -> Sequence[WaitingReply]:
        """The requests neither published nor refused, oldest first, each with its flag."""
        now = self._clock()
        async with self._uow_factory() as uow:
            return [
                WaitingReply(reply=reply, late=reply_is_late(reply, now=now))
                for reply in await uow.replies.queue()
            ]
