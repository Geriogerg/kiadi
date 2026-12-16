# SPDX-License-Identifier: AGPL-3.0-or-later
"""The retention purge of client data (roadmap R15, S12 and S15, docs/legal/retention.md).

The application role runs the owner's function ``purge_expired_client_data()`` (migrations
0018, 0020, 0026, 0028 and 0030): it holds no DELETE on the searches, the feedback nor the
notices, and chooses neither the durations nor the clock.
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
    # Of the notices and the requests for a right of reply older than 30 days.
    moderation_fingerprints_erased: int
    reports_deleted: int  # notices closed for more than 3 years; their decisions stay
    replies_deleted: int  # requests for a right of reply refused more than 3 years ago
    # Requests published more than 3 years ago whose sender was erased; the reply stays.
    reply_requesters_erased: int
    login_links_deleted: int  # links sent by mail, the day after they expired (S19)
    sessions_deleted: int  # sessions, the day after they ended (S19)


async def purge_expired(session: AsyncSession) -> PurgeCounts:
    """Purge what docs/legal/retention.md no longer allows to keep, in the session's
    transaction: the caller commits it, or rolls it back to count only."""
    row = (await session.execute(text("SELECT * FROM purge_expired_client_data()"))).one()
    return PurgeCounts(
        searches_deleted=int(row.searches_deleted),
        fingerprints_erased=int(row.fingerprints_erased),
        openings_deleted=int(row.openings_deleted),
        feedback_deleted=int(row.feedback_deleted),
        moderation_fingerprints_erased=int(row.moderation_fingerprints_erased),
        reports_deleted=int(row.reports_deleted),
        replies_deleted=int(row.replies_deleted),
        reply_requesters_erased=int(row.reply_requesters_erased),
        login_links_deleted=int(row.login_links_deleted),
        sessions_deleted=int(row.sessions_deleted),
    )
