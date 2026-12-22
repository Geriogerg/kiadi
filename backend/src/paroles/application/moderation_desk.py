# SPDX-License-Identifier: AGPL-3.0-or-later
"""The front page of the moderators' desk (roadmap S25c, ADR-0036): what waits in each section.

Counts only: each section lists its own items on its page. It reads neither the registry of
publishers nor Wikidata, so the desk shows what waits even while those are out of reach.
"""

from collections.abc import Callable

from paroles.application.review_contributions import current_moderator
from paroles.domain.entities import AppUser
from paroles.domain.moderation import DeskCounts
from paroles.ports.repositories import UnitOfWork


class ModerationDesk:
    """What waits for the moderators, section by section (S25c)."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def counts(self, moderator: AppUser) -> DeskCounts:
        """What waits in each section now.

        Raises:
            ModerationRefusedError: If the account is not a moderator now.
        """
        async with self._uow_factory() as uow:
            await current_moderator(uow, moderator)
            open_reports, priority_reports = await uow.reports.count_open()
            return DeskCounts(
                held=await uow.contributions.count_held(),
                persons=await uow.contributions.count_proposed_persons(),
                statement_appeals=await uow.appeals.count_open_on_statements(),
                open_reports=open_reports,
                priority_reports=priority_reports,
                unreviewed_feedback=await uow.stance_feedback.count_unreviewed(),
                held_imports=await uow.contributions.held_imports(),
                waiting_replies=await uow.replies.count_waiting(),
                batches=await uow.contributions.count_batches_for_review(),
            )
