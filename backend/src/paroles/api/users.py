# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public profile of a contributor (roadmap S24, ADR-0035; docs/03-architecture.md
§3.7.4): what they brought that a reader sees, under their handle. Never their address, nor
what waits, was refused or withdrawn."""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from paroles.api.deps import get_contributor_profile, no_index
from paroles.api.errors import problem_responses
from paroles.api.persons import ExcerptOut, TimelineSourceOut
from paroles.api.recordings import MediaSpanOut, moment_out
from paroles.application.contributor_profile import (
    PROFILE_PAGE,
    PROFILE_PAGE_MAX,
    GetContributorProfile,
)
from paroles.domain.enums import VerificationLevel
from paroles.domain.errors import InvalidCursorError
from paroles.domain.profile import ContributedStatement, TimelineCursor

# One answer for every handle without a public profile: unknown, retired, a bot, not public.
NO_PROFILE = "No such contributor."
# A handle is at most 31 characters (domain/accounts.py); a bot's is longer, never shown.
_HANDLE_MAX_CHARS = 64

router = APIRouter(prefix="/v1/users", tags=["users"], dependencies=[Depends(no_index)])


class ContributedPersonOut(BaseModel):
    id: UUID
    name: str


class ContributedStatementOut(BaseModel):
    statement_id: UUID
    person: ContributedPersonOut
    spoken_date: str | None  # only the known parts: 2026, 2026-11 or 2026-11-26
    excerpt: ExcerptOut
    verification_level: VerificationLevel
    source: TimelineSourceOut
    # The moment of the words in an audio or a video (S22); never a text's, even with a span.
    moment: MediaSpanOut | None


class ContributorProfileOut(BaseModel):
    """A contributor, as everyone may see them."""

    handle: str
    since: str | None  # the month the account joined (YYYY-MM); null once it was deleted
    deleted: bool
    published: int  # their statements a default list shows
    moderated: int  # their statements moderation hid or removed: counted, never shown
    statements: list[ContributedStatementOut]  # newest first, the undated ones last
    next_cursor: str | None  # None: no other page


def _month(moment: datetime) -> str:
    return moment.strftime("%Y-%m")


def _item(found: ContributedStatement) -> ContributedStatementOut:
    statement, source, excerpt = found.statement, found.source, found.excerpt
    return ContributedStatementOut(
        statement_id=statement.id,
        person=ContributedPersonOut(id=statement.person_id, name=found.person_name),
        spoken_date=statement.spoken_display(),
        excerpt=ExcerptOut(
            text=excerpt.text, cut_before=excerpt.cut_before, cut_after=excerpt.cut_after
        ),
        verification_level=statement.verification_level,
        source=TimelineSourceOut(
            kind=source.kind,
            url=source.canonical_url,
            title=source.title,
            publisher=found.publisher,
        ),
        moment=moment_out(source.kind, statement.start_ms, statement.end_ms),
    )


@router.get(
    "/{handle}",
    responses=problem_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def get_contributor(
    handle: str,
    profiles: Annotated[GetContributorProfile, Depends(get_contributor_profile)],
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=PROFILE_PAGE_MAX)] = PROFILE_PAGE,
) -> ContributorProfileOut:
    """The public profile of a contributor and a page of their published statements;
    ``cursor`` is the ``next_cursor`` of the page before."""
    try:
        after = None if cursor is None else TimelineCursor.decode(cursor)
    except InvalidCursorError:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY, detail="The cursor is not one of this server."
        ) from None
    found = None
    if len(handle) <= _HANDLE_MAX_CHARS:
        found = await profiles.run(handle, after=after, limit=limit)
    if found is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, detail=NO_PROFILE)
    return ContributorProfileOut(
        handle=found.account.handle,
        since=None if found.deleted else _month(found.account.created_at),
        deleted=found.deleted,
        published=found.counts.published,
        moderated=found.counts.moderated,
        statements=[_item(each) for each in found.statements],
        next_cursor=None if found.next_cursor is None else found.next_cursor.encode(),
    )
