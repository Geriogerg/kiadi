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
from tenacity import wait_none

from paroles.adapters.ml.mistral_stance import MistralStanceClassifier, mistral_stance
from paroles.adapters.ml.stance_prompt import StancePrompt
from paroles.domain.enums import StanceLabel
from paroles.domain.errors import ConfigurationError
from paroles.domain.hypothesis import hypothesis_hash
from paroles.domain.stance import ClassifierRefusedError, Span, StanceInput
from paroles.logging import configure_logging
from paroles.settings import Settings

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
Exemple : hypothèse "l'orateur veut planter des arbres", passage "Plantons des arbres."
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


class Clock:
    def __init__(self, *times: float) -> None:
        self.times = list(times)

    def __call__(self) -> float:
        return self.times.pop(0)


# S10-T16
async def test_a_valid_answer_gives_a_result_its_usage_and_its_cost(
    build: Callable[..., MistralStanceClassifier], capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    api = FakeMistral(answer(stance(), prompt_tokens=900, completion_tokens=40))

    outcome = await build(api, clock=Clock(10.0, 10.25)).classify(HYPOTHESIS, PASSAGE)

    assert outcome.error is None
    assert outcome.result is not None
    assert outcome.result.label is StanceLabel.SUPPORTS
    assert outcome.result.evidence == Span(14, 51)
    usage = outcome.usage
    assert (usage.input_tokens, usage.output_tokens, usage.attempts) == (900, 40, 1)
    assert usage.cost_eur == pytest.approx(900 * 0.2 / 1e6 + 40 * 0.6 / 1e6)
    assert usage.latency_s == pytest.approx(0.25)
    line = capsys.readouterr().out.strip()
    event = json.loads(line)
    assert event["event"] == "stance_classified"
    assert event["engine_version"] == "mistral-small-2603"
    assert event["label"] == "supports"
    assert event["usage_in"] == 900
    assert event["usage_out"] == 40
    assert event["cost_eur"] == pytest.approx(0.000204)
    assert event["hypothesis_hash"] == hypothesis_hash(HYPOTHESIS)
    for private in (KEY, HYPOTHESIS, PASSAGE.text, "repousser progressivement"):
        assert private not in line


async def test_an_answer_in_chunks_is_read_from_its_text_chunks(
    build: Callable[..., MistralStanceClassifier],
) -> None:
    chunks = [
        {"type": "thinking", "thinking": [{"type": "text", "text": "Le passage propose\u2026"}]},
        {"type": "text", "text": stance()},
    ]
    api = FakeMistral(answer(chunks))

    outcome = await build(api, reasoning_effort="low").classify(HYPOTHESIS, PASSAGE)

    assert outcome.result is not None
    assert outcome.result.label is StanceLabel.SUPPORTS
    assert api.body()["reasoning_effort"] == "low"


# S10-T17
async def test_an_invalid_answer_is_retried_once_with_its_reason(
    build: Callable[..., MistralStanceClassifier],
) -> None:
    in_context_only = stance(evidence="Enfin !")
    api = FakeMistral(
        answer(in_context_only, prompt_tokens=900, completion_tokens=40),
        answer(stance(), prompt_tokens=1000, completion_tokens=30),
    )

    outcome = await build(api).classify(HYPOTHESIS, PASSAGE)

    assert outcome.result is not None
    assert outcome.result.label is StanceLabel.SUPPORTS
    retry = api.body(1)["messages"]
    assert [m["role"] for m in retry] == ["system", "user", "assistant", "user"]
    assert retry[2]["content"] == in_context_only
    assert retry[3]["content"] == (
        "Réponse refusée : la preuve doit être recopiée mot pour mot du passage. Réponds à nouveau."
    )
    assert outcome.usage.attempts == 2
    assert (outcome.usage.input_tokens, outcome.usage.output_tokens) == (1900, 70)
    assert outcome.usage.cost_eur == pytest.approx((1900 * 0.2 + 70 * 0.6) / 1e6)


async def test_a_second_invalid_answer_gives_an_error_code_and_no_model_text(
    build: Callable[..., MistralStanceClassifier], capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    api = FakeMistral(answer("Pas du JSON du tout."), answer(stance(evidence="Enfin !")))

    outcome = await build(api).classify(HYPOTHESIS, PASSAGE)

    assert outcome.result is None
    assert outcome.error == "evidence_not_in_passage"
    assert outcome.usage.attempts == 2
    assert len(api.requests) == 2
    line = capsys.readouterr().out
    assert json.loads(line)["error"] == "evidence_not_in_passage"
    for private in ("Pas du JSON", "Enfin", HYPOTHESIS, KEY):
        assert private not in line


def refusal(status: int, kind: str = "rate_limited") -> httpx.Response:
    error = {"object": "error", "message": "...", "type": kind, "code": "3505"}
    return httpx.Response(status, json=error)


# S10-T18
async def test_rate_limits_server_and_network_errors_are_retried(
    build: Callable[..., MistralStanceClassifier],
) -> None:
    api = FakeMistral(
        refusal(429),
        refusal(503, "service_unavailable"),
        httpx.ConnectTimeout("slow"),
        answer(stance()),
    )

    outcome = await build(api, max_attempts=4, wait=wait_none()).classify(HYPOTHESIS, PASSAGE)

    assert outcome.result is not None
    assert len(api.requests) == 4
    assert outcome.usage.attempts == 1  # attempts count the answers paid for


@pytest.mark.parametrize(
    "failures",
    [
        [refusal(429), refusal(429), refusal(429)],
        [refusal(500, "internal"), refusal(502, "bad_gateway"), httpx.ReadTimeout("slow")],
    ],
)
async def test_after_the_last_attempt_the_api_is_unreachable(
    build: Callable[..., MistralStanceClassifier], failures: list[httpx.Response | Exception]
) -> None:
    api = FakeMistral(*failures)

    outcome = await build(api, max_attempts=3, wait=wait_none()).classify(HYPOTHESIS, PASSAGE)

    assert outcome.result is None
    assert outcome.error == "unreachable"
    assert outcome.usage.attempts == 0
    assert len(api.requests) == 3


async def test_an_unreachable_retry_keeps_the_cost_of_the_first_answer(
    build: Callable[..., MistralStanceClassifier],
) -> None:
    api = FakeMistral(
        answer("pas du JSON", prompt_tokens=900, completion_tokens=40), refusal(503), refusal(503)
    )

    outcome = await build(api, max_attempts=2, wait=wait_none()).classify(HYPOTHESIS, PASSAGE)

    assert outcome.error == "unreachable"
    assert (outcome.usage.attempts, outcome.usage.input_tokens) == (1, 900)


# S10-T19
@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (400, "invalid_model"),
        (401, "unauthorized"),
        (402, "payment_required"),
        (403, "forbidden"),
        (404, "not_found"),
        (422, "invalid_request"),
    ],
)
async def test_a_client_error_stops_with_a_configuration_error(
    build: Callable[..., MistralStanceClassifier], status: int, kind: str
) -> None:
    api = FakeMistral(refusal(status, kind))

    with pytest.raises(ConfigurationError) as raised:
        await build(api, wait=wait_none()).classify(HYPOTHESIS, PASSAGE)

    assert len(api.requests) == 1  # never retried: the next passage would fail the same way
    assert f"HTTP {status}" in str(raised.value)
    assert kind in str(raised.value)
    assert KEY not in str(raised.value)


