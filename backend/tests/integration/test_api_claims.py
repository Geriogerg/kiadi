# SPDX-License-Identifier: AGPL-3.0-or-later
"""The claim search API end to end (roadmap S11): search, stream (SSE), share link, limits.

The fictional sitting of ``tests/fixtures/search``, its hashing embedder, and the scripted
stance and summary fakes; as the application role.
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.api.app import create_app
from paroles.api.deps import ClaimModels
from paroles.application.embed_passages import EmbedPassages
from paroles.domain.claims import client_fingerprint
from paroles.domain.enums import StanceLabel
from paroles.domain.ids import StatementId, uuid7
from paroles.domain.segmentation import segment_statement
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

from .conftest import as_recording

pytestmark = pytest.mark.integration

HYPOTHESIS = "Il faut repousser l'âge de départ à la retraite"
SALT = "not-a-real-salt"
LABELS = [StanceLabel.SUPPORTS, StanceLabel.SUPPORTS, StanceLabel.CONTRADICTS, StanceLabel.NUANCED]

Client = Callable[..., Any]


async def script(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
    """A label for every passage of the sitting, its whole text as the evidence."""
    async with session_factory() as session:
        texts = list(await session.scalars(text("SELECT text FROM passage ORDER BY id")))
    return {passage: (LABELS[n % len(LABELS)], passage, 0.9) for n, passage in enumerate(texts)}


@pytest.fixture
async def classifier(
    scripted_stance: Any, session_factory: async_sessionmaker[AsyncSession], sitting: Any
) -> Any:
    return scripted_stance(await script(session_factory))


@pytest.fixture
def api(
    migrated_url: str, app_url: str, sitting: Any, classifier: Any, scripted_summary: Any
) -> Client:
    """``api(**settings)`` opens a client of an app with the sitting's search services."""

    @asynccontextmanager
    async def open_api(
        *,
        models: ClaimModels | str | None = "default",
        address: str = "127.0.0.1",
        **overrides: Any,
    ) -> AsyncIterator[httpx.AsyncClient]:
        settings = Settings(
            _env_file=None,
            env="test",
            database_url=migrated_url,
            app_database_url=app_url,
            fingerprint_salt=SALT,
            **overrides,
        )
        if models == "default":
            models = ClaimModels(
                embedder=sitting.embedder, classifier=classifier, writer=scripted_summary()
            )
        app = create_app(settings, claims=models if isinstance(models, ClaimModels) else None)
        transport = httpx.ASGITransport(app=app, client=(address, 4321))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
        await app.state.engine.dispose()

    return open_api


def search_body(sitting: Any, hypothesis: str = HYPOTHESIS, person: str = "A") -> dict[str, Any]:
    return {"person_id": str(sitting.persons[person].id), "hypothesis": hypothesis}


def events(stream: str) -> list[tuple[str, Any]]:
    """The (event, data) of each server-sent event; comments (keep-alive pings) left out."""
    found = []
    for block in stream.strip().split("\n\n"):
        lines = [line for line in block.splitlines() if not line.startswith(":")]
        if not lines:
            continue
        fields = dict(line.split(": ", 1) for line in lines)
        found.append((fields["event"], json.loads(fields["data"])))
    return found


async def searched(client: httpx.AsyncClient, sitting: Any) -> str:
    response = await client.post("/v1/claims/search", json=search_body(sitting))
    assert response.status_code == 202, response.text
    query_id: str = response.json()["query_id"]
    return query_id


async def streamed(client: httpx.AsyncClient, query_id: str) -> list[tuple[str, Any]]:
    response = await client.get(f"/v1/claims/{query_id}/stream")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-robots-tag"] == "noindex"
    found = events(response.text)
    found.append(("x-method-version", response.headers.get("x-method-version")))
    return found


def method_version(stream: list[tuple[str, Any]]) -> Any:
    """The method version the stream's response header gave."""
    return dict(stream)["x-method-version"]


async def count(session_factory: async_sessionmaker[AsyncSession], sql: str) -> int:
    async with session_factory() as session:
        return int(await session.scalar(text(sql)) or 0)


