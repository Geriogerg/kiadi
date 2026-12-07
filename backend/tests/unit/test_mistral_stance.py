# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Mistral stance classifier against a fake API (roadmap S10, ADR-0017).

No test calls the real API: an ``httpx.MockTransport`` plays Mistral. Synthetic text, a
fictional speaker only.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from paroles.adapters.ml.mistral_stance import MistralStanceClassifier
from paroles.adapters.ml.stance_prompt import StancePrompt
from paroles.domain.stance import StanceInput

KEY = "not-a-real-mistral-key"
HYPOTHESIS = "L'orateur veut repousser l'âge de départ à la retraite"
PASSAGE = StanceInput(
    text="Je propose de repousser progressivement l'âge légal de départ à soixante-quatre ans.",
    context_before=("Le président : La parole est à l'orateur.", "M. Durand : Enfin !"),
    context_after=("M. Martin : C'est inacceptable !",),
)
PROMPT = """<!-- section: system -->
Tu classes la relation entre un passage et l'hypothèse formulée par un utilisateur.
<!-- section: examples -->
Exemple : hypothèse « l'orateur veut planter des arbres », passage « Plantons des arbres. »
<!-- section: user -->
Hypothèse : {hypothesis}
Contexte avant : {context_before}
Passage à juger : {passage}
Contexte après : {context_after}
<!-- section: correction -->
Réponse refusée : {reason}. Réponds à nouveau.
<!-- section: reasons -->
- evidence_not_in_passage : la preuve doit être recopiée mot pour mot du passage
- not_json : la réponse doit être un objet JSON
"""


def write_prompt(folder: Path, text: str = PROMPT, name: str = "stance_test") -> Path:
    path = folder / f"{name}.md"
    path.write_text(text, encoding="utf-8")
    return path


def answer(
    content: Any, *, prompt_tokens: int = 900, completion_tokens: int = 40
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "cmpl-1",
            "object": "chat.completion",
            "model": "mistral-small-2603",
            "created": 1,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        },
    )


def stance(label: str = "supports", evidence: str = "repousser progressivement l'âge légal") -> str:
    payload = {"evidence": evidence, "label": label, "flags": [], "confidence": 0.9}
    return json.dumps(payload, ensure_ascii=False)


class FakeMistral:
    """Answers each request with the next response (or raises it), and keeps every request."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def body(self, index: int = -1) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[index].content)
        return body


@pytest.fixture
def build(tmp_path: Path) -> Callable[..., MistralStanceClassifier]:
    def build(
        api: FakeMistral, *, examples: bool = True, **options: Any
    ) -> MistralStanceClassifier:
        prompt = StancePrompt.load(write_prompt(tmp_path), examples=examples)
        return MistralStanceClassifier(
            httpx.AsyncClient(transport=httpx.MockTransport(api)),
            api_key=SecretStr(KEY),
            base_url="https://api.eu.mistral.ai",
            model="mistral-small-2603",
            prompt=prompt,
            price_input_eur_per_mtok=0.2,
            price_output_eur_per_mtok=0.6,
            **options,
        )

    return build


# S10-T14
async def test_the_request_pins_model_temperature_seed_reasoning_off_and_the_strict_schema(
    build: Callable[..., MistralStanceClassifier],
) -> None:
    api = FakeMistral(answer(stance()))

    await build(api).classify(HYPOTHESIS, PASSAGE)

    request = api.requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://api.eu.mistral.ai/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = api.body()
    assert body["model"] == "mistral-small-2603"
    assert body["temperature"] == 0
    assert isinstance(body["random_seed"], int)
    assert body["reasoning_effort"] == "none"
    schema = body["response_format"]["json_schema"]
    assert body["response_format"]["type"] == "json_schema"
    assert schema["strict"] is True
    properties = schema["schema"]["properties"]
    assert list(properties) == ["evidence", "label", "flags", "confidence"]
    assert properties["label"]["enum"] == ["supports", "contradicts", "nuanced", "off_topic"]
    assert properties["flags"]["items"]["enum"] == [
        "reported_speech",
        "irony_suspected",
        "conditional",
        "question",
        "negation_scope",
    ]
    assert schema["schema"]["additionalProperties"] is False
    assert set(schema["schema"]["required"]) == set(properties)


# S10-T15
async def test_the_request_holds_hypothesis_passage_and_context_in_separate_sections(
    build: Callable[..., MistralStanceClassifier],
) -> None:
    api = FakeMistral(answer(stance()), answer(stance()))

    await build(api).classify(HYPOTHESIS, PASSAGE)
    await build(api, examples=False).classify(HYPOTHESIS, PASSAGE)

    few_shot, zero_shot = api.body(0)["messages"], api.body(1)["messages"]
    assert [m["role"] for m in few_shot] == ["system", "user"]
    assert "hypothèse formulée par un utilisateur" in few_shot[0]["content"]
    assert "Plantons des arbres" in few_shot[0]["content"]
    assert "Plantons des arbres" not in zero_shot[0]["content"]
    user = few_shot[1]["content"]
    assert f"Hypothèse : {HYPOTHESIS}" in user
    assert f"Passage à juger : {PASSAGE.text}" in user
    # One passage of context on each side: the nearest one.
    assert "Contexte avant : M. Durand : Enfin !" in user
    assert "La parole est à l'orateur" not in user
    assert "Contexte après : M. Martin : C'est inacceptable !" in user
    assert zero_shot[1]["content"] == user
