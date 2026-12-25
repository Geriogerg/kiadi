# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the profile of a person reads (roadmap S14), and the public profile of a contributor
(S24). Every list holds only what the default search shows: public, not unverifiable. Whether
the person is active is the caller's check; a contributor's lists hold the statements of active
persons only."""

from collections.abc import Sequence
from typing import Protocol

from paroles.domain.ids import PersonId, UserId
from paroles.domain.profile import (
    ContributedStatement,
    ContributorCounts,
    Coverage,
    CoveredPerson,
    TimelineCursor,
    TimelineEntry,
    TimelineFilters,
    TopicCount,
)


class ProfileReader(Protocol):
    async def coverage(self, person_id: PersonId) -> Coverage:
        """How many statements and passages of the person, and between which dates."""
        ...

    async def covered(self, *, limit: int) -> tuple[Sequence[CoveredPerson], int]:
        """At most ``limit`` active persons with a statement, the most statements first (the
        same count, by name), and how many such persons there are in all."""
        ...

    async def topic_counts(self, person_id: PersonId) -> Sequence[TopicCount]:
        """The themes that at least one passage of the person carries, in no given order."""
        ...

    async def has_topic(self, slug: str) -> bool:
        """Whether the stored taxonomy holds this theme."""
        ...

    async def timeline(
        self,
        person_id: PersonId,
        filters: TimelineFilters,
        *,
        after: TimelineCursor | None,
        limit: int,
    ) -> Sequence[TimelineEntry]:
        """At most ``limit`` statements after the cursor, newest first, the undated ones last.

        With a theme filter, the excerpt of each is its first passage that carries the theme.
        """
        ...

    async def contributor_counts(self, contributor_id: UserId) -> ContributorCounts:
        """How many statements of the contributor a default list shows, and how many
        moderation hid or removed."""
        ...

    async def contributed(
        self, contributor_id: UserId, *, after: TimelineCursor | None, limit: int
    ) -> Sequence[ContributedStatement]:
        """At most ``limit`` statements the contributor brought, after the cursor, as a
        default list shows them: newest first, the undated ones last."""
        ...
