# SPDX-License-Identifier: AGPL-3.0-or-later
"""The retention purge of client data (roadmap R15 and S12, docs/legal/retention.md).

The application role runs the owner's function ``purge_expired_client_data()`` (migrations
0018 and 0020): it holds no DELETE on the searches nor on the feedback, and chooses neither the
durations nor the clock.
"""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True, slots=True)
class PurgeCounts:
    """What one purge removed."""

    searches_deleted: int  # older than 12 months, with their summary and stream openings
    fingerprints_erased: int  # of the searches older than 30 days
    openings_deleted: int  # stream openings older than 30 days
    feedback_deleted: int  # feedback on a stance label older than 12 months


async def purge_expired(session: AsyncSession) -> PurgeCounts:
    """Purge what docs/legal/retention.md no longer allows to keep, in the session's
    transaction: the caller commits it, or rolls it back to count only."""
    row = (await session.execute(text("SELECT * FROM purge_expired_client_data()"))).one()
    return PurgeCounts(
        searches_deleted=int(row.searches_deleted),
        fingerprints_erased=int(row.fingerprints_erased),
        openings_deleted=int(row.openings_deleted),
        feedback_deleted=int(row.feedback_deleted),
    )
