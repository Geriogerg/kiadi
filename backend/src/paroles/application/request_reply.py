# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record a request for a right of reply to a statement, and acknowledge it (roadmap S15).

The person a statement is attributed to, or someone who acts for them, sends a text to show
next to it. The request is recorded for that person, in its own transaction; its
acknowledgment is sent after, to the address given. Nothing is shown: a moderator first checks
who asks, then publishes or refuses (``application/handle_reply.py``).
"""

from collections.abc import Callable
from datetime import UTC, datetime

from paroles.application.intake import ClientLimit, Receipt
from paroles.application.notices import reply_acknowledgment
from paroles.domain.enums import ReplyCapacity
from paroles.domain.errors import MailError, NotFoundError
from paroles.domain.ids import ReplyId, StatementId, uuid7
from paroles.domain.moderation import Reply, clean_reply_request
from paroles.ports.crypto import PiiCipher
from paroles.ports.mail import Mailer
from paroles.ports.repositories import UnitOfWork

AUDIT_TARGET = "right_of_reply"


class RequestReply:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        cipher: PiiCipher,
        mailer: Mailer,
        *,
        site_url: str,
        rate_limit: int,
        rate_window_s: int,
        max_chars: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._mailer = mailer
        self._site_url = site_url
        self._limit = ClientLimit(rate_limit, rate_window_s)
        self._max_chars = max_chars
        self._clock = clock

    async def run(
        self,
        *,
        statement_id: StatementId,
        requester_name: str | None,
        requester_capacity: ReplyCapacity,
        requester_email: str | None,
        text: str,
        fingerprint: str,
    ) -> Receipt:
        """Record the request for the person of the statement; send its acknowledgment.

        A mail server that does not take the message is not an error: the request is
        recorded, and the receipt says that no acknowledgment left.

        ``fingerprint`` is the keyed hash of the client's address: the limit counts by it.

        Raises:
            InvariantViolationError: If the request breaks a rule (name, capacity, address,
                text). The message never holds what was sent.
            RateLimitedError: If the client already sent ``rate_limit`` requests in the window.
            NotFoundError: If the statement is not one a reader can see: unknown, hidden, or
                of a person who is not shown.
        """
        request = clean_reply_request(
            requester_name=requester_name,
            requester_capacity=requester_capacity,
            requester_email=requester_email,
            text=text,
            max_chars=self._max_chars,
        )
        received_at = self._clock()
        async with self._uow_factory() as uow:
            await self._limit.enforce(uow.replies, fingerprint, now=received_at)
            statement = await uow.statements.get_public(statement_id)
            if statement is None:
                raise NotFoundError(f"no public statement {statement_id}")
            reply = Reply(
                id=ReplyId(uuid7()),
                statement_id=statement.id,
                person_id=statement.person_id,
                requester_name=request.requester_name,
                requester_capacity=request.requester_capacity,
                requester_email_encrypted=self._cipher.encrypt(request.requester_email),
                text=request.text,
                client_fingerprint_hash=fingerprint,
            )
            await uow.replies.add(reply)
            # The statement only: nothing that was written, nothing about who asks.
            await uow.audit.record(
                "reply.received",
                target_type=AUDIT_TARGET,
                target_id=reply.id,
                details={"statement_id": str(statement.id)},
            )
            await uow.commit()
        mail = reply_acknowledgment(
            request.requester_email,
            reference=str(reply.id),
            statement_id=statement.id,
            received_at=received_at,
            site_url=self._site_url,
        )
        try:
            await self._mailer.send(mail)
        except MailError:
            return Receipt(reference=str(reply.id), acknowledged=False)
        return Receipt(reference=str(reply.id), acknowledged=True)
