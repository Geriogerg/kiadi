# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every LLM exchange is traced with what it cost, never with what it read or wrote
(roadmap S16, ADR-0028). No test reaches Mistral nor Langfuse: ``httpx.MockTransport`` plays
both. Synthetic text, a fictional hypothesis."""

import asyncio
import hashlib
import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
import structlog
from pydantic import SecretStr
from tenacity import wait_none

from paroles.adapters.ml.mistral_chat import AnswerRefusedError, ChatRefusedError, MistralChat
from paroles.adapters.ml.mistral_stance import mistral_stance
from paroles.adapters.ml.mistral_summary import mistral_summary
from paroles.adapters.ml.mistral_topics import mistral_topics
from paroles.adapters.observability.langfuse import LangfuseTracer, llm_tracer
from paroles.domain.enums import StanceLabel
from paroles.domain.ids import PassageId, uuid7
from paroles.domain.registry import RegistryTopic
from paroles.domain.stance import StanceInput
from paroles.domain.summary import SummaryPassage
from paroles.logging import configure_logging
from paroles.ports.tracing import LlmCall
from paroles.settings import Settings

MISTRAL_KEY = "not-a-real-mistral-key"
LANGFUSE_KEY = "not-a-real-langfuse-key"
HYPOTHESIS = "Une hypothese temoin que personne ne doit lire ailleurs"
PASSAGE = "Un passage temoin, invente pour ce test"
ANSWER = "une reponse temoin du modele"
REQUEST_ID = "0123456789abcdef0123456789abcdef"
MESSAGES = [
    {"role": "system", "content": "Consigne."},
    {"role": "user", "content": f"{HYPOTHESIS}\n{PASSAGE}"},
]


def answer(content: str = ANSWER, *, tokens_in: int = 900, tokens_out: int = 40) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out},
        },
    )


class Recorder:
    """A tracer that keeps what it is handed."""

    def __init__(self) -> None:
        self.calls: list[LlmCall] = []

    def record(self, call: LlmCall) -> None:
        self.calls.append(call)

    async def aclose(self) -> None:
        return None


class Api:
    """Answers each request with the next response (or raises it), and keeps every request."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self.responses.pop(0) if self.responses else httpx.Response(200, json={})
        if isinstance(response, Exception):
            raise response
        return response

    def spans(self) -> list[dict[str, Any]]:
        """Every span received, its attributes read as a mapping."""
        received = []
        for request in self.requests:
            for resource in json.loads(request.content)["resourceSpans"]:
                for scope in resource["scopeSpans"]:
                    received.extend(_readable(span) for span in scope["spans"])
        return received


def _readable(span: dict[str, Any]) -> dict[str, Any]:
    attributes = {
        attribute["key"]: next(iter(attribute["value"].values()))
        for attribute in span["attributes"]
    }
    return span | {"attributes": attributes}


def chat(mistral: Api, tracer: Any, *, clock: Callable[[], float] | None = None) -> MistralChat:
    options: dict[str, Any] = {} if clock is None else {"clock": clock}
    return MistralChat(
        httpx.AsyncClient(transport=httpx.MockTransport(mistral)),
        api_key=SecretStr(MISTRAL_KEY),
        base_url="https://api.eu.mistral.ai",
        model="mistral-small-2603",
        price_input_eur_per_mtok=0.2,
        price_output_eur_per_mtok=0.6,
        max_tokens=100,
        max_attempts=2,
        wait=wait_none(),
        tracer=tracer,
        **options,
    )


async def exchange(chat: MistralChat, *, refuse: bool = False) -> Any:
    def check(content: str) -> str:
        if refuse:
            raise AnswerRefusedError("not_json")
        return content

    return await chat.exchange(
        MESSAGES,
        name="stance",
        prompt_version="stance_test",
        schema={"type": "object"},
        check=check,
        correction=lambda reason: f"Corrige : {reason}",
    )


def langfuse(api: Api, **options: Any) -> LangfuseTracer:
    return LangfuseTracer(
        httpx.AsyncClient(transport=httpx.MockTransport(api)),
        base_url="https://cloud.langfuse.com",
        secret_key=SecretStr(LANGFUSE_KEY),
        project_id="project-of-the-test",
        environment="test",
        release="paroles@test",
        **options,
    )


@pytest.fixture(autouse=True)
def _no_request() -> Iterator[None]:
    structlog.contextvars.clear_contextvars()
    yield
    structlog.contextvars.clear_contextvars()


class Clock:
    def __init__(self, *times: float) -> None:
        self.times = list(times)

    def __call__(self) -> float:
        return self.times.pop(0)


