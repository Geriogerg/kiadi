# SPDX-License-Identifier: AGPL-3.0-or-later
"""LLM traces sent to Langfuse (roadmap S16, ADR-0028).

Langfuse takes traces as OpenTelemetry spans over HTTP (``/api/public/otel/v1/traces``); its
former ingestion API is gone since 2026-11-16. One span is a small JSON document: it is posted
with ``httpx``, without the Langfuse SDK nor the OpenTelemetry packages. A span says which
system answered, what it cost and how it ended; it holds no text of the exchange.

The trace of a call is the request it serves: its id is the request id of the logs. Spans
leave from a background task, a batch at a time; a failure is logged and the spans are lost.
"""

import asyncio
import hashlib
import json
import re
import secrets
import time
from collections.abc import Callable
from importlib.metadata import version
from typing import Any
from uuid import uuid4

import httpx
import structlog
from pydantic import SecretStr

from paroles.ports.tracing import LlmCall
from paroles.settings import Settings

logger = structlog.get_logger(__name__)

OK = "ok"
_TRACE_ID = re.compile(r"^[0-9a-f]{32}$")
_SPAN_KIND_CLIENT = 3
_STATUS_OK, _STATUS_ERROR = 1, 2
_NS_PER_S = 1_000_000_000
# Spans kept while Langfuse does not answer; beyond, the oldest are dropped.
_MAX_PENDING = 1000
_TIMEOUT_S = 5.0


def _trace_id(request_id: str) -> str:
    """The request id itself when it has the shape of a trace id (ours have), else its hash."""
    if _TRACE_ID.fullmatch(request_id):
        return request_id
    return hashlib.sha256(request_id.encode()).hexdigest()[:32]


def _text(key: str, value: object) -> dict[str, Any]:
    return {"key": key, "value": {"stringValue": str(value)}}


def _count(key: str, value: int) -> dict[str, Any]:
    # OTLP/JSON writes 64-bit integers as strings.
    return {"key": key, "value": {"intValue": str(value)}}


class LangfuseTracer:
    """An ``LlmTracer`` that posts spans to a Langfuse project.

    Args:
        client: The HTTP client (closed by ``aclose``).
        secret_key: Sent as a bearer token; never logged.
        now_ns: The time a call ended, in nanoseconds since the epoch.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        base_url: str,
        secret_key: SecretStr,
        project_id: str,
        environment: str,
        release: str,
        now_ns: Callable[[], int] = time.time_ns,
    ) -> None:
        self._client = client
        self._url = f"{base_url.rstrip('/')}/api/public/otel/v1/traces"
        self._headers = {
            "Authorization": f"Bearer {secret_key.get_secret_value()}",
            "langfuse-project-id": project_id,
            # Without it, Langfuse shows the spans up to ten minutes late.
            "x-langfuse-ingestion-version": "4",
        }
        self._environment = environment
        self._release = release
        self._now_ns = now_ns
        # Outside a request (a command), the calls of one run are one trace.
        self._run_trace_id = uuid4().hex
        self._pending: list[dict[str, Any]] = []
        self._sending: asyncio.Task[None] | None = None

    def record(self, call: LlmCall) -> None:
        try:
            self._pending.append(self._span(call))
            del self._pending[:-_MAX_PENDING]
            if self._sending is None or self._sending.done():
                self._sending = asyncio.get_running_loop().create_task(self._send_pending())
        except Exception as error:  # a trace is never worth the call it describes
            logger.warning("llm_trace_failed", spans=1, reason=type(error).__name__)

    async def aclose(self) -> None:
        if self._sending is not None:
            try:
                await asyncio.wait_for(self._sending, timeout=_TIMEOUT_S)
            except TimeoutError:
                logger.warning("llm_trace_failed", spans=len(self._pending), reason="timeout")
        await self._client.aclose()

    async def _send_pending(self) -> None:
        """Post what is pending, then what was recorded meanwhile, until nothing is left."""
        while self._pending:
            spans, self._pending = self._pending, []
            try:
                response = await self._client.post(
                    self._url, json=self._document(spans), headers=self._headers
                )
                reason = f"HTTP {response.status_code}" if response.is_error else None
            except httpx.HTTPError as error:
                reason = type(error).__name__
            if reason is not None:
                logger.warning("llm_trace_failed", spans=len(spans), reason=reason)

    def _span(self, call: LlmCall) -> dict[str, Any]:
        usage = call.usage
        ended = self._now_ns()
        request_id = structlog.contextvars.get_contextvars().get("request_id")
        attributes = [
            _text("langfuse.observation.type", "generation"),
            _text("langfuse.observation.model.name", call.model),
            _text(
                "langfuse.observation.usage_details",
                json.dumps({"input": usage.input_tokens, "output": usage.output_tokens}),
            ),
            _count("gen_ai.usage.input_tokens", usage.input_tokens),
            _count("gen_ai.usage.output_tokens", usage.output_tokens),
            _text("langfuse.observation.metadata.engine", call.engine),
            _text("langfuse.observation.metadata.prompt_version", call.prompt_version),
            _text("langfuse.observation.metadata.outcome", call.outcome),
            _text("langfuse.observation.metadata.attempts", usage.attempts),
            # Euros: the cost field of Langfuse is in dollars, so the cost is metadata.
            _text("langfuse.observation.metadata.cost_eur", f"{usage.cost_eur:.8f}"),
            _text("langfuse.environment", self._environment),
            _text("langfuse.release", self._release),
        ]
        status: dict[str, Any] = {"code": _STATUS_OK}
        if call.outcome != OK:
            status = {"code": _STATUS_ERROR, "message": call.outcome}
            attributes += [
                _text("langfuse.observation.level", "ERROR"),
                _text("langfuse.observation.status_message", call.outcome),
            ]
        if isinstance(request_id, str):
            attributes.append(_text("langfuse.trace.metadata.request_id", request_id))
        return {
            "traceId": _trace_id(request_id) if isinstance(request_id, str) else self._run_trace_id,
            "spanId": secrets.token_hex(8),
            "name": call.name,
            "kind": _SPAN_KIND_CLIENT,
            "startTimeUnixNano": str(ended - round(usage.latency_s * _NS_PER_S)),
            "endTimeUnixNano": str(ended),
            "attributes": attributes,
            "status": status,
        }

    def _document(self, spans: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "resourceSpans": [
                {
                    "resource": {"attributes": [_text("service.name", "paroles")]},
                    "scopeSpans": [{"scope": {"name": "paroles.llm"}, "spans": spans}],
                }
            ]
        }


def llm_tracer(
    settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
) -> LangfuseTracer | None:
    """The tracer of the settings; None without ``PAROLES_LANGFUSE_SECRET_KEY``."""
    key, project = settings.langfuse_secret_key, settings.langfuse_project_id
    if key is None or project is None:
        return None
    return LangfuseTracer(
        httpx.AsyncClient(transport=transport, timeout=_TIMEOUT_S),
        base_url=settings.langfuse_base_url,
        secret_key=key,
        project_id=project,
        environment=settings.env,
        release=f"paroles@{version('paroles')}",
    )
