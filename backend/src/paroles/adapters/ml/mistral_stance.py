# SPDX-License-Identifier: AGPL-3.0-or-later
"""The production stance classifier: a Mistral model through its API (roadmap S10, ADR-0017).

One chat completion per passage (:mod:`paroles.adapters.ml.mistral_chat`), whose answer must
follow a strict JSON schema. The evidence comes back as a quote, located in the passage by
:func:`paroles.domain.stance.parse_stance_output`.
"""

import time
from collections.abc import Callable
from pathlib import Path

import httpx
import structlog
from pydantic import SecretStr
from tenacity.wait import wait_base

from paroles.adapters.ml.mistral_chat import (
    ENGINE,
    REPLAY_KEY,
    AnswerRefusedError,
    ChatRefusedError,
    MistralChat,
)
from paroles.adapters.ml.stance_prompt import StancePrompt
from paroles.domain.errors import ConfigurationError
from paroles.domain.hypothesis import hypothesis_hash
from paroles.domain.stance import (
    ClassifierRefusedError,
    InvalidStanceOutputError,
    StanceInput,
    StanceOutcome,
    StanceResult,
    parse_stance_output,
)
from paroles.ports.tracing import LlmTracer
from paroles.settings import Settings

logger = structlog.get_logger(__name__)

PROMPT = Path(__file__).parent / "prompts" / "stance_v2.md"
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
        tracer: LlmTracer | None = None,
    ) -> None:
        self._chat = MistralChat(
            client,
            api_key=api_key,
            base_url=base_url,
            model=model,
            price_input_eur_per_mtok=price_input_eur_per_mtok,
            price_output_eur_per_mtok=price_output_eur_per_mtok,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            temperature=temperature,
            max_attempts=max_attempts,
            wait=wait,
            clock=clock,
            tracer=tracer,
        )
        self._prompt = prompt

    @property
    def engine(self) -> str:
        return ENGINE

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._chat.aclose()

    @property
    def engine_version(self) -> str:
        return self._chat.model

    @property
    def prompt_version(self) -> str:
        return self._prompt.version

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        def check(content: str) -> StanceResult:
            try:
                return parse_stance_output(content, passage.text)
            except InvalidStanceOutputError as refused:
                raise AnswerRefusedError(refused.reason.value) from None

        messages = [
            {"role": "system", "content": self._prompt.system},
            {"role": "user", "content": self._prompt.user_message(hypothesis, passage)},
        ]
        try:
            exchange = await self._chat.exchange(
                messages,
                name="stance",
                prompt_version=self._prompt.version,
                schema=self._prompt.schema,
                check=check,
                correction=self._prompt.correction_message,
            )
        except ChatRefusedError as refused:
            raise ClassifierRefusedError(str(refused), usage=refused.usage) from None
        outcome = StanceOutcome(result=exchange.result, error=exchange.error, usage=exchange.usage)
        self._log(hypothesis, outcome)
        return outcome

    def _log(self, hypothesis: str, outcome: StanceOutcome) -> None:
        """One event per classification; never the key, the hypothesis or any text.

        Token counts are named ``usage_*``: the log filter masks any field named like a token.
        """
        usage = outcome.usage
        logger.info(
            "stance_classified",
            engine=ENGINE,
            engine_version=self._chat.model,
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
    tracer: LlmTracer | None = None,
) -> MistralStanceClassifier:
    """The classifier of the settings, or of ``model`` at ``prices`` (euros per million tokens).

    ``transport`` replaces the network (cassettes); with ``replay``, no key is needed.
    ``tracer`` is told of every call.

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
        api_key=REPLAY_KEY if key is None else key,
        base_url=settings.mistral_base_url,
        model=model or settings.stance_model,
        prompt=StancePrompt.load(prompt_path, examples=examples),
        price_input_eur_per_mtok=price_in,
        price_output_eur_per_mtok=price_out,
        reasoning_effort=reasoning_effort,
        max_attempts=settings.mistral_max_attempts,
        tracer=tracer,
    )
