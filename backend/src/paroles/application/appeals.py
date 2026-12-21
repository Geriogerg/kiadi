# SPDX-License-Identifier: AGPL-3.0-or-later
"""Appeals of a moderator's decision, as the moderators answer them (roadmap S25c, ADR-0036).

A contributor sends an appeal from the page of their contribution
(``application.contributions.Contributions.appeal``); it reopens what it contests. The next
decision on it answers the appeal: an approval or a restore reverses the decision contested, a
refusal, an uphold or a legal removal upholds it. That answer is final.
"""

from dataclasses import dataclass
from datetime import date, datetime

from paroles.domain.appeal import Appeal, appealable, last_day
from paroles.domain.ids import UserId
from paroles.domain.moderation import ModerationAction
from paroles.ports.repositories import UnitOfWork

APPEAL_AUDIT_TARGET = "appeal"


@dataclass(frozen=True, slots=True)
class Standing:
    """Where a decision stands against an appeal now: the last day it may be appealed (None:
    it may not, or no longer), and whether it answers an appeal (then it is final)."""

    appealable_until: date | None
    final: bool


async def standing(
    uow: UnitOfWork, decision: ModerationAction, *, in_force: ModerationAction, now: datetime
) -> Standing:
    """Where ``decision`` stands at ``now``, ``in_force`` being the decision in force on what
    it decided (a decision replaced by another is no longer appealed)."""
    if decision.created_at is None:  # read from the database: set
        raise LookupError("a decision without its time")
    final = await uow.appeals.answers_an_appeal(decision.id)
    refusal = appealable(
        in_force,
        shown=decision.id,
        now=now,
        appealed=await uow.appeals.of_decision(decision.id) is not None,
        answers_an_appeal=final,
    )
    return Standing(last_day(decision.created_at) if refusal is None else None, final)


async def withdraw_appeals(
    uow: UnitOfWork, appellant_id: UserId, *, now: datetime, by: UserId
) -> None:
    """Withdraw the open appeals of a deleted account (``by``: who asked for the deletion): no
    answer is sent to nobody. Called by the deletion, which holds the account first."""
    for appeal in await uow.appeals.lock_open_of_appellant(appellant_id):
        withdrawn = appeal.withdraw(at=now)
        await uow.appeals.save(withdrawn)
        await uow.audit.record(
            f"appeal.{withdrawn.status.value}",
            actor_id=by,
            target_type=APPEAL_AUDIT_TARGET,
            target_id=withdrawn.id,
            details={"decision_id": str(withdrawn.decision_id)},
        )


async def close_appeal(
    uow: UnitOfWork, appeal: Appeal | None, answer: ModerationAction, *, at: datetime
) -> None:
    """Close ``appeal`` (locked by the caller, the open one of what ``answer`` decides; None:
    nothing was appealed) with ``answer``, stored before it. The audit holds the IDs only."""
    if appeal is None:
        return
    closed = appeal.close(answer, at=at)
    await uow.appeals.save(closed)
    await uow.audit.record(
        f"appeal.{closed.status.value}",
        actor_id=answer.decided_by,
        target_type=APPEAL_AUDIT_TARGET,
        target_id=closed.id,
        details={"decision_id": str(closed.decision_id), "outcome_id": str(answer.id)},
    )
