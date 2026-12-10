# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator handles a request for a right of reply (roadmap S15).

Three steps, each one transaction, each recorded in the audit log with who took it: the
moderator makes sure of who asks (``verify``, with the means of the check), then publishes
the reply next to its statement (``publish``), or refuses it with a reason (``refuse``).
Publishing needs the check, and a statement that is public. The words of the moderator (the
means, the reason) are kept with the request, never in the audit log, never public.

A reply is never a statement nor a passage: it is never searched, never classified.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from paroles.application.moderate_statement import moderator_account
from paroles.application.request_reply import AUDIT_TARGET
from paroles.domain.entities import AppUser
from paroles.domain.enums import Visibility
from paroles.domain.errors import ConflictError, NotFoundError
from paroles.domain.ids import ReplyId
from paroles.domain.moderation import (
    IdentityCheck,
    Reply,
    ReplyEvent,
    clean_means,
    clean_refusal_reason,
    reply_transition,
)
from paroles.ports.repositories import UnitOfWork


async def open_reply(uow: UnitOfWork, reply_id: ReplyId) -> Reply:
    """The request, locked until the transaction ends.

    Raises:
        NotFoundError: If there is no such request.
    """
    reply = await uow.replies.lock(reply_id)
    if reply is None:
        raise NotFoundError(f"no request for a right of reply {reply_id}")
    return reply


async def _readable_statement(uow: UnitOfWork, reply: Reply) -> None:
    """A reply is published next to a statement a reader can see. The statement is locked
    until the transaction ends: a decision about it waits for this one.

    Raises:
        ConflictError: If the statement is hidden or removed. A published reply never moves:
            published now, it would be shown to nobody, and for a removed statement for good.
    """
    statement = await uow.statements.lock(reply.statement_id)
    visibility = None if statement is None else statement.visibility
    if visibility is not Visibility.PUBLIC:
        state = "missing" if visibility is None else visibility.value
        raise ConflictError(
            f"the statement of this reply is not public ({state}): restore it first, "
            "or refuse the reply"
        )


class HandleReply:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def verify(self, reply_id: ReplyId, *, means: str, moderator_handle: str) -> Reply:
        """Record that the moderator made sure of who asks, and how.

        Raises:
            InvariantViolationError: If the means are blank or too long.
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such request.
            InvalidTransition: If the request is not just received.
        """
        means = clean_means(means)
        return await self._decide(
            reply_id,
            ReplyEvent.VERIFY,
            moderator_handle,
            lambda reply, moderator, now: replace(
                reply,
                identity_check=IdentityCheck(
                    means=means, verified_by=moderator.id, verified_at=now
                ),
            ),
        )

    async def publish(self, reply_id: ReplyId, *, moderator_handle: str) -> Reply:
        """Publish the reply: it is shown next to its statement from now on.

        Raises:
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such request.
            InvalidTransition: If who asks was not checked, or the request is closed.
            ConflictError: If the statement is not public: nobody would read the reply.
        """
        return await self._decide(
            reply_id,
            ReplyEvent.PUBLISH,
            moderator_handle,
            lambda reply, _moderator, now: replace(reply, published_at=now, decided_at=now),
        )

    async def refuse(self, reply_id: ReplyId, *, reason: str, moderator_handle: str) -> Reply:
        """Refuse the reply, with the reason: it is never shown.

        Raises:
            InvariantViolationError: If the reason is blank or too long.
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such request.
            InvalidTransition: If the request is already published or refused.
        """
        reason = clean_refusal_reason(reason)
        return await self._decide(
            reply_id,
            ReplyEvent.REFUSE,
            moderator_handle,
            lambda reply, _moderator, now: replace(reply, refusal_reason=reason, decided_at=now),
        )

    async def _decide(
        self,
        reply_id: ReplyId,
        event: ReplyEvent,
        moderator_handle: str,
        change: Callable[[Reply, AppUser, datetime], Reply],
    ) -> Reply:
        async with self._uow_factory() as uow:
            moderator = await moderator_account(uow, moderator_handle)
            reply = await open_reply(uow, reply_id)
            status = reply_transition(reply.status, event)
            if event is ReplyEvent.PUBLISH:
                await _readable_statement(uow, reply)
            decided = replace(change(reply, moderator, self._clock()), status=status)
            await uow.replies.save(decided)
            # Who decided, about which statement: none of the words of the moderator.
            await uow.audit.record(
                f"reply.{status.value}",
                actor_id=moderator.id,
                target_type=AUDIT_TARGET,
                target_id=reply.id,
                details={"statement_id": str(reply.statement_id)},
            )
            await uow.commit()
        return decided
