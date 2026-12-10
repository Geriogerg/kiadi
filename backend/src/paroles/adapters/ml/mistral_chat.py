# SPDX-License-Identifier: AGPL-3.0-or-later
"""A chat with a Mistral model whose answer is checked (roadmap S10, S11, ADR-0017).

The stance classifier and the summary writer talk to the model the same way: chat completions
at temperature 0 with a fixed seed and reasoning off, whose answer must follow a strict JSON
schema. Rate limits, server errors and network failures are retried after a pause. An answer
the caller's check refuses is sent back once with the reason; a second refusal is an error.
Every answer is paid for: the exchange accounts for its tokens, euros and time.
"""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)
from tenacity.wait import wait_base

from paroles.domain.errors import ConfigurationError
from paroles.domain.stance import LlmUsage
from paroles.ports.tracing import LlmCall, LlmTracer

ENGINE = "mistral"
# Sent instead of a key when replaying cassettes: the replaying transport never forwards it.
REPLAY_KEY = SecretStr("replaying-cassettes-needs-no-key")
# A refused answer is sent back once with the reason; a second refusal is an error.
ANSWERS = 2
UNREACHABLE = "unreachable"
# How a traced exchange ended when it has no error code of its own.
ANSWERED, REFUSED = "ok", "refused"
SEED = 20261207
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERROR = 500

Message = dict[str, str]


class _RetryableError(Exception):
    """A rate limit or a server error: worth another attempt after a pause."""


