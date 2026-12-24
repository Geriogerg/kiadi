# SPDX-License-Identifier: AGPL-3.0-or-later
"""A statement with its passages, source, archives and context (roadmap S06)."""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from paroles.api.deps import StatementPageQuery, get_statement_history, get_statement_page
from paroles.api.errors import problem_responses
from paroles.api.recordings import MediaSpanOut, moment_out
from paroles.application.moderate_statement import signs_as_moderation
from paroles.application.statement_history import GetStatementHistory, HistoryEntry
from paroles.application.statement_page import ContextPassage, StatementPage
from paroles.domain.entities import AppUser, Person, SourceArchive
from paroles.domain.enums import (
    ArchiveProvider,
    ArchiveStatus,
    DataLayer,
    ReplyCapacity,
    SourceKind,
    UserKind,
    VerificationLevel,
)
from paroles.domain.ids import StatementId
from paroles.domain.revisions import DiffOp

router = APIRouter(prefix="/v1", tags=["statements"])


class PersonOut(BaseModel):
    id: UUID
    display_name: str


class SourceOut(BaseModel):
    id: UUID
    kind: SourceKind
    url: str
    title: str | None
    published_date: str | None  # only the known parts: 2026, 2026-11 or 2026-11-26
    publisher: str | None
    license: str | None


class ArchiveOut(BaseModel):
    provider: ArchiveProvider
    url: str | None  # never for an internal snapshot
    captured_at: datetime | None
    status: ArchiveStatus


class PassageOut(BaseModel):
    id: UUID
    ordinal: int
    text: str
    char_start: int | None
    char_end: int | None


class ContextPassageOut(BaseModel):
    statement_id: UUID
    passage_id: UUID
    person: PersonOut
    text: str
    start_ms: int | None


class ContextOut(BaseModel):
    before: list[ContextPassageOut]
    after: list[ContextPassageOut]


class ReplyOut(BaseModel):
    """A published reply to the statement (right of reply): never a quote of the source."""

    text: str
    published_at: datetime
    capacity: ReplyCapacity  # sent by the person, or by someone who acts for them


class StatementOut(BaseModel):
    id: UUID
    text: str
    language: str
    spoken_date: str | None  # only the known parts: 2026, 2026-11 or 2026-11-26
    start_ms: int | None
    end_ms: int | None
    # The moment of the words in an audio or a video (S22); never a text's, even with a span.
    moment: MediaSpanOut | None
    source_record_id: str | None
    verification_level: VerificationLevel
    layer: DataLayer
    contributor: str | None
    contributor_kind: Literal["bot", "human"] | None  # None without a contributor
    contributor_profile: bool  # whether the site shows the contributor's page (S24, S25)
    person: PersonOut
    source: SourceOut
    archives: list[ArchiveOut]
    passages: list[PassageOut]
    context: ContextOut
    replies: list[ReplyOut]  # oldest first


class AuthorOut(BaseModel):
    # None for the moderation: a moderator is never named in public (ADR-0027).
    handle: str | None
    kind: Literal["bot", "human", "moderation"]


class DiffRunOut(BaseModel):
    op: DiffOp
    text: str


class FieldChangeOut(BaseModel):
    field: Literal["spoken_date", "verification_level", "language"]
    old: str | None
    new: str | None


class RevisionOut(BaseModel):
    revision: int
    created_at: datetime
    reason: str
    author: AuthorOut
    created: bool  # the first version; every other field below is then empty
    text_diff: list[DiffRunOut] | None  # None: the words did not change
    changes: list[FieldChangeOut]
    technical: bool  # an internal field changed (an offset, an identifier): never detailed
    # This version or the one before was not public: what changed is not told (principle 4).
    withheld: bool


class StatementHistoryOut(BaseModel):
    revisions: list[RevisionOut]  # newest first


def _kind(user: AppUser) -> Literal["bot", "human"]:
    """An import bot, or a person (an administrator is a person too)."""
    return "bot" if user.kind is UserKind.BOT else "human"


