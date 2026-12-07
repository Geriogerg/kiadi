# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cassettes: API exchanges recorded once, then replayed without network or key (S10, ADR-0017).

A cassette is a JSON Lines file, one exchange per line: the request (method, path, JSON body)
and the response (status, JSON body). Headers are never stored: neither the key the request
carried nor the provider's identifiers. A request is found again by the hash of its method,
path and canonical body (keys sorted), so the host and the order of the keys do not matter.

Replaying refuses a request the cassette does not hold: the prompt, the model or the cases
changed since the recording, and the cassette must be recorded again. Recording starts the
cassette afresh at its first answer and never answers from it: every request reaches the real
API, so that a retry gets a new answer (the transport cannot tell a usable answer from a 200
the client will retry). Successes (2xx) are written, and the last one written for a request is
the one replayed; an error (a rate limit, a server error, a refusal) goes back to the caller
unwritten, so a recording refused before any answer erases nothing. Home-made, to add no
dependency.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx

from paroles.domain.errors import ConfigurationError


def _canonical(body: bytes) -> Any:
    try:
        return json.loads(body) if body else None
    except ValueError:
        return body.decode("utf-8", errors="replace")


def _key(method: str, path: str, body: Any) -> str:
    text = json.dumps([method, path, body], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class CassetteTransport(httpx.AsyncBaseTransport):
    """Args:
    path: The cassette file.
    record: Start the cassette afresh and send new requests to ``real``.
    real: The network (by default ``httpx.AsyncHTTPTransport``), used only when recording.
    """

    def __init__(
        self, path: Path, *, record: bool = False, real: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._path = path
        self._record = record
        self._real = real
        self._exchanges: dict[str, dict[str, Any]] = {}
        # Recording rewrites the cassette from its first answer on: a recording refused before
        # any call (no key) leaves the cassette as it was.
        self._fresh = record
        if not record and path.exists():
            # One exchange per "\n": splitlines() would also cut at a U+2028 inside a text.
            lines = path.read_text(encoding="utf-8").split("\n")
            for line in filter(None, lines):  # the last answer wins
                exchange = json.loads(line)
                request = exchange["request"]
                key = _key(request["method"], request["path"], request["body"])
                self._exchanges[key] = exchange["response"]

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = _canonical(await request.aread())
        key = _key(request.method, request.url.path, body)
        if self._record:
            response = await self._call(request, body)
            if httpx.codes.is_success(response["status"]):
                self._write(request, body, response)
            return self._response(response)
        if key not in self._exchanges:
            raise ConfigurationError(
                f"{self._path} holds no answer to this request (the prompt, the model or "
                "the cases changed): re-record the cassette with --record"
            )
        return self._response(self._exchanges[key])

    @staticmethod
    def _response(response: dict[str, Any]) -> httpx.Response:
        if "text" in response:
            return httpx.Response(response["status"], text=response["text"])
        return httpx.Response(response["status"], json=response["body"])

    async def _call(self, request: httpx.Request, body: Any) -> dict[str, Any]:
        if self._real is None:
            self._real = httpx.AsyncHTTPTransport()
        answer = await self._real.handle_async_request(request)
        content = await answer.aread()
        await answer.aclose()
        response: dict[str, Any] = {"status": answer.status_code}
        try:
            response["body"] = json.loads(content)
        except ValueError:  # an error page of a proxy: passed on as it came
            response["text"] = content.decode("utf-8", errors="replace")
        return response

    def _write(self, request: httpx.Request, body: Any, response: dict[str, Any]) -> None:
        exchange = {
            "request": {"method": request.method, "path": request.url.path, "body": body},
            "response": response,
        }
        if self._fresh:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text("", encoding="utf-8")
            self._fresh = False
        with self._path.open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(exchange, ensure_ascii=False, separators=(",", ":")) + "\n")

    async def aclose(self) -> None:
        if self._real is not None:
            await self._real.aclose()
