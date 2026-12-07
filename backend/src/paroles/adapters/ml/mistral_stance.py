# SPDX-License-Identifier: AGPL-3.0-or-later
"""The production stance classifier: a Mistral model through its API (roadmap S10, ADR-0017).

One chat completion per passage, at temperature 0 with a fixed seed and reasoning off, whose
answer must follow a strict JSON schema. The evidence comes back as a quote, located in the
passage by :func:`paroles.domain.stance.parse_stance_output`.
"""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import structlog
from pydantic import SecretStr
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)
from tenacity.wait import wait_base

from paroles.adapters.ml.stance_prompt import StancePrompt
from paroles.domain.errors import ConfigurationError
from paroles.domain.hypothesis import hypothesis_hash
from paroles.domain.stance import (
    ClassifierRefusedError,
    InvalidStanceOutputError,
    LlmUsage,
    StanceInput,
    StanceOutcome,
    StanceResult,
    parse_stance_output,
)
from paroles.settings import Settings

logger = structlog.get_logger(__name__)

ENGINE = "mistral"
PROMPT = Path(__file__).parent / "prompts" / "stance_v1.md"
# Sent instead of a key when replaying cassettes: the replaying transport never forwards it.
_REPLAY_KEY = SecretStr("replaying-cassettes-needs-no-key")
# A refused answer is sent back once with the reason; a second refusal is an error.
ANSWERS = 2
UNREACHABLE = "unreachable"
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERROR = 500


class _RetryableError(Exception):
    """A rate limit or a server error: worth another attempt after a pause."""


SEED = 20261207
MAX_TOKENS = 400


