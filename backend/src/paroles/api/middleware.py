# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request logging with a request id propagated to logs and to the response."""

import re
import time
from http import HTTPStatus
from uuid import uuid4

import structlog
from starlette.middleware.base import RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from paroles.api.security import protect

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

logger = structlog.get_logger(__name__)


def _request_id(request: Request) -> str:
    incoming = request.headers.get(REQUEST_ID_HEADER, "")
    return incoming if _SAFE_REQUEST_ID.fullmatch(incoming) else uuid4().hex


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def _count(request: Request, status: int, start: float) -> None:
    """One more request in the metrics, under the template of its route (never its path)."""
    route = request.scope.get("route")
    request.app.state.metrics.observe(
        method=request.method,
        route=getattr(route, "path", None),
        status=status,
        seconds=time.perf_counter() - start,
    )


async def log_requests(request: Request, call_next: RequestResponseEndpoint) -> Response:
    """Log one line per request (method, path, status, duration); the query string is not logged."""
    request_id = _request_id(request)
    request.state.request_id = request_id
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)
    method, path = request.method, request.url.path
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as error:
        logger.exception("request_failed", method=method, path=path, duration_ms=_elapsed_ms(start))
        request.app.state.errors.report(error, request_id=request_id)
        _count(request, HTTPStatus.INTERNAL_SERVER_ERROR, start)
        raise
    response.headers[REQUEST_ID_HEADER] = request_id
    protect(response.headers, path)
    _count(request, response.status_code, start)
    logger.info(
        "request",
        method=method,
        path=path,
        status=response.status_code,
        duration_ms=_elapsed_ms(start),
    )
    return response
