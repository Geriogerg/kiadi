# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Mistral summary writer (roadmap S11, ADR-0010): requests, checks, retries, cost, logs.

The API is a mock transport; synthetic passages of a fictional speaker.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from tenacity import wait_none

from paroles.adapters.ml.mistral_summary import MistralSummaryWriter, mistral_summary
from paroles.adapters.ml.summary_prompt import ANSWER_SCHEMA, SummaryPrompt
from paroles.domain.enums import StanceLabel
from paroles.domain.errors import ConfigurationError
from paroles.domain.hypothesis import hypothesis_hash
from paroles.domain.ids import PassageId, uuid7
from paroles.domain.summary import (
    Summary,
    SummaryPassage,
    SummarySentence,
    WriterRefusedError,
)
from paroles.logging import configure_logging
from paroles.settings import Settings

KEY = "not-a-real-mistral-key"
HYPOTHESIS = "L'orateur veut réduire la dette"
PASSAGES = [
    SummaryPassage(
        PassageId(uuid7()), "Nous réduirons la dette de moitié avant 2030.", StanceLabel.SUPPORTS
    ),
    SummaryPassage(
        PassageId(uuid7()), "Réduire la dette maintenant serait une faute.", StanceLabel.CONTRADICTS
    ),
]
PROMPT = """<!-- section: system -->
Tu résumes ce qu'une personne a dit, d'après les passages donnés.
<!-- section: user -->
Hypothèse : {hypothesis}
{passages}
<!-- section: passage -->
{ref} ({label}) : {text}
<!-- section: correction -->
Réponse refusée : {reason}. Réponds à nouveau.
<!-- section: reasons -->
- unknown_reference : cite seulement P1, P2…
- quote_not_in_passage : recopie mot pour mot
"""
VALID = {
    "sentences": [
        {
            "text": "La personne annonce : « Nous réduirons la dette de moitié ».",
            "passages": ["P1"],
        },
        {"text": "Elle juge aussi qu'agir maintenant serait une faute.", "passages": ["P2", "P2"]},
    ]
}
WRITTEN = Summary(
    (
        SummarySentence(
            "La personne annonce : « Nous réduirons la dette de moitié ».",
            (PASSAGES[0].passage_id,),
        ),
        SummarySentence(
            "Elle juge aussi qu'agir maintenant serait une faute.", (PASSAGES[1].passage_id,)
        ),
    )
)


def answer(
    content: Any, *, prompt_tokens: int = 1200, completion_tokens: int = 90
) -> httpx.Response:
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    return httpx.Response(
        200,
        json={
            "id": "cmpl-1",
            "object": "chat.completion",
            "model": "mistral-small-2603",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        },
    )


def refusal(status: int, kind: str = "rate_limited") -> httpx.Response:
    return httpx.Response(status, json={"object": "error", "message": "...", "type": kind})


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


class Clock:
    def __init__(self, *times: float) -> None:
        self.times = list(times)

    def __call__(self) -> float:
        return self.times.pop(0)


@pytest.fixture
def build(tmp_path: Path) -> Callable[..., MistralSummaryWriter]:
    path = tmp_path / "summary_test.md"
    path.write_text(PROMPT, encoding="utf-8")

    def build(api: FakeMistral, **options: Any) -> MistralSummaryWriter:
        return MistralSummaryWriter(
            httpx.AsyncClient(transport=httpx.MockTransport(api)),
            api_key=SecretStr(KEY),
            base_url="https://api.eu.mistral.ai",
            model="mistral-small-2603",
            prompt=SummaryPrompt.load(path),
            price_input_eur_per_mtok=0.2,
            price_output_eur_per_mtok=0.6,
            **options,
        )

    return build


# S11-T34
async def test_a_valid_answer_gives_a_summary_with_passage_ids_and_its_cost(
    build: Callable[..., MistralSummaryWriter],
) -> None:
    api = FakeMistral(answer(VALID, prompt_tokens=1200, completion_tokens=90))
    writer = build(api, clock=Clock(5.0, 6.5))

    outcome = await writer.write(HYPOTHESIS, PASSAGES)

    assert (outcome.summary, outcome.error) == (WRITTEN, None)
    usage = outcome.usage
    assert (usage.input_tokens, usage.output_tokens, usage.attempts) == (1200, 90, 1)
    assert usage.cost_eur == pytest.approx((1200 * 0.2 + 90 * 0.6) / 1e6)
    assert usage.latency_s == pytest.approx(1.5)
    assert (writer.engine, writer.engine_version) == ("mistral", "mistral-small-2603")
    assert writer.prompt_version.startswith("summary_test@")
    request = api.requests[0]
    assert str(request.url) == "https://api.eu.mistral.ai/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = api.body()
    assert (body["model"], body["temperature"], body["reasoning_effort"]) == (
        "mistral-small-2603",
        0.0,
        "none",
    )
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "summary", "schema": ANSWER_SCHEMA, "strict": True},
    }
    system, user = body["messages"]
    assert system == {"role": "system", "content": writer.prompt.system}
    assert user["content"] == writer.prompt.user_message(HYPOTHESIS, PASSAGES)
    assert "P2 (contre) : Réduire la dette maintenant serait une faute." in user["content"]


