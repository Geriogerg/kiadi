# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator hides, restores or removes a statement (roadmap S15).

One transaction: the visibility of the statement changes (a revision, with a fixed public
reason), the decision is recorded with its facts and its ground, and the audit log tells who
decided. Every read of the site filters on the visibility (search, pages, timelines, stored
results), so the statement leaves them, or comes back, at once: nothing is rebuilt.
"""

from collections.abc import Callable
from dataclasses import replace

from paroles.domain.entities import AppUser
from paroles.domain.enums import ModerationActionKind, UserKind
from paroles.domain.errors import ModerationRefusedError, NotFoundError
from paroles.domain.ids import ModerationActionId, StatementId, uuid7
from paroles.domain.moderation import PUBLIC_REASONS, ModerationAction, visibility_after
from paroles.ports.repositories import ChangeContext, UnitOfWork

MODERATOR_ROLE = "moderator"
AUDIT_TARGET = "statement"


async def moderator_account(uow: UnitOfWork, handle: str) -> AppUser:
    """The account that moderates under ``handle``.

    Raises:
        ModerationRefusedError: Unless it is an administrator account with the role of
            moderator, not deleted.
    """
    user = await uow.users.get_by_handle(handle)
    if (
        user is None
        or user.kind is not UserKind.ADMIN
        or MODERATOR_ROLE not in user.roles
        or user.deleted_at is not None
    ):
        raise ModerationRefusedError(f"{handle} is not a moderator account")
    return user


class ModerateStatement:
    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def run(
        self,
        statement_id: StatementId,
        action: ModerationActionKind,
        *,
        facts: str,
        ground: str,
        moderator_handle: str,
    ) -> ModerationAction:
        """Take ``action`` on the statement, as the moderator; return the decision recorded.

        Raises:
            ModerationRefusedError: If the account is not a moderator.
            NotFoundError: If there is no such statement.
            InvalidTransition: If the action cannot be taken on the statement as it is.
            InvariantViolationError: If the facts or the ground are blank or too long.
        """
        async with self._uow_factory() as uow:
            moderator = await moderator_account(uow, moderator_handle)
            statement = await uow.statements.lock(statement_id)
            if statement is None:
                raise NotFoundError(f"no statement {statement_id}")
            visibility = visibility_after(action, statement.visibility)
            decided = ModerationAction(
                id=ModerationActionId(uuid7()),
                statement_id=statement.id,
                action=action,
                facts_and_circumstances=facts.strip(),
                legal_or_policy_ground=ground.strip(),
                decided_by=moderator.id,
            )
            # The reason of the revision is public: fixed words, never the moderator's.
            await uow.statements.update(
                replace(statement, visibility=visibility),
                ChangeContext(author_id=moderator.id, reason=PUBLIC_REASONS[action]),
            )
            await uow.moderation_actions.add(decided)
            await uow.audit.record(
                f"moderation.{action.value}",
                actor_id=moderator.id,
                target_type=AUDIT_TARGET,
                target_id=statement.id,
                details={"action_id": str(decided.id), "report_id": None},
            )
            await uow.commit()
        return decided