# S11-T46
async def test_post_search_returns_202_with_the_query_id_and_headers(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with api(address="203.0.113.7") as client:
        response = await client.post("/v1/claims/search", json=search_body(sitting))

    assert response.status_code == 202
    body = response.json()
    query_id = body["query_id"]
    assert response.headers["location"] == f"/v1/claims/{query_id}"
    assert body["stream_url"] == f"/v1/claims/{query_id}/stream"
    assert response.headers["x-robots-tag"] == "noindex"
    assert response.headers["x-method-version"] == body["method_version"]
    assert len(body["method_version"]) == 12
    async with session_factory() as session:
        row = (await session.execute(text("SELECT * FROM claim_query"))).one()
    assert str(row.id) == query_id
    assert len(row.passage_ids) == 20  # the search's best passages, recorded for the share link
    # Only a keyed hash of the address is kept, never the address.
    assert row.client_fingerprint_hash == client_fingerprint("203.0.113.7", salt=SALT)
    assert "203.0.113.7" not in json.dumps([str(value) for value in row])


# S11-T47
async def test_the_stream_sends_passages_then_conclusion_summary_and_done(
    api: Client,
    sitting: Any,
    classifier: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        query_id = await searched(client, sitting)
        stream = await streamed(client, query_id)

    kinds = [kind for kind, _ in stream][:-1]
    assert kinds == [
        *(["passage_classified"] * 5 + ["progress"]) * 4,
        "conclusion",
        "summary",
        "done",
    ]
    passages = [data for kind, data in stream if kind == "passage_classified"]
    assert [item["rank"] for item in passages] == list(range(1, 21))
    first = passages[0]
    assert first["source"]["url"] == "https://exemple.example/seance/1"
    # A record's span is the moment of the speech in the video of its sitting: not shown (S22).
    assert first["moment"] is None
    assert first["label"] in {label.value for label in StanceLabel}
    assert first["evidence"] == {"start": 0, "end": len(first["text"])}
    assert (first["cached"], first["unclassified"]) == (False, None)
    assert stream[4 + 1] == ("progress", {"classified": 5, "total": 20})
    conclusion = dict(stream)["conclusion"]
    assert conclusion["formula"] == "conclusion@1"
    assert sum(conclusion["counts"].values()) == 20
    summary = dict(stream)["summary"]
    assert summary["sentences"]
    assert summary["cached"] is False
    assert dict(stream)["done"]["stats"]["examined"] == 20
    assert dict(stream)["done"]["method_version"] == method_version(stream)
    assert len(classifier.calls) == 20
    assert await count(session_factory, "SELECT count(*) FROM stance_judgment") == 20
    assert await count(session_factory, "SELECT count(*) FROM claim_summary") == 1
    assert await count(session_factory, "SELECT count(*) FROM llm_usage") == 21


# S22 (CLAUDE.md principle 1): a passage of a recording is shown with its moment, in the stream
# and in the stored result a share link reads.
async def test_a_passage_of_a_video_gives_its_moment(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        statement_id = await session.scalar(text("SELECT id FROM statement LIMIT 1"))
        rows = await session.execute(text("SELECT id, start_ms, end_ms FROM passage"))
        spans = {str(row.id): {"start_ms": row.start_ms, "end_ms": row.end_ms} for row in rows}
    await as_recording(session_factory, statement_id)  # the sitting's one source: a video

    async with api() as client:
        query_id = await searched(client, sitting)
        stream = await streamed(client, query_id)
        shared = (await client.get(f"/v1/claims/{query_id}")).json()

    passages = [data for kind, data in stream if kind == "passage_classified"]
    assert passages
    assert {item["source"]["kind"] for item in passages} == {"video"}
    assert [item["moment"] for item in passages] == [spans[item["passage_id"]] for item in passages]
    assert [item["moment"] for item in shared["passages"]] == [item["moment"] for item in passages]


# S11-T48
async def test_a_second_identical_search_comes_from_the_cache_in_under_500_ms(
    api: Client, sitting: Any, classifier: Any
) -> None:
    async with api() as client:
        first = await streamed(client, await searched(client, sitting))
        calls = len(classifier.calls)
        started = time.perf_counter()
        second = await streamed(client, await searched(client, sitting))
        elapsed = time.perf_counter() - started

    assert elapsed < 0.5
    assert len(classifier.calls) == calls  # no new classification
    again = [data for kind, data in second if kind == "passage_classified"]
    assert all(item["cached"] for item in again)
    assert [item["label"] for item in again] == [
        data["label"] for kind, data in first if kind == "passage_classified"
    ]
    assert dict(second)["summary"]["cached"] is True
    assert dict(second)["conclusion"] == dict(first)["conclusion"]


# S11-T49
async def test_over_budget_the_stream_still_answers_200_with_unclassified_passages(
    api: Client, sitting: Any, classifier: Any
) -> None:
    async with api(llm_monthly_budget_eur=0) as client:
        stream = await streamed(client, await searched(client, sitting))

    passages = [data for kind, data in stream if kind == "passage_classified"]
    assert len(passages) == 20
    assert {(item["label"], item["unclassified"]) for item in passages} == {(None, "budget")}
    assert dict(stream)["conclusion"] is None
    assert dict(stream)["summary"]["sentences"] == []
    assert dict(stream)["done"]["stats"]["unclassified"] == {"budget": 20}
    assert classifier.calls == []


# S11-T50
async def test_get_claim_returns_the_stored_result_for_a_share_link(
    api: Client, sitting: Any
) -> None:
    async with api() as client:
        query_id = await searched(client, sitting)
        stream = await streamed(client, query_id)
        response = await client.get(f"/v1/claims/{query_id}")
        unknown = await client.get(f"/v1/claims/{uuid4()}")

    assert response.status_code == 200
    assert response.headers["x-robots-tag"] == "noindex"
    body = response.json()
    assert response.headers["x-method-version"] == body["method_version"]
    assert body["query_id"] == query_id
    assert body["hypothesis"] == HYPOTHESIS
    streamed_passages = [data for kind, data in stream if kind == "passage_classified"]
    assert [(p["passage_id"], p["label"]) for p in body["passages"]] == [
        (p["passage_id"], p["label"]) for p in streamed_passages
    ]
    assert body["conclusion"] == dict(stream)["conclusion"]
    assert body["summary"]["sentences"] == dict(stream)["summary"]["sentences"]
    assert body["stats"] == dict(stream)["done"]["stats"]
    assert body["method_version"] == dict(stream)["done"]["method_version"]
    assert unknown.status_code == 404
    assert unknown.headers["content-type"] == "application/problem+json"


# S11-T51
async def test_search_is_rate_limited_per_ip(api: Client, sitting: Any) -> None:
    async with api(claim_rate_limit=2) as client:
        statuses = [
            (await client.post("/v1/claims/search", json=search_body(sitting))).status_code
            for _ in range(2)
        ]
        refused = await client.post("/v1/claims/search", json=search_body(sitting))
    async with api(claim_rate_limit=2, address="198.51.100.4") as other:
        passed = await other.post("/v1/claims/search", json=search_body(sitting))

    assert statuses == [202, 202]
    assert refused.status_code == 429
    assert refused.headers["content-type"] == "application/problem+json"
    assert 3500 <= int(refused.headers["retry-after"]) <= 3600
    assert passed.status_code == 202


# S11-T52
async def test_unknown_or_inactive_person_and_invalid_hypothesis_are_refused(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        await session.execute(
            text("UPDATE person SET status = 'proposed', wikidata_qid = NULL WHERE id = :id"),
            {"id": sitting.persons["B"].id},
        )
        await session.commit()
    long_one = "Il faut " + "vraiment " * 40 + "repousser la retraite"
    async with api() as client:
        unknown = await client.post(
            "/v1/claims/search", json={**search_body(sitting), "person_id": str(uuid4())}
        )
        proposed = await client.post("/v1/claims/search", json=search_body(sitting, person="B"))
        invalid = [
            await client.post("/v1/claims/search", json=search_body(sitting, hypothesis))
            for hypothesis in ("ok", "   o \n  ", long_one)
        ]

    assert (unknown.status_code, proposed.status_code) == (404, 404)
    assert [response.status_code for response in invalid] == [422, 422, 422]
    for response in invalid:
        assert response.headers["content-type"] == "application/problem+json"
        assert "vraiment" not in response.text  # the hypothesis is never echoed back
    assert await count(session_factory, "SELECT count(*) FROM claim_query") == 0


# S11-T53
async def test_search_is_unavailable_when_the_search_services_are_not_configured(
    api: Client, sitting: Any, hashing_embedder: Any
) -> None:
    async with api(models=None) as client:
        posted = await client.post("/v1/claims/search", json=search_body(sitting))
        stream = await client.get(f"/v1/claims/{uuid4()}/stream")
    # The index holds the vectors of another model than the one loaded.
    foreign = ClaimModels(embedder=hashing_embedder(model_id="test/other@1"))
    async with api(models=foreign) as client:
        mismatched = await client.post("/v1/claims/search", json=search_body(sitting))

    assert (posted.status_code, stream.status_code, mismatched.status_code) == (503, 503, 503)
    assert posted.headers["content-type"] == "application/problem+json"


# S11-T54
async def test_the_stream_of_an_unknown_query_is_404(
    api: Client, sitting: Any, classifier: Any, scripted_summary: Any
) -> None:
    async with api() as client:
        missing = await client.get(f"/v1/claims/{uuid4()}/stream")
        query_id = await searched(client, sitting)
    # The summary prompt changed since the search: its stream would mix two methods.
    changed = ClaimModels(
        embedder=sitting.embedder,
        classifier=classifier,
        writer=scripted_summary(prompt_version="summary@2"),
    )
    async with api(models=changed) as client:
        conflict = await client.get(f"/v1/claims/{query_id}/stream")
        shared = await client.get(f"/v1/claims/{query_id}")

    assert missing.status_code == 404
    assert missing.headers["content-type"] == "application/problem+json"
    assert conflict.status_code == 409
    assert shared.status_code == 200  # the share link still shows the stored result


# R03: an invisible character is refused before anything is searched or stored, and the text is
# never echoed. The body is sent as ASCII JSON: a lone surrogate travels as its escape.
@pytest.mark.parametrize("char", ["\u200b", "\U000e0041", "\u202e", "\ue000", "\ud800"])
async def test_invisible_characters_are_refused(
    api: Client, sitting: Any, session_factory: async_sessionmaker[AsyncSession], char: str
) -> None:
    hypothesis = f"Il faut repousser{char} l'âge de départ à la retraite"
    async with api() as client:
        response = await client.post(
            "/v1/claims/search",
            content=json.dumps(search_body(sitting, hypothesis)).encode("ascii"),
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert "repousser" not in response.text  # the hypothesis is never echoed back
    assert await count(session_factory, "SELECT count(*) FROM claim_query") == 0


# R05: a passage of a search shows the licence of its source, in the stream and the share link.
async def test_a_passage_shows_the_license_of_its_source(api: Client, sitting: Any) -> None:
    async with api() as client:
        query_id = await searched(client, sitting)
        stream = await streamed(client, query_id)
        shared = (await client.get(f"/v1/claims/{query_id}")).json()

    streamed_cards = [data for kind, data in stream if kind == "passage_classified"]
    assert {card["source"]["license"] for card in streamed_cards} == {"etalab-2.0"}
    assert {card["source"]["license"] for card in shared["passages"]} == {"etalab-2.0"}


async def two_streams(
    client: httpx.AsyncClient, sitting: Any, classifier: Any
) -> tuple[list[tuple[str, Any]], list[tuple[str, Any]]]:
    """Two streams of one search, opened at once (a reload, a second tab)."""
    classifier.yields = 5  # a call takes time: the streams overlap
    query_id = await searched(client, sitting)
    first, second = await asyncio.gather(streamed(client, query_id), streamed(client, query_id))
    return first, second


def classified(stream: list[tuple[str, Any]]) -> list[Any]:
    return [data for kind, data in stream if kind == "passage_classified"]


# R07 (review M-09): each stream paid for every passage of the search.
async def test_two_streams_of_one_search_classify_once(
    api: Client,
    sitting: Any,
    classifier: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        first, _ = await two_streams(client, sitting, classifier)

    passages = len(classified(first))
    assert passages > 1
    assert len(classifier.calls) == passages
    paid = "SELECT count(*) FROM llm_usage WHERE purpose = 'stance'"
    assert await count(session_factory, paid) == passages


async def test_the_second_stream_replays_what_the_first_stored(
    api: Client, sitting: Any, classifier: Any
) -> None:
    async with api() as client:
        first, second = await two_streams(client, sitting, classifier)

    one, other = classified(first), classified(second)
    # Each passage was paid for once: one stream classified it, the other read what it stored.
    assert [a["cached"] != b["cached"] for a, b in zip(one, other, strict=True)] == [True] * len(
        one
    )
    assert [item["label"] for item in one] == [item["label"] for item in other]
    assert sorted([dict(first)["summary"]["cached"], dict(second)["summary"]["cached"]]) == [
        False,
        True,
    ]


# R07 (review M-09): only the POST counted, so a stream could be opened again and again.
async def test_stream_openings_count_towards_the_client_limit(api: Client, sitting: Any) -> None:
    # Over the budget, nothing is ever stored: every opening still has passages to classify.
    async with api(claim_rate_limit=2, llm_monthly_budget_eur=0) as client:
        query_id = await searched(client, sitting)  # 1
        url = f"/v1/claims/{query_id}/stream"
        first = await client.get(url)  # part of the search
        again = await client.get(url)  # 2
        refused = await client.get(url)
    async with api(claim_rate_limit=2, address="198.51.100.4") as other:
        theirs = await other.get(url)  # another client: its own limit

    assert [first.status_code, again.status_code, theirs.status_code] == [200, 200, 200]
    assert refused.status_code == 429
    assert refused.headers["content-type"] == "application/problem+json"
    assert 3500 <= int(refused.headers["retry-after"]) <= 3600


# S16: every open stream holds a database connection and pays a model, so a client has few.
async def test_a_client_streams_at_most_two_searches_at_once(
    api: Client, sitting: Any, classifier: Any
) -> None:
    classifier.yields = 5  # a call takes time: the streams overlap
    async with api() as client:
        query_id = await searched(client, sitting)
        url = f"/v1/claims/{query_id}/stream"
        at_once = await asyncio.gather(client.get(url), client.get(url), client.get(url))
        later = await client.get(url)  # the streams ended: their places are free

    assert sorted(response.status_code for response in at_once) == [200, 200, 429]
    refused = next(response for response in at_once if response.status_code == 429)
    assert refused.headers["content-type"] == "application/problem+json"
    assert 1 <= int(refused.headers["retry-after"]) <= 30  # seconds, not the hour of the limit
    assert later.status_code == 200


async def test_a_stream_refused_for_its_number_is_not_counted_as_a_search(
    api: Client, sitting: Any, classifier: Any
) -> None:
    classifier.yields = 5
    # Over the budget, nothing is ever stored: every opening counts towards the hourly limit.
    async with api(
        claim_concurrent_streams=1, claim_rate_limit=3, llm_monthly_budget_eur=0
    ) as client:
        query_id = await searched(client, sitting)  # 1
        url = f"/v1/claims/{query_id}/stream"
        await client.get(url)  # part of the search
        at_once = await asyncio.gather(client.get(url), client.get(url))  # 2, and one refused
        last = await client.get(url)  # 3: the refused one took nothing from the limit

    assert sorted(response.status_code for response in at_once) == [200, 429]
    assert last.status_code == 200


async def test_a_client_that_leaves_gives_its_place_back(
    api: Client, sitting: Any, classifier: Any
) -> None:
    classifier.yields = 1000  # a stream long enough to be left before it ends
    async with api(claim_concurrent_streams=1) as client:
        query_id = await searched(client, sitting)
        url = f"/v1/claims/{query_id}/stream"
        open_stream = asyncio.create_task(client.get(url))
        await classifier.called.wait()  # the stream is classifying: it holds the place
        meanwhile = await client.get(url)
        open_stream.cancel()  # the client goes away: the server stops the stream
        with pytest.raises(asyncio.CancelledError):
            await open_stream
        classifier.yields = 0
        after = await client.get(url)

    assert meanwhile.status_code == 429
    assert after.status_code == 200


async def said_by_a(
    uow_factory: Any, sitting: Any, session_factory: async_sessionmaker[AsyncSession], words: str
) -> Any:
    """A statement of A at the end of the sitting, cut and embedded: the ID of its passage."""
    async with session_factory() as session:
        last = await session.scalar(
            text("SELECT id FROM statement WHERE person_id = :person ORDER BY start_ms DESC"),
            {"person": sitting.persons["A"].id},
        )
        end = await session.scalar(text("SELECT max(end_ms) FROM statement"))
    async with uow_factory() as uow:
        author = await uow.users.get_by_handle("bot:exemple")
        statement = await uow.statements.get_public(StatementId(last))
        added = await uow.statements.add(
            replace(
                statement, id=StatementId(uuid7()), text=words, start_ms=end, end_ms=end + 1000
            ),
            ChangeContext(author_id=author.id, reason="test"),
        )
        await uow.passages.replace_for_statement(added.id, segment_statement(added))
        await uow.commit()
    await EmbedPassages(uow_factory, sitting.embedder).run()
    async with session_factory() as session:
        return await session.scalar(
            text("SELECT id FROM passage WHERE statement_id = :id"), {"id": added.id}
        )


async def found(
    client: httpx.AsyncClient, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> list[Any]:
    """The passages a search of the hypothesis examines, best first."""
    query_id = await searched(client, sitting)
    async with session_factory() as session:
        passage_ids = await session.scalar(
            text("SELECT passage_ids FROM claim_query WHERE id = :id"), {"id": query_id}
        )
    return list(passage_ids)


# R11: "Défavorable.", "Même avis." take their meaning from an amendment no context gives.
async def test_very_short_statements_are_left_out_of_claim_search(
    api: Client, sitting: Any, uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    short = await said_by_a(
        uow_factory,
        sitting,
        session_factory,
        "Repousser l'âge de départ à la retraite : défavorable.",
    )

    async with api(claim_min_statement_words=0) as client:
        kept = await found(client, sitting, session_factory)
    async with api() as client:
        left_out = await found(client, sitting, session_factory)

    assert short in kept  # nine words, those of the hypothesis: found when none is left out
    assert short not in left_out  # under ten words: left out by default
    assert len(left_out) == len(kept)  # the next passage takes its place