# S16-C1
async def test_every_exchange_is_handed_to_the_tracer_with_what_it_cost() -> None:
    tracer = Recorder()

    await exchange(chat(Api(answer()), tracer, clock=Clock(10.0, 10.25)))
    await exchange(chat(Api(answer(), answer()), tracer), refuse=True)
    await exchange(chat(Api(httpx.Response(503), httpx.Response(503)), tracer))
    with pytest.raises(ChatRefusedError):
        await exchange(chat(Api(httpx.Response(401, json={"type": "unauthorized"})), tracer))

    answered, refused_twice, unreachable, refused = tracer.calls
    assert (answered.name, answered.engine, answered.model, answered.prompt_version) == (
        "stance",
        "mistral",
        "mistral-small-2603",
        "stance_test",
    )
    assert answered.outcome == "ok"
    usage = answered.usage
    assert (usage.input_tokens, usage.output_tokens, usage.attempts) == (900, 40, 1)
    assert usage.cost_eur == pytest.approx(900 * 0.2 / 1e6 + 40 * 0.6 / 1e6)
    assert usage.latency_s == pytest.approx(0.25)
    assert (refused_twice.outcome, refused_twice.usage.attempts) == ("not_json", 2)
    assert (unreachable.outcome, unreachable.usage.attempts) == ("unreachable", 0)
    assert (refused.outcome, refused.usage.attempts) == ("refused", 0)


# S16-C2
async def test_a_trace_holds_no_text_of_the_exchange() -> None:
    recorder, api = Recorder(), Api()
    tracer = langfuse(api)

    await exchange(chat(Api(answer()), recorder))
    await exchange(chat(Api(answer()), tracer))
    await tracer.aclose()

    sent = api.requests[0].content.decode()
    for written in (repr(recorder.calls[0]), sent):
        for text in (HYPOTHESIS, PASSAGE, ANSWER, "Consigne", MISTRAL_KEY):
            assert text not in written


# S16-C3
async def test_langfuse_receives_a_generation_over_otlp() -> None:
    api = Api()
    tracer = langfuse(api, now_ns=lambda: 1_800_000_000_000_000_000)

    await exchange(chat(Api(answer()), tracer, clock=Clock(10.0, 10.25)))
    await tracer.aclose()

    [request] = api.requests
    assert request.method == "POST"
    assert str(request.url) == "https://cloud.langfuse.com/api/public/otel/v1/traces"
    assert request.headers["authorization"] == f"Bearer {LANGFUSE_KEY}"
    assert request.headers["langfuse-project-id"] == "project-of-the-test"
    assert request.headers["x-langfuse-ingestion-version"] == "4"
    assert request.headers["content-type"] == "application/json"
    [span] = api.spans()
    assert span["name"] == "stance"
    assert (span["startTimeUnixNano"], span["endTimeUnixNano"]) == (
        "1799999999750000000",
        "1800000000000000000",
    )
    assert span["status"] == {"code": 1}
    attributes = span["attributes"]
    assert attributes["langfuse.observation.type"] == "generation"
    assert attributes["langfuse.observation.model.name"] == "mistral-small-2603"
    assert json.loads(attributes["langfuse.observation.usage_details"]) == {
        "input": 900,
        "output": 40,
    }
    assert (attributes["gen_ai.usage.input_tokens"], attributes["gen_ai.usage.output_tokens"]) == (
        "900",
        "40",
    )
    assert attributes["langfuse.observation.metadata.prompt_version"] == "stance_test"
    assert attributes["langfuse.observation.metadata.outcome"] == "ok"
    assert attributes["langfuse.observation.metadata.attempts"] == "1"
    assert float(attributes["langfuse.observation.metadata.cost_eur"]) == pytest.approx(0.000204)
    assert attributes["langfuse.environment"] == "test"
    assert attributes["langfuse.release"] == "paroles@test"


# S16-C3: a call without an answer is an error of its trace.
async def test_a_call_without_an_answer_is_an_error_of_its_trace() -> None:
    api = Api()
    tracer = langfuse(api)

    await exchange(chat(Api(httpx.Response(503), httpx.Response(503)), tracer))
    await tracer.aclose()

    [span] = api.spans()
    assert span["status"] == {"code": 2, "message": "unreachable"}
    assert span["attributes"]["langfuse.observation.level"] == "ERROR"
    assert span["attributes"]["langfuse.observation.status_message"] == "unreachable"


# S16-C4
async def test_the_calls_of_one_request_share_a_trace() -> None:
    api = Api()
    tracer = langfuse(api)

    structlog.contextvars.bind_contextvars(request_id=REQUEST_ID)
    await exchange(chat(Api(answer()), tracer))
    await exchange(chat(Api(answer()), tracer))
    structlog.contextvars.bind_contextvars(request_id="given-by-the-client")
    await exchange(chat(Api(answer()), tracer))
    structlog.contextvars.clear_contextvars()
    await exchange(chat(Api(answer()), tracer))
    await exchange(chat(Api(answer()), tracer))
    await tracer.aclose()

    first, second, other, alone, alone_too = api.spans()
    # The id of the request is the id of its trace: one search is one trace, found by the id
    # the logs and the error tracker carry.
    assert first["traceId"] == second["traceId"] == REQUEST_ID
    assert first["attributes"]["langfuse.trace.metadata.request_id"] == REQUEST_ID
    assert other["traceId"] == hashlib.sha256(b"given-by-the-client").hexdigest()[:32]
    assert other["attributes"]["langfuse.trace.metadata.request_id"] == "given-by-the-client"
    # Outside a request (a command), the calls of one run are one trace.
    assert alone["traceId"] == alone_too["traceId"]
    assert alone["traceId"] not in {REQUEST_ID, other["traceId"]}
    assert "langfuse.trace.metadata.request_id" not in alone["attributes"]
    assert len({span["spanId"] for span in api.spans()}) == 5
    assert all(len(span["spanId"]) == 16 for span in api.spans())