# S11-T35
async def test_a_refused_answer_is_corrected_once_then_given_up(
    build: Callable[..., MistralSummaryWriter],
) -> None:
    unknown = {"sentences": [{"text": "Elle veut réduire la dette.", "passages": ["P3"]}]}
    invented = {"sentences": [{"text": "Elle veut « tout couper ».", "passages": ["P1"]}]}
    api = FakeMistral(answer(unknown), answer(invented))

    outcome = await build(api).write(HYPOTHESIS, PASSAGES)

    assert (outcome.summary, outcome.error) == (None, "quote_not_in_passage")
    assert (outcome.usage.attempts, outcome.usage.input_tokens) == (2, 2400)
    retried = api.body()["messages"]
    assert retried[-2] == {"role": "assistant", "content": json.dumps(unknown, ensure_ascii=False)}
    assert retried[-1] == {
        "role": "user",
        "content": "Réponse refusée : cite seulement P1, P2…. Réponds à nouveau.",
    }
    # Corrected the second time: the summary stands.
    corrected = await build(FakeMistral(answer(unknown), answer(VALID))).write(HYPOTHESIS, PASSAGES)
    assert (corrected.summary, corrected.usage.attempts) == (WRITTEN, 2)


# S11-T36
async def test_a_client_error_stops_with_the_paid_usage(
    build: Callable[..., MistralSummaryWriter],
) -> None:
    api = FakeMistral(answer("pas du JSON", prompt_tokens=1500), refusal(402, "payment_required"))

    with pytest.raises(WriterRefusedError) as raised:
        await build(api, wait=wait_none()).write(HYPOTHESIS, PASSAGES)

    assert (raised.value.usage.attempts, raised.value.usage.input_tokens) == (1, 1500)
    assert "HTTP 402" in str(raised.value)
    assert KEY not in str(raised.value)
    assert len(api.requests) == 2
    # Rate limits, server and network errors are retried.
    flaky = FakeMistral(refusal(429), refusal(503), httpx.ConnectTimeout("slow"), answer(VALID))
    outcome = await build(flaky, max_attempts=4, wait=wait_none()).write(HYPOTHESIS, PASSAGES)
    assert (outcome.summary, len(flaky.requests)) == (WRITTEN, 4)
    down = FakeMistral(refusal(503), refusal(503))
    lost = await build(down, max_attempts=2, wait=wait_none()).write(HYPOTHESIS, PASSAGES)
    assert (lost.summary, lost.error, lost.usage.attempts) == (None, "unreachable", 0)


# S11-T37
async def test_the_summary_log_event_holds_no_text(
    build: Callable[..., MistralSummaryWriter], capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    api = FakeMistral(answer(VALID, prompt_tokens=1200, completion_tokens=90))

    await build(api).write(HYPOTHESIS, PASSAGES)

    line = capsys.readouterr().out.strip()
    event = json.loads(line)
    assert event["event"] == "summary_written"
    assert event["engine_version"] == "mistral-small-2603"
    assert event["hypothesis_hash"] == hypothesis_hash(HYPOTHESIS)
    assert (event["passages"], event["sentences"], event["error"]) == (2, 2, None)
    assert (event["usage_in"], event["usage_out"], event["attempts"]) == (1200, 90, 1)
    for private in (KEY, HYPOTHESIS, *(item.text for item in PASSAGES), "réduire la dette"):
        assert private not in line


DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"


# S11-T38
async def test_the_summary_writer_needs_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PAROLES_MISTRAL_API_KEY", raising=False)
    without = Settings(_env_file=None, database_url=DB_URL)

    with pytest.raises(ConfigurationError, match="PAROLES_MISTRAL_API_KEY"):
        mistral_summary(without)

    monkeypatch.setenv("PAROLES_MISTRAL_API_KEY", KEY)
    settings = Settings(_env_file=None, database_url=DB_URL)
    api = FakeMistral(answer(VALID))
    writer = mistral_summary(settings, transport=httpx.MockTransport(api))
    outcome = await writer.write(HYPOTHESIS, PASSAGES)
    await writer.aclose()

    # The summary is written by the stance model, at its prices.
    assert writer.engine_version == settings.stance_model
    assert writer.prompt_version.startswith("summary_v1@")
    assert outcome.usage.cost_eur == pytest.approx(
        (
            1200 * settings.stance_price_input_eur_per_mtok
            + 90 * settings.stance_price_output_eur_per_mtok
        )
        / 1e6
    )
    assert str(api.requests[0].url).startswith(settings.mistral_base_url)
