# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator hides, restores or removes a statement (roadmap S15).

The visibility of the statement changes in one transaction. Every read of the site filters on
it (search, pages, timelines, stored results), so the statement leaves them, or comes back, at
once: nothing is rebuilt.
"""

from collections.abc import Callable
from dataclasses import replace

from paroles.domain.enums import ModerationActionKind
from paroles.domain.errors import ModerationRefusedError, NotFoundError
from paroles.domain.ids import StatementId
from paroles.domain.moderation import PUBLIC_REASONS, visibility_after
from paroles.ports.repositories import ChangeContext, UnitOfWork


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
    ) -> None:
        """Take ``action`` on the statement, as the moderator.

        Raises:
            ModerationRefusedError: If the account is not known.
            NotFoundError: If there is no such statement.
            InvalidTransition: If the action cannot be taken on the statement as it is.
        """
        async with self._uow_factory() as uow:
            moderator = await uow.users.get_by_handle(moderator_handle)
            if moderator is None:
                raise ModerationRefusedError(f"{moderator_handle} is not a moderator account")
            statement = await uow.statements.lock(statement_id)
            if statement is None:
                raise NotFoundError(f"no statement {statement_id}")
            visibility = visibility_after(action, statement.visibility)
            await uow.statements.update(
                replace(statement, visibility=visibility),
                ChangeContext(author_id=moderator.id, reason=PUBLIC_REASONS[action]),
            )
            await uow.commit()
