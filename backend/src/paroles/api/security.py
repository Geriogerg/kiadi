# SPDX-License-Identifier: AGPL-3.0-or-later
"""Guards of every answer and every request body (roadmap S16, ADR-0028).

Every answer carries the security headers of ``paroles.api.errors.ANSWER_HEADERS``. A request
body is bounded: uvicorn sets no limit of its own, and a body the routes refuse is not counted
by the rate limits.
"""

from http import HTTPStatus

from fastapi import HTTPException
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from paroles.api.errors import ANSWER_HEADERS, problem_response

_POLICY = "Content-Security-Policy"
# The interactive documentation (development only) is a page whose scripts come from
# elsewhere: the policy of the data answers would leave it blank.
_PAGES = ("/docs", "/redoc")


def protect(headers: MutableHeaders, path: str) -> None:
    """Add the security headers of an answer to ``path``."""
    for name, value in ANSWER_HEADERS.items():
        if name != _POLICY or not path.startswith(_PAGES):
            headers[name] = value


class LimitBody:
    """Refuse a request body over ``max_bytes`` with 413: on the length it declares, before a
    byte is read; else when what was read passes the limit."""

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        detail = f"The request body must hold at most {self._max_bytes} bytes."
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > self._max_bytes:
            refusal = problem_response(
                Request(scope), HTTPStatus.REQUEST_ENTITY_TOO_LARGE, detail=detail
            )
            await refusal(scope, receive, send)
            return
        read = 0

        async def bounded() -> Message:
            nonlocal read
            message = await receive()
            if message["type"] == "http.request":
                read += len(message.get("body", b""))
                if read > self._max_bytes:
                    # Raised where the route reads its body: answered like any refusal.
                    raise HTTPException(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, detail=detail)
            return message

        await self._app(scope, bounded, send)
