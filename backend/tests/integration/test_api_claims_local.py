# SPDX-License-Identifier: AGPL-3.0-or-later
"""A claim search with the local NLI model, end to end (roadmap S32, ADR-0030).

The app is built by its composition root (``paroles.asgi``) from settings that hold a Mistral
key, as a developer's .env may: the key turns nothing on. The model's probabilities are scripted
(the real model runs in ``tests/ml``); the fictional sitting of ``tests/fixtures/search`` and its
hashing embedder; as the application role. Every connection out of the machine is refused.
"""

import json
from functools import partial
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles import asgi
from paroles.adapters.ml.nli_stance import REPOSITORY, NliStanceClassifier
from paroles.domain.enums import StanceLabel
from paroles.settings import Settings

pytestmark = pytest.mark.integration

HYPOTHESIS = "Il faut repousser l'âge de départ à la retraite"
LABELS = [StanceLabel.SUPPORTS, StanceLabel.SUPPORTS, StanceLabel.CONTRADICTS, StanceLabel.NUANCED]
# (entailment, neutral, contradiction) that nli_label turns into each label.
PROBABILITIES = {
    StanceLabel.SUPPORTS: (0.9, 0.05, 0.05),
    StanceLabel.CONTRADICTS: (0.05, 0.05, 0.9),
    StanceLabel.NUANCED: (0.45, 0.1, 0.45),
}
OFF_TOPIC = (0.1, 0.8, 0.1)


class ScriptedNli:
    """The probabilities of the model, scripted by passage text; records what it reads."""

    def __init__(self, texts: list[str]) -> None:
        self.labels = {passage: LABELS[n % len(LABELS)] for n, passage in enumerate(texts)}
        self.read: list[str] = []

    def __call__(self, premise: str, hypothesis: str) -> tuple[float, float, float]:
        self.read.append(premise)
        label = self.labels.get(premise)
        return OFF_TOPIC if label is None else PROBABILITIES[label]


def events(stream: str) -> list[tuple[str, Any]]:
    found = []
    for block in stream.strip().split("\n\n"):
        lines = [line for line in block.splitlines() if not line.startswith(":")]
        if lines:
            fields = dict(line.split(": ", 1) for line in lines)
            found.append((fields["event"], json.loads(fields["data"])))
    return found


async def search(client: httpx.AsyncClient, sitting: Any) -> list[tuple[str, Any]]:
    body = {"person_id": str(sitting.persons["A"].id), "hypothesis": HYPOTHESIS}
    response = await client.post("/v1/claims/search", json=body)
    assert response.status_code == 202, response.text
    stream = await client.get(f"/v1/claims/{response.json()['query_id']}/stream")
    assert stream.status_code == 200, stream.text
    return events(stream.text)


async def rows(session_factory: async_sessionmaker[AsyncSession], sql: str) -> list[Any]:
    async with session_factory() as session:
        return list(await session.execute(text(sql)))


# S32-T7: criteria 2 and 3 of S32.
async def test_a_search_with_the_local_nli_model_sends_nothing_out_and_pays_nothing(
    *,
    migrated_url: str,
    app_url: str,
    sitting: Any,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    no_way_out: Any,
) -> None:
    texts = [row.text for row in await rows(session_factory, "SELECT text FROM passage")]
    model = ScriptedNli(texts)
    monkeypatch.setattr(asgi, "find_spec", lambda name: object())
    monkeypatch.setattr(asgi, "load_embedder", lambda settings: sitting.embedder)
    monkeypatch.setattr(
        asgi, "NliStanceClassifier", partial(NliStanceClassifier, probabilities=model)
    )
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=migrated_url,
        app_database_url=app_url,
        fingerprint_salt="not-a-real-salt",
        mistral_api_key="not-a-real-mistral-key",
        mistral_max_attempts=1,
    )
    guard = no_way_out(make_url(app_url).host)
    app = asgi.create_app(settings)
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 4321))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        first = await search(client, sitting)
        read = len(model.read)
        second = await search(client, sitting)
    await app.state.engine.dispose()

    assert guard.attempts == []
    passages = [data for kind, data in first if kind == "passage_classified"]
    assert len(passages) == 20
    assert {item["label"] for item in passages} >= {"supports", "contradicts"}
    assert all(item["unclassified"] is None for item in passages)
    assert dict(first)["conclusion"] is not None
    assert dict(first)["summary"] == {"sentences": [], "reason": "unavailable", "cached": False}
    assert await rows(session_factory, "SELECT count(*) FROM llm_usage") == [(0,)]
    assert await rows(
        session_factory, "SELECT DISTINCT engine, engine_version FROM stance_judgment"
    ) == [("nli", f"{REPOSITORY}@{settings.nli_revision}")]
    # The same search again: every label comes from storage, the model reads nothing more.
    assert len(model.read) == read == 20
    again = [data for kind, data in second if kind == "passage_classified"]
    assert [item["cached"] for item in again] == [True] * 20
