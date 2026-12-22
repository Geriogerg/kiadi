# SPDX-License-Identifier: AGPL-3.0-or-later
"""Guards of every answer, every request body and the open streams (roadmap S16, ADR-0028).

Every answer carries the security headers of ``paroles.api.errors.ANSWER_HEADERS``. A request
body is bounded: uvicorn sets no limit of its own, and a body the routes refuse is not counted
by the rate limits. A client holds few streams at once: each one keeps a database connection
and pays a model for as long as it runs. A request that changes an account comes from the site
(S19, ADR-0032).
"""

from collections import Counter
from collections.abc import Mapping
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


def require_trusted_origin(request: Request) -> None:
    """Refuse (403) a request to an account route that a page of another origin sent: the
    defence against a forged request carrying the reader's cookie (ADR-0032). Every browser
    sends an Origin with a POST, so a request without one is refused too. Checked on every
    route that changes something; a GET changes nothing.
    """
    if request.headers.get("origin") not in request.app.state.trusted_origins:
        raise HTTPException(HTTPStatus.FORBIDDEN, detail="This request must come from the site.")


class LimitBody:
    """Refuse a request body over ``max_bytes`` with 413: on the length it declares, before a
    byte is read; else when what was read passes the limit. A route of ``larger`` (method,
    path) takes the body it names instead: the upload of a file of entries (S37)."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_bytes: int,
        larger: Mapping[tuple[str, str], int] | None = None,
    ) -> None:
        self._app = app
        self._max_bytes = max_bytes
        self._larger = dict(larger or {})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        limit = self._larger.get((scope["method"], scope["path"]), self._max_bytes)
        detail = f"The request body must hold at most {limit} bytes."
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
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
                if read > limit:
                    # Raised where the route reads its body: answered like any refusal.
                    raise HTTPException(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, detail=detail)
            return message

        await self._app(scope, bounded, send)


class ClientSlots:
    """The places each client holds at once, ``limit`` at most. Kept in this process's memory:
    with several processes, each one counts its own."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._held: Counter[str] = Counter()

    def take(self, client: str) -> bool:
        """Hold one more place for ``client``, unless it holds them all."""
        if self._held[client] >= self._limit:
            return False
        self._held[client] += 1
        return True

    def release(self, client: str) -> None:
        """Give back a place ``client`` took."""
        self._held[client] -= 1
        if self._held[client] <= 0:
            del self._held[client]  # a client that left leaves nothing behind