def _author(user: AppUser) -> AuthorOut:
    if signs_as_moderation(user):
        return AuthorOut(handle=None, kind="moderation")
    return AuthorOut(handle=user.handle, kind=_kind(user))


def _revision(entry: HistoryEntry) -> RevisionOut:
    revision, changes = entry.revision, entry.changes
    return RevisionOut(
        revision=revision.number,
        created_at=revision.created_at,
        reason=revision.reason,
        author=_author(entry.author),
        created=changes is None,
        text_diff=(
            None
            if changes is None or changes.text is None
            else [DiffRunOut(op=run.op, text=run.text) for run in changes.text]
        ),
        changes=(
            []
            if changes is None
            else [
                FieldChangeOut.model_validate(change, from_attributes=True)
                for change in changes.fields
            ]
        ),
        technical=changes is not None and changes.technical,
        withheld=changes is not None and changes.withheld,
    )


def _person(person: Person) -> PersonOut:
    return PersonOut(id=person.id, display_name=person.display_name)


def _archive(archive: SourceArchive) -> ArchiveOut:
    return ArchiveOut(
        provider=archive.provider,
        url=archive.public_url,
        captured_at=archive.captured_at,
        status=archive.status,
    )


def _context(item: ContextPassage) -> ContextPassageOut:
    return ContextPassageOut(
        statement_id=item.passage.statement_id,
        passage_id=item.passage.id,
        person=_person(item.person),
        text=item.passage.text,
        start_ms=item.passage.start_ms,
    )


def _page(page: StatementPage) -> StatementOut:
    statement, source = page.statement, page.source
    return StatementOut(
        id=statement.id,
        text=statement.text,
        language=statement.language,
        spoken_date=statement.spoken_display(),
        start_ms=statement.start_ms,
        end_ms=statement.end_ms,
        moment=moment_out(source.kind, statement.start_ms, statement.end_ms),
        source_record_id=statement.source_record_id,
        verification_level=statement.verification_level,
        layer=statement.layer,
        contributor=None if page.contributor is None else page.contributor.handle,
        contributor_kind=None if page.contributor is None else _kind(page.contributor),
        contributor_profile=page.contributor is not None and page.contributor.profile_shown,
        person=_person(page.person),
        source=SourceOut(
            id=source.id,
            kind=source.kind,
            url=source.canonical_url,
            title=source.title,
            published_date=source.published_display(),
            publisher=None if page.publisher is None else page.publisher.name,
            license=source.license,
        ),
        archives=[_archive(archive) for archive in page.archives],
        passages=[
            PassageOut(
                id=passage.id,
                ordinal=passage.ordinal,
                text=passage.text,
                char_start=passage.char_start,
                char_end=passage.char_end,
            )
            for passage in page.passages
        ],
        context=ContextOut(
            before=[_context(item) for item in page.before],
            after=[_context(item) for item in page.after],
        ),
        replies=[
            ReplyOut(text=reply.text, published_at=reply.published_at, capacity=reply.capacity)
            for reply in page.replies
        ],
    )


@router.get(
    "/statements/{statement_id}",
    responses=problem_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def get_statement(
    statement_id: UUID, query: Annotated[StatementPageQuery, Depends(get_statement_page)]
) -> StatementOut:
    """A public statement: its verbatim text, passages, source, archives, context, and the
    published replies of the person (right of reply)."""
    page = await query.run(StatementId(statement_id))
    if page is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, "No public statement with this ID.")
    return _page(page)


@router.get(
    "/statements/{statement_id}/revisions",
    responses=problem_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def get_statement_revisions(
    statement_id: UUID, history: Annotated[GetStatementHistory, Depends(get_statement_history)]
) -> StatementHistoryOut:
    """The versions of a public statement, newest first: author, reason and what changed."""
    entries = await history.run(StatementId(statement_id))
    if entries is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, "No public statement with this ID.")
    return StatementHistoryOut(revisions=[_revision(entry) for entry in entries])
