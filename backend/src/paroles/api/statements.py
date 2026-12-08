# SPDX-License-Identifier: AGPL-3.0-or-later
"""A statement with its passages, source, archives and context (roadmap S06)."""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from paroles.api.deps import StatementPageQuery, get_statement_page
from paroles.api.errors import problem_responses
from paroles.application.statement_page import ContextPassage, StatementPage
from paroles.domain.entities import Person, SourceArchive
from paroles.domain.enums import (
    ArchiveProvider,
    ArchiveStatus,
    DataLayer,
    SourceKind,
    VerificationLevel,
)
from paroles.domain.ids import StatementId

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


class StatementOut(BaseModel):
    id: UUID
    text: str
    language: str
    spoken_date: str | None  # only the known parts: 2026, 2026-11 or 2026-11-26
    start_ms: int | None
    end_ms: int | None
    source_record_id: str | None
    verification_level: VerificationLevel
    layer: DataLayer
    contributor: str | None
    person: PersonOut
    source: SourceOut
    archives: list[ArchiveOut]
    passages: list[PassageOut]
    context: ContextOut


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
        source_record_id=statement.source_record_id,
        verification_level=statement.verification_level,
        layer=statement.layer,
        contributor=None if page.contributor is None else page.contributor.handle,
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
    )


@router.get(
    "/statements/{statement_id}",
    responses=problem_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def get_statement(
    statement_id: UUID, query: Annotated[StatementPageQuery, Depends(get_statement_page)]
) -> StatementOut:
    """A public statement: its verbatim text, passages, source, archives and context."""
    page = await query.run(StatementId(statement_id))
    if page is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, "No public statement with this ID.")
    return _page(page)
