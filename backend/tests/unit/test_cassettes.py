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
