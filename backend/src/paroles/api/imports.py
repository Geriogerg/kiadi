# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files of entries uploaded on the site (roadmap S37, ADR-0037, route B of ADR-0031).

``POST /v1/imports?licence=…`` takes the bytes of a file of ``paroles.statement/1`` entries as
they are (``application/x-ndjson``): the site never decodes them, and they are read here
exactly as `paroles import` reads a file (no byte order mark, UTF-8 only), off the event loop.
The route alone takes a body this large (``import_upload_max_bytes``). One error refuses the
whole file: the answer is its report, one issue per error, each with its fixed code, never a
value. A valid file becomes one batch that waits for its sample, then for a moderator. The
bytes are never stored nor logged. A route of a session, for an importer's account only.
"""

import asyncio
import io
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from paroles.adapters.sources.jsonl_reader import ReadEntries, ReadLimits, read_stream
from paroles.api.accounts import signed_in
from paroles.api.contributions import OUTDATED_TERMS, SIGNED_OUT
from paroles.api.deps import get_import_batches, no_index, no_store
from paroles.api.errors import (
    FieldConflictError,
    FileRefusedError,
    RetryLaterError,
    ValidationIssue,
    problem_responses,
)
from paroles.api.security import require_trusted_origin
from paroles.application.import_batches import ImportBatches
from paroles.domain.accounts import is_importer
from paroles.domain.entry_format import EntryError, EntryErrorCode, Licence
from paroles.domain.errors import (
    AccountGoneError,
    BatchRefusedError,
    NotAnImporterError,
    OutdatedTermsError,
    RateLimitedError,
)
from paroles.ports.auth import SignedIn
from paroles.settings import Settings

NDJSON = "application/x-ndjson"
NOT_AN_IMPORTER = "Only an importer's account uploads a file of entries."
CUT = "The report stops here: correct these lines, then send the file again."

UPLOAD_PATH = "/v1/imports"

router = APIRouter(
    prefix=UPLOAD_PATH,
    tags=["imports"],
    dependencies=[Depends(no_index), Depends(no_store)],
)


class BatchUploadOut(BaseModel):
    """The batch a file became: how many of its lines it keeps, and the lines left out because
    the site already shows their words."""

    id: UUID
    entries: int
    skipped: list[int]


def _location(error: EntryError) -> list[str | int]:
    if error.line == 0:
        return ["body"]
    parts = [] if error.field is None else error.field.split(".")
    return ["body", error.line, *(int(part) if part.isdigit() else part for part in parts)]


def _report(errors: tuple[EntryError, ...], *, truncated: bool) -> FileRefusedError:
    # The message names the rule; the key a sender wrote (``EntryError.key``) is never sent.
    issues = [
        ValidationIssue(loc=_location(error), msg=error.message, type=error.code.value)
        for error in errors
    ]
    if truncated:
        issues.append(
            ValidationIssue(loc=["body"], msg=CUT, type=EntryErrorCode.TOO_MANY_ERRORS.value)
        )
    return FileRefusedError(issues)


def _limits(settings: Settings) -> ReadLimits:
    return ReadLimits(
        max_line_bytes=settings.import_max_line_bytes,
        max_text_chars=settings.import_max_text_chars,
        max_depth=settings.import_max_depth,
        max_file_bytes=settings.import_upload_max_bytes,
        max_errors=settings.import_upload_max_errors,
    )


def _read(data: bytes, settings: Settings) -> ReadEntries:
    return read_stream(io.BytesIO(data), _limits(settings), size=len(data))


@router.post(
    "",
    status_code=HTTPStatus.CREATED,
    dependencies=[Depends(require_trusted_origin)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "The file of entries, one paroles.statement/1 entry a line.",
            "content": {NDJSON: {"schema": {"type": "string", "format": "binary"}}},
        }
    },
    responses={
        HTTPStatus.CREATED: {
            "headers": {
                "Location": {"description": "Where the batch lives.", "schema": {"type": "string"}}
            }
        },
        **problem_responses(
            HTTPStatus.UNAUTHORIZED,
            HTTPStatus.FORBIDDEN,
            HTTPStatus.CONFLICT,
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            HTTPStatus.UNPROCESSABLE_ENTITY,
            HTTPStatus.TOO_MANY_REQUESTS,
            HTTPStatus.SERVICE_UNAVAILABLE,
        ),
    },
)
async def upload_batch(
    request: Request,
    licence: Annotated[Licence, Query(description="The licence every line declares.")],
    session: Annotated[SignedIn, Depends(signed_in)],
    batches: Annotated[ImportBatches, Depends(get_import_batches)],
    response: Response,
) -> BatchUploadOut:
    """Upload a file of entries under one licence: it becomes one batch, which waits for the
    check of a sample, then for a moderator. Nothing is published before."""
    if not is_importer(session.user):
        # Before a byte of the file is read.
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=NOT_AN_IMPORTER)
    settings: Settings = request.app.state.settings
    data = await request.body()
    read = await asyncio.to_thread(_read, data, settings)
    del data
    if not read.report.is_valid:
        raise _report(read.report.errors, truncated=read.report.truncated)
    try:
        uploaded = await batches.upload(session.user, licence=licence, lines=read.entries)
    except BatchRefusedError as refused:
        raise _report(refused.errors, truncated=refused.truncated) from None
    except NotAnImporterError:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail=NOT_AN_IMPORTER) from None
    except RateLimitedError as over:
        raise RetryLaterError(
            "Too many files were sent: try again later.", over.retry_after_s
        ) from None
    except AccountGoneError:
        raise HTTPException(HTTPStatus.UNAUTHORIZED, detail=SIGNED_OUT) from None
    except OutdatedTermsError:
        raise FieldConflictError(OUTDATED_TERMS, field="terms_version", reason="outdated") from None
    batch = uploaded.contribution
    response.headers["Location"] = f"/v1/contributions/{batch.id}"
    return BatchUploadOut(id=batch.id, entries=uploaded.entries, skipped=list(uploaded.skipped))
