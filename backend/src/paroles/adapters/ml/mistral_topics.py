# SPDX-License-Identifier: AGPL-3.0-or-later
"""The arbiter of themes: a Mistral model through its API (roadmap S14, ADR-0017).

One chat completion per passage whose themes similarity could not call
(:mod:`paroles.adapters.ml.mistral_chat`). The answer follows a strict JSON schema that lists
the candidate slugs: the model gives labels only, never text.
"""

import time
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx
import structlog
from pydantic import SecretStr
from tenacity.wait import wait_base

from paroles.adapters.ml.mistral_chat import (
    ENGINE,
    AnswerRefusedError,
    ChatRefusedError,
    MistralChat,
)
from paroles.adapters.ml.topics_prompt import TopicsPrompt, answer_schema
from paroles.domain.errors import ConfigurationError
from paroles.domain.registry import RegistryTopic
from paroles.domain.topics import (
    ArbiterRefusedError,
    InvalidTopicsOutputError,
    parse_topics_output,
)
from paroles.ports.topics import ArbiterOutcome
from paroles.ports.tracing import LlmTracer
from paroles.settings import Settings

logger = structlog.get_logger(__name__)

PROMPT = Path(__file__).parent / "prompts" / "topics_v1.md"
# A list of slugs: a few dozen tokens at most.
MAX_TOKENS = 120


class MistralTopicArbiter:
    """Args:
    client: The HTTP client (its transport may be simulated).
    api_key: Sent as a bearer token; never logged.
    model: A versioned model name; it is the ``engine_version`` of what it decides.
    prompt: The versioned prompt.
    price_*_eur_per_mtok: Euros per million tokens, to account for each call.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: SecretStr,
        base_url: str,
        model: str,
        prompt: TopicsPrompt,
        price_input_eur_per_mtok: float,
        price_output_eur_per_mtok: float,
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
            max_attempts=max_attempts,
            wait=wait,
            clock=clock,
            tracer=tracer,
        )
        self._prompt = prompt

    @property
    def engine(self) -> str:
        return ENGINE

    @property
    def engine_version(self) -> str:
        return self._chat.model

    @property
    def prompt_version(self) -> str:
        return self._prompt.version

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._chat.aclose()

    async def arbitrate(self, passage: str, candidates: Sequence[RegistryTopic]) -> ArbiterOutcome:
        """Which of ``candidates`` the passage is about.

        Raises:
            ArbiterRefusedError: If Mistral refuses the request (key, model, billing), with
                what was paid before.
        """
        slugs = [topic.slug for topic in candidates]

        def check(content: str) -> frozenset[str]:
            try:
                return parse_topics_output(content, slugs)
            except InvalidTopicsOutputError as refused:
                raise AnswerRefusedError(refused.reason.value) from None

        messages = [
            {"role": "system", "content": self._prompt.system},
            {"role": "user", "content": self._prompt.user_message(passage, candidates)},
        ]
        try:
            exchange = await self._chat.exchange(
                messages,
                name="topics",
                prompt_version=self._prompt.version,
                schema=answer_schema(slugs),
                check=check,
                correction=self._prompt.correction_message,
            )
        except ChatRefusedError as refused:
            raise ArbiterRefusedError(str(refused), usage=refused.usage) from None
        usage = exchange.usage
        # One event per call; never the key or any text. Token counts are named ``usage_*``:
        # the log filter masks any field named like a token.
        logger.info(
            "topics_arbitrated",
            engine=ENGINE,
            engine_version=self._chat.model,
            prompt_version=self._prompt.version,
            candidates=len(slugs),
            kept=None if exchange.result is None else len(exchange.result),
            error=exchange.error,
            usage_in=usage.input_tokens,
            usage_out=usage.output_tokens,
            cost_eur=usage.cost_eur,
            attempts=usage.attempts,
            latency_ms=round(usage.latency_s * 1000),
        )
        return ArbiterOutcome(chosen=exchange.result, error=exchange.error, usage=usage)


def mistral_topics(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    tracer: LlmTracer | None = None,
    prompt_path: Path = PROMPT,
) -> MistralTopicArbiter:
    """The arbiter of the settings: the stance model, at its prices.

    ``transport`` replaces the network (tests); ``tracer`` is told of every call.

    Raises:
        ConfigurationError: Without ``PAROLES_MISTRAL_API_KEY``.
    """
    key = settings.mistral_api_key
    if key is None:
        raise ConfigurationError("the arbiter of themes needs PAROLES_MISTRAL_API_KEY (in .env)")
    return MistralTopicArbiter(
        httpx.AsyncClient(transport=transport, timeout=settings.mistral_timeout_s),
        api_key=key,
        base_url=settings.mistral_base_url,
        model=settings.stance_model,
        prompt=TopicsPrompt.load(prompt_path),
        price_input_eur_per_mtok=settings.stance_price_input_eur_per_mtok,
        price_output_eur_per_mtok=settings.stance_price_output_eur_per_mtok,
        max_attempts=settings.mistral_max_attempts,
        tracer=tracer,
    )
