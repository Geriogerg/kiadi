# SPDX-License-Identifier: AGPL-3.0-or-later
"""Recorded API exchanges, replayed without network or key (roadmap S10, ADR-0017)."""

import json
from pathlib import Path

import httpx
import pytest

from paroles.adapters.ml.cassettes import CassetteTransport
from paroles.domain.errors import ConfigurationError

KEY = "not-a-real-mistral-key"
URL = "https://api.eu.mistral.ai/v1/chat/completions"
BODY = {"model": "mistral-small-2603", "messages": [{"role": "user", "content": "Passage"}]}
ANSWER = {"choices": [{"message": {"role": "assistant", "content": "{}"}}], "usage": {}}


class Api:
    """Plays the real API while recording: counts the calls, sees every header."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        return httpx.Response(200, json=ANSWER, headers={"x-request-id": "req-1"})


async def post(transport: httpx.AsyncBaseTransport, body: object) -> httpx.Response:
    async with httpx.AsyncClient(transport=transport) as client:
        return await client.post(URL, json=body, headers={"Authorization": f"Bearer {KEY}"})


async def record(path: Path, api: Api) -> None:
    await post(CassetteTransport(path, record=True, real=httpx.MockTransport(api)), BODY)


# S10-T30
async def test_a_recorded_response_is_replayed_for_the_same_request(tmp_path: Path) -> None:
    cassette = tmp_path / "smoke.jsonl"
    api = Api()
    await record(cassette, api)
    same_body_other_order = dict(reversed(BODY.items()))

    replayed = await post(CassetteTransport(cassette), same_body_other_order)

    assert len(api.calls) == 1
    assert (replayed.status_code, replayed.json()) == (200, ANSWER)


# S10-T31
async def test_an_unrecorded_request_is_refused_and_asks_to_re_record(tmp_path: Path) -> None:
    cassette = tmp_path / "smoke.jsonl"
    await record(cassette, Api())

    with pytest.raises(ConfigurationError, match=r"smoke\.jsonl.*re-record"):
        await post(CassetteTransport(cassette), {**BODY, "model": "mistral-small-2609"})
    with pytest.raises(ConfigurationError, match="re-record"):
        await post(CassetteTransport(tmp_path / "absent.jsonl"), BODY)


# S10-T32
async def test_recording_stores_the_exchange_without_any_header_or_secret(tmp_path: Path) -> None:
    cassette = tmp_path / "smoke.jsonl"
    cassette.write_text('{"stale": true}\n', encoding="utf-8")
    api = Api()

    await record(cassette, api)

    text = cassette.read_text(encoding="utf-8")
    assert api.calls[0].headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in text
    assert "authorization" not in text.lower()
    assert "req-1" not in text
    [exchange] = [json.loads(line) for line in text.splitlines()]
    assert exchange["request"] == {
        "method": "POST",
        "path": "/v1/chat/completions",
        "body": BODY,
    }
    assert exchange["response"] == {"status": 200, "body": ANSWER}


class Scripted:
    """The real API answering each request with the next status of its script."""

    def __init__(self, *statuses: int) -> None:
        self.statuses = list(statuses)
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        status = self.statuses.pop(0)
        if status == 200:
            return httpx.Response(200, json=ANSWER)
        return httpx.Response(status, json={"message": "Rate limit exceeded"})


# S10-T73 (final review): a rate limit met while recording was kept and replayed to the retries,
# so the case ended unreachable and the cassette held the error.
async def test_recording_passes_an_error_through_without_keeping_it(tmp_path: Path) -> None:
    cassette = tmp_path / "smoke.jsonl"
    api = Scripted(429, 200)
    transport = CassetteTransport(cassette, record=True, real=httpx.MockTransport(api))

    first, retry = await post(transport, BODY), await post(transport, BODY)

    assert (first.status_code, retry.status_code, api.calls) == (429, 200, 2)
    [exchange] = [json.loads(line) for line in cassette.read_text(encoding="utf-8").splitlines()]
    assert exchange["response"] == {"status": 200, "body": ANSWER}


# S10-T74 (final review): a refusal from the API wiped the cassette it was recording over.
async def test_a_recording_refused_by_the_api_leaves_the_cassette_as_it_was(
    tmp_path: Path,
) -> None:
    cassette = tmp_path / "smoke.jsonl"
    recorded_before = '{"request": {}, "response": {}}\n'
    cassette.write_text(recorded_before, encoding="utf-8")
    transport = CassetteTransport(cassette, record=True, real=httpx.MockTransport(Scripted(401)))

    refused = await post(transport, BODY)

    assert refused.status_code == 401
    assert cassette.read_text(encoding="utf-8") == recorded_before


class Answers:
    """The real API answering each request with the next response of its list."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return self.responses.pop(0)


# S10-T82 (verification of the fixes): a 200 without a usable answer, which the classifier
# retries, was kept and replayed to the retries: recording never answers from the cassette.
async def test_recording_sends_every_request_and_the_last_answer_is_replayed(
    tmp_path: Path,
) -> None:
    cassette = tmp_path / "smoke.jsonl"
    api = Answers(httpx.Response(200, text="<html>proxy</html>"), httpx.Response(200, json=ANSWER))
    transport = CassetteTransport(cassette, record=True, real=httpx.MockTransport(api))

    first, retry = await post(transport, BODY), await post(transport, BODY)
    replayed = await post(CassetteTransport(cassette), BODY)

    assert (first.text, retry.json(), api.calls) == ("<html>proxy</html>", ANSWER, 2)
    assert replayed.json() == ANSWER


# S10-T90 (fourth round): a line separator inside a recorded text (U+2028, U+2029, U+0085) split
# the exchange in two when the cassette was read, and the replay failed on broken JSON.
async def test_a_recorded_text_with_line_separators_is_replayed(tmp_path: Path) -> None:
    cassette = tmp_path / "smoke.jsonl"
    text = "Un\u2028deux\u2029trois\u0085quatre"
    body = {**BODY, "messages": [{"role": "user", "content": text}]}
    await post(CassetteTransport(cassette, record=True, real=httpx.MockTransport(Api())), body)

    replayed = await post(CassetteTransport(cassette), body)

    assert (replayed.status_code, replayed.json()) == (200, ANSWER)
