# SPDX-License-Identifier: AGPL-3.0-or-later
"""Error responses as ``application/problem+json`` (RFC 9457).

Every error body is a ``Problem``, built from the model the OpenAPI document declares
(roadmap R05): the generated client reads exactly what the API sends.
"""

from http import HTTPStatus
from typing import Any
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as StarletteHTTPException

# What every data answer carries (roadmap S16, ADR-0028): the API answers data, never a page.
# Nothing it sends may be run, framed, sniffed for another type, nor named as a referrer.
DATA_POLICY = "default-src 'none'; frame-ancestors 'none'"
ANSWER_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": DATA_POLICY,
}
PROBLEM_JSON = "application/problem+json"
PROBLEM_REF = "#/components/schemas/Problem"


class ValidationIssue(BaseModel):
    """What failed in a request: where, and why. Never the value sent."""

    model_config = ConfigDict(extra="forbid")

    loc: list[str | int]
    msg: str
    type: str


class Problem(BaseModel):
    """An error, as problem details (RFC 9457)."""

    model_config = ConfigDict(extra="forbid")

    type: str  # always about:blank: the status and the title say it all
    title: str
    status: int
    instance: str
    detail: str | None = None
    request_id: str | None = None
    errors: list[ValidationIssue] | None = None  # 422: what failed; 409: the field in conflict
    retry_after_s: int | None = None  # 429: when to try again, as the Retry-After header
    existing_id: UUID | None = None  # 409: what already exists (a person of the site, S24)


_VALIDATION_FAILED = "Request validation failed."


class RetryLaterError(StarletteHTTPException):
    """429: the client may try again in ``retry_after_s`` seconds, which the body also says
    (a browser reads it there even where it cannot read the ``Retry-After`` header)."""

    def __init__(self, detail: str, retry_after_s: int) -> None:
        super().__init__(
            HTTPStatus.TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(retry_after_s)},
        )
        self.retry_after_s = retry_after_s


class FieldConflictError(StarletteHTTPException):
    """409 about one field of the request: the body names it (``errors``), so that a form can
    show it where it was typed. ``reason`` is a fixed word, never the value sent."""

    def __init__(
        self, detail: str, *, field: str, reason: str, existing_id: UUID | None = None
    ) -> None:
        super().__init__(HTTPStatus.CONFLICT, detail=detail)
        self.issue = ValidationIssue(loc=["body", field], msg=reason, type=reason)
        self.existing_id = existing_id  # what already exists, that the form may lead to


class FieldRefusedError(StarletteHTTPException):
    """422 about one field of the request, refused by a rule of the domain: answered as a
    refused validation, so that a form shows it where it was typed. ``rule`` names the rule,
    never the value sent; ``reason`` is the rule in a fixed word, the ``type`` of the issue."""

    def __init__(self, *, field: tuple[str, ...], rule: str, reason: str) -> None:
        super().__init__(HTTPStatus.UNPROCESSABLE_ENTITY, detail=_VALIDATION_FAILED)
        self.issue = ValidationIssue(loc=["body", *field], msg=rule, type=reason)


class FileRefusedError(StarletteHTTPException):
    """422 for a file refused as a whole (S37): one issue per error, at ``["body", line,
    *field]`` (``["body"]`` for the whole file), its ``type`` a fixed code
    (``entry_format.EntryErrorCode``); never a value, nor a key the sender wrote."""

    def __init__(self, issues: list[ValidationIssue]) -> None:
        super().__init__(HTTPStatus.UNPROCESSABLE_ENTITY, detail="The file is refused.")
        self.issues = issues


_HEADERS: dict[int, dict[str, Any]] = {
    HTTPStatus.TOO_MANY_REQUESTS: {
        "Retry-After": {
            "description": "Seconds to wait before trying again.",
            "schema": {"type": "integer"},
        }
    }
}


