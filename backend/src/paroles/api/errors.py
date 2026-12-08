# SPDX-License-Identifier: AGPL-3.0-or-later
"""Error responses as ``application/problem+json`` (RFC 9457)."""

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_JSON = "application/problem+json"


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


def problem_response(
    request: Request,
    status: int,
    detail: str | None = None,
    headers: dict[str, str] | None = None,
    **extensions: Any,
) -> JSONResponse:
    """Build a problem details response; ``extensions`` become extra members."""
    body: dict[str, Any] = {
        "type": "about:blank",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "instance": request.url.path,
    }
    if detail is not None:
        body["detail"] = detail
    request_id = getattr(request.state, "request_id", None)
    if request_id is not None:
        body["request_id"] = request_id
    body.update(extensions)
    # An error is never worth indexing, wherever it comes from (roadmap R05).
    return JSONResponse(
        body,
        status_code=status,
        media_type=PROBLEM_JSON,
        headers={**(headers or {}), "X-Robots-Tag": "noindex"},
    )


async def _http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        raise TypeError(exc)
    detail = exc.detail if isinstance(exc.detail, str) else None
    headers = dict(exc.headers) if exc.headers else None
    extensions = {"retry_after_s": exc.retry_after_s} if isinstance(exc, RetryLaterError) else {}
    return problem_response(request, exc.status_code, detail=detail, headers=headers, **extensions)


async def _validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise TypeError(exc)
    # Only location, message and type: never echo the submitted input back.
    errors = [
        {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]
    return problem_response(
        request,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        detail="Request validation failed.",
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