class AnswerRefusedError(Exception):
    """The caller's check refuses an answer; ``reason`` is the code the correction explains."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ChatRefusedError(ConfigurationError):
    """Mistral refused the request (key, model, billing, schema): every request would fail the
    same way. ``usage`` is what the exchange had already paid before the refusal."""

    def __init__(self, message: str, *, usage: LlmUsage) -> None:
        super().__init__(message)
        self.usage = usage


@dataclass(frozen=True, slots=True)
class Exchange[T]:
    """The checked answer, or why there is none (a refusal code or ``unreachable``), and what
    every answer cost."""

    result: T | None
    error: str | None
    usage: LlmUsage


class MistralChat:
    """Args:
    client: The HTTP client (its transport may replay cassettes).
    api_key: Sent as a bearer token; never logged.
    model: A versioned model name: the ``engine_version`` of what it writes.
    price_*_eur_per_mtok: Euros per million tokens, to account for each answer.
    reasoning_effort: ``none`` for the production model; a reasoning model takes another.
    tracer: Told of every exchange and what it cost, never of its text (roadmap S16).
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: SecretStr,
        base_url: str,
        model: str,
        price_input_eur_per_mtok: float,
        price_output_eur_per_mtok: float,
        max_tokens: int,
        reasoning_effort: str = "none",
        temperature: float = 0.0,
        max_attempts: int = 4,
        wait: wait_base | None = None,
        clock: Callable[[], float] = time.perf_counter,
        tracer: LlmTracer | None = None,
    ) -> None:
        self._client = client
        self._tracer = tracer
        self._api_key = api_key
        self._url = f"{base_url.rstrip('/')}/v1/chat/completions"
        self._model = model
        self._prices = (price_input_eur_per_mtok, price_output_eur_per_mtok)
        self._max_tokens = max_tokens
        self._reasoning_effort = reasoning_effort
        self._temperature = temperature
        self._max_attempts = max_attempts
        self._wait = wait or wait_exponential_jitter(initial=1, max=30)
        self._clock = clock

    @property
    def model(self) -> str:
        return self._model

    async def aclose(self) -> None:
        """Close the HTTP client, and send the traces that have not left yet."""
        await self._client.aclose()
        if self._tracer is not None:
            await self._tracer.aclose()

    async def exchange[T](
        self,
        messages: list[Message],
        *,
        name: str,
        prompt_version: str,
        schema: Mapping[str, object],
        check: Callable[[str], T],
        correction: Callable[[str], str],
    ) -> Exchange[T]:
        """The answer to ``messages``, as ``check`` reads it.

        ``check`` raises :class:`AnswerRefusedError` to refuse an answer: the model is told
        ``correction(reason)`` and answers once more.

        Raises:
            ChatRefusedError: If Mistral refuses the request itself, with what was paid.
        """
        started = self._clock()
        tokens_in = tokens_out = answers = 0
        result: T | None = None
        error: str | None = None
        while result is None and answers < ANSWERS:
            try:
                body = await self._complete(messages, name, schema)
            except (_RetryableError, httpx.TransportError):
                error = UNREACHABLE
                break
            except ConfigurationError as refused:
                # The answers before the refusal were paid for: the caller records them.
                paid = self._usage(tokens_in, tokens_out, answers, started)
                self._trace(name, prompt_version, paid, REFUSED)
                raise ChatRefusedError(str(refused), usage=paid) from None
            used_in, used_out = _usage(body)
            tokens_in, tokens_out, answers = tokens_in + used_in, tokens_out + used_out, answers + 1
            content = _content(body)
            try:
                result, error = check(content), None
            except AnswerRefusedError as refused:
                error = refused.reason
                messages = [
                    *messages,
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": correction(refused.reason)},
                ]
        usage = self._usage(tokens_in, tokens_out, answers, started)
        self._trace(name, prompt_version, usage, error or ANSWERED)
        return Exchange(result, error, usage)

    def _trace(self, name: str, prompt_version: str, usage: LlmUsage, outcome: str) -> None:
        if self._tracer is not None:
            self._tracer.record(
                LlmCall(
                    name=name,
                    engine=ENGINE,
                    model=self._model,
                    prompt_version=prompt_version,
                    usage=usage,
                    outcome=outcome,
                )
            )

    def _usage(self, tokens_in: int, tokens_out: int, answers: int, started: float) -> LlmUsage:
        price_in, price_out = self._prices
        return LlmUsage(
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            cost_eur=(tokens_in * price_in + tokens_out * price_out) / 1_000_000,
            attempts=answers,
            latency_s=self._clock() - started,
        )

    async def _complete(
        self, messages: list[Message], name: str, schema: Mapping[str, object]
    ) -> dict[str, Any]:
        """One answer, after up to ``max_attempts`` tries on rate limits and server errors.

        Raises:
            _RetryableError, httpx.TransportError: From the last attempt.
        """
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(self._max_attempts),
            wait=self._wait,
            retry=retry_if_exception_type((_RetryableError, httpx.TransportError)),
            reraise=True,
        ):
            with attempt:
                return await self._post(messages, name, schema)
        raise _RetryableError("no attempt made")  # pragma: no cover (the loop always returns)

    async def _post(
        self, messages: list[Message], name: str, schema: Mapping[str, object]
    ) -> dict[str, Any]:
        response = await self._client.post(
            self._url,
            json={
                "model": self._model,
                "messages": messages,
                "temperature": self._temperature,
                "random_seed": SEED,
                "reasoning_effort": self._reasoning_effort,
                "max_tokens": self._max_tokens,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": name, "schema": schema, "strict": True},
                },
            },
            headers={"Authorization": f"Bearer {self._api_key.get_secret_value()}"},
        )
        status = response.status_code
        if status == _HTTP_TOO_MANY_REQUESTS or status >= _HTTP_SERVER_ERROR:
            raise _RetryableError(f"HTTP {status}")
        if response.is_error:
            # The same request would fail every time (key, model, billing, schema): stop.
            raise ConfigurationError(
                f"Mistral refused the request (HTTP {status}, {_error_kind(response)}): check "
                "PAROLES_MISTRAL_API_KEY, the model name and the billing of the account"
            )
        try:
            payload = response.json()
            payload["choices"][0]["message"]["content"]
        except (ValueError, LookupError, TypeError):
            raise _RetryableError(f"HTTP {status} without an answer") from None
        answer: dict[str, Any] = payload
        return answer


def _content(body: dict[str, Any]) -> str:
    """The answer's text: a string, or the text chunks of a reasoning model's answer."""
    content = body["choices"][0]["message"]["content"]
    if isinstance(content, list):
        return "".join(
            chunk.get("text", "")
            for chunk in content
            if isinstance(chunk, dict) and chunk.get("type") == "text"
        )
    return str(content)


def _error_kind(response: httpx.Response) -> str:
    """The error type and code Mistral gives, never its message (it may echo the request)."""
    try:
        body = response.json()
    except ValueError:
        return "no detail"
    if not isinstance(body, dict):
        return "no detail"
    kind = "/".join(str(body[key]) for key in ("type", "code") if body.get(key))
    return kind or "no detail"


def _usage(body: dict[str, Any]) -> tuple[int, int]:
    usage = body.get("usage") or {}
    return int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
