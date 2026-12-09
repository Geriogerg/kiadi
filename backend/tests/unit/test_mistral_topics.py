# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Mistral arbiter of themes (roadmap S14): requests, checks, cost.

The API is a mock transport; a synthetic passage of nobody.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from paroles.adapters.ml.mistral_topics import PROMPT, MistralTopicArbiter, mistral_topics
from paroles.adapters.ml.topics_prompt import TopicsPrompt
from paroles.domain.errors import ConfigurationError
from paroles.domain.registry import RegistryTopic
from paroles.domain.topics import ArbiterRefusedError
from paroles.settings import Settings

KEY = "not-a-real-mistral-key"
PASSAGE = "Les classes de vingt-neuf élèves restent la règle, et la cantine coûte trop cher."
SCHOOL = RegistryTopic(
    slug="ecole", label_fr="École", definition_fr="Les écoles, les classes et les élèves."
)
BANKS = RegistryTopic(
    slug="banques", label_fr="Banques", definition_fr="Les frais bancaires et le découvert."
)
PROMPT_TEXT = """<!-- section: system -->
Tu dis de quels thèmes parle un passage.
<!-- section: user -->
Passage : {passage}
Thèmes proposés :
{topics}
<!-- section: topic -->
- {slug} ({label}) : {definition}
<!-- section: correction -->
Réponse refusée : {reason}. Réponds à nouveau.
<!-- section: reasons -->
- outside_candidates : choisis seulement parmi les thèmes proposés
- malformed : il faut une liste « topics »
"""


def answer(content: Any, *, prompt_tokens: int = 300, completion_tokens: int = 8) -> httpx.Response:
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    return httpx.Response(
        200,
        json={
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        },
    )


class FakeMistral:
    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0)

    def body(self, index: int = -1) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[index].content)
        return body


@pytest.fixture
def build(tmp_path: Path) -> Callable[[FakeMistral], MistralTopicArbiter]:
    path = tmp_path / "topics_test.md"
    path.write_text(PROMPT_TEXT, encoding="utf-8")

    def build(api: FakeMistral) -> MistralTopicArbiter:
        return MistralTopicArbiter(
            httpx.AsyncClient(transport=httpx.MockTransport(api)),
            api_key=SecretStr(KEY),
            base_url="https://api.eu.mistral.ai",
            model="mistral-small-2603",
            prompt=TopicsPrompt.load(path),
            price_input_eur_per_mtok=0.2,
            price_output_eur_per_mtok=0.6,
        )

    return build


async def test_the_request_holds_the_passage_and_the_candidate_definitions(
    build: Callable[[FakeMistral], MistralTopicArbiter],
) -> None:
    api = FakeMistral(answer({"topics": ["ecole"]}))

    outcome = await build(api).arbitrate(PASSAGE, [SCHOOL, BANKS])

    assert (outcome.chosen, outcome.error) == (frozenset({"ecole"}), None)
    body = api.body()
    system, user = body["messages"]
    assert system["content"] == "Tu dis de quels thèmes parle un passage."
    assert user["content"] == (
        f"Passage : {PASSAGE}\nThèmes proposés :\n"
        "- ecole (École) : Les écoles, les classes et les élèves.\n"
        "- banques (Banques) : Les frais bancaires et le découvert."
    )
    # Labels only: the answer is a list of the slugs offered, and no field takes free text.
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "topics",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "topics": {
                        "type": "array",
                        "items": {"type": "string", "enum": ["ecole", "banques"]},
                    }
                },
                "required": ["topics"],
                "additionalProperties": False,
            },
        },
    }
    assert (body["temperature"], body["reasoning_effort"]) == (0.0, "none")
    # No theme at all is an answer too.
    none = await build(FakeMistral(answer({"topics": []}))).arbitrate(PASSAGE, [SCHOOL, BANKS])
    assert (none.chosen, none.error) == (frozenset(), None)


async def test_a_refused_answer_is_sent_back_once_then_is_an_error(
    build: Callable[[FakeMistral], MistralTopicArbiter],
) -> None:
    outside = {"topics": ["sante"]}
    api = FakeMistral(answer(outside), answer({"themes": ["ecole"]}))

    outcome = await build(api).arbitrate(PASSAGE, [SCHOOL, BANKS])

    assert (outcome.chosen, outcome.error) == (None, "malformed")
    assert outcome.usage.attempts == 2
    retried = api.body()["messages"]
    assert retried[-2] == {"role": "assistant", "content": json.dumps(outside)}
    assert retried[-1] == {
        "role": "user",
        "content": "Réponse refusée : choisis seulement parmi les thèmes proposés. "
        "Réponds à nouveau.",
    }
    for bad, reason in (("pas du JSON", "not_json"), ({"topics": "ecole"}, "malformed")):
        refused = await build(FakeMistral(answer(bad), answer(bad))).arbitrate(PASSAGE, [SCHOOL])
        assert (refused.chosen, refused.error) == (None, reason)
    # Corrected the second time: the answer stands.
    corrected = await build(
        FakeMistral(answer(outside), answer({"topics": ["banques"]}))
    ).arbitrate(PASSAGE, [SCHOOL, BANKS])
    assert (corrected.chosen, corrected.usage.attempts) == (frozenset({"banques"}), 2)


async def test_the_arbiter_names_its_model_and_prompt_and_accounts_its_cost(
    build: Callable[[FakeMistral], MistralTopicArbiter], tmp_path: Path
) -> None:
    arbiter = build(FakeMistral(answer({"topics": []}, prompt_tokens=300, completion_tokens=8)))

    outcome = await arbiter.arbitrate(PASSAGE, [SCHOOL])

    assert (arbiter.engine, arbiter.engine_version) == ("mistral", "mistral-small-2603")
    assert arbiter.prompt_version.startswith("topics_test@")
    assert (outcome.usage.input_tokens, outcome.usage.output_tokens) == (300, 8)
    assert outcome.usage.cost_eur == pytest.approx((300 * 0.2 + 8 * 0.6) / 1e6)
    # Another wording is another version: labels made with the old one are redone.
    other = tmp_path / "topics_test.md"
    other.write_text(PROMPT_TEXT.replace("Tu dis", "Dis-moi"), encoding="utf-8")
    assert TopicsPrompt.load(other).version != arbiter.prompt_version
    # Mistral refusing the request itself (key, model) stops everything, with what was paid.
    refusing = build(FakeMistral(httpx.Response(401, json={"type": "unauthorized"})))
    with pytest.raises(ArbiterRefusedError) as refused:
        await refusing.arbitrate(PASSAGE, [SCHOOL])
    assert refused.value.usage.attempts == 0


def test_the_arbiter_of_the_settings_needs_the_key_and_its_prompt_file_is_valid() -> None:
    url = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"
    without_key = Settings(_env_file=None, database_url=url)  # type: ignore[call-arg]
    with_key = Settings(_env_file=None, database_url=url, mistral_api_key=KEY)  # type: ignore[call-arg]

    with pytest.raises(ConfigurationError, match="PAROLES_MISTRAL_API_KEY"):
        mistral_topics(without_key)
    arbiter = mistral_topics(with_key, transport=httpx.MockTransport(FakeMistral()))

    assert arbiter.engine_version == with_key.stance_model
    assert arbiter.prompt_version.startswith(f"{PROMPT.stem}@")
    assert PROMPT.name == "topics_v1.md"
