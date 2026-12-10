# SPDX-License-Identifier: AGPL-3.0-or-later
"""The production summary writer: a Mistral model through its API (roadmap S11, ADR-0010).

One chat completion per summary (:mod:`paroles.adapters.ml.mistral_chat`), whose answer must
follow a strict JSON schema. The answer is checked by
:func:`paroles.domain.summary.parse_summary_output`: a sentence that cites a passage it was not
given, or quotes what its passages do not say word for word, is sent back once with the reason.
The summary is written by the stance model, at its prices.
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
from paroles.adapters.ml.summary_prompt import SummaryPrompt
from paroles.domain.errors import ConfigurationError
from paroles.domain.hypothesis import hypothesis_hash
from paroles.domain.summary import (
    InvalidSummaryError,
    Summary,
    SummaryOutcome,
    SummaryPassage,
    WriterRefusedError,
    parse_summary_output,
)
from paroles.ports.tracing import LlmTracer
from paroles.settings import Settings

logger = structlog.get_logger(__name__)

PROMPT = Path(__file__).parent / "prompts" / "summary_v1.md"
# Five short sentences with their references, and room for a verbose model.
MAX_TOKENS = 700


class MistralSummaryWriter:
    """Args:
    client: The HTTP client.
    api_key: Sent as a bearer token; never logged.
    model: A versioned model name; it is the ``engine_version`` of every summary.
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
        prompt: SummaryPrompt,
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

    @property
    def prompt(self) -> SummaryPrompt:
        return self._prompt

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._chat.aclose()

    async def write(self, hypothesis: str, passages: Sequence[SummaryPassage]) -> SummaryOutcome:
        """The summary of ``passages`` for the hypothesis, checked against them.

        Raises:
            WriterRefusedError: If Mistral refuses the request (key, model, billing), with what
                was paid before.
        """
        refs = self._prompt.refs(passages)
        given = {item.passage_id: item.text for item in passages}

        def check(content: str) -> Summary:
            try:
                return parse_summary_output(content, refs, given)
            except InvalidSummaryError as refused:
                raise AnswerRefusedError(refused.reason.value) from None

        messages = [
            {"role": "system", "content": self._prompt.system},
            {"role": "user", "content": self._prompt.user_message(hypothesis, passages)},
        ]
        try:
            exchange = await self._chat.exchange(
                messages,
                name="summary",
                prompt_version=self._prompt.version,
                schema=self._prompt.schema,
                check=check,
                correction=self._prompt.correction_message,
            )
        except ChatRefusedError as refused:
            raise WriterRefusedError(str(refused), usage=refused.usage) from None
        outcome = SummaryOutcome(
            summary=exchange.result, error=exchange.error, usage=exchange.usage
        )
        self._log(hypothesis, len(passages), outcome)
        return outcome

    def _log(self, hypothesis: str, passages: int, outcome: SummaryOutcome) -> None:
        """One event per summary; never the key, the hypothesis or any text.

        Token counts are named ``usage_*``: the log filter masks any field named like a token.
        """
        usage = outcome.usage
        logger.info(
            "summary_written",
            engine=ENGINE,
            engine_version=self._chat.model,
            prompt_version=self._prompt.version,
            hypothesis_hash=hypothesis_hash(hypothesis),
            passages=passages,
            sentences=None if outcome.summary is None else len(outcome.summary.sentences),
            error=outcome.error,
            usage_in=usage.input_tokens,
            usage_out=usage.output_tokens,
            cost_eur=usage.cost_eur,
            attempts=usage.attempts,
            latency_ms=round(usage.latency_s * 1000),
        )


def mistral_summary(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    tracer: LlmTracer | None = None,
    prompt_path: Path = PROMPT,
) -> MistralSummaryWriter:
    """The summary writer of the settings: the stance model, at its prices.

    ``transport`` replaces the network (tests); ``tracer`` is told of every call.

    Raises:
        ConfigurationError: Without ``PAROLES_MISTRAL_API_KEY``.
    """
    key = settings.mistral_api_key
    if key is None:
        raise ConfigurationError("the summary writer needs PAROLES_MISTRAL_API_KEY (in .env)")
    return MistralSummaryWriter(
        httpx.AsyncClient(transport=transport, timeout=settings.mistral_timeout_s),
        api_key=key,
        base_url=settings.mistral_base_url,
        model=settings.stance_model,
        prompt=SummaryPrompt.load(prompt_path),
        price_input_eur_per_mtok=settings.stance_price_input_eur_per_mtok,
        price_output_eur_per_mtok=settings.stance_price_output_eur_per_mtok,
        max_attempts=settings.mistral_max_attempts,
        tracer=tracer,
    )
