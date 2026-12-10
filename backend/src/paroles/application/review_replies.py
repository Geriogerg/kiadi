# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a moderator reads of the requests for a right of reply (roadmap S15)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from paroles.application.handle_reply import open_reply
from paroles.application.moderate_statement import moderator_account
from paroles.application.request_reply import AUDIT_TARGET
from paroles.application.review_reports import stored_address
from paroles.domain.ids import ReplyId
from paroles.domain.moderation import Reply, reply_is_late
from paroles.ports.crypto import PiiCipher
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


@dataclass(frozen=True, slots=True)
class ReplyRead:
    """A request as its moderator reads it: with the address of who asks in clear."""

    reply: Reply
    requester_email: str | None
    # The address is stored and the key of this server does not read it (the key changed):
    # the rest of the request is read all the same.
    email_unreadable: bool = False


class ReadReply:
    """Opens one request for a moderator: what was sent, and by whom. Every reading is
    recorded in the audit log, with who read and never what was read. Reading decides
    nothing: the request stays as it was."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], cipher: PiiCipher) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher

    async def run(self, reply_id: ReplyId, *, moderator_handle: str) -> ReplyRead:
        """The request with the identity of who asks.

        Raises:
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such request.
        """
        async with self._uow_factory() as uow:
            moderator = await moderator_account(uow, moderator_handle)
            reply = await open_reply(uow, reply_id)
            email, unreadable = stored_address(self._cipher, reply.requester_email_encrypted)
            await uow.audit.record(
                "reply.identity_read",
                actor_id=moderator.id,
                target_type=AUDIT_TARGET,
                target_id=reply.id,
            )
            await uow.commit()
        return ReplyRead(reply=reply, requester_email=email, email_unreadable=unreadable)
