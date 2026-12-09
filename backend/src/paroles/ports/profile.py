# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the profile of a person reads (roadmap S14). Every answer holds only what the default
search shows: public, not unverifiable. Whether the person is active is the caller's check."""

from collections.abc import Sequence
from typing import Protocol

from paroles.domain.ids import PersonId
from paroles.domain.profile import (
    Coverage,
    TimelineCursor,
    TimelineEntry,
    TimelineFilters,
    TopicCount,
)


class ProfileReader(Protocol):
    async def coverage(self, person_id: PersonId) -> Coverage:
        """How many statements and passages of the person, and between which dates."""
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
