# SPDX-License-Identifier: AGPL-3.0-or-later
"""The production stance classifier: a Mistral model through its API (roadmap S10, ADR-0017).

One chat completion per passage, at temperature 0 with a fixed seed and reasoning off, whose
answer must follow a strict JSON schema. The evidence comes back as a quote, located in the
passage by :func:`paroles.domain.stance.parse_stance_output`.
"""

import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import SecretStr

from paroles.adapters.ml.stance_prompt import StancePrompt
from paroles.domain.stance import (
    LlmUsage,
    StanceInput,
    StanceOutcome,
    parse_stance_output,
)

ENGINE = "mistral"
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
        self._clock = clock

    @property
    def engine(self) -> str:
        return ENGINE

    @property
    def engine_version(self) -> str:
        return self._model

    @property
    def prompt_version(self) -> str:
        return self._prompt.version

    async def classify(self, hypothesis: str, passage: StanceInput) -> StanceOutcome:
        messages = [
            {"role": "system", "content": self._prompt.system},
            {"role": "user", "content": self._prompt.user_message(hypothesis, passage)},
        ]
        body = await self._complete(messages)
        content = body["choices"][0]["message"]["content"]
        result = parse_stance_output(content, passage.text)
        return StanceOutcome(result=result, error=None, usage=LlmUsage(attempts=1))

    async def _complete(self, messages: list[dict[str, str]]) -> dict[str, Any]:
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
        payload: dict[str, Any] = response.json()
        return payload