class MistralStanceClassifier:
    """Args:
    client: The HTTP client (its transport may replay cassettes).
    api_key: Sent as a bearer token; never logged.
    model: A versioned model name; it is the ``engine_version`` of every judgment.
    prompt: The versioned prompt.
    price_*_eur_per_mtok: Euros per million tokens, to account for each call.
    reasoning_effort: ``none`` for the production model; a reasoning model takes another.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: SecretStr,
        base_url: str,
        model: str,
        prompt: StancePrompt,
        price_input_eur_per_mtok: float,
        price_output_eur_per_mtok: float,
        reasoning_effort: str = "none",
        temperature: float = 0.0,
        max_tokens: int = MAX_TOKENS,
        max_attempts: int = 4,
        wait: wait_base | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._client = client
        self._api_key = api_key
        self._url = f"{base_url.rstrip('/')}/v1/chat/completions"
        self._model = model
        self._prompt = prompt
        self._prices = (price_input_eur_per_mtok, price_output_eur_per_mtok)
        self._reasoning_effort = reasoning_effort
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._max_attempts = max_attempts
        self._wait = wait or wait_exponential_jitter(initial=1, max=30)
        self._clock = clock

    @property
    def engine(self) -> str:
        return ENGINE

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._client.aclose()

    @property
    def engine_version(self) -> str:
        return self._model

    @property
    def prompt_version(self) -> str:
        return self._prompt.version

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        started = self._clock()
        messages = [
            {"role": "system", "content": self._prompt.system},
            {"role": "user", "content": self._prompt.user_message(hypothesis, passage)},
        ]
        tokens_in = tokens_out = answers = 0
        result: StanceResult | None = None
        error: str | None = None
        while result is None and answers < ANSWERS:
            try:
                body = await self._complete(messages)
            except (_RetryableError, httpx.TransportError):
                error = UNREACHABLE
                break
            except ConfigurationError as refused:
                # The answers before the refusal were paid for: the caller records them.
                paid = self._usage(tokens_in, tokens_out, answers, started)
                raise ClassifierRefusedError(str(refused), usage=paid) from None
            used_in, used_out = _usage(body)
            tokens_in, tokens_out, answers = tokens_in + used_in, tokens_out + used_out, answers + 1
            content = _content(body)
            try:
                result, error = parse_stance_output(content, passage.text), None
            except InvalidStanceOutputError as refused:
                error = refused.reason.value
                messages += [
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": self._prompt.correction_message(error)},
                ]
        usage = self._usage(tokens_in, tokens_out, answers, started)
        outcome = StanceOutcome(result=result, error=error, usage=usage)
        self._log(hypothesis, outcome)
        return outcome

    def _usage(self, tokens_in: int, tokens_out: int, answers: int, started: float) -> LlmUsage:
        price_in, price_out = self._prices
        return LlmUsage(
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            cost_eur=(tokens_in * price_in + tokens_out * price_out) / 1_000_000,
            attempts=answers,
            latency_s=self._clock() - started,
        )

    def _log(self, hypothesis: str, outcome: StanceOutcome) -> None:
        """One event per classification; never the key, the hypothesis or any text.

        Token counts are named ``usage_*``: the log filter masks any field named like a token.
        """
        usage = outcome.usage
        logger.info(
            "stance_classified",
            engine=ENGINE,
            engine_version=self._model,
            prompt_version=self._prompt.version,
            hypothesis_hash=hypothesis_hash(hypothesis),
            label=None if outcome.result is None else outcome.result.label.value,
            error=outcome.error,
            usage_in=usage.input_tokens,
            usage_out=usage.output_tokens,
            cost_eur=usage.cost_eur,
            attempts=usage.attempts,
            latency_ms=round(usage.latency_s * 1000),
        )

    async def _complete(self, messages: list[dict[str, str]]) -> dict[str, Any]:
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
                return await self._post(messages)
        raise _RetryableError("no attempt made")  # pragma: no cover (the loop always returns)

    async def _post(self, messages: list[dict[str, str]]) -> dict[str, Any]:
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
                    "json_schema": {
                        "name": "stance",
                        "schema": self._prompt.schema,
                        "strict": True,
                    },
                },
            },
            headers={"Authorization": f"Bearer {self._api_key.get_secret_value()}"},
        )
        status = response.status_code
        if status == _HTTP_TOO_MANY_REQUESTS or status >= _HTTP_SERVER_ERROR:
            raise _RetryableError(f"HTTP {status}")
        if response.is_error:
            # The same request would fail for every passage (key, model, billing, schema): stop.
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


def mistral_stance(
    settings: Settings,
    *,
    model: str | None = None,
    prices: tuple[float, float] | None = None,
    examples: bool = True,
    reasoning_effort: str = "none",
    transport: httpx.AsyncBaseTransport | None = None,
    replay: bool = False,
    prompt_path: Path = PROMPT,
) -> MistralStanceClassifier:
    """The classifier of the settings, or of ``model`` at ``prices`` (euros per million tokens).

    ``transport`` replaces the network (cassettes); with ``replay``, no key is needed.

    Raises:
        ConfigurationError: Without a key for live calls or recording, or for another model
            than the settings' without its prices.
    """
    key = settings.mistral_api_key
    if key is None and not replay:
        raise ConfigurationError(
            "the Mistral classifier needs PAROLES_MISTRAL_API_KEY (in .env) to call the API "
            "or to record cassettes; replaying cassettes needs none"
        )
    if model is not None and model != settings.stance_model and prices is None:
        raise ConfigurationError(f"no price for {model}: give its prices in euros per Mtok")
    price_in, price_out = prices or (
        settings.stance_price_input_eur_per_mtok,
        settings.stance_price_output_eur_per_mtok,
    )
    return MistralStanceClassifier(
        httpx.AsyncClient(transport=transport, timeout=settings.mistral_timeout_s),
        api_key=_REPLAY_KEY if key is None else key,
        base_url=settings.mistral_base_url,
        model=model or settings.stance_model,
        prompt=StancePrompt.load(prompt_path, examples=examples),
        price_input_eur_per_mtok=price_in,
        price_output_eur_per_mtok=price_out,
        reasoning_effort=reasoning_effort,
        max_attempts=settings.mistral_max_attempts,
    )
