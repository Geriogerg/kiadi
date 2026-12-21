# SPDX-License-Identifier: AGPL-3.0-or-later
"""The retention purge of client data (roadmap R15, S12 and S15, docs/legal/retention.md).

The application role runs the owner's function ``purge_expired_client_data()`` (migrations
0018, 0020, 0026, 0028, 0030 and 0039): it holds no DELETE on the searches, the feedback, the
notices nor the appeals, and chooses neither the durations nor the clock.

The rows of the private copies of checked pages (S21, ADR-0034 point 9) are purged by the role
itself, which may delete an evidence and mark an archive: their duration is a setting
(``PAROLES_SNAPSHOT_RETENTION_DAYS``), to confirm with a lawyer.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from paroles.domain.moderation import APPEAL_WINDOW_MONTHS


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
    # Withdrawn appeals, the closed ones of deleted accounts, and those answered more than 3
    # years ago (S25c); an open appeal stays.
    appeals_deleted: int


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
        appeals_deleted=int(row.appeals_deleted),
    )


@dataclass(frozen=True, slots=True)
class SnapshotRows:
    """What one purge did to the rows of the copies of pages, and what they still refer to."""

    # The evidence of contributions closed without publication, and the evidence read before
    # the retention's start.
    evidence_deleted: int
    archives_expired: int  # copies of pages kept before the retention's start
    referenced: frozenset[str]  # the storage keys a row still refers to


# Closed without a statement and never appealed: refused by the checks, or withdrawn.
_CLOSED_UNPUBLISHED = ("auto_rejected", "withdrawn")
# The last day to appeal is a whole day (domain/appeal.py, S25c): the copy of a refusal stays
# this much past the window, so that an appeal sent late on that day still finds it.
_APPEAL_MARGIN_DAYS = 2


async def purge_snapshot_rows(session: AsyncSession, *, before: datetime) -> SnapshotRows:
    """Delete the evidence of the contributions closed without publication and the evidence
    read before ``before``; mark ``expired`` the copies of pages kept before ``before``. In the
    session's transaction: the caller commits it, then removes the files nothing refers to.

    The evidence of a contribution a moderator refused stays while the refusal can be appealed
    (APPEAL_WINDOW_MONTHS and two days from the decision, however old the copy; from the reading
    if the decision has no time), then goes; once an appeal upheld the refusal, which is then
    final, it goes at once. The evidence of a contribution an appeal reopened stays while the
    appeal is open, however old (S25c). The evidence of a contribution still waiting for a
    moderator otherwise goes at ``before`` like any other: a decision then finds no copy, and can
    only refuse.

    The rows the purge locks (KEY SHARE, until its commit) make a decision that comes meanwhile
    wait for it: the purge is short and runs once a day.

    The evidence of a contribution a decision holds (its row locked: a moderator's approval
    reads its copy, S25) stays until the next purge; a decision that comes after waits for this
    one and finds its evidence gone."""
    evidence = await session.execute(
        text(
            "DELETE FROM contribution_evidence WHERE contribution_id IN ("
            " SELECT c.id FROM contribution c"
            " JOIN contribution_evidence e ON e.contribution_id = c.id"
            " WHERE c.status = ANY(:closed)"
            " OR (c.status = 'rejected' AND ("
            " EXISTS (SELECT 1 FROM appeal a"
            " WHERE a.contribution_id = c.id AND a.status = 'upheld')"
            " OR COALESCE(c.decided_at, e.captured_at)"
            " < now() - make_interval(months => :appeal_months, days => :margin)))"
            " OR (c.status <> 'rejected' AND e.captured_at < :before"
            " AND NOT EXISTS (SELECT 1 FROM appeal a"
            " WHERE a.contribution_id = c.id AND a.status = 'open'))"
            " FOR KEY SHARE OF c SKIP LOCKED)"
            " RETURNING contribution_id"
        ),
        {
            "closed": list(_CLOSED_UNPUBLISHED),
            "appeal_months": APPEAL_WINDOW_MONTHS,
            "margin": _APPEAL_MARGIN_DAYS,
            "before": before,
        },
    )
    archives = await session.execute(
        text(
            "UPDATE source_archive SET status = 'expired'"
            " WHERE provider = 'internal_snapshot' AND status = 'ok' AND captured_at < :before"
            " RETURNING id"
        ),
        {"before": before},
    )
    referenced = await session.scalars(
        text(
            "SELECT storage_key FROM contribution_evidence"
            " UNION SELECT storage_key FROM source_archive"
            " WHERE provider = 'internal_snapshot' AND status <> 'expired'"
            " AND storage_key IS NOT NULL"
        )
    )
    return SnapshotRows(
        evidence_deleted=len(evidence.all()),
        archives_expired=len(archives.all()),
        referenced=frozenset(referenced),
    )