# S16-C5
@pytest.mark.parametrize("failure", [httpx.Response(500), httpx.ConnectError("no route")])
async def test_a_langfuse_failure_never_reaches_the_search(
    failure: httpx.Response | Exception, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    capsys.readouterr()
    tracer = langfuse(Api(failure))

    result = await exchange(chat(Api(answer()), tracer))
    await tracer.aclose()

    assert (result.result, result.error) == (ANSWER, None)
    logged = capsys.readouterr().out
    [event] = [json.loads(line) for line in logged.splitlines() if "llm_trace_failed" in line]
    assert event["spans"] == 1
    assert LANGFUSE_KEY not in logged


# S16-C6
async def test_traces_leave_off_the_request_path_and_are_flushed_at_shutdown() -> None:
    released = asyncio.Event()
    received: list[int] = []

    async def stalled(request: httpx.Request) -> httpx.Response:
        await released.wait()
        spans = json.loads(request.content)["resourceSpans"][0]["scopeSpans"][0]["spans"]
        received.append(len(spans))
        return httpx.Response(200, json={})

    tracer = LangfuseTracer(
        httpx.AsyncClient(transport=httpx.MockTransport(stalled)),
        base_url="https://cloud.langfuse.com",
        secret_key=SecretStr(LANGFUSE_KEY),
        project_id="project-of-the-test",
        environment="test",
        release="paroles@test",
    )

    # Langfuse does not answer: the three exchanges end all the same.
    for _ in range(3):
        result = await asyncio.wait_for(exchange(chat(Api(answer()), tracer)), timeout=1)
        assert result.error is None
        await asyncio.sleep(0)  # the background task takes what is pending
    assert received == []

    released.set()
    await tracer.aclose()

    # The first span left alone; those recorded while it was on its way left together.
    assert received == [1, 2]
    await tracer.aclose()  # closing twice is harmless


def _settings(**values: Any) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:unused@127.0.0.1:1/unused",
        app_database_url="postgresql+psycopg://paroles_app:unused@127.0.0.1:1/unused",
        mistral_api_key=MISTRAL_KEY,
        mistral_max_attempts=1,
        **values,
    )


# S16-C7: the classifier, the summary writer and the arbiter of themes each trace their calls.
async def test_the_three_mistral_clients_trace_their_calls() -> None:
    tracer = Recorder()
    settings = _settings()

    def down() -> httpx.MockTransport:
        return httpx.MockTransport(Api(httpx.Response(503)))

    classifier = mistral_stance(settings, transport=down(), tracer=tracer)
    writer = mistral_summary(settings, transport=down(), tracer=tracer)
    arbiter = mistral_topics(settings, transport=down(), tracer=tracer)
    await classifier.classify(HYPOTHESIS, StanceInput(PASSAGE))
    await writer.write(
        HYPOTHESIS, [SummaryPassage(PassageId(uuid7()), PASSAGE, StanceLabel.SUPPORTS)]
    )
    await arbiter.arbitrate(
        PASSAGE, [RegistryTopic(slug="ecole", label_fr="École", definition_fr="Les écoles.")]
    )

    assert [(call.name, call.outcome) for call in tracer.calls] == [
        ("stance", "unreachable"),
        ("summary", "unreachable"),
        ("topics", "unreachable"),
    ]
    assert [call.prompt_version for call in tracer.calls] == [
        classifier.prompt_version,
        writer.prompt_version,
        arbiter.prompt_version,
    ]


# S16-C7
async def test_the_tracer_is_the_one_of_the_settings() -> None:
    assert llm_tracer(_settings()) is None

    api = Api()
    tracer = llm_tracer(
        _settings(
            langfuse_secret_key=LANGFUSE_KEY,
            langfuse_project_id="project-of-the-test",
            langfuse_base_url="https://langfuse.example.org/",
        ),
        transport=httpx.MockTransport(api),
    )

    assert tracer is not None
    await exchange(chat(Api(answer()), tracer))
    await tracer.aclose()
    [request] = api.requests
    assert str(request.url) == "https://langfuse.example.org/api/public/otel/v1/traces"
    assert request.headers["authorization"] == f"Bearer {LANGFUSE_KEY}"
    assert request.headers["langfuse-project-id"] == "project-of-the-test"