def problem_responses(
    *statuses: HTTPStatus, retry_after: bool = True
) -> dict[int | str, dict[str, Any]]:
    """The ``responses=`` of a route that answers these errors, as ``Problem`` documents.

    ``retry_after=False``: its 429 is not a matter of time, and names no time to wait for.
    """
    declared: dict[int | str, dict[str, Any]] = {}
    for status in statuses:
        declared[status] = {
            "description": status.phrase,
            "content": {PROBLEM_JSON: {"schema": {"$ref": PROBLEM_REF}}},
        }
        if retry_after and status in _HEADERS:
            declared[status]["headers"] = _HEADERS[status]
    return declared


# The routes of a session: an account (S19, api/accounts.py) and its contributions (S20,
# api/contributions.py). No cache keeps their answers.
_SESSION_PATHS = (
    "/v1/auth/",
    "/v1/account",
    "/v1/contributions",
    "/v1/moderation",
    "/v1/imports",  # a file of entries an importer uploads (S37)
)
# A route of a session on a path whose reads are public: a person proposed (S24).
_SESSION_ROUTES = frozenset({("POST", "/v1/persons")})


def problem_response(
    request: Request,
    status: int,
    detail: str | None = None,
    headers: dict[str, str] | None = None,
    *,
    errors: list[ValidationIssue] | None = None,
    retry_after_s: int | None = None,
    existing_id: UUID | None = None,
) -> JSONResponse:
    """Build a problem details response."""
    problem = Problem(
        type="about:blank",
        title=HTTPStatus(status).phrase,
        status=status,
        instance=request.url.path,
        detail=detail,
        request_id=getattr(request.state, "request_id", None),
        errors=errors,
        retry_after_s=retry_after_s,
        existing_id=existing_id,
    )
    # An error is never worth indexing, wherever it comes from (roadmap R05). It carries the
    # security headers of every answer itself: the one of an unhandled error is built outside
    # the middleware that adds them (roadmap S16). A refusal on a route of a session is no
    # more stored than its answers (S19, S20).
    private = (
        request.url.path.startswith(_SESSION_PATHS)
        or (request.method, request.url.path) in _SESSION_ROUTES
    )
    return JSONResponse(
        problem.model_dump(mode="json", exclude_none=True),
        status_code=status,
        media_type=PROBLEM_JSON,
        headers={
            **(headers or {}),
            "X-Robots-Tag": "noindex",
            **({"Cache-Control": "no-store"} if private else {}),
            **ANSWER_HEADERS,
        },
    )


async def _http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        raise TypeError(exc)
    detail = exc.detail if isinstance(exc.detail, str) else None
    headers = dict(exc.headers) if exc.headers else None
    retry_after_s = exc.retry_after_s if isinstance(exc, RetryLaterError) else None
    errors = [exc.issue] if isinstance(exc, FieldConflictError | FieldRefusedError) else None
    if isinstance(exc, FileRefusedError):
        errors = exc.issues
    existing_id = exc.existing_id if isinstance(exc, FieldConflictError) else None
    return problem_response(
        request,
        exc.status_code,
        detail=detail,
        headers=headers,
        errors=errors,
        retry_after_s=retry_after_s,
        existing_id=existing_id,
    )


def _location(error: dict[str, Any]) -> list[str | int]:
    """Where a request failed, in names the route wrote. The name of a field the route does
    not know was written by the sender, like a value: it is left out."""
    location = list(error["loc"])
    return location[:-1] if error["type"] == "extra_forbidden" else location


async def _validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise TypeError(exc)
    # Only location, message and type: never echo the submitted input back.
    errors = [
        ValidationIssue(loc=_location(error), msg=error["msg"], type=error["type"])
        for error in exc.errors()
    ]
    return problem_response(
        request,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        detail=_VALIDATION_FAILED,
        errors=errors,
    )


async def _unhandled_exception_handler(request: Request, _exc: Exception) -> JSONResponse:
    return problem_response(
        request, HTTPStatus.INTERNAL_SERVER_ERROR, detail="An unexpected error occurred."
    )


def register_error_handlers(app: FastAPI) -> None:
    """Make every error leave the API as a problem details document."""
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_exception_handler)
    app.add_exception_handler(Exception, _unhandled_exception_handler)
