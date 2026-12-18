# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public profile of a contributor (roadmap S24, ADR-0035): their handle, the month they
joined, how many of their statements are published and how many moderation hid or removed,
and the published ones, as the default search shows them.

Only a person's account has one, and only while its profile is public; a deleted account
keeps one under its anonymous handle, without the month it joined, since what it brought stays
published (ADR-0032, 12). Nothing that waits, was refused or withdrawn is listed or counted.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from paroles.domain.entities import AppUser
from paroles.domain.enums import UserKind
from paroles.domain.profile import ContributedStatement, ContributorCounts, TimelineCursor
from paroles.ports.repositories import UnitOfWork

# The statements of one page of a profile, and the most a client may ask for.
PROFILE_PAGE = 20
PROFILE_PAGE_MAX = 50


@dataclass(frozen=True, slots=True)
class ContributorProfile:
    account: AppUser
    counts: ContributorCounts
    statements: Sequence[ContributedStatement]
    next_cursor: TimelineCursor | None  # None: this page is the last one

    @property
    def deleted(self) -> bool:
        return self.account.deleted_at is not None


def _shown(account: AppUser | None) -> bool:
    """A person's account, with a public profile or deleted (its contributions stay public)."""
    return (
        account is not None
        and account.kind is UserKind.HUMAN
        and (account.public_profile or account.deleted_at is not None)
    )


class GetContributorProfile:
    def __init__(self, uow_factory: Callable[[], UnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def run(
        self, handle: str, *, after: TimelineCursor | None, limit: int
    ) -> ContributorProfile | None:
        """The profile of the account of ``handle`` and a page of its statements; None if it
        has none (unknown, retired, a bot, or not public): the same answer for all."""
        async with self._uow_factory() as uow:
            account = await uow.users.get_by_handle(handle)
            if account is None or not _shown(account):
                return None
            counts = await uow.profiles.contributor_counts(account.id)
            found = await uow.profiles.contributed(account.id, after=after, limit=limit + 1)
        page = found[:limit]
        last = page[-1].cursor() if len(found) > limit else None
        return ContributorProfile(account, counts, page, last)