# S10-T78 (final review): a refusal of the corrective call (the account's spending limit reached
# meanwhile) lost the answer paid for just before it, and the ledger never saw it.
async def test_a_refusal_after_a_paid_answer_carries_what_was_paid(
    build: Callable[..., MistralStanceClassifier],
) -> None:
    api = FakeMistral(
        answer("pas du JSON", prompt_tokens=1500, completion_tokens=40),
        refusal(402, "payment_required"),
    )

    with pytest.raises(ClassifierRefusedError) as raised:
        await build(api, wait=wait_none()).classify(HYPOTHESIS, PASSAGE)

    usage = raised.value.usage
    assert (usage.input_tokens, usage.output_tokens, usage.attempts) == (1500, 40, 1)
    assert usage.cost_eur == pytest.approx((1500 * 0.2 + 40 * 0.6) / 1e6)
    assert "HTTP 402" in str(raised.value)
    assert KEY not in str(raised.value)


async def test_a_refusal_of_the_first_request_carries_nothing_paid(
    build: Callable[..., MistralStanceClassifier],
) -> None:
    with pytest.raises(ClassifierRefusedError) as raised:
        await build(FakeMistral(refusal(401, "unauthorized"))).classify(HYPOTHESIS, PASSAGE)

    assert (raised.value.usage.attempts, raised.value.usage.cost_eur) == (0, 0.0)


async def test_a_success_without_an_answer_is_retried_then_unreachable(
    build: Callable[..., MistralStanceClassifier],
) -> None:
    api = FakeMistral(httpx.Response(200, json={"object": "chat.completion"}), httpx.Response(200))

    outcome = await build(api, max_attempts=2, wait=wait_none()).classify(HYPOTHESIS, PASSAGE)

    assert outcome.error == "unreachable"
    assert len(api.requests) == 2


DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"


def settings_without_key(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.delenv("PAROLES_MISTRAL_API_KEY", raising=False)
    return Settings(_env_file=None, database_url=DB_URL)  # type: ignore[call-arg]  # pydantic-settings reads the rest from the environment


# S10-T20
def test_a_live_classifier_without_a_key_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = settings_without_key(monkeypatch)

    with pytest.raises(ConfigurationError, match="PAROLES_MISTRAL_API_KEY"):
        mistral_stance(settings, prompt_path=write_prompt(tmp_path))


async def test_replaying_needs_no_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    api = FakeMistral(answer(stance()))
    settings = settings_without_key(monkeypatch)

    classifier = mistral_stance(
        settings,
        prompt_path=write_prompt(tmp_path),
        transport=httpx.MockTransport(api),
        replay=True,
    )
    outcome = await classifier.classify(HYPOTHESIS, PASSAGE)
    await classifier.aclose()

    assert outcome.result is not None
    assert classifier.engine_version == settings.stance_model
    assert str(api.requests[0].url).startswith(settings.mistral_base_url)


def test_another_model_needs_its_prices(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PAROLES_MISTRAL_API_KEY", KEY)
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[call-arg]  # pydantic-settings reads the rest from the environment

    with pytest.raises(ConfigurationError, match="price"):
        mistral_stance(settings, model="mistral-large-4-0", prompt_path=write_prompt(tmp_path))
