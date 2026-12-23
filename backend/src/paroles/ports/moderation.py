# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persistence of notices, of the decisions of moderators and of the requests for a right of
reply (roadmap S15). A notice and a request hold personal data, a decision its reasons: the
one public read is the published replies of a statement."""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from paroles.domain.appeal import Appeal
from paroles.domain.enums import DecisionTarget, ReportCategory, ReportStatus
from paroles.domain.ids import (
    AppealId,
    ContributionId,
    ModerationActionId,
    ReplyId,
    ReportId,
    StatementId,
    UserId,
)
from paroles.domain.moderation import (
    DeskCursor,
    ModerationAction,
    PublishedReply,
    Reply,
    Report,
)


class ClientLog(Protocol):
    """What one client sent through a form of the site, known by the keyed hash of its
    address: the rate limit of the form counts there."""

    async def lock_client(self, fingerprint: str) -> None:
        """Hold the client's lock until the transaction ends: what one client sends is counted
        and recorded one at a time, so two at once cannot both pass the limit."""
        ...

    async def recent(self, fingerprint: str, *, since: datetime) -> tuple[int, datetime | None]:
        """How many the client sent at or after ``since``, and when the oldest was."""
        ...


class AddressStore(Protocol):
    """The encrypted e-mail addresses a table holds, for the change of their key (S16)."""

    async def encrypted_addresses(self, *, lock: bool) -> Sequence[tuple[UUID, bytes]]:
        """Every stored address with the id of its row; with ``lock``, nobody else may change
        them until the transaction ends (to rewrite them), else they are only read."""
        ...

    async def set_encrypted_address(self, row_id: UUID, stored: bytes) -> None:
        """Replace the stored address of a row by the same address under another key."""
        ...


class ReportRepository(ClientLog, AddressStore, Protocol):
    async def add(self, report: Report) -> None: ...

    async def lock(self, report_id: ReportId) -> Report | None:
        """The report, and nobody else may change it until the transaction ends."""
        ...

    async def set_status(
        self, report_id: ReportId, status: ReportStatus, *, decided_at: datetime | None = None
    ) -> None:
        """Move the report to ``status``; ``decided_at`` is when a decision closed it."""
        ...

    async def get(self, report_id: ReportId) -> Report | None:
        """The report, as committed now; not locked."""
        ...

    async def lock_for_decision(
        self,
        statement_id: StatementId,
        *,
        open_ones: bool,
        closed_by: ModerationActionId | None = None,
    ) -> Sequence[Report]:
        """The reports a decision on the statement answers, each locked until the transaction
        ends, in ONE batch by id (S25c), as the purge locks old notices: with ``open_ones``, the
        open reports about the statement or one of its passages (one received before its
        statement was kept is found by what it names); with ``closed_by``, the reports that
        decision closed (a restore on appeal answers them anew)."""
        ...

    async def lock_for_statements(
        self,
        statement_ids: Collection[StatementId],
        *,
        open_ones: bool,
        closed_by: ModerationActionId | None = None,
    ) -> Sequence[Report]:
        """As ``lock_for_decision``, for a decision on several statements at once (the
        withdrawal of a batch, S37): one batch by id."""
        ...

    async def about_statement(self, statement_id: StatementId) -> Sequence[Report]:
        """Every report about the statement or one of its passages, whatever became of it, as
        committed now; not locked (S25c: the notifiers a decision's reasons may not name)."""
        ...

    async def about_statements(self, statement_ids: Collection[StatementId]) -> Sequence[Report]:
        """As ``about_statement``, for several statements at once (the statements of a batch,
        S37)."""
        ...

    async def close(
        self,
        report_ids: Sequence[ReportId],
        status: ReportStatus,
        *,
        decision_id: ModerationActionId,
        decided_at: datetime,
    ) -> None:
        """Close the reports with the decision that answers them (written before them); their
        notifiers are told of it once it is committed (S25c)."""
        ...

    async def closed_by(self, decision_id: ModerationActionId) -> Sequence[ReportId]:
        """The reports this decision closed (S25c)."""
        ...

    async def hold_untold_decision(self, report_id: ReportId) -> Report | None:
        """The report, when the decision that closed it is not told to its notifier yet and
        this transaction now holds it: until it ends, no one else tells it. None when it was
        told, is being told, or no decision named it (closed before S25c)."""
        ...

    async def mark_decision_sent(self, report_id: ReportId, *, at: datetime) -> bool:
        """Record that its notifier was told of the decision at ``at``; False, and nothing
        written, if it was already recorded."""
        ...

    async def pending_decision_mail(self) -> Sequence[ReportId]:
        """The reports that hold an address and whose decision was not told yet, oldest
        decision first (S25c)."""
        ...

    async def queue(
        self, *, status: ReportStatus | None = None, category: ReportCategory | None = None
    ) -> Sequence[Report]:
        """The reports to examine: the open ones (or those in ``status``), of ``category`` if
        given; priority categories first, then oldest first."""
        ...

    async def count_open(self) -> tuple[int, int]:
        """How many reports are open, and how many of them are of a priority category."""
        ...

    async def open_page(self, *, after: DeskCursor | None, limit: int) -> Sequence[Report]:
        """The open reports after ``after``, at most ``limit``: priority categories first
        (``DeskCursor.rank`` 0, the others 1), then oldest first (S25c, the moderators' desk)."""
        ...

    async def mark_acknowledged(self, report_id: ReportId, *, at: datetime) -> bool:
        """Record that the acknowledgment of a report was sent at ``at``. A ``received``
        report becomes ``acknowledged``; one a moderator already opened or decided keeps its
        status: the time alone tells that its acknowledgment left.

        False, and nothing written, if its acknowledgment was already recorded.
        """
        ...

    async def pending_acknowledgment(self) -> Sequence[Report]:
        """The reports that hold an address and whose acknowledgment did not leave yet,
        oldest first, whatever their review became since (opened, decided)."""
        ...

    async def target_statement(self, report: Report) -> StatementId | None:
        """The statement a report is about, or that holds the passage it is about, whatever
        its visibility: the one recorded when the notice was received, which stays when the
        passage is cut again (a new cut replaces the passages of a statement). Without it (a
        notice recorded before the statement was kept), looked up from what the notice names:
        None if that names nothing any more."""
        ...


class ModerationActionRepository(Protocol):
    """Decisions are added, never rewritten nor deleted: only the time their author was told is
    set, once."""

    async def add(self, action: ModerationAction) -> None: ...

    async def get(self, action_id: ModerationActionId) -> ModerationAction | None: ...

    async def on_target(
        self, target_type: DecisionTarget, target_id: UUID
    ) -> Sequence[ModerationAction]:
        """The decisions taken on this statement, contribution or report, oldest first."""
        ...

    async def hold_untold(self, action_id: ModerationActionId) -> bool:
        """Whether the decision is not told yet and this transaction now holds it: until it
        ends, no one else tells it. False when it was told, or someone tells it now (S25)."""
        ...

    async def mark_notified(self, action_id: ModerationActionId, *, at: datetime) -> bool:
        """Record that the author of the decision was told, if it was not yet: whether this
        call recorded it (S25)."""
        ...

    async def pending_notification(self) -> Sequence[ModerationActionId]:
        """The decisions on a contribution written for its author and not told yet, whose
        account is a person's, not deleted, with an address: oldest first (S25)."""
        ...


class AppealRepository(Protocol):
    """The appeals of decisions (S25c). What a contributor wrote never changes: only an
    appeal's status, the time it was closed and the decision that answered it."""

    async def add(self, appeal: Appeal) -> None:
        """Store a new appeal.

        Raises:
            AppealRefusedError: If its decision is already appealed (``already_appealed``), or
                its contribution has an open appeal.
        """
        ...

    async def of_decision(self, decision_id: ModerationActionId) -> Appeal | None:
        """The appeal of this decision, whatever became of it."""
        ...

    async def answers_an_appeal(self, decision_id: ModerationActionId) -> bool:
        """Whether this decision closed an appeal: then it is final."""
        ...

    async def latest_of(
        self, contribution_ids: Sequence[ContributionId]
    ) -> Mapping[ContributionId, Appeal]:
        """The last appeal about each of these contributions that has one."""
        ...

    async def lock_open(self, contribution_id: ContributionId) -> Appeal | None:
        """The open appeal about the contribution, if any, and nobody else may change it until
        the transaction ends. Locked after the contribution (the lock rule, ADR-0036)."""
        ...

    async def save(self, appeal: Appeal) -> None:
        """Store how the appeal was closed: its status, when, and the answer."""
        ...

    async def get(self, appeal_id: AppealId) -> Appeal | None:
        """The appeal, whatever became of it; not locked."""
        ...

    async def of_appellant(self, appellant_id: UserId) -> Sequence[Appeal]:
        """Every appeal the account sent, oldest first: its export (S25c)."""
        ...

    async def lock_open_of_appellant(self, appellant_id: UserId) -> Sequence[Appeal]:
        """The open appeals the account sent, locked in the order of their ids: its deletion
        withdraws them, after the account lock (S25c)."""
        ...

    async def count_open_on_statements(self) -> int:
        """How many appeals of decisions on statements wait for an answer (S25c)."""
        ...

    async def open_on_statements(self, *, after: DeskCursor | None, limit: int) -> Sequence[Appeal]:
        """The open appeals of decisions on statements, oldest first, after ``after``: the
        moderators' desk (a contribution's appeal reopens it in the held queue)."""
        ...


class ReplyRepository(ClientLog, AddressStore, Protocol):
    async def add(self, reply: Reply) -> None: ...

    async def lock(self, reply_id: ReplyId) -> Reply | None:
        """The request, and nobody else may change it until the transaction ends."""
        ...

    async def save(self, reply: Reply) -> None:
        """Store what a moderator decided: the status, the check of who asks, the publication
        time, the reason of a refusal. What was sent never changes."""
        ...

    async def count_waiting(self) -> int:
        """How many requests ``queue`` lists, without reading them (S25c)."""
        ...

    async def queue(self) -> Sequence[Reply]:
        """The requests to examine: those neither published nor refused, oldest first."""
        ...

    async def published_for(self, statement_id: StatementId) -> Sequence[PublishedReply]:
        """The published replies to a statement, oldest first: the one public read."""
        ...
